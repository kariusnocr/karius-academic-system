"""Semantic HTML/MHTML/RSS/Atom Parser with MathML/KaTeX/MathJax -> `FormulaData` Extraction (`web/parser.py`, L3)."""

from __future__ import annotations

import json
import re
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from karius_academic_system.foundation.token_utils import estimate_tokens, truncate_to_token_budget
from karius_academic_system.studio.core import formulas as _formulas
from karius_academic_system.studio.core.ir import (
    BlockType,
    CanonicalDocument,
    DocBlock,
    DocumentMetadata,
    FormulaData,
    MediaAsset,
    TableData,
)
from karius_academic_system.studio.ingestors.web.fetch import (
    DEFAULT_MAX_WEB_BYTES,
    _decode_web_bytes,
    _extract_html_from_mhtml,
    fetch_web_url,
    is_web_url,
)

_NOISE_ID_CLASS_RE = re.compile(r"(?:^|[\s_-])(cookie|consent|banner|sidebar|breadcrumb|share-buttons|social-share|newsletter|popup|modal|advert|adsense)(?:$|[\s_-])", re.IGNORECASE)
_DISPLAY_MATH_RE = re.compile(r"\$\$(.+?)\$\$|\\\[(.+?)\\\]", re.DOTALL)
_INLINE_MATH_RE = re.compile(r"\\\((.+?)\\\)|(?<!\\)(?<!\$)\$(?!\$)(?!\s)((?:\\\$|[^$\n])+?)(?<!\s)(?<!\\)\$(?!\$)(?!\d)", re.DOTALL)
_CODE_LANG_RE = re.compile(r"(?:^|\s)(?:language|lang)-([A-Za-z0-9_+#.-]+)", re.IGNORECASE)
_HIDDEN_STYLE_RE = re.compile(r"(?:display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0+)?(?:\s*;|\s*$|\s)|font-size\s*:\s*0(?:px|pt|em|rem|%)?(?:\s*;|\s*$|\s))", re.IGNORECASE)
_VOID_HTML_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})


def _is_hidden_dom_element(amap: Dict[str, str]) -> bool:
    """Detect hidden DOM nodes commonly abused for Indirect Prompt Injection."""
    if amap.get("aria-hidden", "").strip().lower() == "true" or ("hidden" in amap and amap.get("hidden", "").strip().lower() != "false"):
        return True
    return bool((style := amap.get("style", "")) and _HIDDEN_STYLE_RE.search(style))


def _build_formula_block(expr: str, raw: str = "") -> DocBlock:
    clean = unicodedata.normalize("NFC", (expr or "").strip())
    return DocBlock(
        block_type=BlockType.EQUATION, text=clean,
        formula_data=FormulaData(
            raw=raw or f"$${clean}$$", latex=clean, mathml=_formulas.latex_to_mathml(clean),
            unicode_pretty=_formulas.latex_to_unicode_pretty(clean), domain=_formulas.detect_formula_domain(clean),
            si_units=_formulas.extract_si_units(clean), qa_status=_formulas.validate_formula(clean).status,
        ),
    )


@dataclass
class WebExtractionResult:
    """Structured extraction output for HTML, MHTML, or RSS/Atom sources."""

    source: str
    kind: str = "web_html"
    title: str = ""
    canonical_url: str = ""
    description: str = ""
    author: str = ""
    published_at: str = ""
    language: str = ""
    opengraph: Dict[str, str] = field(default_factory=dict)
    twitter_card: Dict[str, str] = field(default_factory=dict)
    json_ld: List[Dict[str, Any]] = field(default_factory=list)
    links: List[Dict[str, str]] = field(default_factory=list)
    images: List[Dict[str, str]] = field(default_factory=list)
    media_embeds: List[Dict[str, str]] = field(default_factory=list)
    feed_entries: List[Dict[str, str]] = field(default_factory=list)
    code_blocks: List[Dict[str, str]] = field(default_factory=list)
    equations: List[str] = field(default_factory=list)
    word_count: int = 0
    plain_text: str = ""
    hidden_nodes_stripped: int = 0
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class _RichWebHTMLParser(HTMLParser):
    """Semantic HTML parser preserving articles, tables, code, MathML/KaTeX/MathJax formulas, media & metadata."""

    _SKIP_ALWAYS = frozenset({"script", "style", "noscript", "template", "svg"})
    _SKIP_CHROME = frozenset({"nav", "footer", "aside", "form"})

    def __init__(self, *, base_url: str = "", strip_chrome: bool = True) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url, self.strip_chrome = base_url, strip_chrome
        self.title = self.canonical_url = self.description = self.author = self.published_at = self.language = ""
        self.opengraph: Dict[str, str] = {}
        self.twitter_card: Dict[str, str] = {}
        self.json_ld: List[Dict[str, Any]] = []
        self.links: List[Dict[str, str]] = []
        self.images: List[Dict[str, str]] = []
        self.media_embeds: List[Dict[str, str]] = []
        self.code_blocks: List[Dict[str, str]] = []
        self.equations: List[str] = []
        self.blocks: List[DocBlock] = []
        self.hidden_nodes_stripped = 0
        self._skip_stack: List[str] = []
        self._title_buf: List[str] = []
        self._json_ld_buf: List[str] = []
        self._mathjax_buf: List[str] = []
        self._block_buf: List[str] = []
        self._cur_link_buf: List[str] = []
        self._table_caption_buf: List[str] = []
        self._cur_row: List[str] = []
        self._cell_buf: List[str] = []
        self._math_annotation_buf: List[str] = []
        self._math_text_buf: List[str] = []
        self._standalone_annot_buf: List[str] = []
        self._table_rows: List[List[str]] = []
        self._in_title = self._in_json_ld = self._in_mathjax_script = self._mathjax_is_block = False
        self._cur_block_tag: Optional[str] = None
        self._cur_code_lang = self._cur_link_href = self._table_caption = self._math_alttext = ""
        self._in_link = self._in_table = self._table_has_header = self._in_table_caption = self._in_cell = False
        self._tbl_cnt = self._img_cnt = self._math_depth = self._katex_display_nesting = 0
        self._math_is_block = self._math_in_annotation = self._standalone_annot = False
        self._seen_links: Set[str] = set()
        self._seen_imgs: Set[str] = set()
        self._seen_media: Set[str] = set()

    def _abs(self, raw_url: str) -> str:
        u = (raw_url or "").strip()
        if not u or u.startswith(("javascript:", "mailto:", "tel:", "#")):
            return ""
        return urllib.parse.urljoin(self.base_url, u) if self.base_url else u

    def _handle_meta_tag(self, amap: Dict[str, str]) -> None:
        name, prop, content = amap.get("name", "").lower().strip(), amap.get("property", "").lower().strip(), amap.get("content", "").strip()
        if not content:
            return
        if prop.startswith("og:"):
            self.opengraph[prop] = content
            for key, attr in (("og:title", "title"), ("og:description", "description"), ("og:url", "canonical_url")):
                if prop == key and not getattr(self, attr):
                    setattr(self, attr, content)
        if name.startswith("twitter:") or prop.startswith("twitter:"):
            self.twitter_card[name or prop] = content
        if name == "description" and not self.description:
            self.description = content
        elif name in {"author", "article:author"} and not self.author:
            self.author = content
        elif (name in {"pubdate", "publish-date", "date"} or prop in {"article:published_time", "og:updated_time"}) and not self.published_at:
            self.published_at = content

    def _handle_start_special_script(self, amap: Dict[str, str]) -> bool:
        stype = amap.get("type", "").lower().strip()
        if stype == "application/ld+json":
            self._in_json_ld, self._json_ld_buf = True, []
            self._skip_stack.append("script")
            return True
        if stype.startswith("math/tex"):
            self._in_mathjax_script, self._mathjax_buf = True, []
            self._mathjax_is_block = "mode=display" in stype
            if self._mathjax_is_block:
                self._flush_block()
            self._skip_stack.append("script")
            return True
        return False

    def _handle_start_media_or_table(self, t: str, amap: Dict[str, str]) -> bool:
        if t in {"video", "audio", "source", "iframe"}:
            src = self._abs(amap.get("src", "") or amap.get("data-src", ""))
            if src and src not in self._seen_media:
                self._seen_media.add(src)
                self.media_embeds.append({"tag": t, "src": src, "type": amap.get("type", "").strip(), "title": amap.get("title", "").strip(), "poster": self._abs(amap.get("poster", ""))})
            return True
        if t == "img":
            src = self._abs(amap.get("src", "") or amap.get("data-src", "") or amap.get("data-original", ""))
            alt = amap.get("alt", "").strip()
            if src and src not in self._seen_imgs:
                self._seen_imgs.add(src)
                self.images.append({"src": src, "alt": alt, "title": amap.get("title", "").strip()})
                self._img_cnt += 1
                self.blocks.append(DocBlock(BlockType.MEDIA, media_asset=MediaAsset(f"web_img_{self._img_cnt}", "figure", image_path=src, caption=alt, alt_text=alt)))
            return True
        if t == "a":
            if href := self._abs(amap.get("href", "")):
                self._in_link, self._cur_link_href, self._cur_link_buf = True, href, []
            return True
        if t == "table":
            self._flush_block()
            self._in_table, self._table_rows, self._table_caption, self._table_has_header = True, [], "", False
            return True
        if self._in_table:
            if t == "caption":
                self._in_table_caption, self._table_caption_buf = True, []
            elif t == "tr":
                self._cur_row = []
            elif t in {"td", "th"}:
                if t == "th" and not self._table_rows:
                    self._table_has_header = True
                self._in_cell, self._cell_buf = True, []
            return True
        return False

    def _handle_start_math_tag(self, t: str, amap: Dict[str, str]) -> bool:
        cls_tokens = amap.get("class", "").lower().split()
        if t in {"span", "div"} and (self._katex_display_nesting > 0 or "katex-display" in cls_tokens):
            self._katex_display_nesting += 1
        if raw_tex := amap.get("data-tex", "").strip():
            is_blk = amap.get("display", "").lower().strip() in {"true", "block"} or self._katex_display_nesting > 0 or self._cur_block_tag is None
            if is_blk:
                self._flush_block()
            self._finish_math_expr(raw_tex, is_blk)
            if t not in _VOID_HTML_TAGS:
                self._skip_stack.append(t)
            return True
        if t == "math":
            if self._math_depth == 0:
                self._math_is_block = (amap.get("display", "").lower().strip() == "block") or (self._katex_display_nesting > 0) or (self._cur_block_tag is None)
                if self._math_is_block:
                    self._flush_block()
                self._math_alttext, self._math_in_annotation, self._math_annotation_buf, self._math_text_buf = amap.get("alttext", "").strip(), False, [], []
            self._math_depth += 1
            return True
        if self._math_depth > 0:
            if t == "annotation" and any(tok in amap.get("encoding", "").lower() for tok in ("tex", "latex")):
                self._math_in_annotation, self._math_annotation_buf = True, []
            return True
        if t == "annotation" and any(tok in amap.get("encoding", "").lower() for tok in ("tex", "latex")):
            self._standalone_annot, self._standalone_annot_buf = True, []
            return True
        return False

    def _handle_start_body_tag(self, t: str, amap: Dict[str, str]) -> None:
        if self._handle_start_math_tag(t, amap):
            return
        if t == "code" and self._cur_block_tag == "pre":
            if (m_lang := _CODE_LANG_RE.search(amap.get("class", ""))) and not self._cur_code_lang:
                self._cur_code_lang = m_lang.group(1).lower()
            return
        if self._handle_start_media_or_table(t, amap):
            return
        if t in {"h1", "h2", "h3", "h4", "p", "li", "blockquote", "pre", "figcaption"}:
            self._flush_block()
            self._cur_block_tag = t
            m_lang = _CODE_LANG_RE.search(amap.get("class", "")) if t == "pre" else None
            self._cur_code_lang = m_lang.group(1).lower() if m_lang else ""

    def handle_starttag(self, tag: str, attrs: Sequence[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if self._skip_stack:
            if t == self._skip_stack[-1] and t not in _VOID_HTML_TAGS:
                self._skip_stack.append(t)
            return
        amap = {k.lower(): (v or "") for k, v in attrs}
        if t == "html" and amap.get("lang") and not self.language:
            self.language = amap["lang"].strip()
        if t == "title":
            self._in_title, self._title_buf = True, []
            return
        if t == "link":
            if "canonical" in amap.get("rel", "").lower() and (href := self._abs(amap.get("href", ""))) and not self.canonical_url:
                self.canonical_url = href
            return
        if t == "meta":
            self._handle_meta_tag(amap)
            return
        if _is_hidden_dom_element(amap):
            self.hidden_nodes_stripped += 1
            if t not in _VOID_HTML_TAGS:
                self._skip_stack.append(t)
            return
        if t == "script" and self._handle_start_special_script(amap):
            return
        if t in self._SKIP_ALWAYS or (self.strip_chrome and t in self._SKIP_CHROME) or (
            self.strip_chrome and t in {"div", "section"} and _NOISE_ID_CLASS_RE.search(f"{amap.get('id', '')} {amap.get('class', '')}")
        ):
            self._skip_stack.append(t)
            return
        self._handle_start_body_tag(t, amap)

    def _finish_math_expr(self, expr: str, is_block: bool) -> None:
        clean = unicodedata.normalize("NFC", (expr or "").strip())
        if not clean:
            return
        if clean not in self.equations:
            self.equations.append(clean)
        if is_block:
            self.blocks.append(_build_formula_block(clean))
        elif self._cur_block_tag:
            self._block_buf.append(f" \\({clean}\\) ")
        elif self._in_table and self._in_cell:
            self._cell_buf.append(f" \\({clean}\\) ")

    def _handle_end_table(self, t: str) -> None:
        if t == "caption" and self._in_table_caption:
            self._table_caption, self._table_caption_buf, self._in_table_caption = " ".join("".join(self._table_caption_buf).split()).strip(), [], False
        elif t in {"td", "th"} and self._in_cell:
            self._cur_row.append(" ".join("".join(self._cell_buf).split()))
            self._cell_buf, self._in_cell = [], False
        elif t == "tr":
            if any(c.strip() for c in self._cur_row):
                self._table_rows.append(list(self._cur_row))
            self._cur_row = []
        elif t == "table":
            self._in_table = False
            if self._table_rows:
                self._tbl_cnt += 1
                self.blocks.append(DocBlock(BlockType.TABLE, table_data=TableData(f"web_tbl_{self._tbl_cnt}", list(self._table_rows), caption=self._table_caption, has_header=self._table_has_header or len(self._table_rows) > 1)))
            self._table_rows, self._table_caption, self._table_has_header = [], "", False

    def _handle_end_script(self) -> None:
        if self._in_json_ld:
            self._in_json_ld = False
            try:
                parsed_ld = json.loads("".join(self._json_ld_buf).strip())
                self.json_ld.extend(parsed_ld if isinstance(parsed_ld, list) else ([parsed_ld] if isinstance(parsed_ld, dict) else []))
            except Exception:
                pass
        elif self._in_mathjax_script:
            self._in_mathjax_script = False
            self._finish_math_expr("".join(self._mathjax_buf).strip(), self._mathjax_is_block)
        if self._skip_stack and self._skip_stack[-1] == "script":
            self._skip_stack.pop()

    def _handle_end_math(self, t: str) -> None:
        if t == "annotation" and self._math_in_annotation:
            self._math_in_annotation = False
        elif t == "math":
            self._math_depth -= 1
            if self._math_depth == 0:
                expr = "".join(self._math_annotation_buf).strip() or self._math_alttext or " ".join("".join(self._math_text_buf).split()).strip()
                self._finish_math_expr(expr, self._math_is_block)
                self._math_alttext, self._math_annotation_buf, self._math_text_buf = "", [], []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title" and self._in_title:
            self._in_title = False
            if cand := " ".join("".join(self._title_buf).split()).strip():
                self.title = unicodedata.normalize("NFC", cand)
            return
        if t == "script" and (self._in_json_ld or self._in_mathjax_script):
            self._handle_end_script()
            return
        if self._skip_stack:
            if t == self._skip_stack[-1]:
                self._skip_stack.pop()
            return
        if t == "annotation" and self._standalone_annot:
            self._standalone_annot = False
            is_blk = self._katex_display_nesting > 0 or self._cur_block_tag is None
            if is_blk:
                self._flush_block()
            self._finish_math_expr("".join(self._standalone_annot_buf).strip(), is_blk)
            self._standalone_annot_buf = []
            return
        if t in {"span", "div"} and self._katex_display_nesting > 0:
            self._katex_display_nesting -= 1
        if self._math_depth > 0:
            self._handle_end_math(t)
            return
        if t == "a" and self._in_link:
            self._in_link = False
            if self._cur_link_href and self._cur_link_href not in self._seen_links:
                self._seen_links.add(self._cur_link_href)
                self.links.append({"href": self._cur_link_href, "text": " ".join("".join(self._cur_link_buf).split()).strip()[:240]})
            self._cur_link_href, self._cur_link_buf = "", []
            return
        if self._in_table:
            self._handle_end_table(t)
            return
        if t == self._cur_block_tag:
            self._flush_block()

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_buf.append(data)
        elif self._in_json_ld:
            self._json_ld_buf.append(data)
        elif self._in_mathjax_script:
            self._mathjax_buf.append(data)
        elif self._standalone_annot:
            self._standalone_annot_buf.append(data)
        elif self._skip_stack:
            return
        elif self._math_depth > 0:
            if self._math_in_annotation:
                self._math_annotation_buf.append(data)
            elif tok := data.strip():
                self._math_text_buf.append(tok + " ")
        else:
            self._handle_body_data(data)

    def _handle_body_data(self, data: str) -> None:
        if self._in_link:
            self._cur_link_buf.append(data)
        if self._in_table:
            if self._in_table_caption:
                self._table_caption_buf.append(data)
            elif self._in_cell:
                self._cell_buf.append(data)
        elif self._cur_block_tag:
            self._block_buf.append(data)
        elif "$$" in data or r"\[" in data:
            for m in _DISPLAY_MATH_RE.finditer(data):
                if expr := (m.group(1) or m.group(2) or "").strip():
                    self._finish_math_expr(expr, True)

    def _flush_block(self) -> None:
        if not self._cur_block_tag:
            return
        raw, tag, lang = "".join(self._block_buf), self._cur_block_tag, self._cur_code_lang
        self._cur_block_tag, self._cur_code_lang = None, ""
        self._block_buf.clear()
        if tag == "pre":
            code_txt = raw.strip("\r\n")
            if code_txt.strip():
                self.code_blocks.append({"language": lang, "code": code_txt})
                self.blocks.append(DocBlock(BlockType.CODE, text=code_txt, language=lang))
            return
        txt = unicodedata.normalize("NFC", " ".join(raw.split()))
        if not txt:
            return
        for m_in in _INLINE_MATH_RE.finditer(txt):
            eq_in = unicodedata.normalize("NFC", (m_in.group(1) or m_in.group(2) or "").strip())
            if eq_in and eq_in not in self.equations:
                self.equations.append(eq_in)
        btype = {"h1": BlockType.HEADING_1, "h2": BlockType.HEADING_2, "h3": BlockType.HEADING_3, "h4": BlockType.HEADING_4, "li": BlockType.LIST_ITEM, "blockquote": BlockType.BLOCKQUOTE, "figcaption": BlockType.CENTER_NOTE}.get(tag, BlockType.PARAGRAPH)
        if btype == BlockType.PARAGRAPH and _DISPLAY_MATH_RE.search(txt):
            pos = 0
            for m in _DISPLAY_MATH_RE.finditer(txt):
                if before := txt[pos : m.start()].strip():
                    self.blocks.append(DocBlock(BlockType.PARAGRAPH, text=before))
                if expr := unicodedata.normalize("NFC", (m.group(1) or m.group(2) or "").strip()):
                    if expr not in self.equations:
                        self.equations.append(expr)
                    self.blocks.append(_build_formula_block(expr, raw=m.group(0)))
                pos = m.end()
            if tail := txt[pos:].strip():
                self.blocks.append(DocBlock(BlockType.PARAGRAPH, text=tail))
            return
        self.blocks.append(DocBlock(btype, text=txt))


def _strip_html_tags(raw_html: str) -> str:
    p = _RichWebHTMLParser(strip_chrome=False)
    p.feed(raw_html or "")
    p._flush_block()
    text = "\n".join(b.plain_text() for b in p.blocks if b.plain_text()).strip()
    return text or " ".join(re.sub(r"<[^>]+>", " ", raw_html or "").split())


def _parse_rss_or_atom(xml_text: str, *, base_url: str = "") -> Tuple[CanonicalDocument, WebExtractionResult]:
    root = ET.fromstring(xml_text.strip().encode("utf-8", errors="replace"))
    tag_local = root.tag.rsplit("}", 1)[-1].lower()
    blocks: List[DocBlock] = []
    entries: List[Dict[str, str]] = []
    links: List[Dict[str, str]] = []
    if tag_local == "rss" or root.find("channel") is not None:
        kind = "rss_feed"
        ch = root.find("channel") if root.find("channel") is not None else root
        assert ch is not None
        feed_title, feed_desc = (ch.findtext("title") or "").strip(), (ch.findtext("description") or "").strip()
        raw_items = [((it.findtext("title") or "").strip(), (it.findtext("link") or "").strip(), (it.findtext("pubDate") or "").strip(), _strip_html_tags(it.findtext("description") or "")) for it in ch.findall("item")]
    else:
        kind = "atom_feed"
        m_ns = re.match(r"^\{([^}]+)\}", root.tag)
        ns = f"{{{m_ns.group(1)}}}" if m_ns else ""
        feed_title, feed_desc = (root.findtext(f"{ns}title") or "").strip(), (root.findtext(f"{ns}subtitle") or "").strip()
        raw_items = []
        for e in root.findall(f"{ns}entry"):
            link_el = e.find(f"{ns}link")
            href_val = str(link_el.attrib.get("href") or "").strip() if link_el is not None else ""
            raw_items.append(((e.findtext(f"{ns}title") or "").strip(), href_val, (e.findtext(f"{ns}updated") or e.findtext(f"{ns}published") or "").strip(), _strip_html_tags(e.findtext(f"{ns}content") or e.findtext(f"{ns}summary") or "")))
    if feed_desc:
        blocks.append(DocBlock(BlockType.CALLOUT, callout_kind="note", text=feed_desc))
    for it_title, it_link, it_pub, it_body in raw_items:
        entries.append({"title": it_title, "link": it_link, "published": it_pub, "summary": it_body})
        if it_link:
            links.append({"href": it_link, "text": it_title})
        blocks.extend(
            b for b in (
                DocBlock(BlockType.HEADING_2, text=it_title) if it_title else None,
                DocBlock(BlockType.CENTER_NOTE, text=f"{it_pub} · {it_link}".strip(" ·")) if (it_pub or it_link) else None,
                DocBlock(BlockType.PARAGRAPH, text=it_body) if it_body else None,
            ) if b is not None
        )
    plain = "\n\n".join(b.plain_text() for b in blocks if b.plain_text()).strip()
    res = WebExtractionResult(base_url or kind, kind, feed_title or "Nguồn cấp tin Web", base_url, feed_desc, links=links, feed_entries=entries, word_count=len(plain.split()), plain_text=plain)
    doc = CanonicalDocument(metadata=DocumentMetadata(title=res.title, source_path=base_url, source_type=kind, pipeline_used="ingestors:web_ingestor", extra={"canonical_url": base_url, "feed_entry_count": len(entries)}), blocks=blocks)
    return doc, res


def extract_web_content(raw_content: str, *, base_url: str = "", content_type: str = "", strip_chrome: bool = True) -> Tuple[CanonicalDocument, WebExtractionResult]:
    """Extract structured `CanonicalDocument` & `WebExtractionResult` from HTML, MHTML, or RSS/Atom."""
    body, ct_low, eff_base, kind = str(raw_content or ""), (content_type or "").lower(), base_url, "web_html"
    head_snip = body[:600].lstrip().lower()
    if "multipart/related" in head_snip or ("mime-version:" in head_snip and "content-location:" in head_snip):
        body, mhtml_base = _extract_html_from_mhtml(body)
        eff_base, kind = eff_base or mhtml_base, "web_mhtml"
    if any(tok in ct_low for tok in ("application/rss+xml", "application/atom+xml")) or head_snip.startswith("<rss") or "<rss " in head_snip or "<feed " in head_snip or (head_snip.startswith("<?xml") and ("<rss" in head_snip or "<feed" in head_snip)):
        try:
            return _parse_rss_or_atom(body, base_url=eff_base)
        except ET.ParseError:
            pass
    parser = _RichWebHTMLParser(base_url=eff_base, strip_chrome=strip_chrome)
    parser.feed(body)
    parser._flush_block()
    blocks = list(parser.blocks)
    if not any(b.plain_text().strip() for b in blocks) and strip_chrome:
        fb = _RichWebHTMLParser(base_url=eff_base, strip_chrome=False)
        fb.feed(body)
        fb._flush_block()
        blocks = list(fb.blocks)
        for attr in ("links", "images", "media_embeds", "code_blocks", "equations"):
            if not getattr(parser, attr):
                setattr(parser, attr, getattr(fb, attr))
    for obj in parser.json_ld:
        if not parser.author and obj.get("author"):
            auth = obj["author"]
            parser.author = str(auth["name"]) if isinstance(auth, dict) and auth.get("name") else (auth if isinstance(auth, str) else "")
        if not parser.published_at and obj.get("datePublished"):
            parser.published_at = str(obj["datePublished"])
    plain = unicodedata.normalize("NFC", "\n\n".join(b.plain_text() for b in blocks if b.plain_text()).strip())
    res = WebExtractionResult(
        eff_base or kind, kind, parser.title or (urllib.parse.urlparse(eff_base).netloc if eff_base else "Trang Web"),
        parser.canonical_url or eff_base, parser.description, parser.author, parser.published_at, parser.language,
        parser.opengraph, parser.twitter_card, parser.json_ld, parser.links, parser.images, parser.media_embeds,
        [], parser.code_blocks, parser.equations, len(plain.split()), plain, parser.hidden_nodes_stripped,
    )
    doc = CanonicalDocument(
        metadata=DocumentMetadata(
            title=res.title, authors=[res.author] if res.author else [], language=res.language or "vi",
            source_path=eff_base, source_type=kind, pipeline_used="ingestors:web_ingestor",
            extra={"canonical_url": res.canonical_url, "published_at": res.published_at, "opengraph": res.opengraph, "link_count": len(res.links), "image_count": len(res.images), "media_embed_count": len(res.media_embeds), "code_block_count": len(res.code_blocks), "equation_count": len(res.equations), "hidden_nodes_stripped": res.hidden_nodes_stripped},
        ),
        blocks=([DocBlock(BlockType.CALLOUT, callout_kind="note", text=res.description)] if res.description else []) + blocks,
    )
    return doc, res


def _render_block_markdown(block: DocBlock) -> str:
    txt = block.plain_text().strip()
    if block.block_type in BlockType.HEADING_TYPES:
        return f"{'#' * int(block.block_type.split('_')[-1])} {txt}" if txt else ""
    if block.block_type == BlockType.CODE:
        return f"```{block.language}\n{block.text}\n```" if block.text.strip() else ""
    if block.block_type == BlockType.EQUATION:
        expr = (block.formula_data.latex if block.formula_data else block.text).strip()
        return f"$$\n{expr}\n$$" if expr else ""
    if block.block_type == BlockType.TABLE and block.table_data and block.table_data.rows:
        rows = block.table_data.rows
        return "\n".join(["| " + " | ".join(rows[0]) + " |", "| " + " | ".join("---" for _ in rows[0]) + " |", *("| " + " | ".join(r) + " |" for r in rows[1:])])
    if block.block_type == BlockType.LIST_ITEM:
        return f"- {txt}" if txt else ""
    return f"> {txt}" if (block.block_type in {BlockType.BLOCKQUOTE, BlockType.CALLOUT} and txt) else txt


def _split_doc_sections(doc: CanonicalDocument) -> List[Dict[str, Any]]:
    hlvls = {BlockType.HEADING_1: 1, BlockType.HEADING_2: 2, BlockType.HEADING_3: 3, BlockType.HEADING_4: 4}
    sections: List[Dict[str, Any]] = []
    cur_b: List[DocBlock] = []
    cur_h, cur_lvl, cur_s = doc.metadata.title or "Overview", 1, 0

    def _flush(end_i: int) -> None:
        if not cur_b and sections:
            return
        md = "\n\n".join(m for b in cur_b if (m := _render_block_markdown(b))).strip()
        prev = next((b.plain_text().strip() for b in cur_b if b.block_type not in hlvls and b.plain_text().strip()), cur_h)
        sections.append({"section_id": f"sec_{len(sections) + 1}", "level": cur_lvl, "heading": cur_h, "block_start": cur_s, "block_end": end_i, "token_count": estimate_tokens(md), "preview": truncate_to_token_budget(prev, 30, suffix="..."), "markdown": md})

    for idx, blk in enumerate(doc.blocks):
        if blk.block_type in hlvls and blk.plain_text().strip():
            if cur_b:
                _flush(idx)
            cur_h, cur_lvl, cur_s, cur_b = blk.plain_text().strip(), hlvls[blk.block_type], idx, [blk]
        else:
            cur_b.append(blk)
    if cur_b or not sections:
        _flush(len(doc.blocks))
    return sections


def build_web_outline(doc: CanonicalDocument, res: WebExtractionResult, *, fetched_via: str = "static_w0") -> Dict[str, Any]:
    """Build a compact token-efficient outline (sections, numbered links & counts) for W0/W1/W2 browsing."""
    sections = [{k: v for k, v in s.items() if k != "markdown"} for s in _split_doc_sections(doc)]
    links = [{"link_id": f"lnk_{i}", "text": str(lk.get("text") or "").strip()[:120], "href": str(lk.get("href") or "").strip()} for i, lk in enumerate(res.links[:50], start=1) if lk.get("href")]
    return {
        "title": res.title or doc.metadata.title, "canonical_url": res.canonical_url or res.source,
        "description": res.description, "language": res.language or doc.metadata.language, "fetched_via": fetched_via,
        "word_count": res.word_count, "estimated_tokens": estimate_tokens(res.plain_text or doc.plain_text()),
        "hidden_nodes_stripped": res.hidden_nodes_stripped, "sections": sections, "links": links,
        "equation_count": len(res.equations), "table_count": sum(1 for b in doc.blocks if b.block_type == BlockType.TABLE),
        "code_block_count": len(res.code_blocks), "image_count": len(res.images),
    }


def extract_focused_markdown(doc: CanonicalDocument, *, focus_query: str = "", max_tokens: int = 2000) -> str:
    """Extract Markdown focused on `focus_query` (or ordered full page) capped to `max_tokens`."""
    budget, sections = max(80, int(max_tokens)), _split_doc_sections(doc)
    terms = [t for t in re.findall(r"[\wÀ-ỹ]+", str(focus_query or "").lower()) if len(t) >= 2]
    if terms:
        scored = sorted(((sum(f"{s['heading']} {s['markdown']}".lower().count(t) for t in terms), -i, s) for i, s in enumerate(sections)), key=lambda x: (x[0], x[1]), reverse=True)
        ordered = [s for hits, _, s in scored if hits > 0] or sections
    else:
        ordered = sections
    out_parts, used = [], 0
    for sec in ordered:
        if not (md := str(sec.get("markdown") or "").strip()):
            continue
        cost = estimate_tokens(md)
        if used + cost <= budget:
            out_parts.append(md)
            used += cost
        else:
            if (rem := budget - used) >= 32:
                out_parts.append(truncate_to_token_budget(md, rem, suffix="\n[... truncated]"))
            break
    return "\n\n".join(out_parts).strip()


def ingest_web_to_canonical(
    source_or_url: str | Path, *, title: str = "", strip_chrome: bool = True, timeout_sec: int = 25,
    max_bytes: int = DEFAULT_MAX_WEB_BYTES, allow_private_hosts: bool = False,
    transport: Optional[Callable[[str, Dict[str, str], int], Tuple[int, str, Dict[str, str], bytes]]] = None,
) -> Tuple[CanonicalDocument, WebExtractionResult]:
    """Ingest an HTTP/HTTPS URL or local `.html`/`.mhtml`/`.rss`/`.atom` file into `CanonicalDocument`."""
    raw_str = str(source_or_url).strip()
    if is_web_url(raw_str):
        fetched = fetch_web_url(raw_str, timeout_sec=timeout_sec, max_bytes=max_bytes, allow_private_hosts=allow_private_hosts, transport=transport)
        doc, res = extract_web_content(fetched.text, base_url=fetched.final_url, content_type=fetched.content_type, strip_chrome=strip_chrome)
    else:
        p = Path(raw_str).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Không tìm thấy tệp web cục bộ: `{p}`")
        text, _ = _decode_web_bytes(p.read_bytes())
        doc, res = extract_web_content(text, base_url=p.as_uri(), content_type="", strip_chrome=strip_chrome)
        doc.metadata.source_path, res.source = str(p), str(p)
    if title:
        doc.metadata.title = res.title = title
    return doc, res
