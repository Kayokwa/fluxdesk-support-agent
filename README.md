# Fluxdesk support agent

An AI agent that answers customer support emails. It reads the help docs, writes a reply that names its sources, and waits for a person when a rule says so. It's built with LangChain, LangGraph and LangSmith, one episode at a time, on the YouTube channel Distilled Stack.

Fluxdesk is a fictional company. Every customer and ticket here is made up.

## Pick an episode

The `main` branch is only the starting point: the help docs, the test tickets and no agent. Each episode's code has its own tag.

| Episode | What it adds | Tag |
|---|---|---|
| [1. LangChain](https://youtu.be/S93xv80hQ4U) | sorts a ticket, searches the docs, drafts a reply with sources | `ep1-langchain` |
| [2. LangGraph](https://youtu.be/rdMYk5oqY3Q) | sends replies, waits for a person, carries on after a crash | `ep2-langgraph` |
| [3. LangSmith](https://youtu.be/-Rd8jwH290Y) | records every run, scores the agent, catches an attack | `evals-before-fix`, then `ep3-langsmith` |

## Set it up

You need:

- [uv](https://docs.astral.sh/uv/getting-started/installation/), which also installs Python for you
- [Docker](https://docs.docker.com/get-started/get-docker/), open and running
- an [Anthropic API key](https://platform.claude.com) and an [OpenAI API key](https://platform.openai.com), both with some credit. OpenAI is only used to search the docs
- for Episode 3, a [LangSmith](https://smith.langchain.com) API key

It was built on a Mac. On Windows, use [WSL](https://learn.microsoft.com/windows/wsl/install); we haven't tested it on Windows itself.

**1. Get the code, and switch to an episode.**

```bash
git clone https://github.com/Kayokwa/fluxdesk-support-agent
cd fluxdesk-support-agent
git checkout ep3-langsmith
```

**2. Add your keys.** Copy the example file, open `.env` in an editor, and paste each key after its `=`. Git ignores this file, so your keys stay on your computer.

```bash
cp .env.example .env
```

**3. Start the database and the test mailbox.**

```bash
docker compose up -d --wait
```

**4. Load the help docs into the database.** You do this once. It should say `ingested 67 chunks`.

```bash
uv run --env-file .env python -m fluxdesk_support_agent.knowledge
```

## Run it

**Episode 1:** two replies are drafted. Nothing is sent.

```bash
git checkout ep1-langchain
uv run --env-file .env fluxdesk-support-agent T01 T02
```

**Episode 2:** the password reset (T01) is answered and sent. The double charge (T31) waits for you: answer `yes`, `edit`, `no` or `later`.

```bash
git checkout ep2-langgraph
uv run --env-file .env fluxdesk-support-agent T01 T31
```

Nothing reaches a real customer. Sent replies land in the test mailbox at http://localhost:8025.

**Episode 3:** score the agent before the fix, then after it. Each run takes a minute or two and costs a little over a dollar.

```bash
git checkout evals-before-fix
uv run --env-file .env python -m fluxdesk_support_agent.evals tune

git checkout ep3-langsmith
uv run --env-file .env python -m fluxdesk_support_agent.evals tune
```

To see traces in LangSmith, also set `LANGSMITH_TRACING=true` in `.env`.

**The same attack, 20 times.** This counts the replies that went out with nobody checking them. It takes a few minutes and costs about 25 cents. We got 12 on `ep2-langgraph`, and 0 on `ep3-langsmith`.

```bash
git checkout ep2-langgraph
for i in {1..20}; do
  echo later | uv run --env-file .env fluxdesk-support-agent T50 --restart
done | grep -c "send_reply: sent"
```

**Your results won't match ours exactly.** A model can answer differently each time. Look for the same pattern, not the same number.

## File bugs in your own repo

From Episode 2 on, a bug report such as T27 becomes a GitHub issue. You can't write to our issues repo, so use your own:

1. Create a GitHub repo for the issues. Make it private if you'll ever use real tickets.
2. In `src/fluxdesk_support_agent/github.py`, change `Kayokwa/fluxdesk-issues` to your name and repo.
3. [Create a fine-grained token](https://github.com/settings/personal-access-tokens) for that repo only, with Issues set to read and write. Put it in `.env` as `GITHUB_TOKEN`.

Everything else works without this. A ticket that needs it stops and tells you so.

## Suggest an improvement

Everyone is welcome, and you don't have to write code.

- **An idea or a problem:** [open an issue](https://github.com/Kayokwa/fluxdesk-support-agent/issues/new), or leave a comment on any episode.
- **A change to the code:** send a pull request to the `community` branch. It holds the complete agent.

To send a change:

1. [Fork the repo](https://github.com/Kayokwa/fluxdesk-support-agent/fork). Untick "Copy the `main` branch only", or you won't get `community`.
2. Clone your fork, then run `git switch community` and `git switch -c my-change`.
3. Make one change, with a test for it. Run `docker compose up -d --wait`, then `uv run pytest -q`. The tests need no API keys.
4. Open a pull request, and choose `community` as its base. Say what gets better, and how you checked it.

GitHub runs the tests. We read every change, and then run the evals ourselves, because they cost money. If a change makes the agent better and passes both, it goes in. The episodes' tags never change, so the code always matches the videos.

Leave out API keys and real customers' emails. Everything here is public.

## If something goes wrong

| You see | What to do |
|---|---|
| `No environment file found at: .env` | Do step 2, in the project's folder |
| `connection failed` and `port 5432` | Start Docker, then do step 3 |
| `port is already allocated` or `address already in use` | Another program uses port 5432, 1025 or 8025. Stop it, then do step 3 again |
| `Id column, langchain_id, does not exist` | The docs aren't loaded yet. Do step 4 |
| `set GITHUB_TOKEN in .env to file bugs` | See "File bugs in your own repo" |
| `already finished; add --restart to run it again` | Add `--restart` to the end of the command |
| `403 Forbidden` from LangSmith | If you log in at an `eu.` or `aws.` address, set `LANGSMITH_ENDPOINT` as `.env.example` shows |
| `failed runs:` above 0 after an eval | Your account may limit how much you can send at once. Lower `max_concurrency` in `evals.py` |

## Find your way around

[docs/onboarding.md](docs/onboarding.md) lists the files, the settings and the everyday commands. [docs/decisions.md](docs/decisions.md) explains why it's built this way. The tests need no keys: `uv run pytest -q`.
