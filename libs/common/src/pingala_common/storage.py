"""Object storage (T021): one interface, a local filesystem backend (dev/tests) and S3.

Checksums use the UPS form ``sha256:<64 hex>`` (``DatasetRecord.checksum``,
``ExportBundle.files[].checksum``, ``SiteContext.source_file.checksum``).

Storage URIs follow UPS 1.3.0 ``StorageUri`` (RFC-0005 section 2b): never a local path.

- ``s3://<bucket>/<key>``: ``S3Storage``;
- ``store://<key>``: ``LocalStorage``, the key relative to its root (the development object store);
- ``seed://<path>``: curated seed records with no stored bytes (knowledge seed library).

Records written before 1.3.0 hold absolute ``file:///C:/Users/...`` URIs. Readers accept them for
one release through :func:`legacy_storage_uri` (or ``LocalStorage.key_for_uri``), which maps a file
inside a storage root to ``store://<key>``.
"""

from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, BinaryIO, Final
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from pingala_common.errors import PingalaError

if TYPE_CHECKING:
    from pingala_common.config import Settings

CHECKSUM_RE: Final = re.compile(r"^sha256:[0-9a-f]{64}$")
_CHUNK: Final = 1 << 20
STORE_SCHEME: Final = "store://"
#: UPS ``StorageUri`` pattern (common.schema.json), kept here so producers can check cheaply.
STORAGE_URI_RE: Final = re.compile(r"^(s3|store|seed)://[A-Za-z0-9][A-Za-z0-9._-]*(/[^\s]*)?$")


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


def store_uri(key: str) -> str:
    """``store://<key>`` for a key of the development object store (``LocalStorage``)."""
    return STORE_SCHEME + normalise_key(key)


def is_storage_uri(uri: str) -> bool:
    """True for a UPS ``StorageUri`` (``s3://``, ``store://`` or ``seed://``; never a path)."""
    return len(uri) <= 1024 and bool(STORAGE_URI_RE.match(uri))


def file_uri_path(uri: str) -> Path:
    """Local path of a ``file://`` URI (``file:///C:/x`` on Windows, ``file:///x`` elsewhere)."""
    parsed = urlparse(uri)
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
        raise ValueError(f"not a local file URI: {uri!r}")
    return Path(url2pathname(unquote(parsed.path)))


def legacy_storage_uri(uri: str, root: str | Path | None = None, marker: str = "raw") -> str:
    """Read shim for records written before UPS 1.3.0 (RFC-0005): map an absolute ``file://`` URI
    to ``store://<key>``.

    With ``root``, a file inside it becomes ``store://<path relative to root>``. Without (or
    outside) it, a path containing ``/<marker>/`` maps what follows the LAST such segment (the
    raw-data root convention: ``.../data/raw/osm/x.json`` -> ``store://osm/x.json``). Anything else
    is returned unchanged, so it still fails ``StorageUri`` validation loudly.
    """
    if not uri.startswith("file:"):
        return uri
    try:
        path = file_uri_path(uri)
    except ValueError:
        return uri
    if root is not None:
        base = Path(root).resolve()
        try:
            rel = path.resolve().relative_to(base)
        except ValueError:
            rel = None
        if rel is not None and rel.parts:
            return store_uri(rel.as_posix())
    posix = unquote(urlparse(uri).path)
    token = f"/{marker}/"
    if marker and token in posix:
        rest = posix.rsplit(token, 1)[1]
        try:
            return store_uri(rest)
        except PingalaError:
            return uri
    return uri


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
    """Stores objects under ``root``; URIs are ``store://<key>`` (key relative to ``root``, UPS
    ``StorageUri``), never local paths. Dev and tests only."""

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
            uri=store_uri(key),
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
        self._path(key)  # validates the key stays inside the root
        return store_uri(key)

    def uri_for_path(self, path: str | Path) -> str:
        """``store://<key>`` for a file written directly under the root (e.g. a stage cache)."""
        resolved = Path(path).resolve()
        if not resolved.is_relative_to(self.root) or resolved == self.root:
            raise PingalaError(
                "INTERNAL",
                "A stored file ended up outside the storage folder.",
                detail=f"{resolved} is not under {self.root}",
            )
        return store_uri(resolved.relative_to(self.root).as_posix())

    def key_for_uri(self, uri: str) -> str:
        """The key of a ``store://`` URI, or of a legacy ``file://`` URI inside the root."""
        uri = legacy_storage_uri(uri, self.root, marker="")
        if not uri.startswith(STORE_SCHEME):
            raise PingalaError(
                "INTERNAL",
                "That stored file isn't in this storage.",
                detail=f"not a store:// URI under {self.root}: {uri!r}",
            )
        return normalise_key(uri.removeprefix(STORE_SCHEME))

    def path_for_uri(self, uri: str) -> Path:
        """Local file for a ``store://`` (or legacy ``file://``) URI; never escapes the root."""
        return self._path(self.key_for_uri(uri))

    def download_url(self, key: str, expires_s: int = 3600) -> str:
        # Development only: a browser-openable local link (never stored in UPS objects).
        return self._path(key).as_uri()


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
