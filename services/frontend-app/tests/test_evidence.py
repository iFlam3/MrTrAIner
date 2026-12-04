import base64
import os
import uuid

import pytest
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import ClientError, EndpointConnectionError

from frontend_app.evidence import DAYS, MAX_BYTES, Evidence, parse
from frontend_app.media import MediaError

SID = "ab" * 16
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200 + b"\xff\xd9"


def shot(**changes):
    return {"session_id": SID, "exercise": "squat", "n": 9, "jpeg": base64.b64encode(JPEG).decode()} | changes


class FakeS3:
    def __init__(self, exists=False, error=None):
        self.objects, self.calls, self.error = {}, [], error
        self.exists = exists

    def _call(self, *call):
        self.calls.append(call)
        if self.error:
            raise self.error

    def create_bucket(self, Bucket):
        self._call("create_bucket", Bucket)
        if self.exists:
            raise ClientError({"Error": {"Code": "BucketAlreadyOwnedByYou"}}, "CreateBucket")
        self.exists = True

    def put_bucket_lifecycle_configuration(self, Bucket, LifecycleConfiguration):
        self._call("lifecycle", Bucket, LifecycleConfiguration["Rules"][0]["Expiration"]["Days"])

    def put_object(self, Bucket, Key, Body, ContentType):
        self._call("put_object", Bucket, Key, ContentType)
        self.objects[Key] = Body

    def list_objects_v2(self, Bucket, Prefix):
        self._call("list_objects_v2", Bucket, Prefix)
        found = [{"Key": k} for k in self.objects if k.startswith(Prefix)]
        return {"Contents": found} if found else {}

    def delete_object(self, Bucket, Key):
        self._call("delete_object", Bucket, Key)
        del self.objects[Key]


def test_shot_from_the_camera_is_parsed():
    assert parse(shot()) == (SID, "squat", 9, JPEG)


@pytest.mark.parametrize("bad", [
    {"session_id": "../../other"}, {"session_id": None}, {"exercise": "../x"}, {"exercise": "deadlift"},
    {"n": 0}, {"n": "9"}, {"n": True}, {"n": 10_000}, {"jpeg": "no es base64!"}, {"jpeg": None},
    {"jpeg": base64.b64encode(b"<svg onload=alert(1)>").decode()},  # no es un JPEG
    {"jpeg": base64.b64encode(JPEG[:-2] + b"\x00" * MAX_BYTES + b"\xff\xd9").decode()},  # JPEG, pero enorme
])
def test_anything_else_from_the_browser_is_rejected(bad):
    with pytest.raises(ValueError):
        parse(shot(**bad))


def test_not_a_mapping_is_rejected():
    with pytest.raises(ValueError):
        parse("hola")


def test_photo_is_stored_under_its_session_in_a_bucket_that_forgets():
    s3 = FakeS3()
    key = Evidence(s3, bucket="session-evidence").save(SID, "squat", 9, JPEG)
    assert key == f"{SID}/squat-009.jpg" and s3.objects[key] == JPEG
    assert s3.calls == [("create_bucket", "session-evidence"), ("lifecycle", "session-evidence", DAYS),
                        ("put_object", "session-evidence", key, "image/jpeg")]


def test_bucket_is_prepared_once():
    s3 = FakeS3(exists=True)  # creado por otro proceso: no es un error
    evidence = Evidence(s3)
    evidence.save(SID, "squat", 9, JPEG)
    evidence.save(SID, "squat", 10, JPEG)
    assert [c[0] for c in s3.calls] == ["create_bucket", "lifecycle", "put_object", "put_object"]


def test_deleting_removes_only_that_session():
    s3 = FakeS3()
    evidence = Evidence(s3)
    other = "cd" * 16
    for sid, n in [(SID, 9), (SID, 10), (other, 3)]:
        evidence.save(sid, "squat", n, JPEG)
    assert evidence.delete(SID) == 2
    assert list(s3.objects) == [f"{other}/squat-003.jpg"]


def test_delete_checks_the_session_id():
    s3 = FakeS3()
    with pytest.raises(ValueError):
        Evidence(s3).delete("")  # sin id, el prefijo sería el bucket entero
    assert s3.calls == []


def test_storage_failure_is_a_media_error():
    s3 = FakeS3(error=EndpointConnectionError(endpoint_url="http://minio:9000"))
    with pytest.raises(MediaError, match="MinIO"):
        Evidence(s3).save(SID, "squat", 9, JPEG)


# --- Contra el MinIO de docker compose, en un bucket de usar y tirar. ---

@pytest.mark.skipif(not os.environ.get("AWS_ENDPOINT_URL_S3"), reason="sin AWS_ENDPOINT_URL_S3")
def test_real_minio_keeps_the_photo_until_it_is_deleted():
    import boto3

    s3, bucket = boto3.client("s3"), f"test-evidence-{uuid.uuid4().hex[:8]}"
    try:
        key = Evidence(s3, bucket=bucket).save(SID, "squat", 9, JPEG)
        assert s3.get_object(Bucket=bucket, Key=key)["Body"].read() == JPEG
        rules = s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"]
        assert [(r["Status"], r["Expiration"]["Days"]) for r in rules] == [("Enabled", DAYS)]
        anonymous = boto3.client("s3", config=Config(signature_version=UNSIGNED))
        with pytest.raises(ClientError, match="AccessDenied"):  # privado: sin credenciales no se lee
            anonymous.get_object(Bucket=bucket, Key=key)
        assert Evidence(s3, bucket=bucket).delete(SID) == 1
        assert "Contents" not in s3.list_objects_v2(Bucket=bucket)
    finally:
        for obj in s3.list_objects_v2(Bucket=bucket).get("Contents", []):
            s3.delete_object(Bucket=bucket, Key=obj["Key"])
        s3.delete_bucket(Bucket=bucket)
