import json
import logging
import os
import socket
import sys

import boto3
import psycopg2
import redis
from flask import Flask, jsonify, request


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "instance": os.getenv("INSTANCE_ID", socket.gethostname()),
            "msg": record.getMessage(),
        }
        return json.dumps(payload, ensure_ascii=False)


handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler])
log = logging.getLogger("festival-api")

app = Flask(__name__)


def env(name):
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"missing env {name}")
    return value


def db_cfg():
    return {
        "dbname": env("POSTGRES_DB"),
        "user": env("POSTGRES_USER"),
        "password": env("POSTGRES_PASSWORD"),
        "host": env("POSTGRES_HOST"),
        "port": int(env("POSTGRES_PORT")),
    }


def s3_client():
    return boto3.client(
        "s3",
        endpoint_url=env("MINIO_ENDPOINT"),
        aws_access_key_id=env("MINIO_ROOT_USER"),
        aws_secret_access_key=env("MINIO_ROOT_PASSWORD"),
    )


def redis_client():
    return redis.Redis(
        host=env("REDIS_HOST"),
        port=int(env("REDIS_PORT")),
        decode_responses=True,
    )


def ensure_schema():
    with psycopg2.connect(**db_cfg()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS entries (
                    id SERIAL PRIMARY KEY,
                    title TEXT NOT NULL,
                    poster_key TEXT NOT NULL
                );
                """
            )
        conn.commit()


@app.get("/health")
def health():
    instance = os.getenv("INSTANCE_ID", socket.gethostname())
    try:
        with psycopg2.connect(**db_cfg(), connect_timeout=2) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
        s3_client().head_bucket(Bucket=env("MINIO_BUCKET"))
        return jsonify({"status": "ok", "instance": instance}), 200
    except Exception:
        log.error("healthcheck_failed")
        return jsonify({"status": "degraded", "instance": instance}), 503


@app.get("/entries")
def list_entries():
    ensure_schema()
    instance = os.getenv("INSTANCE_ID", socket.gethostname())
    with psycopg2.connect(**db_cfg()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, title, poster_key FROM entries ORDER BY id DESC;"
            )
            rows = [
                {"id": row[0], "title": row[1], "poster_key": row[2]}
                for row in cur.fetchall()
            ]
    log.info("listed_entries count=%s", len(rows))
    return jsonify({"handled_by": instance, "entries": rows}), 200


@app.post("/entries")
def create_entry():
    ensure_schema()
    instance = os.getenv("INSTANCE_ID", socket.gethostname())
    title = request.form.get("title", "Без названия")
    upload = request.files.get("poster")
    if upload is None or not upload.filename:
        return jsonify({"error": "Нужен файл poster"}), 400

    bucket = env("MINIO_BUCKET")
    key = upload.filename
    s3_client().upload_fileobj(upload, bucket, key)

    with psycopg2.connect(**db_cfg()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO entries (title, poster_key) VALUES (%s, %s) RETURNING id;",
                (title, key),
            )
            entry_id = cur.fetchone()[0]
        conn.commit()

    job = {
        "entry_id": entry_id,
        "title": title,
        "bucket": bucket,
        "key": key,
    }
    redis_client().lpush(env("REDIS_QUEUE"), json.dumps(job, ensure_ascii=False))
    log.info("entry_created id=%s", entry_id)
    return (
        jsonify(
            {
                "handled_by": instance,
                "id": entry_id,
                "title": title,
                "poster_key": key,
                "queued_job": job,
            }
        ),
        201,
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("APP_PORT", "8000")))
