FROM ghcr.io/astral-sh/uv:0.7.8 AS uv
FROM python:3.12.10-slim-bookworm AS build

COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never
COPY .python-version pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
COPY migrations ./migrations
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12.10-slim-bookworm

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=build /app/.venv /app/.venv
USER 10001:10001
EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn", "speaky_agent.main:app", "--host", "0.0.0.0", "--port", "8000"]
