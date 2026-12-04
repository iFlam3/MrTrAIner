"""MinIO por S3: los GIFs de referencia del catálogo (subidos por etl-catalog). Los lee el servidor de Streamlit,
así MinIO no se expone al navegador. Conexión y credenciales, de las variables estándar de boto3:
AWS_ENDPOINT_URL_S3, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY y AWS_REGION."""

import os
import re

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

GIF_KEY = re.compile(r"videos/[0-9A-Za-z-]+\.gif")  # forma de gif_key en el catálogo: videos/0413-HsvHqgf.gif


class MediaError(Exception):
    """MinIO no responde o le falta el objeto: la interfaz enseña el resto sin el GIF."""


class Media:
    def __init__(self, s3=None, *, bucket: str | None = None):
        # Timeouts cortos: sin MinIO, la página sigue (sin GIF) en vez de quedarse colgada.
        self.s3 = s3 or boto3.client("s3", config=Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 2}))
        self.bucket = bucket or os.environ.get("S3_BUCKET", "exercise-media")

    def gif(self, key: str) -> bytes:
        if not GIF_KEY.fullmatch(key):
            raise ValueError(f"clave de GIF no válida: {key!r}")
        try:
            return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except (BotoCoreError, ClientError) as e:
            raise MediaError(f"MinIO no da el GIF {key}: {e}") from None
