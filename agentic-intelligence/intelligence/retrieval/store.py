"""Content-addressed S3 excerpts and exact cosine search within approved sources."""
from contextlib import closing
import hashlib
import json
from math import isfinite

TITAN = "amazon.titan-embed-text-v2:0"
DIMENSIONS = 1024


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def embed(client, text):
    response = client.invoke_model(
        modelId=TITAN, contentType="application/json", accept="application/json",
        body=json.dumps(dict(inputText=text, dimensions=DIMENSIONS, normalize=True)),
    )
    with closing(response["body"]) as stream:
        values = json.loads(stream.read())["embedding"]
    if (not isinstance(values, list) or len(values) != DIMENSIONS or not any(values)
            or not all(type(x) in (int, float) and isfinite(x) and abs(x) <= 1 for x in values)):
        raise ValueError("invalid Titan embedding")
    return json.dumps(values, allow_nan=False)


def connect(dsn, *, readonly):
    import psycopg2
    db = psycopg2.connect(dsn, connect_timeout=2, sslmode="verify-full",
                          options="-c statement_timeout=1500 -c search_path=pg_catalog,public")
    db.set_session(readonly=readonly)
    return db


SEARCH = """
    SELECT sha256, passage FROM public.m3_excerpts
    WHERE model = %s AND sha256 = ANY(%s)
    ORDER BY embedding <=> %s::vector, sha256
"""
UPSERT = """
    INSERT INTO public.m3_excerpts (sha256, passage, object_version, model, embedding)
    VALUES (%s, %s, %s, %s, %s::vector)
    ON CONFLICT (sha256) DO UPDATE SET
        passage = EXCLUDED.passage, object_version = EXCLUDED.object_version,
        model = EXCLUDED.model, embedding = EXCLUDED.embedding, indexed_at = CURRENT_TIMESTAMP
"""


def nearest(dsn, hashes, vector):
    with closing(connect(dsn, readonly=True)) as db, db, db.cursor() as cursor:
        cursor.execute(SEARCH, (TITAN, sorted(hashes), vector))
        return cursor.fetchall()


def aws_client(service, region):
    import boto3
    from botocore.config import Config
    config = Config(connect_timeout=1, read_timeout=4, retries={"total_max_attempts": 1})
    return boto3.client(service, region_name=region, config=config)
