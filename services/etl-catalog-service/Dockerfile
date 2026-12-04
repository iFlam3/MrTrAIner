FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    FASTEMBED_CACHE_PATH=/opt/models \
    HF_HUB_OFFLINE=1 \
    PATH="/app/.venv/bin:$PATH"
# Sin telemetría, también durante el build: onnxruntime >= 1.32 en Linux sube telemetría 1DS a Microsoft
# por HTTPS (dejaba /tmp/.ses en la imagen) y huggingface_hub envía la suya al descargar.
ENV ORT_DISABLE_TELEMETRY=1 \
    HF_HUB_DISABLE_TELEMETRY=1
WORKDIR /app

# 1) Dependencias: capa cacheada mientras no cambie uv.lock.
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project

# 2) Modelo de embeddings dentro de la imagen: el ETL arranca sin red. Mismo modelo que EMBEDDING_MODEL.
RUN HF_HUB_OFFLINE=0 python -c "from fastembed import TextEmbedding; TextEmbedding('jinaai/jina-embeddings-v2-base-es')"
# huggingface_hub deja metadatos en 0600 y el ETL corre como nobody. Capa aparte: solo copia esos ficheros.
RUN find /opt/models ! -perm -a+r -exec chmod a+rX {} +

# 3) Código.
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

USER nobody
CMD ["python", "-m", "etl_catalog"]
