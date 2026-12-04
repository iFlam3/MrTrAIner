"""Transformaciones puras del ETL: validación, limpieza y matching. Sin red ni base de datos."""

import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from jsonschema import Draft202012Validator

_STOPWORDS = frozenset({"a", "the", "with", "to", "on", "and", "of"})
_SYNONYMS = {"flye": "fly", "flie": "fly"}


def validate(records: list, schema: dict, dataset_dir: Path) -> tuple[list[dict], list[dict]]:
    """Separa registros válidos de rechazados: schema, id duplicado, fecha ilegible, media inexistente."""
    schema_errors = defaultdict(list)
    for err in Draft202012Validator(schema).iter_errors(records):
        if not err.absolute_path:
            raise ValueError(f"exercises.json no es un array de ejercicios: {err.message[:200]}")
        index, *field = err.absolute_path
        schema_errors[index].append(f"{'/'.join(map(str, field)) or '<registro>'}: {err.message[:200]}")

    valid, rejects, seen = [], [], set()
    for i, rec in enumerate(records):
        errors = schema_errors.get(i) or _semantic_errors(rec, seen, dataset_dir)
        if errors:
            rejects.append({"index": i, "id": rec.get("id") if isinstance(rec, dict) else None, "errors": errors})
        else:
            seen.add(rec["id"])
            valid.append(rec)
    return valid, rejects


def _semantic_errors(rec: dict, seen: set, dataset_dir: Path) -> list[str]:
    errors = []
    if rec["id"] in seen:
        errors.append("id duplicado")
    try:
        datetime.fromisoformat(rec["created_at"])
    except ValueError:
        errors.append(f"created_at: fecha ilegible {rec['created_at']!r}")
    for field in ("gif_url", "image"):
        rel = PurePosixPath(rec[field])
        # El dataset no es de confianza: nada de rutas fuera de dataset_dir.
        if ".." in rel.parts or not (dataset_dir / rel).is_file():
            errors.append(f"{field}: no existe dentro del dataset: {rec[field]}")
    return errors


def clean(rec: dict) -> dict:
    """Registro validado -> fila de `exercise`. Descarta `category` (duplica `body_part`)."""
    created = datetime.fromisoformat(rec["created_at"])
    return {
        "id": rec["id"],
        "name": _text(rec["name"]),
        "body_part": _tag(rec["body_part"]),
        "equipment": _tag(rec["equipment"]),
        "target": _tag(rec["target"]),
        "muscle_group": _tag(rec["muscle_group"]),
        "secondary_muscles": list(dict.fromkeys(map(_tag, rec["secondary_muscles"]))),
        "instructions": {lang: _text(text) for lang, text in rec["instructions"].items()},
        "instruction_steps": {lang: [_text(s) for s in steps] for lang, steps in rec["instruction_steps"].items()},
        "gif_key": rec["gif_url"],
        "image_key": rec["image"],
        "media_id": rec["media_id"],
        "attribution": _text(rec["attribution"]),
        "source_created_at": created if created.tzinfo else created.replace(tzinfo=UTC),
    }


def parse_kaggle(rows: Iterable[dict]) -> list[dict]:
    """Filas de megaGymDataset.csv -> filas de `kaggle_exercise`. '', 'None' y rating 0.0 (sin calificar) -> NULL."""
    return [
        {
            "id": int(r[""]),
            "title": _text(r["Title"]),
            "description": _text(r["Desc"]) or None,
            "type": _text(r["Type"]),
            "body_part": _text(r["BodyPart"]),
            "equipment": None if _text(r["Equipment"]) in ("", "None") else _text(r["Equipment"]),
            "level": _text(r["Level"]),
            "rating": float(r["Rating"].strip() or 0) or None,
            "rating_desc": _text(r["RatingDesc"]) or None,
        }
        for r in rows
    ]


def name_key(name: str) -> frozenset[str]:
    """Clave de matching: tokens en minúscula, singular simple, sinónimos y sin stopwords. Ignora el orden."""
    tokens = set()
    for t in re.findall(r"[a-z0-9]+", name.lower()):
        if len(t) > 3 and t.endswith("s"):
            t = t[:-1]
        t = _SYNONYMS.get(t, t)
        if t not in _STOPWORDS:
            tokens.add(t)
    return frozenset(tokens)


def match_kaggle(exercises: Iterable[dict], kaggle: Iterable[dict]) -> dict[str, int]:
    """exercise.id -> kaggle id cuando ambos nombres tienen la misma clave.

    ponytail: igualdad de tokens = alta precisión y ~16 % de cobertura. Pasar a ER difuso si hace falta más.
    """
    index: dict[frozenset[str], int] = {}
    for k in kaggle:
        index.setdefault(name_key(k["title"]), k["id"])  # títulos repetidos: gana el primero
    return {e["id"]: index[key] for e in exercises if (key := name_key(e["name"])) and key in index}


def _text(s: str) -> str:
    return " ".join(s.split())


def _tag(s: str) -> str:
    return _text(s).lower()
