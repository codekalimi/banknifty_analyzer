# Production image. Build from the project root:  docker build -f deploy/Dockerfile -t bna .
FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app
# Dependencies first (cached layer), then the project itself
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY config ./config
RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH" \
    TZ=Asia/Kolkata \
    BNA_ENV=prod \
    BNA_DATA_DIR=/data \
    BNA_SECRETS_BACKEND=file \
    BNA_SECRETS_DIR=/run/secrets/bna

RUN useradd --create-home --uid 1000 bna && mkdir -p /data && chown bna:bna /data
USER bna
VOLUME ["/data"]
CMD ["bna", "doctor"]
