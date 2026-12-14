"""File storage adapter: local directory (dev/tests), S3-compatible, or private Vercel Blob (prod).

The database stores only metadata (files table); bytes live here.
- Development/tests: local directory adapter (`root` or `STORAGE_LOCAL_ROOT`).
- Production: durable object storage (`PRIVATE_READ_WRITE_TOKEN` or S3-compatible
  `STORAGE_URL` + `STORAGE_BUCKET`) is strictly required. Failures never
  silently fall back to ephemeral local disk.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from typing import Optional, Tuple

MAX_OBJECT_BYTES = 50 * 1024 * 1024
_SAFE_CONTENT_TYPE_RE = re.compile(r"^[a-zA-Z0-9!#$&^_.+-]+/[a-zA-Z0-9!#$&^_.+-]+(?:\s*;.*)?$")


class StorageDurabilityError(RuntimeError):
    """Raised when production durable object storage is missing, misconfigured, or fails."""


def _is_production_env(config: dict) -> bool:
    if config.get("production") is True:
        return True
    if config.get("production") is False:
        return False
    return (
        os.environ.get("VERCEL_ENV", "").strip().lower() in ("production", "preview")
        or os.environ.get("ATLAS_ENV", "").strip().lower() in ("production", "preview")
    )


class FileStore:
    """put/get/delete of binary blobs. Keys are relative storage keys like
    ``datasets/<project>/train.csv`` or ``documents/<owner>/<doc_id>_<name>``."""

    def __init__(self, config: Optional[dict] = None):
        config = config or {}
        self.backend_kind = "local"
        self.access = "local"
        self._s3 = None
        self._blob_urls: dict[str, str] = {}
        self._is_prod = _is_production_env(config)

        local_override = bool(config.get("root"))
        private_token = (
            config.get("private_blob_token")
            or ("" if local_override else os.environ.get("PRIVATE_READ_WRITE_TOKEN"))
            or ""
        ).strip()
        public_token = (
            config.get("blob_token")
            or ("" if local_override else os.environ.get("BLOB_READ_WRITE_TOKEN"))
            or ""
        ).strip()

        # 1. Private Vercel Blob (preferred durable private storage)
        if private_token:
            self._blob_token = private_token
            self.backend_kind = "vercel_blob"
            self.access = "private"
            store_id = (config.get("private_store_id") or os.environ.get("PRIVATE_STORE_ID") or "").strip()
            if not store_id:
                raise StorageDurabilityError(
                    "PRIVATE_STORE_ID is required when PRIVATE_READ_WRITE_TOKEN is configured; "
                    "refusing to fall back to a hardcoded store ID."
                )
            self._store_id = store_id
            subdomain = store_id.replace("store_", "").lower()
            self._base_host = f"{subdomain}.private.blob.vercel-storage.com"
        elif public_token and not self._is_prod:
            # Public blob token is disallowed in production for private user documents
            self._blob_token = public_token
            self.backend_kind = "vercel_blob"
            self.access = "public"
            store_id = (config.get("blob_store_id") or os.environ.get("BLOB_STORE_ID") or "").strip()
            self._store_id = store_id
            subdomain = store_id.replace("store_", "").lower() if store_id else ""
            self._base_host = f"{subdomain}.public.blob.vercel-storage.com" if subdomain else "blob.vercel-storage.com"
        else:
            self._blob_token = ""
            self._store_id = ""
            self._base_host = ""

        # 2. S3-compatible private storage
        if self.backend_kind == "local":
            storage_url = (
                config.get("storage_url")
                or ("" if local_override else os.environ.get("STORAGE_URL"))
                or ""
            ).strip()
            bucket = (
                config.get("storage_bucket")
                or ("" if local_override else os.environ.get("STORAGE_BUCKET"))
                or ""
            ).strip()
            if storage_url and bucket:
                try:
                    import boto3  # optional dependency
                    self._s3 = boto3.client(
                        "s3",
                        endpoint_url=storage_url,
                        aws_access_key_id=config.get("storage_access_key_id") or os.environ.get("STORAGE_ACCESS_KEY_ID"),
                        aws_secret_access_key=config.get("storage_secret_access_key") or os.environ.get("STORAGE_SECRET_ACCESS_KEY"),
                    )
                    self._bucket = bucket
                    self.backend_kind = "s3"
                    self.access = "private"
                except Exception as exc:
                    print(f"[FILESTORE S3 ERROR] init_failed error_type={type(exc).__name__}")
                    if self._is_prod or config.get("require_durable"):
                        raise StorageDurabilityError(
                            f"Configured S3 storage failed to initialize ({type(exc).__name__})."
                        ) from exc

        # 3. Local directory (development & explicit test roots only)
        if self.backend_kind == "local":
            if self._is_prod and not local_override:
                if public_token:
                    raise StorageDurabilityError(
                        "Public Vercel Blob (BLOB_READ_WRITE_TOKEN) is not permitted for private user documents in production; "
                        "configure PRIVATE_READ_WRITE_TOKEN or S3-compatible STORAGE_URL/STORAGE_BUCKET."
                    )
                raise StorageDurabilityError(
                    "Durable object storage is required in production (configure PRIVATE_READ_WRITE_TOKEN or S3 STORAGE_URL/STORAGE_BUCKET)."
                )
            root = (
                config.get("root")
                or os.environ.get("STORAGE_LOCAL_ROOT")
                or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "object_store")
            )
            self._root = root
            self.access = "local"
            os.makedirs(self._root, exist_ok=True)

    # ------------------------------------------------------------------ status
    def status(self) -> dict:
        """Report deterministic storage provider, access level, and durability."""
        if self.backend_kind == "vercel_blob":
            is_connected = bool(self._blob_token)
        elif self.backend_kind == "s3":
            is_connected = self._s3 is not None
        else:
            is_connected = True

        persistent = self.backend_kind in ("vercel_blob", "s3")
        durability = "durable" if persistent else "local_disk"
        return {
            "storage_provider": self.backend_kind,
            "storage_access": self.access,
            "storage_connected": is_connected,
            "durability": durability,
            "persistent": persistent,
        }

    # ------------------------------------------------------------------ paths
    def _safe_key(self, key: str) -> str:
        raw = str(key or "").strip()
        if not raw or "\x00" in raw:
            raise ValueError(f"Invalid storage key: {key!r}")
        normalized = raw.replace("\\", "/").lstrip("/")
        parts = [p for p in normalized.split("/") if p]
        if not parts or any(p in (".", "..") for p in parts):
            raise ValueError(f"Invalid storage key: {key!r}")
        return "/".join(parts)

    @staticmethod
    def _validate_content_type(content_type: Optional[str]) -> str:
        if not content_type:
            return "application/octet-stream"
        ct = str(content_type).strip()
        if not _SAFE_CONTENT_TYPE_RE.match(ct):
            raise ValueError(f"Invalid content_type: {content_type!r}")
        return ct

    def generate_signed_url(self, key: str, expires_in: int = 300) -> Optional[str]:
        """Generate a short-lived signed download URL when S3 is configured."""
        key = self._safe_key(key)
        if self.backend_kind == "s3" and self._s3 is not None:
            try:
                return self._s3.generate_presigned_url(
                    "get_object",
                    Params={"Bucket": self._bucket, "Key": key},
                    ExpiresIn=max(30, min(3600, int(expires_in))),
                )
            except Exception as exc:
                print(f"[FILESTORE S3 ERROR] signed_url_failed error_type={type(exc).__name__}")
                raise StorageDurabilityError(f"Failed to generate signed URL ({type(exc).__name__}).") from exc
        return None

    # ------------------------------------------------------------------- ops
    def put(self, key: str, data: bytes, content_type: Optional[str] = None) -> Tuple[str, int, str]:
        """Store bytes durably; returns (storage_key, size_bytes, sha256)."""
        key = self._safe_key(key)
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("data must be bytes")
        if len(data) > MAX_OBJECT_BYTES:
            raise ValueError(f"Object exceeds {MAX_OBJECT_BYTES // (1024 * 1024)} MB limit.")
        safe_ct = self._validate_content_type(content_type)
        digest = hashlib.sha256(data).hexdigest()

        if self.backend_kind == "vercel_blob":
            if not self._blob_token:
                raise StorageDurabilityError("Vercel Blob token is missing.")
            try:
                url = f"https://blob.vercel-storage.com/{key}?addRandomSuffix=false"
                headers = {
                    "Authorization": f"Bearer {self._blob_token}",
                    "x-api-version": "7",
                    "Content-Type": safe_ct,
                    "x-add-random-suffix": "0",
                }
                if self.access == "private":
                    headers["x-vercel-blob-access"] = "private"

                req = urllib.request.Request(url, data=data, headers=headers, method="PUT")
                with urllib.request.urlopen(req, timeout=30) as resp:
                    resp_data = json.loads(resp.read().decode("utf-8"))
                    blob_url = resp_data.get("url")
                    if blob_url:
                        self._blob_urls[key] = blob_url
                return key, len(data), digest
            except Exception as exc:
                print(f"[FILESTORE BLOB ERROR] put_failed error_type={type(exc).__name__}")
                raise StorageDurabilityError(
                    f"Durable Vercel Blob upload failed ({type(exc).__name__}); refusing local-disk fallback."
                ) from exc

        if self.backend_kind == "s3":
            if self._s3 is None:
                raise StorageDurabilityError("S3 client is not initialized.")
            try:
                self._s3.put_object(Bucket=self._bucket, Key=key, Body=data, ContentType=safe_ct)
                return key, len(data), digest
            except Exception as exc:
                print(f"[FILESTORE S3 ERROR] put_failed error_type={type(exc).__name__}")
                raise StorageDurabilityError(
                    f"Durable S3 upload failed ({type(exc).__name__}); refusing local-disk fallback."
                ) from exc

        path = os.path.join(self._root, key.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        return key, len(data), digest

    def get(self, key: str) -> Optional[bytes]:
        key = self._safe_key(key)

        if self.backend_kind == "vercel_blob":
            target_url = self._blob_urls.get(key) or (f"https://{self._base_host}/{key}" if self._base_host else None)
            if not target_url:
                raise StorageDurabilityError("Vercel Blob host is not configured for read.")
            try:
                headers = {"Authorization": f"Bearer {self._blob_token}"} if self._blob_token else {}
                req = urllib.request.Request(target_url, headers=headers)
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return resp.read()
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    return None
                print(f"[FILESTORE BLOB ERROR] get_failed status={exc.code}")
                raise StorageDurabilityError(f"Vercel Blob read failed (HTTP {exc.code}).") from exc
            except Exception as exc:
                print(f"[FILESTORE BLOB ERROR] get_failed error_type={type(exc).__name__}")
                raise StorageDurabilityError(f"Vercel Blob read failed ({type(exc).__name__}).") from exc

        if self.backend_kind == "s3":
            if self._s3 is None:
                raise StorageDurabilityError("S3 client is not initialized.")
            try:
                response = self._s3.get_object(Bucket=self._bucket, Key=key)
                return response["Body"].read()
            except Exception as exc:
                code = str(getattr(exc, "response", {}).get("Error", {}).get("Code", ""))
                if code in ("NoSuchKey", "404", "NotFound"):
                    return None
                print(f"[FILESTORE S3 ERROR] get_failed error_type={type(exc).__name__}")
                raise StorageDurabilityError(f"S3 read failed ({type(exc).__name__}).") from exc

        if hasattr(self, "_root"):
            path = os.path.join(self._root, key.replace("/", os.sep))
            if os.path.exists(path):
                with open(path, "rb") as f:
                    return f.read()

        legacy_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data", "storage", key.replace("/", os.sep)
        )
        if os.path.exists(legacy_path):
            with open(legacy_path, "rb") as f:
                return f.read()

        return None

    def delete(self, key: str) -> bool:
        key = self._safe_key(key)

        if self.backend_kind == "vercel_blob":
            target_url = self._blob_urls.get(key) or (f"https://{self._base_host}/{key}" if self._base_host else None)
            if not target_url or not self._blob_token:
                raise StorageDurabilityError("Vercel Blob delete requires configured token and store host.")
            try:
                del_url = "https://blob.vercel-storage.com/delete"
                payload = json.dumps({"urls": [target_url]}).encode("utf-8")
                req = urllib.request.Request(
                    del_url,
                    data=payload,
                    headers={
                        "Authorization": f"Bearer {self._blob_token}",
                        "Content-Type": "application/json",
                        "x-api-version": "7",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15):
                    pass
                self._blob_urls.pop(key, None)
                return True
            except Exception as exc:
                print(f"[FILESTORE BLOB ERROR] delete_failed error_type={type(exc).__name__}")
                raise StorageDurabilityError(f"Vercel Blob delete failed ({type(exc).__name__}).") from exc

        if self.backend_kind == "s3":
            if self._s3 is None:
                raise StorageDurabilityError("S3 client is not initialized.")
            try:
                self._s3.delete_object(Bucket=self._bucket, Key=key)
                return True
            except Exception as exc:
                print(f"[FILESTORE S3 ERROR] delete_failed error_type={type(exc).__name__}")
                raise StorageDurabilityError(f"S3 delete failed ({type(exc).__name__}).") from exc

        if hasattr(self, "_root"):
            path = os.path.join(self._root, key.replace("/", os.sep))
            if os.path.exists(path):
                os.remove(path)
                return True

        legacy_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data", "storage", key.replace("/", os.sep)
        )
        if os.path.exists(legacy_path):
            os.remove(legacy_path)
            return True

        return False

    def local_path(self, key: str) -> Optional[str]:
        """Local adapter only: absolute path of the stored object."""
        if self.backend_kind != "local":
            return None
        key = self._safe_key(key)
        if hasattr(self, "_root"):
            path = os.path.join(self._root, key.replace("/", os.sep))
            if os.path.exists(path):
                return path
        return None


_default_file_store: Optional[FileStore] = None


def get_file_store() -> FileStore:
    global _default_file_store
    if _default_file_store is None:
        _default_file_store = FileStore()
    return _default_file_store


def record_file(repo, file_store: FileStore, key: str, data: bytes,
                file_type: Optional[str] = None,
                owner_user_id: Optional[str] = None) -> dict:
    """Store bytes and insert the files-table metadata row. Returns metadata."""
    import uuid
    storage_key, size, digest = file_store.put(key, data, content_type=file_type)
    file_id = str(uuid.uuid4())
    repo._execute(
        """INSERT INTO files (id, storage_key, storage_backend, file_type, size_bytes, hash_sha256, owner_user_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (file_id, storage_key, file_store.backend_kind, file_type, size, digest, owner_user_id),
    )
    return {"id": file_id, "storageKey": storage_key, "sizeBytes": size,
            "sha256": digest, "backend": file_store.backend_kind}
