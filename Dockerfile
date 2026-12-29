FROM python:3.12-slim-trixie
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /bin/uv
WORKDIR /app

# Libraries first: they rarely change, so Docker reuses this step.
COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --locked --no-dev --no-install-project

COPY src src
COPY data data
RUN uv sync --locked --no-dev

ENV PATH="/app/.venv/bin:$PATH"
# Logs appear as they are written, and in order.
ENV PYTHONUNBUFFERED=1
USER nobody
CMD ["uvicorn", "fluxdesk_support_agent.web:app", "--host", "0.0.0.0"]
