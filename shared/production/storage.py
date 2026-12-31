"""Signed upload and read-back verification of finished artifacts.

The Worker's /files contract signs `METHOD\\n<key>\\nsha256(body)`, so no
credential is ever put in a URL. Every uploaded artifact is read back with a
signed GET and its SHA-256 is compared with the local digest; a mismatch is
reported in `errors` instead of being treated as stored. Uploads remain
best-effort and never fail a production; the local manifest stays
authoritative for the run.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional

Transport = Callable[[str, str, Dict[str, str], bytes], "tuple[int, Any]"]


def _default_transport(method: str, url: str, headers: Dict[str, str], body: bytes):
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            # Bytes are required: GET returns the raw artifact (for example MP4).
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(type(exc).__name__) from None


def _response_bytes(response: Any) -> bytes:
    if isinstance(response, (bytes, bytearray)):
        return bytes(response)
    if response is None:
        return b""
    return str(response).encode("utf-8", "replace")


def _response_text(response: Any) -> str:
    return _response_bytes(response).decode("utf-8", "replace")


def _env(env: Optional[Dict[str, str]], key: str) -> str:
    source = os.environ if env is None else env
    return str(source.get(key) or "").strip()


def _signature(secret: str, method: str, key: str, digest: str) -> str:
    canonical = f"{method}\n{key}\n{digest}".encode("utf-8")
    return "sha256=" + hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()


def upload_artifacts(job_id: str, result: Dict[str, Any], *,
                     env: Optional[Dict[str, str]] = None,
                     transport: Optional[Transport] = None) -> Dict[str, Any]:
    hub = (_env(env, "HUB_URL") or _env(env, "OPSHUB_URL")).rstrip("/")
    secret = _env(env, "HUB_WEBHOOK_SECRET")
    if not hub or not secret:
        return {"enabled": False, "uploaded": [], "verified_items": [], "errors": [],
                "verified": False, "reason": "HUB_URL/HUB_WEBHOOK_SECRET not configured"}

    items: List[Dict[str, Any]] = []
    for art in result.get("artifacts") or []:
        if art.get("path"):
            items.append({"kind": art.get("type") or "artifact", "path": art["path"]})
        for key in ("subtitles", "thumbnail"):
            if art.get(key):
                items.append({"kind": key, "path": art[key]})
    manifest = (result.get("manifest") or {}).get("path")
    if manifest:
        items.append({"kind": "manifest", "path": manifest})

    fn = transport or _default_transport
    empty_digest = hashlib.sha256(b"").hexdigest()
    uploaded, verified_items, errors = [], [], []
    seen = set()
    for item in items:
        path = str(item["path"])
        if not path or path in seen or not os.path.isfile(path):
            continue
        seen.add(path)
        with open(path, "rb") as f:
            body = f.read()
        digest = hashlib.sha256(body).hexdigest()
        name = os.path.basename(path)
        # The Worker signs the decoded R2 key, so sign the raw key and only
        # percent-encode the URL. This keeps spaces/non-ASCII filenames valid.
        key = f"jobs/{job_id}/{item['kind']}/{name}"
        url_key = urllib.parse.quote(key, safe="/")
        headers = {
            "content-type": "application/octet-stream",
            "x-hub-signature-256": _signature(secret, "POST", key, digest),
            "user-agent": "studio-artifact-upload/1.0",
        }
        try:
            status, raw = fn("POST", hub + "/files/" + url_key, headers, body)
            if not 200 <= int(status) < 300:
                errors.append({"key": key, "stage": "upload", "status": status,
                               "detail": _response_text(raw)[:160]})
                continue
            # The Worker echoes the digest it stored. A contradictory echo is an
            # upload failure even when the status is 2xx.
            try:
                echoed = json.loads(_response_text(raw))
            except (ValueError, TypeError):
                echoed = {}
            echoed_digest = str(echoed.get("sha256") or "").lower()
            if echoed_digest and echoed_digest != digest:
                errors.append({"key": key, "stage": "upload", "error": "checksum_mismatch",
                               "expected": digest, "actual": echoed_digest})
                continue
            uploaded.append({"key": key, "sha256": digest, "bytes": len(body)})

            read_headers = {
                "x-hub-signature-256": _signature(secret, "GET", key, empty_digest),
                "user-agent": "studio-artifact-upload/1.0",
            }
            read_status, read_raw = fn("GET", hub + "/files/" + url_key, read_headers, b"")
            if not 200 <= int(read_status) < 300:
                errors.append({"key": key, "stage": "readback", "status": read_status,
                               "detail": _response_text(read_raw)[:160]})
                continue
            read_bytes = _response_bytes(read_raw)
            actual = hashlib.sha256(read_bytes).hexdigest()
            if actual != digest or len(read_bytes) != len(body):
                errors.append({"key": key, "stage": "readback", "error": "checksum_mismatch",
                               "expected": digest, "actual": actual})
                continue
            verified_items.append({"key": key, "sha256": digest, "bytes": len(read_bytes)})
        except Exception as exc:  # noqa: BLE001 - never abort a render
            errors.append({"key": key, "stage": "upload", "error": type(exc).__name__})
    return {
        "enabled": True,
        "uploaded": uploaded,
        "verified_items": verified_items,
        "errors": errors,
        "verified": bool(uploaded) and len(verified_items) == len(uploaded) and not errors,
    }
