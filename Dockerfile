FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /usr/local/bin/uv
WORKDIR /srv/rift
ENV UV_NO_CACHE=1 UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 PATH="/srv/rift/.venv/bin:$PATH"
ARG EXTRAS=""
COPY pyproject.toml uv.lock LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project $EXTRAS
COPY src src
RUN uv sync --frozen --no-dev --no-editable $EXTRAS && useradd --uid 10001 --create-home rift && mkdir /data && chown rift /data
USER 10001
ENV RIFT_DATABASE_URL=sqlite+aiosqlite:////data/rift.db
EXPOSE 8000
CMD ["rift","serve","--host","0.0.0.0"]
