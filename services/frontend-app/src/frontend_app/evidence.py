"""Fotos de las repeticiones con errores, solo si el usuario lo pide: camera.js manda una tira de 4 fotos con el
esqueleto y aquí se guarda en un bucket privado de MinIO, una carpeta por sesión, que las borra solo a los DAYS días.
Conexión y credenciales, como en media.py; bucket en EVIDENCE_BUCKET (session-evidence)."""

import base64
import binascii
import os

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from frontend_app.coach import SESSION_ID
from frontend_app.media import MediaError
from frontend_app.text import EXERCISES

DAYS = 30
MAX_BYTES = 512 * 1024  # la tira (4 fotos de 240 px) ocupa unos 40 KB: esto ya no es una tira


def parse(shot: object) -> tuple[str, str, int, bytes]:
    """La foto tal como llega del navegador → (session_id, exercise, n, jpeg). ValueError si algo no encaja."""
    if not isinstance(shot, dict):
        raise ValueError("la foto no es un objeto")
    session_id, exercise, n, data = (shot.get(k) for k in ("session_id", "exercise", "n", "jpeg"))
    if not (isinstance(session_id, str) and SESSION_ID.fullmatch(session_id)):
        raise ValueError("id de sesión no válido")
    if not (isinstance(exercise, str) and exercise in EXERCISES):
        raise ValueError("ejercicio desconocido")
    if type(n) is not int or not 1 <= n < 10_000:
        raise ValueError("número de repetición no válido")
    if not isinstance(data, str) or len(data) > (MAX_BYTES + 2) // 3 * 4:
        raise ValueError("foto no válida o demasiado grande")
    try:
        jpeg = base64.b64decode(data, validate=True)
    except binascii.Error:
        raise ValueError("la foto no viene en base64") from None
    if not (jpeg.startswith(b"\xff\xd8\xff") and jpeg.endswith(b"\xff\xd9")):
        raise ValueError("la foto no es un JPEG")
    return session_id, exercise, n, jpeg


class Evidence:
    def __init__(self, s3=None, *, bucket: str | None = None):
        self.s3 = s3 or boto3.client("s3", config=Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 2}))
        self.bucket = bucket or os.environ.get("EVIDENCE_BUCKET", "session-evidence")
        self._ready = False

    def save(self, session_id: str, exercise: str, n: int, jpeg: bytes) -> str:
        key = f"{_folder(session_id)}{exercise}-{n:03d}.jpg"
        try:
            self._prepare()
            self.s3.put_object(Bucket=self.bucket, Key=key, Body=jpeg, ContentType="image/jpeg")
        except (BotoCoreError, ClientError) as e:
            raise MediaError(f"MinIO no guarda la foto: {e}") from None
        return key

    def delete(self, session_id: str) -> int:
        """Borra las fotos de una sesión. Devuelve cuántas había."""
        folder, deleted = _folder(session_id), 0
        try:  # se borra según se lista: cada vuelta trae las siguientes (de 1000 en 1000)
            while found := self.s3.list_objects_v2(Bucket=self.bucket, Prefix=folder).get("Contents"):
                for obj in found:
                    self.s3.delete_object(Bucket=self.bucket, Key=obj["Key"])
                    deleted += 1
        except ClientError as e:
            if e.response["Error"]["Code"] != "NoSuchBucket":  # sin bucket no hay fotos
                raise MediaError(f"MinIO no borra las fotos: {e}") from None
        except BotoCoreError as e:
            raise MediaError(f"MinIO no borra las fotos: {e}") from None
        return deleted

    def _prepare(self) -> None:
        """Crea el bucket (privado, como todos en MinIO) con la regla que borra las fotos a los DAYS días."""
        if self._ready:
            return
        try:
            self.s3.create_bucket(Bucket=self.bucket)
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                raise
        self.s3.put_bucket_lifecycle_configuration(Bucket=self.bucket, LifecycleConfiguration={"Rules": [
            {"ID": f"borrar-a-los-{DAYS}-dias", "Status": "Enabled", "Filter": {"Prefix": ""},
             "Expiration": {"Days": DAYS}}]})
        self._ready = True


def _folder(session_id: str) -> str:
    if not SESSION_ID.fullmatch(session_id):  # sin esto, "" sería el bucket entero
        raise ValueError(f"id de sesión no válido: {session_id!r}")
    return f"{session_id}/"
