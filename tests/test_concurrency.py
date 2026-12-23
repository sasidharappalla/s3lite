"""Runs the real server against Postgres, with an in-memory stand-in for MinIO.

Run with TEST_DATABASE_URL=postgresql+psycopg://user:password@host/database
"""

import hashlib
import io
import json
import os
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
import uvicorn

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not set")


class FakeBody(io.BytesIO):
    def iter_chunks(self, chunk_size):
        while chunk := self.read(chunk_size):
            yield chunk


class FakeS3:
    def __init__(self):
        self.blobs = {}

    def list_buckets(self):
        return {}

    def head_bucket(self, Bucket):
        return {}

    def upload_fileobj(self, file, bucket, key, ExtraArgs):
        data = file.read()
        time.sleep(0.02)
        self.blobs[key] = (data, ExtraArgs)

    def get_object(self, Bucket, Key):
        data, extra = self.blobs[Key]
        time.sleep(0.02)
        return {
            "Body": FakeBody(data),
            "ContentLength": len(data),
            "ContentType": extra["ContentType"],
            "Metadata": extra.get("Metadata", {}),
        }


class Client:
    def __init__(self, base_url):
        self.base_url = base_url

    def request(self, method, path, body=None, content_type="application/json"):
        headers = {"X-API-Key": "test-api-key", "Content-Type": content_type}
        request = urllib.request.Request(self.base_url + path, body, headers, method=method)
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.read(), response.headers

    def put(self, path, data):
        head = b'--b\r\nContent-Disposition: form-data; name="file"; filename="f"\r\n\r\n'
        body = head + data + b"\r\n--b--\r\n"
        return json.loads(self.request("PUT", path, body, "multipart/form-data; boundary=b")[0])


@pytest.fixture(scope="module")
def s3():
    return FakeS3()


@pytest.fixture(scope="module")
def client(s3):
    os.environ["DATABASE_URL"] = DATABASE_URL
    from app import auth, main, storage

    auth.API_KEY = "test-api-key"
    storage._s3 = s3
    server = uvicorn.Server(uvicorn.Config(main.app, port=0, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield Client(f"http://127.0.0.1:{port}")
    server.should_exit = True


@pytest.fixture
def bucket(client):
    name = f"test-{uuid.uuid4().hex[:12]}"
    client.request("POST", "/buckets", json.dumps({"name": name}).encode())
    return f"/buckets/{name}/objects"


def test_server_keeps_answering_under_many_simultaneous_requests(client, bucket):
    def use(i):
        data = os.urandom(5000)
        client.put(f"{bucket}/{i}", data)
        client.request("GET", bucket)
        return client.request("GET", f"{bucket}/{i}")[0] == data

    with ThreadPoolExecutor(200) as pool:
        assert all(pool.map(use, range(400)))


def test_simultaneous_uploads_to_one_key_leave_a_consistent_object(client, bucket):
    with ThreadPoolExecutor(10) as pool:
        sizes = range(1000, 1010)
        list(pool.map(lambda n: client.put(f"{bucket}/same", os.urandom(n)), sizes))

    body, headers = client.request("GET", f"{bucket}/same")
    row = json.loads(client.request("GET", bucket)[0])[0]
    assert hashlib.sha256(body).hexdigest() == headers["ETag"] == row["checksum_sha256"]
    assert row["size"] == len(body)


def test_download_during_an_overwrite_describes_the_bytes_it_sends(client, bucket, s3):
    client.put(f"{bucket}/file", b"old contents")
    # The moment between the new blob being stored and its row being updated.
    new = b"new, longer contents"
    locator = bucket.split("/")[2] + "/file"
    metadata = {"sha256": hashlib.sha256(new).hexdigest()}
    s3.blobs[locator] = (new, {"ContentType": "text/plain", "Metadata": metadata})

    body, headers = client.request("GET", f"{bucket}/file")
    assert body == new
    assert headers["ETag"] == headers["X-Checksum-Sha256"] == metadata["sha256"]
