FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH" \
    STREAMLIT_SERVER_FILE_WATCHER_TYPE=none
WORKDIR /app

# 1) Dependencias: capa cacheada mientras no cambie uv.lock.
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project

# 2) Código. Streamlit lee .streamlit/config.toml del directorio de trabajo; camera.js y camera.css van en el paquete.
COPY .streamlit ./.streamlit
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

USER nobody
EXPOSE 8501
CMD ["python", "-m", "frontend_app"]
