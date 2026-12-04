"""ETL del catálogo: python -m etl_catalog [--force].

Configuración por entorno:
  PGHOST, PGUSER, PGPASSWORD, PGDATABASE                         libpq (psycopg)
  AWS_ENDPOINT_URL_S3, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY  boto3 (MinIO u otro S3)
  DATASET_DIR, KAGGLE_CSV, S3_BUCKET                             rutas y bucket (con valores por defecto)
"""

import argparse
import csv
import hashlib
import io
import json
import logging
import mimetypes
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

import boto3
import psycopg
from fastembed import TextEmbedding
from pgvector.psycopg import register_vector
from psycopg.types.json import Jsonb

from etl_catalog.transform import clean, match_kaggle, parse_kaggle, validate

EMBEDDING_MODEL = "jinaai/jina-embeddings-v2-base-es"  # el Dockerfile descarga este mismo modelo
MAX_REJECT_RATIO = 0.05  # puerta de calidad: si se rechaza más, el dataset está roto y no se carga nada
KAGGLE_COLS = ("id", "title", "description", "type", "body_part", "equipment", "level", "rating", "rating_desc")
EXERCISE_COLS = ("id", "name", "body_part", "equipment", "target", "muscle_group", "secondary_muscles",
                 "instructions", "instruction_steps", "gif_key", "image_key", "media_id", "attribution",
                 "source_created_at", "embedding", "kaggle_id")
log = logging.getLogger("etl_catalog")


def main() -> None:
    parser = argparse.ArgumentParser(prog="etl_catalog", description="Carga el catálogo de ejercicios.")
    parser.add_argument("--force", action="store_true", help="recarga aunque el origen no haya cambiado")
    force = parser.parse_args().force
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    started = datetime.now(UTC)

    dataset_dir = Path(os.environ.get("DATASET_DIR", "/data/exercises-dataset"))
    kaggle_csv = Path(os.environ.get("KAGGLE_CSV", "/data/kaggle-gym-exercise/megaGymDataset.csv"))
    bucket = os.environ.get("S3_BUCKET", "exercise-media")

    # Extract
    raw_json = (dataset_dir / "data/exercises.json").read_bytes()
    raw_schema = (dataset_dir / "data/exercises.schema.json").read_bytes()
    raw_csv = kaggle_csv.read_bytes()
    source_hash = hashlib.sha256(b"\0".join([raw_json, raw_schema, raw_csv, EMBEDDING_MODEL.encode()])).hexdigest()

    # Validate
    records = json.loads(raw_json)
    valid, rejects = validate(records, json.loads(raw_schema), dataset_dir)
    for r in rejects:
        log.warning("rechazado #%s id=%s: %s", r["index"], r["id"], "; ".join(r["errors"]))
    log.info("validación: %d válidos, %d rechazados", len(valid), len(rejects))
    if not valid or len(rejects) > MAX_REJECT_RATIO * len(records):
        raise SystemExit(f"{len(rejects)}/{len(records)} rechazados: dataset roto, no se carga nada")

    uploaded = sync_media(boto3.client("s3"), bucket, dataset_dir, valid)

    with psycopg.connect() as conn:
        conn.execute(files("etl_catalog").joinpath("schema.sql").read_text(encoding="utf-8"))
        last = conn.execute("SELECT source_hash FROM etl_run ORDER BY id DESC LIMIT 1").fetchone()
    if last and last[0] == source_hash and not force:
        log.info("catálogo al día (origen %s…). Usa --force para recargar.", source_hash[:12])
        return

    # Transform sin conexión abierta: embed tarda minutos y una transacción ociosa ese tiempo
    # la corta idle_in_transaction_session_timeout (habitual en Postgres gestionados).
    rows = [clean(r) for r in valid]
    kaggle = parse_kaggle(csv.DictReader(io.StringIO(raw_csv.decode("utf-8-sig"), newline="")))
    if not kaggle:
        raise SystemExit(f"{kaggle_csv} está vacío: no se carga nada")
    matches = match_kaggle(rows, kaggle)
    embeddings = embed([r["instructions"]["es"] for r in rows])

    # Load en una sola transacción: o entra todo o nada.
    with psycopg.connect() as conn:
        register_vector(conn)
        load(conn, rows, kaggle, matches, embeddings)
        conn.execute(
            "INSERT INTO etl_run (source_hash, embedding_model, records_valid, records_rejected, rejects,"
            " kaggle_rows, kaggle_matched, media_uploaded, started_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (source_hash, EMBEDDING_MODEL, len(rows), len(rejects), Jsonb(rejects),
             len(kaggle), len(matches), uploaded, started),
        )
    log.info("carga completa: %d ejercicios, %d filas Kaggle (%d enlazadas), %d objetos subidos",
             len(rows), len(kaggle), len(matches), uploaded)


def sync_media(s3, bucket: str, dataset_dir: Path, records: list[dict]) -> int:
    """Sube los GIFs y miniaturas que falten en el bucket. Idempotente. Devuelve cuántos subió."""
    if bucket not in {b["Name"] for b in s3.list_buckets()["Buckets"]}:
        s3.create_bucket(Bucket=bucket)
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket)
    existing = {obj["Key"] for page in pages for obj in page.get("Contents", [])}
    missing = [key for r in records for key in (r["gif_url"], r["image"]) if key not in existing]

    def put(key: str) -> None:
        s3.put_object(Bucket=bucket, Key=key, Body=(dataset_dir / key).read_bytes(),
                      ContentType=mimetypes.guess_type(key)[0], CacheControl="public, max-age=31536000, immutable")

    with ThreadPoolExecutor(max_workers=10) as pool:  # = pool de conexiones por defecto de botocore
        list(pool.map(put, missing))  # list() propaga la primera excepción
    log.info("media: %d subidos, %d ya estaban en s3://%s", len(missing), len(existing), bucket)
    return len(missing)


def embed(texts: list[str]) -> list:
    start = time.perf_counter()
    vectors = list(TextEmbedding(EMBEDDING_MODEL).embed(texts))
    log.info("embeddings: %d textos con %s en %.1fs", len(texts), EMBEDDING_MODEL, time.perf_counter() - start)
    return vectors


def load(conn: psycopg.Connection, rows: list[dict], kaggle: list[dict], matches: dict, embeddings: list) -> None:
    """Upsert de todo y borrado de lo que ya no está en el origen, dentro de la transacción del llamador."""
    exercises = [
        r | {"instructions": Jsonb(r["instructions"]), "instruction_steps": Jsonb(r["instruction_steps"]),
             "embedding": e, "kaggle_id": matches.get(r["id"])}
        for r, e in zip(rows, embeddings, strict=True)
    ]
    with conn.cursor() as cur:
        cur.executemany(_upsert("kaggle_exercise", KAGGLE_COLS), kaggle)
        cur.executemany(_upsert("exercise", EXERCISE_COLS), exercises)
        cur.execute("DELETE FROM exercise WHERE id <> ALL(%s)", ([r["id"] for r in rows],))
        cur.execute("DELETE FROM kaggle_exercise WHERE id <> ALL(%s)", ([k["id"] for k in kaggle],))


def _upsert(table: str, cols: tuple[str, ...]) -> str:
    # Tabla y columnas son constantes de este módulo, nunca entrada externa.
    return (f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(f'%({c})s' for c in cols)}) "
            f"ON CONFLICT (id) DO UPDATE SET {', '.join(f'{c} = EXCLUDED.{c}' for c in cols[1:])}")


if __name__ == "__main__":
    main()
