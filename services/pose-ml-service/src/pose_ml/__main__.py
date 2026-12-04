"""python -m pose_ml: arranca el servidor (lo usa el contenedor). HOST=0.0.0.0 para escuchar fuera de la máquina."""

import logging
import os

import uvicorn

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
uvicorn.run("pose_ml.app:create_app", factory=True,
            host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")),
            ws_max_size=2 * 1024 * 1024,   # un frame de hasta 1920×1080 en JPEG, PNG o WebP cabe de sobra
            ws_per_message_deflate=False,  # recomprimir imágenes ya comprimidas solo gasta CPU en ambos lados
            server_header=False)
