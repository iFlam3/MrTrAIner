import json
from pathlib import Path

import pytest

from etl_catalog.transform import clean, match_kaggle, parse_kaggle, validate

SCHEMA_PATH = Path(__file__).parents[3] / "data/exercises-dataset/data/exercises.schema.json"
LANGS = ("en", "es", "it", "tr", "ru", "zh", "hi", "pl", "ko", "fr")


@pytest.fixture(scope="module")
def schema():
    if not SCHEMA_PATH.is_file():
        pytest.skip(f"falta el dataset: {SCHEMA_PATH}")
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def dataset(tmp_path):
    for rel in ("videos/0001-abc.gif", "images/0001-abc.jpg"):
        (tmp_path / rel).parent.mkdir(exist_ok=True)
        (tmp_path / rel).write_bytes(b"x")
    return tmp_path


def record(**overrides):
    rec = {
        "id": "0001",
        "name": "barbell full squat",
        "category": "upper legs",
        "body_part": "upper legs",
        "equipment": "barbell",
        "instructions": {lang: "Baja controlado y sube." for lang in LANGS},
        "instruction_steps": {lang: ["Baja controlado.", "Sube."] for lang in LANGS},
        "muscle_group": "quadriceps",
        "secondary_muscles": ["hamstrings", "calves"],
        "target": "glutes",
        "media_id": "abc",
        "image": "images/0001-abc.jpg",
        "gif_url": "videos/0001-abc.gif",
        "attribution": "© Gym visual — https://gymvisual.com/",
        "created_at": "2026-03-18T12:31:32.854798+00:00",
    }
    return rec | overrides


def test_validate_accepts_valid_record(schema, dataset):
    valid, rejects = validate([record()], schema, dataset)
    assert [r["id"] for r in valid] == ["0001"]
    assert rejects == []


def test_validate_rejects_schema_violation_naming_the_field(schema, dataset):
    valid, rejects = validate([record(id="1")], schema, dataset)
    assert valid == []
    assert rejects[0]["errors"][0].startswith("id:")


def test_validate_rejects_duplicate_id(schema, dataset):
    valid, rejects = validate([record(), record()], schema, dataset)
    assert len(valid) == 1
    assert rejects == [{"index": 1, "id": "0001", "errors": ["id duplicado"]}]


def test_validate_rejects_unparseable_created_at(schema, dataset):
    valid, rejects = validate([record(created_at="ayer")], schema, dataset)
    assert valid == []
    assert rejects[0]["errors"][0].startswith("created_at:")


def test_validate_rejects_missing_media_file(schema, dataset):
    (dataset / "videos/0001-abc.gif").unlink()
    valid, rejects = validate([record()], schema, dataset)
    assert valid == []
    assert rejects[0]["errors"][0].startswith("gif_url:")


def test_validate_rejects_media_path_outside_dataset(schema, dataset):
    (dataset.parent / "secret.gif").write_bytes(b"x")
    valid, rejects = validate([record(gif_url="videos/../../secret.gif")], schema, dataset)
    assert valid == []
    assert rejects[0]["errors"][0].startswith("gif_url:")


def test_clean_normalizes_taxonomy_values():
    row = clean(record(equipment=" Body  Weight ", secondary_muscles=["Calves", "calves ", "hamstrings"]))
    assert row["equipment"] == "body weight"
    assert row["secondary_muscles"] == ["calves", "hamstrings"]


def test_clean_drops_redundant_category():
    assert "category" not in clean(record())


def test_clean_returns_timezone_aware_timestamp():
    row = clean(record(created_at="2026-03-18T12:31:32"))
    assert row["source_created_at"].tzinfo is not None


def test_parse_kaggle_maps_missing_values_to_null():
    [row] = parse_kaggle([{"": "7", "Title": "Squat", "Desc": "", "Type": "Strength", "BodyPart": "Quadriceps",
                           "Equipment": "None", "Level": "Beginner", "Rating": "0.0", "RatingDesc": ""}])
    assert row["id"] == 7
    assert (row["description"], row["equipment"], row["rating"], row["rating_desc"]) == (None, None, None, None)


def test_match_kaggle_is_insensitive_to_name_variants():
    kaggle = [{"id": 1, "title": "Lying cable biceps curl"}, {"id": 2, "title": "Squats - With Bands"}]
    exercises = [{"id": "0001", "name": "cable lying bicep curl"}, {"id": "0002", "name": "band squat"}]
    assert match_kaggle(exercises, kaggle) == {"0001": 1, "0002": 2}


def test_match_kaggle_does_not_confuse_incline_with_decline():
    kaggle = [{"id": 1, "title": "Decline barbell bench press"}]
    assert match_kaggle([{"id": "0001", "name": "barbell incline bench press"}], kaggle) == {}
