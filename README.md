<div align="center">

# ☁️ S3-lite Object Storage

### A Lightweight S3-Style Object Storage Service

[![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![MinIO](https://img.shields.io/badge/MinIO-C72E49?style=for-the-badge&logo=minio&logoColor=white)](https://min.io/)
[![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://www.docker.com/)
[![CI](https://github.com/sasidharappalla/s3lite/actions/workflows/ci.yml/badge.svg)](https://github.com/sasidharappalla/s3lite/actions/workflows/ci.yml)

<p align="center">
  <strong>S3-Style REST API</strong> · <strong>Presigned URLs</strong> · <strong>SHA-256 Integrity</strong> · <strong>1,000 Concurrent Clients</strong>
</p>

---

</div>

## 🎯 What is S3-lite?

S3-lite is a **local Storage-as-a-Service** stack that implements the core ideas of AWS S3 behind its own REST API (AWS SDKs can't connect to it directly). It uses PostgreSQL for bucket/object metadata management and MinIO as an S3-compatible blob store — all packaged as a single `docker compose up` deployment.

Perfect for local development or learning how object storage systems work under the hood.

## 🏗️ Architecture

```
┌──────────────┐        ┌──────────────────┐
│   Client     │───────▶│   FastAPI Server  │
│  (REST API)  │        │   (S3-lite Core)  │
└──────────────┘        └────────┬──────────┘
                                 │
                    ┌────────────┼────────────┐
                    │                         │
              ┌─────▼──────┐          ┌──────▼───────┐
              │ PostgreSQL  │          │    MinIO      │
              │  Metadata   │          │  Blob Store   │
              │             │          │ (S3-compat.)  │
              │ • Buckets   │          │               │
              │ • Objects   │          │ • Binary data │
              │ • Checksums │          │ • Checksums   │
              └─────────────┘          └──────────────┘
```

## ✨ Features

### Storage Operations
- **Bucket management** — create and list buckets
- **Object CRUD** — upload, download, list, delete objects
- **Safe overwrites** — simultaneous uploads to one key take turns, and downloads always match their checksum
- **ETag & HEAD metadata** — size and checksum without downloading

### Security
- **API-key authentication** — secure access control for all endpoints
- **HMAC presigned URLs** — time-bound GET/PUT URLs for temporary access
- **SHA-256 checksums** — computed on every upload and returned with every download

### Infrastructure
- **Docker Compose** — single-command deployment of all services
- **PostgreSQL** — structured metadata with ACID guarantees
- **MinIO** — battle-tested S3-compatible object storage backend
- **1,000 concurrent clients** in the [load test](#load-test)

## 🚀 Quick Start

```bash
# Clone the repo
git clone https://github.com/sasidharappalla/s3lite.git
cd s3lite

# Create local-only credentials and replace every placeholder value
cp .env.example .env

# Start everything
docker compose up --build

# API available at http://localhost:8001
# API Docs at http://localhost:8001/docs
# MinIO Console at http://localhost:9001
```

### Example Usage

```bash
# Create a bucket
curl -X POST http://localhost:8001/buckets \
  -H "X-API-Key: your-api-key" \
  -H "Content-Type: application/json" \
  -d '{"name": "my-bucket"}'

# Upload an object
curl -X PUT http://localhost:8001/buckets/my-bucket/objects/hello.txt \
  -H "X-API-Key: your-api-key" \
  -F "file=@hello.txt"

# Generate a presigned URL (time-bound)
curl -X POST http://localhost:8001/buckets/my-bucket/objects/hello.txt/presign \
  -H "X-API-Key: your-api-key" \
  -H "Content-Type: application/json" \
  -d '{"method": "GET", "expires_in": 3600}'
```

## 🛠️ Tech Stack

| Component | Technology | Purpose |
|-----------|-----------|---------|
| **API Server** | FastAPI, Python | REST API layer |
| **Metadata DB** | PostgreSQL | Bucket & object metadata |
| **Blob Store** | MinIO | S3-compatible binary storage |
| **Auth** | API Keys + HMAC | Access control & presigned URLs |
| **Integrity** | SHA-256 | Content checksums |
| **Deployment** | Docker Compose | Container orchestration |

## Load Test

Measured with 1,000 clients active at once, each uploading, downloading, inspecting
and sharing its own 64 KB objects, with about a second between actions. Every download
was checked against its SHA-256.

| | Before | After |
|---|---|---|
| Failed requests | 1,000 of 1,396 (server froze) | **0 of 44,731** |
| Requests per second | – | **866** |
| Response time, median | – | **166 ms** |
| Response time, p95 | – | **586 ms** |
| Corrupted downloads | – | **0** |
| Break-in attempts refused | – | **5,100 of 5,100** |

Break-in attempts are requests with no key, a wrong key, a forged signature, an
extended expiry, or a download link used to delete.

The first load test exposed these problems, all fixed:

- **Freeze:** between 100 and 200 clients, the server stopped answering until it was
  restarted. Requests waiting for a database connection held every thread, while the
  requests that had the connections needed a thread to finish. Uploads made it worse
  by blocking the event loop. Requests now queue before they take either, and uploads
  run in threads.
- **Broken downloads:** 7 of 157 downloads failed when the object was being
  overwritten, because the size and checksum came from the database and the bytes from
  MinIO. Both now come from MinIO.
- **Capacity:** the API now runs four processes and allows more open connections.

"After" is the middle of three runs. Everything, including the load generator, ran in
one 10-CPU, 12 GB Docker VM on an Apple M5 Pro laptop, so this is a local result, not
a production one. To reproduce it with [k6](https://k6.io):

```bash
S3LITE_API_KEY=your-api-key k6 run benchmarks/load.js
```

## 📁 Project Structure

```
s3lite/
├── .env.example
├── .github/workflows/ci.yml
├── app/
│   ├── main.py               # API routes and integrity checks
│   ├── auth.py               # API-key and presigned URL validation
│   ├── db.py                 # PostgreSQL session and startup checks
│   ├── models.py             # SQLAlchemy bucket/object models
│   ├── schemas.py            # Pydantic API schemas
│   └── storage.py            # MinIO client and object mapping
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
├── requirements-dev.txt
├── pyproject.toml
├── tests/
├── benchmarks/load.js
├── LICENSE
└── README.md
```

## Verification

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
ruff check app tests
ruff format --check app tests
pytest   # set TEST_DATABASE_URL to an empty Postgres to run the concurrency tests too
```

GitHub Actions runs the same lint and test commands on Python 3.12 and 3.14.

## 📄 License

MIT License

---

<div align="center">
  <p>Built with ❤️ by <a href="https://github.com/sasidharappalla">Sasidhar Appalla</a></p>
</div>
