"""Object storage (T021): one interface, a local filesystem backend (dev/tests) and S3.

Checksums use the UPS form ``sha256:<64 hex>`` (``DatasetRecord.checksum``,
``ExportBundle.files[].checksum``, ``SiteContext.source_file.checksum``).
"""

from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, BinaryIO, Final

from pingala_common.errors import PingalaError

if TYPE_CHECKING:
    from pingala_common.config import Settings

CHECKSUM_RE: Final = re.compile(r"^sha256:[0-9a-f]{64}$")
_CHUNK: Final = 1 << 20


# ---------------------------------------------------------------------------------------------
# Checksums


def sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def sha256_stream(stream: BinaryIO) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(_CHUNK), b""):
        digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def sha256_file(path: str | Path) -> str:
    with open(path, "rb") as fh:
        return sha256_stream(fh)


def is_checksum(value: str) -> bool:
    return bool(CHECKSUM_RE.match(value))


def verify_checksum(data: bytes, expected: str) -> bool:
    return sha256_bytes(data) == expected


# ---------------------------------------------------------------------------------------------
# Interface


@dataclass(frozen=True, slots=True)
class StoredObject:
    key: str
    uri: str
    size_bytes: int
    checksum: str
    content_type: str


def normalise_key(key: str) -> str:
    """Reject absolute keys and ``..`` so a key can never escape its bucket or root."""
    raw_parts = key.replace("\\", "/").split("/")
    if any(p in ("", ".", "..") or ":" in p for p in raw_parts):
        raise PingalaError(
            "VALIDATION_FAILED",
            "That file name can't be used for storage. Use a simple relative name.",
            detail=f"invalid storage key {key!r}",
        )
    return str(PurePosixPath(*raw_parts))


class ObjectStorage(ABC):
    """Minimal blob store used for uploads, datasets and export files."""

    @abstractmethod
    def put_bytes(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> StoredObject: ...

    @abstractmethod
    def get_bytes(self, key: str) -> bytes: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    @abstractmethod
    def uri_for(self, key: str) -> str: ...

    @abstractmethod
    def download_url(self, key: str, expires_s: int = 3600) -> str:
        """A URL a browser can download from (presigned for S3)."""

    def get_verified(self, key: str, checksum: str) -> bytes:
        data = self.get_bytes(key)
        if not verify_checksum(data, checksum):
            raise PingalaError(
                "INTERNAL",
                "A stored file didn't match its checksum, so we didn't use it. Upload it again.",
                detail=f"checksum mismatch for {key}",
            )
        return data


def _missing(key: str) -> PingalaError:
    return PingalaError(
        "NOT_FOUND",
        "We couldn't find that file. It may have expired; create it again.",
        detail=f"object {key!r} not found",
    )


# ---------------------------------------------------------------------------------------------
# Local filesystem


class LocalStorage(ObjectStorage):
    """Stores objects under ``root``; URIs are ``file://`` URLs. Dev and tests only."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.root / normalise_key(key)).resolve()
        if not path.is_relative_to(self.root):
            raise _missing(key)
        return path

    def put_bytes(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> StoredObject:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".partial")
        tmp.write_bytes(data)
        tmp.replace(path)
        return StoredObject(
            key=normalise_key(key),
            uri=path.as_uri(),
            size_bytes=len(data),
            checksum=sha256_bytes(data),
            content_type=content_type,
        )

    def get_bytes(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise _missing(key)
        return path.read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def uri_for(self, key: str) -> str:
        return self._path(key).as_uri()

    def download_url(self, key: str, expires_s: int = 3600) -> str:
        return self.uri_for(key)


# ---------------------------------------------------------------------------------------------
# S3


class S3Storage(ObjectStorage):
    """S3-compatible storage (AWS S3, MinIO). Requires the optional ``boto3`` dependency."""

    def __init__(
        self,
        bucket: str,
        *,
        endpoint_url: str | None = None,
        access_key: str | None = None,
        secret_key: str | None = None,
        client: Any | None = None,
    ) -> None:
        self.bucket = bucket
        if client is None:
            try:
                import boto3
            except ImportError as exc:  # pragma: no cover - depends on optional extra
                raise PingalaError(
                    "UPSTREAM_UNAVAILABLE",
                    "File storage isn't set up on this server. Ask an administrator to install "
                    "the S3 support (pingala-common[s3]) or use local storage.",
                    retryable=False,
                    detail="boto3 is not installed",
                ) from exc
            client = boto3.client(
                "s3",
                endpoint_url=endpoint_url,
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key,
            )
        self.client = client

    def put_bytes(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> StoredObject:
        key = normalise_key(key)
        checksum = sha256_bytes(data)
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            Metadata={"checksum": checksum},
        )
        return StoredObject(key, self.uri_for(key), len(data), checksum, content_type)

    def get_bytes(self, key: str) -> bytes:
        key = normalise_key(key)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
        except Exception as exc:
            if _is_s3_missing(exc):
                raise _missing(key) from exc
            raise
        body: bytes = response["Body"].read()
        return body

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=normalise_key(key))
        except Exception as exc:
            if _is_s3_missing(exc):
                return False
            raise
        return True

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=normalise_key(key))

    def uri_for(self, key: str) -> str:
        return f"s3://{self.bucket}/{normalise_key(key)}"

    def download_url(self, key: str, expires_s: int = 3600) -> str:
        url: str = self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": normalise_key(key)},
            ExpiresIn=expires_s,
        )
        return url


def _is_s3_missing(exc: Exception) -> bool:
    response = getattr(exc, "response", None)
    code = str((response or {}).get("Error", {}).get("Code", ""))
    return code in ("404", "NoSuchKey", "NotFound")


def storage_from_settings(settings: Settings) -> ObjectStorage:
    if settings.storage_backend == "s3":
        return S3Storage(
            settings.s3_bucket,
            endpoint_url=settings.s3_endpoint,
            access_key=settings.s3_access_key,
            secret_key=settings.s3_secret_key.get_secret_value()
            if settings.s3_secret_key
            else None,
        )
    return LocalStorage(settings.storage_root)
