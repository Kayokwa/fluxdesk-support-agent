import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "infra" / "update.sh"
FAKE_DOCKER = """#!/bin/bash
echo "${VERSION:-} $*" >> "$DOCKER_LOG"
[ -z "${BREAK:-}" ] || ! [[ "${VERSION:-} $*" =~ $BREAK ]]
"""


class Server:
    """The real script and real git, with a stand-in for Docker."""

    def __init__(self, tmp_path: Path) -> None:
        self.origin, self.app, self.log = tmp_path / "origin", tmp_path / "app", tmp_path / "docker.log"
        fake = tmp_path / "bin" / "docker"
        fake.parent.mkdir()
        fake.write_text(FAKE_DOCKER)
        fake.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{fake.parent}:{os.environ['PATH']}",
            "DOCKER_LOG": str(self.log),
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        (self.origin / "infra").mkdir(parents=True)
        shutil.copy(SCRIPT, self.origin / "infra")
        self.git("init", "--quiet", "--initial-branch=live")
        self.first = self.release()
        self.git("clone", "--quiet", str(self.origin), str(self.app))
        (self.app / ".env").touch()

    def git(self, *args: str, where: Path | None = None) -> str:
        done = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=where or self.origin, env=self.env, check=True, capture_output=True, text=True,
        )
        return done.stdout.strip()

    def release(self) -> str:
        self.git("add", ".")
        self.git("commit", "--quiet", "--allow-empty", "-m", "a version")
        return self.git("rev-parse", "HEAD")

    def update(self, broken: str = "") -> tuple[int, list[str]]:
        self.log.write_text("")
        done = subprocess.run(["infra/update.sh"], cwd=self.app, env={**self.env, "BREAK": broken}, capture_output=True)
        return done.returncode, self.log.read_text().splitlines()

    @property
    def checked_out(self) -> str:
        return self.git("rev-parse", "HEAD", where=self.app)


@pytest.fixture
def server(tmp_path) -> Server:
    return Server(tmp_path)


def started(calls: list[str]) -> list[str]:
    return [call.split()[0] for call in calls if " up " in call]


def test_starts_a_new_version_once_and_removes_the_old_image(server) -> None:
    assert started(server.update()[1]) == [server.first]
    assert server.update() == (0, [])
    second = server.release()
    code, calls = server.update()
    assert (code, started(calls), server.checked_out) == (0, [second], second)
    assert any("builder prune" in call for call in calls)
    assert calls[-1].endswith(f"image rm fluxdesk-support-agent:{server.first}")


def test_goes_back_when_a_version_does_not_start_and_leaves_it_alone(server) -> None:
    server.update()
    bad = server.release()
    code, calls = server.update(broken=f"{bad} .* up ")
    assert (code, started(calls), server.checked_out) == (1, [bad, server.first], server.first)
    assert calls[-1].endswith(f"image rm fluxdesk-support-agent:{bad}")
    assert server.update() == (0, [])
    fixed = server.release()
    assert started(server.update()[1]) == [fixed]


@pytest.mark.parametrize("step", ["build", "load-docs"])
def test_a_failed_preparation_leaves_the_running_version_and_is_tried_again(server, step) -> None:
    server.update()
    second = server.release()
    code, calls = server.update(broken=step)
    assert (code, started(calls)) == (1, [])
    assert started(server.update()[1]) == [second]


def test_a_first_start_that_fails_is_tried_again(server) -> None:
    assert server.update(broken=" up ")[0] == 1
    assert started(server.update()[1]) == [server.first]


def test_waits_for_the_keys(server) -> None:
    (server.app / ".env").unlink()
    assert server.update() == (0, [])
