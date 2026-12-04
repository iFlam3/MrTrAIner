import os

import pytest

from frontend_app.media import Media, MediaError


class FakeS3:
    def __init__(self, objects=None, error=None):
        self.objects, self.error, self.calls = objects or {}, error, []

    def get_object(self, Bucket, Key):
        self.calls.append((Bucket, Key))
        if self.error:
            raise self.error
        return {"Body": FakeBody(self.objects[(Bucket, Key)])}


class FakeBody:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data


def test_gif_is_read_from_the_media_bucket():
    s3 = FakeS3({("exercise-media", "videos/0413-HsvHqgf.gif"): b"GIF89a..."})
    assert Media(s3, bucket="exercise-media").gif("videos/0413-HsvHqgf.gif") == b"GIF89a..."


@pytest.mark.parametrize("bad", ["../secret", "videos/../evidence/x.jpg", "videos/a.png", "images/0413-x.jpg", ""])
def test_only_catalog_gif_keys_are_read(bad):
    s3 = FakeS3()
    with pytest.raises(ValueError):
        Media(s3).gif(bad)
    assert s3.calls == []


def test_storage_failure_is_a_media_error():
    from botocore.exceptions import EndpointConnectionError

    s3 = FakeS3(error=EndpointConnectionError(endpoint_url="http://minio:9000"))
    with pytest.raises(MediaError, match="MinIO"):
        Media(s3).gif("videos/0413-HsvHqgf.gif")


# --- Contra el MinIO de docker compose (con los GIFs subidos por etl-catalog). ---

@pytest.mark.skipif(not os.environ.get("AWS_ENDPOINT_URL_S3"), reason="sin AWS_ENDPOINT_URL_S3")
def test_real_minio_serves_the_reference_gif():
    gif = Media().gif("videos/0413-HsvHqgf.gif")
    assert gif[:6] in (b"GIF87a", b"GIF89a") and len(gif) > 10_000
