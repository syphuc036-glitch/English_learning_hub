from __future__ import annotations

import hashlib
import hmac
import logging
import os
import shutil
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

import aiohttp

from backend import db

logger = logging.getLogger(__name__)

CHUNK_SIZE = 256 * 1024  # 256 KB
EMPTY_PAYLOAD_HASH = hashlib.sha256(b"").hexdigest()


@dataclass(frozen=True)
class R2Config:
    endpoint: str
    bucket: str
    access_key_id: str
    secret_access_key: str
    region: str = "auto"


def get_r2_config() -> R2Config | None:
    endpoint = os.environ.get("R2_ENDPOINT", "").strip()
    account_id = os.environ.get("R2_ACCOUNT_ID", "").strip()
    if not endpoint and account_id:
        endpoint = f"https://{account_id}.r2.cloudflarestorage.com"

    bucket = os.environ.get("R2_BUCKET", "").strip()
    access_key_id = os.environ.get("R2_ACCESS_KEY_ID", "").strip()
    secret_access_key = os.environ.get("R2_SECRET_ACCESS_KEY", "").strip()
    region = os.environ.get("R2_REGION", "auto").strip() or "auto"

    if not (endpoint and bucket and access_key_id and secret_access_key):
        return None

    return R2Config(
        endpoint=endpoint.rstrip("/"),
        bucket=bucket,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        region=region,
    )


def is_r2_enabled() -> bool:
    return get_r2_config() is not None


def storage_mode() -> str:
    return "r2" if is_r2_enabled() else "local"


def object_key(kind: str, stored_name: str) -> str:
    return f"{db.KIND_SUBDIRS[kind]}/{stored_name}"


def _rfc3986_quote(value: str, safe: str = "") -> str:
    return urllib.parse.quote(value, safe=f"-_.~{safe}")


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(
    secret_key: str, date_stamp: str, region: str, service: str = "s3"
) -> bytes:
    k_date = _hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


async def _iter_file_chunks(path: Path) -> AsyncIterator[bytes]:
    with path.open("rb") as f:
        while True:
            chunk = f.read(CHUNK_SIZE)
            if not chunk:
                break
            yield chunk


def _build_canonical_uri(parsed_path: str, bucket: str, key: str) -> str:
    base = parsed_path.rstrip("/")
    encoded_bucket = _rfc3986_quote(bucket)
    encoded_key = _rfc3986_quote(key, safe="/")
    return f"{base}/{encoded_bucket}/{encoded_key}"


def _sign_headers(
    cfg: R2Config,
    method: str,
    key: str,
    payload_hash: str,
    extra_headers: dict[str, str] | None = None,
) -> tuple[str, dict[str, str]]:
    parsed = urllib.parse.urlparse(cfg.endpoint)
    host = parsed.netloc
    canonical_uri = _build_canonical_uri(parsed.path, cfg.bucket, key)
    url = f"{parsed.scheme}://{host}{canonical_uri}"

    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")

    signed_map = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    signed_names = sorted(signed_map.keys())
    canonical_headers = "".join(f"{k}:{signed_map[k]}\n" for k in signed_names)
    signed_headers_str = ";".join(signed_names)

    canonical_request = "\n".join(
        [
            method.upper(),
            canonical_uri,
            "",
            canonical_headers,
            signed_headers_str,
            payload_hash,
        ]
    )
    scope = f"{date_stamp}/{cfg.region}/s3/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    k_signing = _signing_key(cfg.secret_access_key, date_stamp, cfg.region)
    signature = hmac.new(
        k_signing, string_to_sign.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    headers: dict[str, str] = {
        "Host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={cfg.access_key_id}/{scope}, "
            f"SignedHeaders={signed_headers_str}, Signature={signature}"
        ),
    }
    if extra_headers:
        headers.update(extra_headers)
    return url, headers


def _safe_unlink(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


async def upload_file(
    local_path: Path, kind: str, stored_name: str, mime_type: str
) -> str:
    """Persist file to Cloudflare R2 if configured, otherwise move into local uploads/.

    Returns the storage backend identifier: 'r2' or 'local'.
    """
    cfg = get_r2_config()
    if cfg is None:
        dest_path = db.get_file_path(kind, stored_name)
        if local_path.resolve() != dest_path.resolve():
            shutil.move(str(local_path), str(dest_path))
        return "local"

    key = object_key(kind, stored_name)
    file_size = local_path.stat().st_size
    payload_hash = _sha256_file(local_path)
    url, headers = _sign_headers(
        cfg,
        "PUT",
        key,
        payload_hash,
        extra_headers={
            "Content-Type": mime_type,
            "Content-Length": str(file_size),
        },
    )

    timeout = aiohttp.ClientTimeout(total=None, sock_connect=30, sock_read=300)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.put(url, headers=headers, data=_iter_file_chunks(local_path)) as resp:
            if resp.status >= 300:
                body_snippet = (await resp.text())[:300]
                raise RuntimeError(
                    f"Không thể tải file lên Cloudflare R2 (HTTP {resp.status}): {body_snippet}"
                )

    _safe_unlink(local_path)
    return "r2"


async def delete_file(storage_backend: str, kind: str, stored_name: str) -> None:
    if storage_backend == "r2":
        cfg = get_r2_config()
        if cfg is None:
            logger.warning("R2 delete skipped: R2 config missing for %s/%s", kind, stored_name)
            return
        key = object_key(kind, stored_name)
        url, headers = _sign_headers(cfg, "DELETE", key, EMPTY_PAYLOAD_HASH)
        timeout = aiohttp.ClientTimeout(total=30)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.delete(url, headers=headers) as resp:
                    if resp.status >= 300 and resp.status != 404:
                        logger.warning(
                            "R2 delete returned HTTP %s for %s", resp.status, key
                        )
        except Exception as exc:
            logger.warning("R2 delete failed for %s: %s", key, exc)
        return

    _safe_unlink(db.get_file_path(kind, stored_name))


def generate_presigned_get_url(
    kind: str,
    stored_name: str,
    content_disposition: str,
    mime_type: str,
    expires_sec: int = 3600,
) -> str:
    cfg = get_r2_config()
    if cfg is None:
        raise RuntimeError("Cloudflare R2 chưa được cấu hình.")

    key = object_key(kind, stored_name)
    parsed = urllib.parse.urlparse(cfg.endpoint)
    host = parsed.netloc
    canonical_uri = _build_canonical_uri(parsed.path, cfg.bucket, key)

    now = datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    scope = f"{date_stamp}/{cfg.region}/s3/aws4_request"

    query_params = {
        "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
        "X-Amz-Credential": f"{cfg.access_key_id}/{scope}",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(expires_sec),
        "X-Amz-SignedHeaders": "host",
        "response-content-disposition": content_disposition,
        "response-content-type": mime_type,
    }
    canonical_qs = "&".join(
        f"{_rfc3986_quote(k)}={_rfc3986_quote(query_params[k])}"
        for k in sorted(query_params.keys())
    )

    canonical_request = "\n".join(
        [
            "GET",
            canonical_uri,
            canonical_qs,
            f"host:{host}\n",
            "host",
            "UNSIGNED-PAYLOAD",
        ]
    )
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    k_signing = _signing_key(cfg.secret_access_key, date_stamp, cfg.region)
    signature = hmac.new(
        k_signing, string_to_sign.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    return f"{parsed.scheme}://{host}{canonical_uri}?{canonical_qs}&X-Amz-Signature={signature}"
