"""
File storage on MongoDB Atlas (GridFS), in the same database as the rest of Grove.

Uses a synchronous pymongo client so the put/get helpers stay plain functions, as
callers in server.py expect. Uploads are capped at 10 MB there, so blocking is brief.
"""
import os
import uuid
import logging
from pathlib import Path

import gridfs
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv(Path(__file__).parent / '.env')

logger = logging.getLogger(__name__)

APP_NAME = "grove-app"
BUCKET_NAME = "files"
_bucket = None


def init_storage():
    global _bucket
    if _bucket is not None:
        return _bucket
    mongo_url = os.environ.get('MONGO_URL')
    if not mongo_url:
        logger.warning("MONGO_URL not set, storage disabled")
        return None
    db = MongoClient(mongo_url)[os.environ.get('DB_NAME', 'grove_db')]
    _bucket = gridfs.GridFSBucket(db, bucket_name=BUCKET_NAME)
    logger.info("Storage initialized (GridFS)")
    return _bucket


def put_object(path: str, data: bytes, content_type: str) -> dict:
    bucket = init_storage()
    if not bucket:
        raise Exception("Storage not initialized")
    # Paths are unique per upload, but replace any earlier file at the same path.
    for old in bucket.find({"filename": path}):
        bucket.delete(old._id)
    bucket.upload_from_stream(path, data, metadata={"content_type": content_type})
    return {"path": path, "size": len(data)}


def get_object(path: str) -> tuple:
    bucket = init_storage()
    if not bucket:
        raise Exception("Storage not initialized")
    try:
        stream = bucket.open_download_stream_by_name(path)
    except gridfs.errors.NoFile:
        raise FileNotFoundError(path)
    content_type = (stream.metadata or {}).get("content_type", "application/octet-stream")
    return stream.read(), content_type


def delete_user_files(user_id: str) -> int:
    """Remove every stored file in this person's upload folder. Returns how many were removed. Safe to repeat."""
    import re
    bucket = init_storage()
    if not bucket:
        raise Exception("Storage not initialized")
    removed = 0
    for old in bucket.find({"filename": {"$regex": f"/uploads/{re.escape(user_id)}/"}}):
        bucket.delete(old._id)
        removed += 1
    return removed


def owns_path(path: str, user_id: str) -> bool:
    """Whether a stored file sits in this person's own upload folder: <anything>/uploads/<user id>/<file>.
    The app prefix is not part of the test, so a rename of it can never lock someone out of their own photos."""
    if not path or not user_id or "://" in path:
        return False
    parts = path.split("/")
    return len(parts) >= 3 and ".." not in parts and parts[-3] == "uploads" and parts[-2] == user_id and bool(parts[-1])


def generate_storage_path(user_id: str, ext: str = "png") -> str:
    return f"{APP_NAME}/uploads/{user_id}/{uuid.uuid4()}.{ext}"
