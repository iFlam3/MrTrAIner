FROM python:3.14-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH" \
    POSE_MODEL=/opt/models/pose_landmarker_full.task \
    HOST=0.0.0.0 \
    MPLBACKEND=Agg \
    MPLCONFIGDIR=/opt/matplotlib
WORKDIR /app

# 0) mediapipe enlaza libEGL y libGLESv2 aunque infiera en CPU: sin ellas no carga el modelo. Bastan los
#    despachadores de glvnd (KB); el paquete libegl1 exige libegl-mesa0, que arrastra Mesa y LLVM (~200 MB)
#    que en CPU no se usan: de libegl1 se extrae solo su librería.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgles2 \
 && cd /tmp && apt-get download libegl1 && dpkg-deb -x libegl1_*.deb / && rm libegl1_*.deb && ldconfig \
 && rm -rf /var/lib/apt/lists/*

# 1) Dependencias: capa cacheada mientras no cambie uv.lock.
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project

# 2) Modelo de pose de MediaPipe (Apache-2.0), verificado por hash: el servicio arranca sin red.
#    El directorio va antes: si lo crea ADD, le aplica también el --chmod (644, sin x) y nobody no puede entrar.
RUN mkdir -m 755 /opt/models
ADD --checksum=sha256:5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1 --chmod=644 \
    https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task \
    /opt/models/pose_landmarker_full.task

# 3) mediapipe importa matplotlib al cargar: su caché de fuentes se genera aquí y no en cada arranque.
#    nobody necesita escribir en ella o matplotlib avisa y crea otra en /tmp.
RUN mkdir -p "$MPLCONFIGDIR" && python -c "import matplotlib.pyplot" && chown -R nobody "$MPLCONFIGDIR"

# 4) Código.
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-editable

USER nobody
EXPOSE 8000
CMD ["python", "-m", "pose_ml"]
