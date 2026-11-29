"""Các trình điều khiển lưu trữ Đám mây mở rộng (`WebDAV/Nextcloud`, `S3/Cloudflare R2/MinIO`, `rclone`) — KAS v2.3.0.

Tất cả đều tuân thủ đầy đủ giao thức `DriveProtocol` (`core/drive_base.py`),
dùng thuần Python stdlib cho WebDAV (RFC 4918) và S3 (AWS Signature Version 4 HMAC-SHA256)
để chạy mượt trên Windows 11 SAC-safe, Linux và Android APK (Chaquopy) mà không cần cài phụ thuộc C nặng.
"""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import hmac
import json
import mimetypes
import os
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.core.config import FOLDER_MIME
from karius_academic_system.core.drive_base import DriveError

WEBDAV_ID_PREFIX = "dav:"
S3_ID_PREFIX = "s3:"
RCLONE_ID_PREFIX = "rclone:"

_DAV_NS = "DAV:"
_S3_NS_DEFAULT = "http://s3.amazonaws.com/doc/2006-03-01/"


def _sanitize_rel_path(raw: str, prefix: str = "") -> str:
    """Chuẩn hóa đường dẫn tương đối trong kho đám mây và chặn tuyệt đối path traversal (`..`)."""
    s = (raw or "").strip()
    if prefix and s.startswith(prefix):
        s = s[len(prefix) :]
    s = s.replace("\\", "/").strip("/")
    if not s or s == ".":
        return ""
    parts: List[str] = []
    for seg in s.split("/"):
        if not seg or seg == ".":
            continue
        if seg == ".." or "\x00" in seg:
            raise DriveError(f"Đường dẫn đám mây không hợp lệ (chặn path traversal): `{raw}`")
        parts.append(seg)
    return "/".join(parts)


def _guess_mime(name: str, is_dir: bool = False) -> str:
    if is_dir:
        return FOLDER_MIME
    mt, _ = mimetypes.guess_type(name)
    return mt or "application/octet-stream"


def _http_date_to_iso(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    if "T" in text and (text.endswith("Z") or "+" in text):
        return text
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.timezone.utc)
        return dt.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return text


def _tag_local(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _find_child_local(elem: ET.Element, name: str) -> Optional[ET.Element]:
    for ch in elem:
        if _tag_local(ch.tag).lower() == name.lower():
            return ch
    return None


def _iter_local(elem: ET.Element, name: str) -> List[ET.Element]:
    target = name.lower()
    return [el for el in elem.iter() if _tag_local(el.tag).lower() == target]


# ============================================================================
# 1. WEBDAV / NEXTCLOUD / OWNCLOUD BACKEND (RFC 4918 — Thuần stdlib)
# ============================================================================
class WebDAVBackend:
    """Trình điều khiển WebDAV / Nextcloud / OwnCloud tuân thủ `DriveProtocol` (thuần Python stdlib)."""

    backend_name = "webdav"

    def __init__(
        self,
        base_url: str,
        *,
        username: str = "",
        password: str = "",
        bearer_token: str = "",
        timeout: int = 30,
    ) -> None:
        raw = (base_url or "").strip()
        if raw.startswith("webdavs://") or raw.startswith("davs://"):
            raw = "https://" + raw.split("://", 1)[1]
        elif raw.startswith("webdav://") or raw.startswith("dav://"):
            raw = "http://" + raw.split("://", 1)[1]
        if not (raw.startswith("http://") or raw.startswith("https://")):
            raise DriveError(f"URL WebDAV không hợp lệ: `{base_url}`")

        parsed = urllib.parse.urlsplit(raw)
        if parsed.username and not username:
            username = urllib.parse.unquote(parsed.username)
        if parsed.password and not password:
            password = urllib.parse.unquote(parsed.password)
        hostport = parsed.hostname or ""
        if parsed.port:
            hostport = f"{hostport}:{parsed.port}"
        clean_path = parsed.path.rstrip("/")
        self.base_url = urllib.parse.urlunsplit((parsed.scheme, hostport, clean_path, "", ""))
        self.base_path = clean_path
        self.username = username or os.environ.get("KAS_WEBDAV_USER", "")
        self.password = password or os.environ.get("KAS_WEBDAV_PASS", "")
        self.bearer_token = bearer_token or os.environ.get("KAS_WEBDAV_TOKEN", "")
        self.timeout = max(5, int(timeout))
        self.root_id = f"{WEBDAV_ID_PREFIX}."

    def _auth_headers(self) -> Dict[str, str]:
        hdrs: Dict[str, str] = {"User-Agent": "KariusAcademicSystem/2.3.0"}
        if self.bearer_token:
            hdrs["Authorization"] = f"Bearer {self.bearer_token}"
        elif self.username or self.password:
            token = base64.b64encode(f"{self.username}:{self.password}".encode("utf-8")).decode("ascii")
            hdrs["Authorization"] = f"Basic {token}"
        return hdrs

    def _url_for_rel(self, rel: str, *, is_dir: bool = False) -> str:
        clean = _sanitize_rel_path(rel, WEBDAV_ID_PREFIX)
        if not clean:
            return self.base_url + ("/" if is_dir else "")
        quoted = "/".join(urllib.parse.quote(seg, safe="") for seg in clean.split("/"))
        return f"{self.base_url}/{quoted}" + ("/" if is_dir else "")

    def _rel_from_href(self, href: str) -> str:
        parsed = urllib.parse.urlsplit(href)
        path = urllib.parse.unquote(parsed.path or "").rstrip("/")
        base = self.base_path.rstrip("/")
        if base and path.startswith(base):
            rel = path[len(base) :].strip("/")
        else:
            rel = path.strip("/")
        return _sanitize_rel_path(rel)

    def _request(
        self,
        method: str,
        url: str,
        *,
        data: Optional[bytes] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[int, Dict[str, str], bytes]:
        hdrs = self._auth_headers()
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return int(resp.status), {k.lower(): v for k, v in resp.headers.items()}, resp.read()
        except urllib.error.HTTPError as err:
            body = err.read() if hasattr(err, "read") else b""
            msg = body.decode("utf-8", errors="ignore")[:240]
            raise DriveError(f"WebDAV {method} {url} lỗi HTTP {err.code}: {msg}") from err
        except urllib.error.URLError as err:
            raise DriveError(f"Không kết nối được máy chủ WebDAV `{url}`: {err.reason}") from err

    def _propfind(self, rel: str, depth: str = "1") -> List[dict]:
        clean = _sanitize_rel_path(rel, WEBDAV_ID_PREFIX)
        url = self._url_for_rel(clean, is_dir=False)
        body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<d:propfind xmlns:d="DAV:"><d:prop>'
            "<d:displayname/><d:getcontentlength/><d:getlastmodified/>"
            "<d:getcontenttype/><d:getetag/><d:resourcetype/>"
            "</d:prop></d:propfind>"
        ).encode("utf-8")
        _, _, raw = self._request(
            "PROPFIND",
            url,
            data=body,
            headers={"Depth": depth, "Content-Type": "application/xml; charset=utf-8"},
        )
        try:
            root_el = ET.fromstring(raw)
        except ET.ParseError as exc:
            raise DriveError(f"Phản hồi XML WebDAV không hợp lệ: {exc}") from exc

        entries: List[dict] = []
        for resp in _iter_local(root_el, "response"):
            href_el = _find_child_local(resp, "href")
            if href_el is None or not (href_el.text or "").strip():
                continue
            item_rel = self._rel_from_href(href_el.text or "")
            propstat = _find_child_local(resp, "propstat")
            prop = _find_child_local(propstat, "prop") if propstat is not None else None
            is_dir = False
            size = 0
            mtime = ""
            etag = ""
            ctype = ""
            disp = ""
            if prop is not None:
                rt = _find_child_local(prop, "resourcetype")
                if rt is not None and _find_child_local(rt, "collection") is not None:
                    is_dir = True
                cl = _find_child_local(prop, "getcontentlength")
                if cl is not None and (cl.text or "").strip().isdigit():
                    size = int((cl.text or "0").strip())
                lm = _find_child_local(prop, "getlastmodified")
                if lm is not None and lm.text:
                    mtime = _http_date_to_iso(lm.text)
                et = _find_child_local(prop, "getetag")
                if et is not None and et.text:
                    etag = et.text.strip().strip('"')
                ct = _find_child_local(prop, "getcontenttype")
                if ct is not None and ct.text:
                    ctype = ct.text.strip()
                dn = _find_child_local(prop, "displayname")
                if dn is not None and dn.text:
                    disp = dn.text.strip()
            name = disp or (item_rel.rsplit("/", 1)[-1] if item_rel else "/")
            parent_rel = item_rel.rsplit("/", 1)[0] if "/" in item_rel else ""
            rec: Dict[str, Any] = {
                "id": f"{WEBDAV_ID_PREFIX}{item_rel or '.'}",
                "name": name,
                "mimeType": FOLDER_MIME if is_dir else (ctype or _guess_mime(name, False)),
                "modifiedTime": mtime,
                "md5Checksum": etag,
                "parents": [f"{WEBDAV_ID_PREFIX}{parent_rel or '.'}"],
                "rel_path": item_rel,
            }
            if not is_dir:
                rec["size"] = str(size)
            entries.append(rec)
        return entries

    def ls(self, folder_id: str) -> List[dict]:
        clean = _sanitize_rel_path(folder_id, WEBDAV_ID_PREFIX)
        all_items = self._propfind(clean, depth="1")
        out = [it for it in all_items if it.get("rel_path", "") != clean]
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
        clean = _sanitize_rel_path(file_id, WEBDAV_ID_PREFIX)
        items = self._propfind(clean, depth="0")
        if not items:
            raise DriveError(f"Không tìm thấy mục WebDAV: `{file_id}`")
        return items[0]

    def stream_info(self, file_ids: Sequence[str], concurrency: int = 8, timeout: int = 600) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        for fid in file_ids:
            try:
                out[fid] = self.info(fid)
            except Exception:
                pass
        return out

    def capabilities(self, file_id: str, fields: str = "canMoveItemOutOfDrive,canEdit,canTrash") -> dict:
        return {
            "id": file_id,
            "capabilities": {"canMoveItemOutOfDrive": True, "canEdit": True, "canTrash": True},
        }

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
        start_id = parent_id or self.root_id
        queue = [start_id]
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
                nm = str(item.get("name", ""))
                if name_exact and nm != name_exact:
                    continue
                if name_contains and name_contains.lower() not in nm.lower():
                    continue
                if file_type == "folder" and item.get("mimeType") != FOLDER_MIME:
                    continue
                if file_type == "file" and item.get("mimeType") == FOLDER_MIME:
                    continue
                mt = str(item.get("modifiedTime", ""))
                if modified_after and mt and mt < modified_after:
                    continue
                if modified_before and mt and mt > modified_before:
                    continue
                results.append(item)
                if len(results) >= max_results:
                    break
        return results

    def download(self, file_id: str, out: Path) -> Path:
        clean = _sanitize_rel_path(file_id, WEBDAV_ID_PREFIX)
        _, _, data = self._request("GET", self._url_for_rel(clean))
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
        parent_rel = _sanitize_rel_path(parent_id, WEBDAV_ID_PREFIX)
        clean_name = _sanitize_rel_path(name)
        rel = f"{parent_rel}/{clean_name}".strip("/")
        self._request("MKCOL", self._url_for_rel(rel, is_dir=True))
        return f"{WEBDAV_ID_PREFIX}{rel}"

    def ensure_folder(self, name: str, parent_id: str) -> str:
        existing = self.find_child(parent_id, name, folder_only=True)
        if existing:
            return str(existing["id"])
        return self.mkdir(name, parent_id)

    def upload(self, local: Path, parent_id: str, mime_type: Optional[str] = None) -> str:
        src = Path(local)
        if not src.is_file():
            raise DriveError(f"Không tìm thấy tệp cục bộ để tải lên WebDAV: `{src}`")
        parent_rel = _sanitize_rel_path(parent_id, WEBDAV_ID_PREFIX)
        rel = f"{parent_rel}/{src.name}".strip("/")
        ct = mime_type or _guess_mime(src.name, False)
        self._request("PUT", self._url_for_rel(rel), data=src.read_bytes(), headers={"Content-Type": ct})
        return f"{WEBDAV_ID_PREFIX}{rel}"

    def update(self, file_id: str, local: Path, mime_type: Optional[str] = None) -> None:
        src = Path(local)
        clean = _sanitize_rel_path(file_id, WEBDAV_ID_PREFIX)
        ct = mime_type or _guess_mime(src.name, False)
        self._request("PUT", self._url_for_rel(clean), data=src.read_bytes(), headers={"Content-Type": ct})

    def rename(self, file_id: str, new_name: str) -> None:
        clean = _sanitize_rel_path(file_id, WEBDAV_ID_PREFIX)
        parent_rel = clean.rsplit("/", 1)[0] if "/" in clean else ""
        dst_rel = f"{parent_rel}/{_sanitize_rel_path(new_name)}".strip("/")
        self._request(
            "MOVE",
            self._url_for_rel(clean),
            headers={"Destination": self._url_for_rel(dst_rel), "Overwrite": "T"},
        )

    def move(self, file_id: str, new_parent_id: str) -> None:
        clean = _sanitize_rel_path(file_id, WEBDAV_ID_PREFIX)
        name = clean.rsplit("/", 1)[-1]
        dst_parent = _sanitize_rel_path(new_parent_id, WEBDAV_ID_PREFIX)
        dst_rel = f"{dst_parent}/{name}".strip("/")
        self._request(
            "MOVE",
            self._url_for_rel(clean),
            headers={"Destination": self._url_for_rel(dst_rel), "Overwrite": "T"},
        )

    def copy(self, file_id: str, new_name: str, parent_id: Optional[str] = None) -> str:
        clean = _sanitize_rel_path(file_id, WEBDAV_ID_PREFIX)
        dst_parent = (
            _sanitize_rel_path(parent_id, WEBDAV_ID_PREFIX)
            if parent_id
            else (clean.rsplit("/", 1)[0] if "/" in clean else "")
        )
        dst_rel = f"{dst_parent}/{_sanitize_rel_path(new_name)}".strip("/")
        self._request(
            "COPY",
            self._url_for_rel(clean),
            headers={"Destination": self._url_for_rel(dst_rel), "Overwrite": "T"},
        )
        return f"{WEBDAV_ID_PREFIX}{dst_rel}"

    def create_shortcut(self, target_id: str, parent_id: str, shortcut_name: Optional[str] = None) -> str:
        name = shortcut_name or f"{_sanitize_rel_path(target_id, WEBDAV_ID_PREFIX).rsplit('/', 1)[-1]}.kaslink"
        parent_rel = _sanitize_rel_path(parent_id, WEBDAV_ID_PREFIX)
        rel = f"{parent_rel}/{name}".strip("/")
        payload = json.dumps({"target_id": target_id}, ensure_ascii=False).encode("utf-8")
        self._request("PUT", self._url_for_rel(rel), data=payload, headers={"Content-Type": "application/json"})
        return f"{WEBDAV_ID_PREFIX}{rel}"

    def batch_rename(self, items: List[Tuple[str, str]]) -> List[Tuple[str, bool, str]]:
        res = []
        for fid, nm in items:
            try:
                self.rename(fid, nm)
                res.append((fid, True, ""))
            except Exception as exc:
                res.append((fid, False, str(exc)))
        return res

    def batch_move(self, items: List[Tuple[str, str]], workers: int = 8) -> List[Tuple[str, bool, str]]:
        res = []
        for fid, dst in items:
            try:
                self.move(fid, dst)
                res.append((fid, True, ""))
            except Exception as exc:
                res.append((fid, False, str(exc)))
        return res

    def batch_copy(self, items: List[Tuple[str, str, str]], workers: int = 8) -> List[Tuple[str, str, bool, str]]:
        res = []
        for fid, nm, pid in items:
            try:
                nid = self.copy(fid, nm, pid)
                res.append((fid, nid, True, ""))
            except Exception as exc:
                res.append((fid, "", False, str(exc)))
        return res


# ============================================================================
# 2. S3 / CLOUDFLARE R2 / MINIO BACKEND (AWS SigV4 thuần stdlib)
# ============================================================================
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
    now = now_utc or _dt.datetime.now(_dt.timezone.utc)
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
        [
            method.upper(),
            canonical_uri,
            canonical_query,
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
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
        self.access_key = (access_key or os.environ.get("KAS_S3_ACCESS_KEY", "") or os.environ.get("AWS_ACCESS_KEY_ID", "")).strip()
        self.secret_key = (secret_key or os.environ.get("KAS_S3_SECRET_KEY", "") or os.environ.get("AWS_SECRET_ACCESS_KEY", "")).strip()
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
        if self.endpoint_url:
            base = f"{self.endpoint_url}/{self.bucket}"
        else:
            base = f"https://{self.bucket}.s3.{self.region}.amazonaws.com"
        url = f"{base}/{encoded_key}" if encoded_key else f"{base}/"
        if query:
            url = f"{url}?{query}"
        return url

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
            hdrs.pop("host", None)  # urllib tự đặt Host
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

        for item in _iter_local(root_el, "Contents"):
            k_el = _find_child_local(item, "Key")
            if k_el is None or not k_el.text:
                continue
            key_txt = k_el.text
            if key_txt.endswith("/"):
                continue
            f_rel = self._rel_from_key(key_txt)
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
        key = self._full_key(rel)
        _, hdrs, _ = self._request("HEAD", key)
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
            try:
                out[fid] = self.info(fid)
            except Exception:
                pass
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
        start_id = parent_id or self.root_id
        queue = [start_id]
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
                nm = str(item.get("name", ""))
                if name_exact and nm != name_exact:
                    continue
                if name_contains and name_contains.lower() not in nm.lower():
                    continue
                if file_type == "folder" and item.get("mimeType") != FOLDER_MIME:
                    continue
                if file_type == "file" and item.get("mimeType") == FOLDER_MIME:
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
        parent_rel = _sanitize_rel_path(parent_id, S3_ID_PREFIX)
        rel = f"{parent_rel}/{_sanitize_rel_path(name)}".strip("/")
        marker_key = self._full_key(rel) + "/"
        self._request("PUT", marker_key, data=b"", extra_headers={"Content-Type": "application/x-directory"})
        return f"{S3_ID_PREFIX}{rel}"

    def ensure_folder(self, name: str, parent_id: str) -> str:
        existing = self.find_child(parent_id, name, folder_only=True)
        if existing:
            return str(existing["id"])
        return self.mkdir(name, parent_id)

    def upload(self, local: Path, parent_id: str, mime_type: Optional[str] = None) -> str:
        src = Path(local)
        if not src.is_file():
            raise DriveError(f"Không tìm thấy tệp cục bộ để tải lên S3: `{src}`")
        parent_rel = _sanitize_rel_path(parent_id, S3_ID_PREFIX)
        rel = f"{parent_rel}/{src.name}".strip("/")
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
        dst_parent = (
            _sanitize_rel_path(parent_id, S3_ID_PREFIX)
            if parent_id
            else (src_rel.rsplit("/", 1)[0] if "/" in src_rel else "")
        )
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
        nm = src_rel.rsplit("/", 1)[-1]
        self.copy(file_id, nm, new_parent_id)
        self._request("DELETE", self._full_key(src_rel))

    def create_shortcut(self, target_id: str, parent_id: str, shortcut_name: Optional[str] = None) -> str:
        name = shortcut_name or f"{_sanitize_rel_path(target_id, S3_ID_PREFIX).rsplit('/', 1)[-1]}.kaslink"
        parent_rel = _sanitize_rel_path(parent_id, S3_ID_PREFIX)
        rel = f"{parent_rel}/{name}".strip("/")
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


# ============================================================================
# 3. RCLONE ADAPTER (OneDrive, Dropbox, MEGA, SFTP, Box, pCloud...)
# ============================================================================
def find_rclone_bin() -> str:
    env_bin = (os.environ.get("RCLONE_BIN") or "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    found = shutil.which("rclone")
    if found:
        return found
    raise DriveError("Không tìm thấy lệnh `rclone` trong PATH. Cài đặt tại https://rclone.org hoặc đặt biến `RCLONE_BIN`.")


def is_rclone_available() -> bool:
    try:
        find_rclone_bin()
        return True
    except DriveError:
        return False


def list_rclone_remotes() -> List[str]:
    """Liệt kê danh sách các remote đã cấu hình trong `rclone` (vd: `onedrive:`, `dropbox:`, `mega:`)."""
    try:
        rbin = find_rclone_bin()
        proc = subprocess.run([rbin, "listremotes"], capture_output=True, text=True, timeout=15)
        if proc.returncode != 0:
            return []
        return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    except Exception:
        return []


class RcloneBackend:
    """Adapter bọc `rclone` CLI theo `DriveProtocol` (mở khóa OneDrive, Dropbox, MEGA, SFTP...)."""

    backend_name = "rclone"

    def __init__(self, spec: str, *, rclone_bin: Optional[str] = None, timeout: int = 120) -> None:
        raw = (spec or "").strip()
        if raw.startswith("rclone:"):
            raw = raw[7:].strip()
        if ":" not in raw:
            raise DriveError(f"Định danh rclone không hợp lệ (cần dạng `rclone:ten_remote:thu_muc`): `{spec}`")
        remote, path = raw.split(":", 1)
        self.remote = remote.strip()
        self.base_path = _sanitize_rel_path(path)
        self.rclone_bin = rclone_bin or find_rclone_bin()
        self.timeout = max(10, int(timeout))
        self.root_id = f"{RCLONE_ID_PREFIX}."

    def _remote_spec(self, rel: str = "") -> str:
        clean = _sanitize_rel_path(rel, RCLONE_ID_PREFIX)
        joined = f"{self.base_path}/{clean}".strip("/") if self.base_path else clean
        return f"{self.remote}:{joined}"

    def _run(self, args: List[str]) -> str:
        proc = subprocess.run(
            [self.rclone_bin, *args],
            capture_output=True,
            text=True,
            timeout=self.timeout,
        )
        if proc.returncode != 0:
            raise DriveError(f"Lỗi rclone (`{' '.join(args[:3])}`): {(proc.stderr or proc.stdout).strip()[:300]}")
        return proc.stdout

    def ls(self, folder_id: str) -> List[dict]:
        rel = _sanitize_rel_path(folder_id, RCLONE_ID_PREFIX)
        out_raw = self._run(["lsjson", "--hash", self._remote_spec(rel)])
        rows = json.loads(out_raw or "[]")
        entries: List[dict] = []
        for row in rows:
            nm = str(row.get("Name") or "")
            if not nm:
                continue
            is_dir = bool(row.get("IsDir"))
            child_rel = f"{rel}/{nm}".strip("/")
            hashes = row.get("Hashes") or {}
            md5 = str(hashes.get("md5") or hashes.get("MD5") or hashes.get("sha1") or "")
            rec: Dict[str, Any] = {
                "id": f"{RCLONE_ID_PREFIX}{child_rel}",
                "name": nm,
                "mimeType": FOLDER_MIME if is_dir else (str(row.get("MimeType") or "") or _guess_mime(nm, False)),
                "modifiedTime": str(row.get("ModTime") or ""),
                "md5Checksum": md5,
                "parents": [f"{RCLONE_ID_PREFIX}{rel or '.'}"],
                "rel_path": child_rel,
            }
            if not is_dir:
                rec["size"] = str(int(row.get("Size") or 0))
            entries.append(rec)
        entries.sort(key=lambda x: (0 if x.get("mimeType") == FOLDER_MIME else 1, str(x.get("name", "")).lower()))
        return entries

    def stream_ls(
        self, folder_ids: Sequence[str], concurrency: int = 4, timeout: int = 600
    ) -> Tuple[Dict[str, List[dict]], Dict[str, str]]:
        ok: Dict[str, List[dict]] = {}
        err: Dict[str, str] = {}
        for fid in folder_ids:
            try:
                ok[fid] = self.ls(fid)
            except Exception as exc:
                err[fid] = str(exc)
        return ok, err

    def info(self, file_id: str) -> dict:
        rel = _sanitize_rel_path(file_id, RCLONE_ID_PREFIX)
        if not rel:
            return {"id": self.root_id, "name": self.remote, "mimeType": FOLDER_MIME, "modifiedTime": ""}
        out_raw = self._run(["lsjson", "--stat", "--hash", self._remote_spec(rel)])
        row = json.loads(out_raw or "{}")
        is_dir = bool(row.get("IsDir"))
        nm = str(row.get("Name") or rel.rsplit("/", 1)[-1])
        parent_rel = rel.rsplit("/", 1)[0] if "/" in rel else ""
        hashes = row.get("Hashes") or {}
        rec: Dict[str, Any] = {
            "id": f"{RCLONE_ID_PREFIX}{rel}",
            "name": nm,
            "mimeType": FOLDER_MIME if is_dir else (str(row.get("MimeType") or "") or _guess_mime(nm, False)),
            "modifiedTime": str(row.get("ModTime") or ""),
            "md5Checksum": str(hashes.get("md5") or hashes.get("MD5") or ""),
            "parents": [f"{RCLONE_ID_PREFIX}{parent_rel or '.'}"],
            "rel_path": rel,
        }
        if not is_dir:
            rec["size"] = str(int(row.get("Size") or 0))
        return rec

    def stream_info(self, file_ids: Sequence[str], concurrency: int = 4, timeout: int = 600) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        for fid in file_ids:
            try:
                out[fid] = self.info(fid)
            except Exception:
                pass
        return out

    def capabilities(self, file_id: str, fields: str = "canMoveItemOutOfDrive,canEdit,canTrash") -> dict:
        return {"id": file_id, "capabilities": {"canMoveItemOutOfDrive": True, "canEdit": True, "canTrash": True}}

    def stream_capabilities(
        self,
        file_ids: Sequence[str],
        fields: str = "canMoveItemOutOfDrive,canEdit,canTrash",
        concurrency: int = 4,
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
        rel = _sanitize_rel_path(parent_id or "", RCLONE_ID_PREFIX)
        out_raw = self._run(["lsjson", "-R", self._remote_spec(rel)])
        rows = json.loads(out_raw or "[]")
        results: List[dict] = []
        for row in rows:
            nm = str(row.get("Name") or "")
            is_dir = bool(row.get("IsDir"))
            if name_exact and nm != name_exact:
                continue
            if name_contains and name_contains.lower() not in nm.lower():
                continue
            if file_type == "folder" and not is_dir:
                continue
            if file_type == "file" and is_dir:
                continue
            p = str(row.get("Path") or nm)
            full_rel = f"{rel}/{p}".strip("/") if rel else p
            results.append(
                {
                    "id": f"{RCLONE_ID_PREFIX}{full_rel}",
                    "name": nm,
                    "mimeType": FOLDER_MIME if is_dir else _guess_mime(nm, False),
                    "size": str(int(row.get("Size") or 0)),
                    "modifiedTime": str(row.get("ModTime") or ""),
                    "rel_path": full_rel,
                }
            )
            if len(results) >= max_results:
                break
        return results

    def download(self, file_id: str, out: Path) -> Path:
        rel = _sanitize_rel_path(file_id, RCLONE_ID_PREFIX)
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        self._run(["copyto", self._remote_spec(rel), str(out)])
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
        parent_rel = _sanitize_rel_path(parent_id, RCLONE_ID_PREFIX)
        rel = f"{parent_rel}/{_sanitize_rel_path(name)}".strip("/")
        self._run(["mkdir", self._remote_spec(rel)])
        return f"{RCLONE_ID_PREFIX}{rel}"

    def ensure_folder(self, name: str, parent_id: str) -> str:
        existing = self.find_child(parent_id, name, folder_only=True)
        if existing:
            return str(existing["id"])
        return self.mkdir(name, parent_id)

    def upload(self, local: Path, parent_id: str, mime_type: Optional[str] = None) -> str:
        src = Path(local)
        parent_rel = _sanitize_rel_path(parent_id, RCLONE_ID_PREFIX)
        rel = f"{parent_rel}/{src.name}".strip("/")
        self._run(["copyto", str(src), self._remote_spec(rel)])
        return f"{RCLONE_ID_PREFIX}{rel}"

    def update(self, file_id: str, local: Path, mime_type: Optional[str] = None) -> None:
        rel = _sanitize_rel_path(file_id, RCLONE_ID_PREFIX)
        self._run(["copyto", str(local), self._remote_spec(rel)])

    def rename(self, file_id: str, new_name: str) -> None:
        rel = _sanitize_rel_path(file_id, RCLONE_ID_PREFIX)
        parent_rel = rel.rsplit("/", 1)[0] if "/" in rel else ""
        dst_rel = f"{parent_rel}/{_sanitize_rel_path(new_name)}".strip("/")
        self._run(["moveto", self._remote_spec(rel), self._remote_spec(dst_rel)])

    def move(self, file_id: str, new_parent_id: str) -> None:
        rel = _sanitize_rel_path(file_id, RCLONE_ID_PREFIX)
        nm = rel.rsplit("/", 1)[-1]
        dst_parent = _sanitize_rel_path(new_parent_id, RCLONE_ID_PREFIX)
        dst_rel = f"{dst_parent}/{nm}".strip("/")
        self._run(["moveto", self._remote_spec(rel), self._remote_spec(dst_rel)])

    def copy(self, file_id: str, new_name: str, parent_id: Optional[str] = None) -> str:
        rel = _sanitize_rel_path(file_id, RCLONE_ID_PREFIX)
        dst_parent = (
            _sanitize_rel_path(parent_id, RCLONE_ID_PREFIX)
            if parent_id
            else (rel.rsplit("/", 1)[0] if "/" in rel else "")
        )
        dst_rel = f"{dst_parent}/{_sanitize_rel_path(new_name)}".strip("/")
        self._run(["copyto", self._remote_spec(rel), self._remote_spec(dst_rel)])
        return f"{RCLONE_ID_PREFIX}{dst_rel}"

    def create_shortcut(self, target_id: str, parent_id: str, shortcut_name: Optional[str] = None) -> str:
        raise DriveError("Rclone backend chưa hỗ trợ tạo shortcut đám mây trực tiếp.")

    def batch_rename(self, items: List[Tuple[str, str]]) -> List[Tuple[str, bool, str]]:
        out = []
        for fid, nm in items:
            try:
                self.rename(fid, nm)
                out.append((fid, True, ""))
            except Exception as exc:
                out.append((fid, False, str(exc)))
        return out

    def batch_move(self, items: List[Tuple[str, str]], workers: int = 4) -> List[Tuple[str, bool, str]]:
        out = []
        for fid, dst in items:
            try:
                self.move(fid, dst)
                out.append((fid, True, ""))
            except Exception as exc:
                out.append((fid, False, str(exc)))
        return out

    def batch_copy(self, items: List[Tuple[str, str, str]], workers: int = 4) -> List[Tuple[str, str, bool, str]]:
        out = []
        for fid, nm, pid in items:
            try:
                nid = self.copy(fid, nm, pid)
                out.append((fid, nid, True, ""))
            except Exception as exc:
                out.append((fid, "", False, str(exc)))
        return out


def test_cloud_backend_connection(kind: str, root: str, **kwargs: Any) -> Dict[str, Any]:
    """Kiểm tra kết nối trực tiếp tới WebDAV / S3 / R2 / MinIO / rclone và trả về số mục ở thư mục gốc."""
    k = (kind or "").strip().lower()
    try:
        if k == "webdav":
            be: Any = WebDAVBackend(root, **kwargs)
        elif k == "s3":
            be = S3Backend(root, **kwargs)
        elif k == "rclone":
            be = RcloneBackend(root, **kwargs)
        else:
            return {"ok": False, "error": f"Loại kho đám mây không hỗ trợ: `{kind}`"}
        items = be.ls(be.root_id)
        return {"ok": True, "backend": k, "root": root, "sample_count": len(items), "sample": items[:10]}
    except Exception as exc:
        return {"ok": False, "backend": k, "root": root, "error": str(exc)}
