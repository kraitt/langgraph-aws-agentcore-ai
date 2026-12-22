# One image for every Python service, which docker-compose.yml gives its command. Built
# from the root of the repo. The images AWS runs are the Dockerfiles beside the code.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv

WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

# dev is for moto, which the stand-in for the prompts uses, and docker is for profiles
# made by `aws login`.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-cache --only-group server --only-group context \
    --only-group runtime --only-group dev --only-group docker

COPY data data
COPY cdk/prompts cdk/prompts
COPY context context
COPY agents agents
COPY api api
COPY docker/services local
