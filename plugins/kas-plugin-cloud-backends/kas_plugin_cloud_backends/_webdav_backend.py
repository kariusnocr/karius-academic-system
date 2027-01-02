"""WebDAV / Nextcloud / OwnCloud Backend (RFC 4918, 100% pure Python stdlib)."""

from __future__ import annotations

import base64
import contextlib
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
    WEBDAV_ID_PREFIX,
    _find_child_local,
    _guess_mime,
    _http_date_to_iso,
    _iter_local,
    _matches_search_filter,
    _sanitize_rel_path,
)


def _extract_dav_prop_fields(prop: Optional[ET.Element]) -> Tuple[bool, int, str, str, str, str]:
    if prop is None:
        return False, 0, "", "", "", ""
    rt = _find_child_local(prop, "resourcetype")
    is_dir = rt is not None and _find_child_local(rt, "collection") is not None
    cl = _find_child_local(prop, "getcontentlength")
    size = int((cl.text or "0").strip()) if (cl is not None and (cl.text or "").strip().isdigit()) else 0
    lm = _find_child_local(prop, "getlastmodified")
    mtime = _http_date_to_iso(lm.text) if (lm is not None and lm.text) else ""
    et = _find_child_local(prop, "getetag")
    etag = et.text.strip().strip('"') if (et is not None and et.text) else ""
    ct = _find_child_local(prop, "getcontenttype")
    ctype = ct.text.strip() if (ct is not None and ct.text) else ""
    dn = _find_child_local(prop, "displayname")
    disp = dn.text.strip() if (dn is not None and dn.text) else ""
    return is_dir, size, mtime, etag, ctype, disp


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
        if raw.startswith(("webdavs://", "davs://")):
            raw = "https://" + raw.split("://", 1)[1]
        elif raw.startswith(("webdav://", "dav://")):
            raw = "http://" + raw.split("://", 1)[1]
        if not raw.startswith(("http://", "https://")):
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
            token = base64.b64encode(f"{self.username}:{self.password}".encode()).decode("ascii")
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
        rel = path[len(base) :].strip("/") if base and path.startswith(base) else path.strip("/")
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

    def _parse_propfind_response(self, resp: ET.Element) -> Optional[Dict[str, Any]]:
        href_el = _find_child_local(resp, "href")
        if href_el is None or not (href_el.text or "").strip():
            return None
        item_rel = self._rel_from_href(href_el.text or "")
        propstat = _find_child_local(resp, "propstat")
        prop = _find_child_local(propstat, "prop") if propstat is not None else None
        is_dir, size, mtime, etag, ctype, disp = _extract_dav_prop_fields(prop)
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
        return rec

    def _propfind(self, rel: str, depth: str = "1") -> List[dict]:
        clean = _sanitize_rel_path(rel, WEBDAV_ID_PREFIX)
        url = self._url_for_rel(clean, is_dir=False)
        body = (
            b'<?xml version="1.0" encoding="utf-8"?>'
            b'<d:propfind xmlns:d="DAV:"><d:prop>'
            b"<d:displayname/><d:getcontentlength/><d:getlastmodified/>"
            b"<d:getcontenttype/><d:getetag/><d:resourcetype/>"
            b"</d:prop></d:propfind>"
        )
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

        return [rec for resp in _iter_local(root_el, "response") if (rec := self._parse_propfind_response(resp)) is not None]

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
            with contextlib.suppress(Exception):
                out[fid] = self.info(fid)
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
                    item,
                    name_exact=name_exact,
                    name_contains=name_contains,
                    file_type=file_type,
                    modified_after=modified_after,
                    modified_before=modified_before,
                ):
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
        rel = f"{parent_rel}/{_sanitize_rel_path(name)}".strip("/")
        self._request("MKCOL", self._url_for_rel(rel, is_dir=True))
        return f"{WEBDAV_ID_PREFIX}{rel}"

    def ensure_folder(self, name: str, parent_id: str) -> str:
        existing = self.find_child(parent_id, name, folder_only=True)
        return str(existing["id"]) if existing else self.mkdir(name, parent_id)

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
        self._request("MOVE", self._url_for_rel(clean), headers={"Destination": self._url_for_rel(dst_rel), "Overwrite": "T"})

    def move(self, file_id: str, new_parent_id: str) -> None:
        clean = _sanitize_rel_path(file_id, WEBDAV_ID_PREFIX)
        name = clean.rsplit("/", 1)[-1]
        dst_rel = f"{_sanitize_rel_path(new_parent_id, WEBDAV_ID_PREFIX)}/{name}".strip("/")
        self._request("MOVE", self._url_for_rel(clean), headers={"Destination": self._url_for_rel(dst_rel), "Overwrite": "T"})

    def copy(self, file_id: str, new_name: str, parent_id: Optional[str] = None) -> str:
        clean = _sanitize_rel_path(file_id, WEBDAV_ID_PREFIX)
        dst_parent = _sanitize_rel_path(parent_id, WEBDAV_ID_PREFIX) if parent_id else (clean.rsplit("/", 1)[0] if "/" in clean else "")
        dst_rel = f"{dst_parent}/{_sanitize_rel_path(new_name)}".strip("/")
        self._request("COPY", self._url_for_rel(clean), headers={"Destination": self._url_for_rel(dst_rel), "Overwrite": "T"})
        return f"{WEBDAV_ID_PREFIX}{dst_rel}"

    def create_shortcut(self, target_id: str, parent_id: str, shortcut_name: Optional[str] = None) -> str:
        name = shortcut_name or f"{_sanitize_rel_path(target_id, WEBDAV_ID_PREFIX).rsplit('/', 1)[-1]}.kaslink"
        rel = f"{_sanitize_rel_path(parent_id, WEBDAV_ID_PREFIX)}/{name}".strip("/")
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


__all__ = ["WebDAVBackend"]
