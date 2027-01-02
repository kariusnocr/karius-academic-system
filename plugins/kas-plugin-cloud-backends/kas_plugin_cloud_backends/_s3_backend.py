"""S3 / Cloudflare R2 / MinIO Backend (AWS Signature Version 4, 100% pure Python stdlib)."""

from __future__ import annotations

import contextlib
import datetime as _dt
import hashlib
import hmac
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.core.config import FOLDER_MIME
from karius_academic_system.core.drive_base import DriveError
from kas_plugin_cloud_backends._common import (
    S3_ID_PREFIX,
    _find_child_local,
    _guess_mime,
    _http_date_to_iso,
    _iter_local,
    _matches_search_filter,
    _sanitize_rel_path,
)


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def sign_s3_v4_headers(
    *,
    method: str,
    url: str,
    access_key: str,
    secret_key: str,
    region: str = "auto",
    service: str = "s3",
    payload: bytes = b"",
    extra_headers: Optional[Dict[str, str]] = None,
    now_utc: Optional[_dt.datetime] = None,
) -> Dict[str, str]:
    """Ký yêu cầu HTTP theo chuẩn AWS Signature Version 4 (`AWS4-HMAC-SHA256`) bằng thuần Python stdlib."""
    parsed = urllib.parse.urlsplit(url)
    host = parsed.netloc
    now = now_utc or _dt.datetime.now(_dt.UTC)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(payload).hexdigest()

    headers: Dict[str, str] = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if extra_headers:
        for k, v in extra_headers.items():
            headers[k.lower().strip()] = str(v).strip()

    sorted_keys = sorted(headers.keys())
    canonical_headers = "".join(f"{k}:{headers[k]}\n" for k in sorted_keys)
    signed_headers = ";".join(sorted_keys)

    q_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    q_pairs.sort(key=lambda kv: (kv[0], kv[1]))
    canonical_query = "&".join(
        f"{urllib.parse.quote(k, safe='-_.~')}={urllib.parse.quote(v, safe='-_.~')}" for k, v in q_pairs
    )
    canonical_uri = urllib.parse.quote(urllib.parse.unquote(parsed.path or "/"), safe="/-_.~")

    canonical_request = "\n".join(
        [method.upper(), canonical_uri, canonical_query, canonical_headers, signed_headers, payload_hash]
    )
    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    k_date = _hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    k_signing = _hmac_sha256(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    out = dict(headers)
    out["Authorization"] = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return out


def parse_s3_uri(uri: str) -> Tuple[str, str]:
    """Tách `s3://bucket/prefix` thành `(bucket, prefix)`."""
    raw = (uri or "").strip()
    if raw.startswith("s3://"):
        rest = raw[5:].strip("/")
        parts = rest.split("/", 1)
        return parts[0], (_sanitize_rel_path(parts[1]) if len(parts) > 1 else "")
    raise DriveError(f"Đường dẫn S3 không hợp lệ (cần dạng `s3://bucket/prefix`): `{uri}`")


class S3Backend:
    """Trình điều khiển S3 / Cloudflare R2 / MinIO tuân thủ `DriveProtocol` với AWS SigV4 thuần stdlib."""

    backend_name = "s3"

    def __init__(
        self,
        s3_uri: str,
        *,
        endpoint_url: str = "",
        access_key: str = "",
        secret_key: str = "",
        region: str = "",
        timeout: int = 30,
    ) -> None:
        self.bucket, self.prefix = parse_s3_uri(s3_uri)
        if not self.bucket:
            raise DriveError("Tên bucket S3/R2/MinIO không được rỗng.")
        self.endpoint_url = (endpoint_url or os.environ.get("KAS_S3_ENDPOINT", "")).strip().rstrip("/")
        self.region = (region or os.environ.get("KAS_S3_REGION", "") or "us-east-1").strip()
        self.access_key = (
            access_key or os.environ.get("KAS_S3_ACCESS_KEY", "") or os.environ.get("AWS_ACCESS_KEY_ID", "")
        ).strip()
        self.secret_key = (
            secret_key or os.environ.get("KAS_S3_SECRET_KEY", "") or os.environ.get("AWS_SECRET_ACCESS_KEY", "")
        ).strip()
        self.timeout = max(5, int(timeout))
        self.root_id = f"{S3_ID_PREFIX}."

    def _full_key(self, rel: str) -> str:
        clean = _sanitize_rel_path(rel, S3_ID_PREFIX)
        if self.prefix and clean:
            return f"{self.prefix}/{clean}"
        return self.prefix or clean

    def _rel_from_key(self, key: str) -> str:
        k = (key or "").strip("/")
        if self.prefix:
            pref = self.prefix.strip("/")
            if k == pref:
                return ""
            if k.startswith(pref + "/"):
                return k[len(pref) + 1 :]
        return k

    def _object_url(self, key: str = "", query: str = "") -> str:
        encoded_key = "/".join(urllib.parse.quote(seg, safe="-_.~") for seg in key.split("/") if seg)
        base = (
            f"{self.endpoint_url}/{self.bucket}"
            if self.endpoint_url
            else f"https://{self.bucket}.s3.{self.region}.amazonaws.com"
        )
        url = f"{base}/{encoded_key}" if encoded_key else f"{base}/"
        return f"{url}?{query}" if query else url

    def _request(
        self,
        method: str,
        key: str = "",
        *,
        query: str = "",
        data: bytes = b"",
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[int, Dict[str, str], bytes]:
        url = self._object_url(key=key, query=query)
        hdrs: Dict[str, str] = {"User-Agent": "KariusAcademicSystem/2.3.0"}
        if extra_headers:
            hdrs.update(extra_headers)
        if self.access_key and self.secret_key:
            signed = sign_s3_v4_headers(
                method=method,
                url=url,
                access_key=self.access_key,
                secret_key=self.secret_key,
                region=self.region,
                payload=data,
                extra_headers=extra_headers,
            )
            hdrs.update(signed)
            hdrs.pop("host", None)
        req = urllib.request.Request(url, data=data if method in {"PUT", "POST"} else None, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return int(resp.status), {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except urllib.error.HTTPError as err:
            body = err.read() if hasattr(err, "read") else b""
            msg = body.decode("utf-8", errors="ignore")[:240]
            raise DriveError(f"S3 {method} `{key}` lỗi HTTP {err.code}: {msg}") from err
        except urllib.error.URLError as err:
            raise DriveError(f"Không kết nối được điểm cuối S3 `{url}`: {err.reason}") from err

    def _parse_ls_dirs(self, root_el: ET.Element, rel: str) -> List[dict]:
        out: List[dict] = []
        seen_dirs = set()
        for cp in _iter_local(root_el, "CommonPrefixes"):
            p_el = _find_child_local(cp, "Prefix")
            if p_el is None or not p_el.text:
                continue
            d_rel = self._rel_from_key(p_el.text.rstrip("/"))
            if not d_rel or d_rel == rel or d_rel in seen_dirs:
                continue
            seen_dirs.add(d_rel)
            out.append(
                {
                    "id": f"{S3_ID_PREFIX}{d_rel}",
                    "name": d_rel.rsplit("/", 1)[-1],
                    "mimeType": FOLDER_MIME,
                    "modifiedTime": "",
                    "parents": [f"{S3_ID_PREFIX}{rel or '.'}"],
                    "rel_path": d_rel,
                }
            )
        return out

    def _parse_ls_files(self, root_el: ET.Element, rel: str) -> List[dict]:
        out: List[dict] = []
        for item in _iter_local(root_el, "Contents"):
            k_el = _find_child_local(item, "Key")
            if k_el is None or not k_el.text or k_el.text.endswith("/"):
                continue
            f_rel = self._rel_from_key(k_el.text)
            if not f_rel or f_rel == rel:
                continue
            sz_el = _find_child_local(item, "Size")
            lm_el = _find_child_local(item, "LastModified")
            et_el = _find_child_local(item, "ETag")
            nm = f_rel.rsplit("/", 1)[-1]
            out.append(
                {
                    "id": f"{S3_ID_PREFIX}{f_rel}",
                    "name": nm,
                    "mimeType": _guess_mime(nm, False),
                    "size": str((sz_el.text or "0").strip()) if sz_el is not None else "0",
                    "modifiedTime": (lm_el.text or "").strip() if lm_el is not None else "",
                    "md5Checksum": (et_el.text or "").strip().strip('"') if et_el is not None else "",
                    "parents": [f"{S3_ID_PREFIX}{rel or '.'}"],
                    "rel_path": f_rel,
                }
            )
        return out

    def ls(self, folder_id: str) -> List[dict]:
        rel = _sanitize_rel_path(folder_id, S3_ID_PREFIX)
        full_pref = self._full_key(rel)
        s3_prefix = f"{full_pref}/" if full_pref else ""
        q = urllib.parse.urlencode({"list-type": "2", "delimiter": "/", "prefix": s3_prefix})
        _, _, raw = self._request("GET", "", query=q)
        try:
            root_el = ET.fromstring(raw)
        except ET.ParseError as exc:
            raise DriveError(f"Phản hồi XML S3 ListObjectsV2 không hợp lệ: {exc}") from exc

        out = [*self._parse_ls_dirs(root_el, rel), *self._parse_ls_files(root_el, rel)]
        out.sort(key=lambda x: (0 if x.get("mimeType") == FOLDER_MIME else 1, str(x.get("name", "")).lower()))
        return out

    def stream_ls(
        self, folder_ids: Sequence[str], concurrency: int = 8, timeout: int = 600
    ) -> Tuple[Dict[str, List[dict]], Dict[str, str]]:
        ok: Dict[str, List[dict]] = {}
        err: Dict[str, str] = {}
        with ThreadPoolExecutor(max_workers=max(1, min(concurrency, 16))) as pool:
            futs = {pool.submit(self.ls, fid): fid for fid in folder_ids}
            for fut in as_completed(futs):
                fid = futs[fut]
                try:
                    ok[fid] = fut.result()
                except Exception as exc:
                    err[fid] = str(exc)
        return ok, err

    def info(self, file_id: str) -> dict:
        rel = _sanitize_rel_path(file_id, S3_ID_PREFIX)
        if not rel:
            return {"id": self.root_id, "name": self.bucket, "mimeType": FOLDER_MIME, "modifiedTime": ""}
        _, hdrs, _ = self._request("HEAD", self._full_key(rel))
        nm = rel.rsplit("/", 1)[-1]
        parent_rel = rel.rsplit("/", 1)[0] if "/" in rel else ""
        return {
            "id": f"{S3_ID_PREFIX}{rel}",
            "name": nm,
            "mimeType": hdrs.get("content-type") or _guess_mime(nm, False),
            "size": hdrs.get("content-length", "0"),
            "modifiedTime": _http_date_to_iso(hdrs.get("last-modified", "")),
            "md5Checksum": hdrs.get("etag", "").strip('"'),
            "parents": [f"{S3_ID_PREFIX}{parent_rel or '.'}"],
            "rel_path": rel,
        }

    def stream_info(self, file_ids: Sequence[str], concurrency: int = 8, timeout: int = 600) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        for fid in file_ids:
            with contextlib.suppress(Exception):
                out[fid] = self.info(fid)
        return out

    def capabilities(self, file_id: str, fields: str = "canMoveItemOutOfDrive,canEdit,canTrash") -> dict:
        return {"id": file_id, "capabilities": {"canMoveItemOutOfDrive": True, "canEdit": True, "canTrash": True}}

    def stream_capabilities(
        self,
        file_ids: Sequence[str],
        fields: str = "canMoveItemOutOfDrive,canEdit,canTrash",
        concurrency: int = 8,
        timeout: int = 600,
    ) -> Dict[str, dict]:
        return {fid: self.capabilities(fid, fields=fields) for fid in file_ids}

    def search(
        self,
        modified_after: Optional[str] = None,
        modified_before: Optional[str] = None,
        parent_id: Optional[str] = None,
        name_exact: Optional[str] = None,
        name_contains: Optional[str] = None,
        file_type: Optional[str] = None,
        include_trashed: bool = False,
        max_results: int = 1000,
    ) -> List[dict]:
        queue = [parent_id or self.root_id]
        results: List[dict] = []
        seen = set()
        while queue and len(results) < max_results:
            cur = queue.pop(0)
            if cur in seen:
                continue
            seen.add(cur)
            for item in self.ls(cur):
                if item.get("mimeType") == FOLDER_MIME:
                    queue.append(item["id"])
                if not _matches_search_filter(
                    item, name_exact=name_exact, name_contains=name_contains, file_type=file_type
                ):
                    continue
                results.append(item)
                if len(results) >= max_results:
                    break
        return results

    def download(self, file_id: str, out: Path) -> Path:
        rel = _sanitize_rel_path(file_id, S3_ID_PREFIX)
        _, _, data = self._request("GET", self._full_key(rel))
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        return out

    def export(self, file_id: str, out: Path, fmt: str) -> Path:
        return self.download(file_id, out)

    def find_child(self, parent_id: str, name: str, folder_only: bool = False) -> Optional[dict]:
        for item in self.ls(parent_id):
            if item.get("name") == name:
                if folder_only and item.get("mimeType") != FOLDER_MIME:
                    continue
                return item
        return None

    def mkdir(self, name: str, parent_id: str) -> str:
        rel = f"{_sanitize_rel_path(parent_id, S3_ID_PREFIX)}/{_sanitize_rel_path(name)}".strip("/")
        self._request("PUT", self._full_key(rel) + "/", data=b"", extra_headers={"Content-Type": "application/x-directory"})
        return f"{S3_ID_PREFIX}{rel}"

    def ensure_folder(self, name: str, parent_id: str) -> str:
        existing = self.find_child(parent_id, name, folder_only=True)
        return str(existing["id"]) if existing else self.mkdir(name, parent_id)

    def upload(self, local: Path, parent_id: str, mime_type: Optional[str] = None) -> str:
        src = Path(local)
        if not src.is_file():
            raise DriveError(f"Không tìm thấy tệp cục bộ để tải lên S3: `{src}`")
        rel = f"{_sanitize_rel_path(parent_id, S3_ID_PREFIX)}/{src.name}".strip("/")
        ct = mime_type or _guess_mime(src.name, False)
        self._request("PUT", self._full_key(rel), data=src.read_bytes(), extra_headers={"Content-Type": ct})
        return f"{S3_ID_PREFIX}{rel}"

    def update(self, file_id: str, local: Path, mime_type: Optional[str] = None) -> None:
        src = Path(local)
        rel = _sanitize_rel_path(file_id, S3_ID_PREFIX)
        ct = mime_type or _guess_mime(src.name, False)
        self._request("PUT", self._full_key(rel), data=src.read_bytes(), extra_headers={"Content-Type": ct})

    def copy(self, file_id: str, new_name: str, parent_id: Optional[str] = None) -> str:
        src_rel = _sanitize_rel_path(file_id, S3_ID_PREFIX)
        dst_parent = _sanitize_rel_path(parent_id, S3_ID_PREFIX) if parent_id else (src_rel.rsplit("/", 1)[0] if "/" in src_rel else "")
        dst_rel = f"{dst_parent}/{_sanitize_rel_path(new_name)}".strip("/")
        copy_source = urllib.parse.quote(f"/{self.bucket}/{self._full_key(src_rel)}", safe="/")
        self._request("PUT", self._full_key(dst_rel), data=b"", extra_headers={"x-amz-copy-source": copy_source})
        return f"{S3_ID_PREFIX}{dst_rel}"

    def rename(self, file_id: str, new_name: str) -> None:
        src_rel = _sanitize_rel_path(file_id, S3_ID_PREFIX)
        self.copy(file_id, new_name)
        self._request("DELETE", self._full_key(src_rel))

    def move(self, file_id: str, new_parent_id: str) -> None:
        src_rel = _sanitize_rel_path(file_id, S3_ID_PREFIX)
        self.copy(file_id, src_rel.rsplit("/", 1)[-1], new_parent_id)
        self._request("DELETE", self._full_key(src_rel))

    def create_shortcut(self, target_id: str, parent_id: str, shortcut_name: Optional[str] = None) -> str:
        name = shortcut_name or f"{_sanitize_rel_path(target_id, S3_ID_PREFIX).rsplit('/', 1)[-1]}.kaslink"
        rel = f"{_sanitize_rel_path(parent_id, S3_ID_PREFIX)}/{name}".strip("/")
        payload = json.dumps({"target_id": target_id}, ensure_ascii=False).encode("utf-8")
        self._request("PUT", self._full_key(rel), data=payload, extra_headers={"Content-Type": "application/json"})
        return f"{S3_ID_PREFIX}{rel}"

    def batch_rename(self, items: List[Tuple[str, str]]) -> List[Tuple[str, bool, str]]:
        return [(fid, True, "") if self._safe_call(self.rename, fid, nm) is None else (fid, False, "error") for fid, nm in items]

    def batch_move(self, items: List[Tuple[str, str]], workers: int = 8) -> List[Tuple[str, bool, str]]:
        out = []
        for fid, dst in items:
            try:
                self.move(fid, dst)
                out.append((fid, True, ""))
            except Exception as exc:
                out.append((fid, False, str(exc)))
        return out

    def batch_copy(self, items: List[Tuple[str, str, str]], workers: int = 8) -> List[Tuple[str, str, bool, str]]:
        out = []
        for fid, nm, pid in items:
            try:
                nid = self.copy(fid, nm, pid)
                out.append((fid, nid, True, ""))
            except Exception as exc:
                out.append((fid, "", False, str(exc)))
        return out

    @staticmethod
    def _safe_call(fn: Any, *args: Any) -> Optional[Exception]:
        try:
            fn(*args)
            return None
        except Exception as exc:
            return exc


__all__ = ["S3Backend", "_hmac_sha256", "parse_s3_uri", "sign_s3_v4_headers"]
