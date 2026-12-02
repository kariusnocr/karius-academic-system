"""Động cơ Ôn tập Ngắt quãng FSRS v4.5 (Spaced Repetition) gắn liền với Mạng Tri Thức Second Brain — KAS v2.7.0.

Hỗ trợ:
- Thuật toán **FSRS-4.5** thuần Python (19 trọng số chuẩn, Độ ổn định trí nhớ S, Độ khó D ∈ [1, 10],
  Xác suất ghi nhớ R(t, S), 4 mức đánh giá: 1=Quên, 2=Khó, 3=Tốt, 4=Dễ + dự báo khoảng thời gian cho cả 4 nút).
- Tự động trích xuất Flashcard ngay từ ghi chú Markdown Second Brain:
  - Cú pháp 1 dòng `Câu hỏi :: Câu trả lời` (loại trừ liên kết ngữ nghĩa `supports:: [[X]]`)
  - Cú pháp nhiều dòng `Q: ...` / `A: ...`
  - Cú pháp điền khuyết Cloze `==cụm từ cần nhớ==` và `{{c1::cụm từ}}`
- Tự động sinh thẻ ôn tập từ Highlight/Annotations của tài liệu kho.
- Thống kê độ bền trí nhớ (Retention Rate %), chuỗi ngày ôn (Streak), phân bố bộ thẻ (Decks) và xuất Anki `.tsv`.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

from karius_academic_system.core.utils import nfc, now_utc_iso
from karius_academic_system.ops.knowledge_graph import _TYPED_REL_ALIASES, parse_yaml_frontmatter
from karius_academic_system.store.sqlite_store import StorageDB, new_doc_uid

# 19 trọng số chuẩn FSRS-4.5 (Open Spaced Repetition)
FSRS_W: Tuple[float, ...] = (
    0.4072,
    1.1829,
    3.1262,
    15.4722,
    7.2102,
    0.5316,
    1.0651,
    0.0234,
    1.616,
    0.1544,
    1.0824,
    1.9813,
    0.0953,
    0.2975,
    2.2042,
    0.2407,
    2.9466,
    0.5034,
    0.6567,
)
TARGET_RETENTION = 0.90
FSRS_FACTOR = 19.0 / 81.0
FSRS_DECAY = -0.5

RATING_LABELS: Dict[int, str] = {1: "Quên", 2: "Khó", 3: "Tốt", 4: "Dễ"}

_FENCED_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
_INLINE_QA_RE = re.compile(r"^(?:[-*]\s+)?([^:\n]{4,180}?)\s*::\s*(.+?)\s*$", re.MULTILINE)
_BLOCK_QA_RE = re.compile(r"^Q:\s*(.+?)\r?\nA:\s*(.+?)(?=\r?\n\r?\n|\r?\nQ:|\Z)", re.MULTILINE | re.DOTALL)
_CLOZE_ANKI_RE = re.compile(r"\{\{c\d+::([^}|]+?)(?:::([^}]+))?\}\}")
_CLOZE_MARK_RE = re.compile(r"==([^=\n]{2,120})==")


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _parse_iso(ts: str) -> dt.datetime:
    if not ts:
        return dt.datetime.now(dt.timezone.utc)
    try:
        clean = ts.replace("Z", "+00:00")
        parsed = dt.datetime.fromisoformat(clean)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return dt.datetime.now(dt.timezone.utc)


def _fmt_iso(d: dt.datetime) -> str:
    return d.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def fsrs_retrievability(elapsed_days: float, stability: float) -> float:
    """Tính xác suất nhớ lại R(t, S) theo đường cong lãng quên lũy thừa của FSRS-4.5."""
    if stability <= 0.0:
        return 0.0
    t = max(0.0, float(elapsed_days))
    return float((1.0 + FSRS_FACTOR * t / stability) ** FSRS_DECAY)


def _next_interval(stability: float, retention: float = TARGET_RETENTION) -> float:
    raw = (stability / FSRS_FACTOR) * ((retention ** (1.0 / FSRS_DECAY)) - 1.0)
    return max(1.0, min(3650.0, round(raw, 2)))


def fsrs_schedule(card: Dict[str, Any], rating: int, *, now: Optional[dt.datetime] = None) -> Dict[str, Any]:
    """Lập lịch ôn tập FSRS-4.5 cho 1 thẻ với mức đánh giá `rating` ∈ {1=Again, 2=Hard, 3=Good, 4=Easy}."""
    r = int(rating)
    if r not in (1, 2, 3, 4):
        raise ValueError("Mức đánh giá FSRS phải thuộc {1 (Quên), 2 (Khó), 3 (Tốt), 4 (Dễ)}.")

    cur_now = now or dt.datetime.now(dt.timezone.utc)
    state = str(card.get("state") or "new")
    s = float(card.get("stability") or 0.0)
    d = float(card.get("difficulty") or 5.0)
    reps = int(card.get("reps") or 0)
    lapses = int(card.get("lapses") or 0)
    last_rev = str(card.get("last_review_at") or "")
    elapsed = max(0.0, (cur_now - _parse_iso(last_rev)).total_seconds() / 86400.0) if last_rev else 0.0

    w = FSRS_W
    if state == "new" or s <= 0.0:
        # Khởi tạo độ ổn định & độ khó ban đầu theo FSRS-4.5
        new_s = max(0.1, w[r - 1])
        new_d = _clamp(w[4] - math.exp(w[5] * (r - 1)) + 1.0, 1.0, 10.0)
        if r == 1:
            next_state = "learning"
            interval = 0.01  # ~15 phút
            lapses += 1
        elif r == 2:
            next_state = "learning"
            interval = 0.5
        elif r == 3:
            next_state = "review"
            interval = max(1.0, round(new_s, 1))
        else:
            next_state = "review"
            interval = max(3.0, _next_interval(new_s))
    else:
        ret = fsrs_retrievability(elapsed, s)
        # Cập nhật độ khó D (mean reversion về D0(4))
        d0_easy = _clamp(w[4] - math.exp(w[5] * 3.0) + 1.0, 1.0, 10.0)
        delta_d = -w[6] * (r - 3.0)
        next_d_raw = d + delta_d * ((10.0 - d) / 9.0)
        new_d = _clamp(w[7] * d0_easy + (1.0 - w[7]) * next_d_raw, 1.0, 10.0)

        if r == 1:
            # Quên (Lapse): giảm ổn định nhưng giữ nền trí nhớ cũ
            new_s = max(
                0.1,
                w[11] * (new_d ** (-w[12])) * (((s + 1.0) ** w[13]) - 1.0) * math.exp(w[14] * (1.0 - ret)),
            )
            next_state = "relearning"
            interval = 0.01
            lapses += 1
        else:
            hard_penalty = w[15] if r == 2 else 1.0
            easy_bonus = w[16] if r == 4 else 1.0
            inc = math.exp(w[8]) * (11.0 - new_d) * (s ** (-w[9])) * (math.exp(w[10] * (1.0 - ret)) - 1.0) * hard_penalty * easy_bonus
            new_s = max(0.1, s * (1.0 + inc))
            next_state = "review"
            interval = _next_interval(new_s)
            if r == 2:
                interval = max(1.0, round(interval * 0.8, 1))
            elif r == 4:
                interval = max(2.0, round(interval * 1.25, 1))

    due_dt = cur_now + dt.timedelta(days=interval)
    return {
        "stability": round(new_s, 4),
        "difficulty": round(new_d, 4),
        "elapsed_days": round(elapsed, 3),
        "scheduled_days": round(interval, 2),
        "reps": reps + 1,
        "lapses": lapses,
        "state": next_state,
        "due_at": _fmt_iso(due_dt),
        "last_review_at": _fmt_iso(cur_now),
    }


def preview_intervals(card: Dict[str, Any], *, now: Optional[dt.datetime] = None) -> Dict[int, str]:
    """Dự báo nhãn thời gian ôn lại cho cả 4 nút đánh giá FSRS (1..4)."""
    out: Dict[int, str] = {}
    for r in (1, 2, 3, 4):
        sched = fsrs_schedule(card, r, now=now)
        days = float(sched["scheduled_days"])
        if days < 0.04:
            out[r] = "15 phút"
        elif days < 1.0:
            out[r] = f"{max(1, round(days * 24))} giờ"
        elif days < 30.0:
            out[r] = f"{round(days, 1):g} ngày"
        else:
            out[r] = f"{round(days / 30.0, 1):g} tháng"
    return out


def _deterministic_card_id(source_kind: str, source_id: str, front_md: str) -> str:
    h = hashlib.sha1(f"{source_kind}|{source_id}|{front_md.strip().lower()}".encode("utf-8")).hexdigest()[:16]
    return f"fc_{h}"


def extract_cards_from_markdown(title: str, body_md: str) -> List[Dict[str, str]]:
    """Trích xuất tự động Flashcard (`Q :: A`, `Q:/A:`, `{{c1::cloze}}`, `==cloze==`) từ ghi chú Second Brain."""
    _, clean = parse_yaml_frontmatter(body_md or "")
    no_code = _FENCED_RE.sub("", clean)
    cards: List[Dict[str, str]] = []
    seen: set[str] = set()

    def _add(ctype: str, front: str, back: str) -> None:
        f = nfc(front).strip()
        b = nfc(back).strip()
        if len(f) < 3 or not b:
            return
        key = f"{ctype}|{f.lower()}"
        if key in seen:
            return
        seen.add(key)
        cards.append({"card_type": ctype, "front_md": f[:600], "back_md": b[:1000]})

    # 1. Cú pháp `Q: ...` / `A: ...`
    for m in _BLOCK_QA_RE.finditer(no_code):
        _add("qa", m.group(1), m.group(2))

    # 2. Cú pháp 1 dòng `Câu hỏi :: Câu trả lời` (bỏ qua quan hệ đồ thị `supports:: [[X]]` và cloze `{{c1::...}}`)
    for m in _INLINE_QA_RE.finditer(no_code):
        if _CLOZE_ANKI_RE.search(m.group(0)):
            continue
        lhs = m.group(1).strip()
        rhs = m.group(2).strip()
        lhs_key = lhs.lower().replace("-", "_")
        if lhs_key in _TYPED_REL_ALIASES or (rhs.startswith("[[") and len(lhs.split()) <= 2):
            continue
        _add("qa", lhs, rhs)

    # 3. Cú pháp điền khuyết Cloze theo từng dòng (`{{c1::đáp án}}` hoặc `==cụm từ==`)
    for raw_line in no_code.splitlines():
        line = raw_line.strip().lstrip("-* ").strip()
        if len(line) < 8:
            continue
        if _CLOZE_ANKI_RE.search(line):
            answers = [m.group(1).strip() for m in _CLOZE_ANKI_RE.finditer(line)]
            masked = _CLOZE_ANKI_RE.sub(lambda m: f"[... {m.group(2)}]" if m.group(2) else "[...]", line)
            _add("cloze", f"({title}) {masked}", " · ".join(answers))
        elif _CLOZE_MARK_RE.search(line):
            answers = [m.group(1).strip() for m in _CLOZE_MARK_RE.finditer(line)]
            masked = _CLOZE_MARK_RE.sub("[...]", line)
            _add("cloze", f"({title}) {masked}", " · ".join(answers))

    return cards


class SpacedRepetitionEngine:
    """Động cơ Ôn tập Ngắt quãng FSRS v4.5 tích hợp hoàn toàn trong `kas.db` (Schema v7)."""

    def __init__(self, db: Optional[StorageDB] = None) -> None:
        self._own = db is None
        self.db = db or StorageDB()

    def close(self) -> None:
        if self._own:
            self.db.close()

    def __enter__(self) -> "SpacedRepetitionEngine":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def _hydrate(self, row: Any, *, with_previews: bool = False) -> Dict[str, Any]:
        d = dict(row)
        try:
            d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        except Exception:
            d["tags"] = []
        d["suspended"] = bool(d.get("suspended", 0))
        if with_previews:
            d["interval_previews"] = {str(k): v for k, v in preview_intervals(d).items()}
        return d

    def upsert_card(
        self,
        front_md: str,
        back_md: str,
        *,
        deck: str = "Mặc định",
        card_type: str = "qa",
        source_kind: str = "manual",
        source_id: str = "",
        tags: Optional[Sequence[str]] = None,
        card_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        f = nfc(front_md or "").strip()
        b = nfc(back_md or "").strip()
        if not f or not b:
            raise ValueError("Mặt trước (`front_md`) và mặt sau (`back_md`) không được để trống.")
        cid = str(card_id or "").strip() or f"fc_{new_doc_uid()[:14]}"
        ct = "cloze" if str(card_type).lower() == "cloze" else "qa"
        now = now_utc_iso()
        tags_json = json.dumps([nfc(str(t)).strip() for t in (tags or []) if str(t).strip()], ensure_ascii=False)

        with self.db._lock:
            old = self.db._conn.execute("SELECT card_id FROM flashcards WHERE card_id = ?", (cid,)).fetchone()
            if old:
                # Bảo toàn hoàn toàn lịch sử học FSRS khi cập nhật nội dung thẻ!
                self.db._conn.execute(
                    "UPDATE flashcards SET deck = ?, card_type = ?, front_md = ?, back_md = ?, tags_json = ?, updated_at = ? "
                    "WHERE card_id = ?",
                    (nfc(deck or "Mặc định").strip(), ct, f, b, tags_json, now, cid),
                )
            else:
                self.db._conn.execute(
                    "INSERT INTO flashcards("
                    "card_id, source_kind, source_id, deck, card_type, front_md, back_md, tags_json, "
                    "stability, difficulty, elapsed_days, scheduled_days, reps, lapses, state, due_at, last_review_at, suspended, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0.0, 5.0, 0.0, 0.0, 0, 0, 'new', ?, '', 0, ?, ?)",
                    (cid, source_kind, source_id, nfc(deck or "Mặc định").strip(), ct, f, b, tags_json, now, now, now),
                )
            self.db._conn.commit()
            row = self.db._conn.execute("SELECT * FROM flashcards WHERE card_id = ?", (cid,)).fetchone()
        return self._hydrate(row, with_previews=True)

    def delete_card(self, card_id: str) -> bool:
        with self.db._lock:
            cur = self.db._conn.execute("DELETE FROM flashcards WHERE card_id = ?", (card_id,))
            self.db._conn.commit()
        return cur.rowcount > 0

    def list_cards(self, *, deck: str = "", source_id: str = "", state: str = "", limit: int = 200) -> List[Dict[str, Any]]:
        with self.db._lock:
            sql = "SELECT * FROM flashcards WHERE 1=1"
            params: List[Any] = []
            if deck.strip():
                sql += " AND deck = ?"
                params.append(deck.strip())
            if source_id.strip():
                sql += " AND source_id = ?"
                params.append(source_id.strip())
            if state.strip():
                sql += " AND state = ?"
                params.append(state.strip().lower())
            sql += " ORDER BY due_at ASC, updated_at DESC LIMIT ?"
            params.append(max(1, min(1000, int(limit))))
            rows = self.db._conn.execute(sql, params).fetchall()
        return [self._hydrate(r) for r in rows]

    def get_due_cards(self, *, deck: str = "", limit: int = 25) -> List[Dict[str, Any]]:
        now = now_utc_iso()
        with self.db._lock:
            sql = "SELECT * FROM flashcards WHERE suspended = 0 AND (due_at = '' OR due_at <= ?)"
            params: List[Any] = [now]
            if deck.strip():
                sql += " AND deck = ?"
                params.append(deck.strip())
            sql += " ORDER BY CASE state WHEN 'relearning' THEN 0 WHEN 'learning' THEN 1 WHEN 'review' THEN 2 ELSE 3 END, due_at ASC LIMIT ?"
            params.append(max(1, min(200, int(limit))))
            rows = self.db._conn.execute(sql, params).fetchall()
        return [self._hydrate(r, with_previews=True) for r in rows]

    def review_card(self, card_id: str, rating: int) -> Dict[str, Any]:
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM flashcards WHERE card_id = ?", (card_id,)).fetchone()
        if not row:
            raise KeyError(f"Không tìm thấy thẻ ôn tập `{card_id}`.")
        card = self._hydrate(row)
        prev_state = str(card["state"])
        sched = fsrs_schedule(card, int(rating))
        now = now_utc_iso()
        with self.db._lock:
            self.db._conn.execute(
                "UPDATE flashcards SET stability = ?, difficulty = ?, elapsed_days = ?, scheduled_days = ?, "
                "reps = ?, lapses = ?, state = ?, due_at = ?, last_review_at = ?, updated_at = ? WHERE card_id = ?",
                (
                    sched["stability"],
                    sched["difficulty"],
                    sched["elapsed_days"],
                    sched["scheduled_days"],
                    sched["reps"],
                    sched["lapses"],
                    sched["state"],
                    sched["due_at"],
                    sched["last_review_at"],
                    now,
                    card_id,
                ),
            )
            self.db._conn.execute(
                "INSERT INTO flashcard_reviews(card_id, rating, prev_state, next_state, scheduled_days, reviewed_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (card_id, int(rating), prev_state, sched["state"], sched["scheduled_days"], now),
            )
            self.db._conn.commit()
            updated = self.db._conn.execute("SELECT * FROM flashcards WHERE card_id = ?", (card_id,)).fetchone()
        return {
            "ok": True,
            "rating": int(rating),
            "rating_label": RATING_LABELS.get(int(rating), str(rating)),
            "card": self._hydrate(updated, with_previews=True),
        }

    def sync_cards_from_vault(self, *, include_annotations: bool = True) -> Dict[str, Any]:
        """Tự động trích xuất và đồng bộ toàn bộ Flashcards từ Ghi chú Second Brain & Highlight tài liệu."""
        synced_notes = 0
        synced_anns = 0
        with self.db._lock:
            notes = self.db._conn.execute("SELECT note_id, title, body_md, tags_json FROM notes").fetchall()
            anns = (
                self.db._conn.execute(
                    "SELECT a.ann_id, a.doc_uid, a.locator, a.quote_text, a.note_md, COALESCE(i.name, a.doc_uid) AS doc_name "
                    "FROM annotations a LEFT JOIN documents d ON d.doc_uid = a.doc_uid LEFT JOIN items i ON i.id = d.item_id"
                ).fetchall()
                if include_annotations
                else []
            )

        for nr in notes:
            nid = str(nr["note_id"])
            title = str(nr["title"])
            tags = json.loads(nr["tags_json"] or "[]")
            deck = tags[0].split("/")[0] if tags else "Second Brain"
            extracted = extract_cards_from_markdown(title, str(nr["body_md"] or ""))
            for ec in extracted:
                cid = _deterministic_card_id("note", nid, ec["front_md"])
                self.upsert_card(
                    ec["front_md"],
                    ec["back_md"],
                    deck=deck,
                    card_type=ec["card_type"],
                    source_kind="note",
                    source_id=nid,
                    tags=tags,
                    card_id=cid,
                )
                synced_notes += 1

        for ar in anns:
            qtxt = str(ar["quote_text"] or "").strip()
            ntxt = str(ar["note_md"] or "").strip()
            if len(qtxt) < 12 or len(ntxt) < 4:
                continue
            aid = str(ar["ann_id"])
            front = f"[{ar['doc_name']} · {ar['locator'] or 'highlight'}]\nGiải thích / Ý nghĩa trích đoạn:\n\"{qtxt[:260]}\""
            cid = _deterministic_card_id("annotation", aid, front)
            self.upsert_card(
                front,
                ntxt,
                deck="Highlights",
                card_type="qa",
                source_kind="annotation",
                source_id=aid,
                tags=["highlight"],
                card_id=cid,
            )
            synced_anns += 1

        return {
            "ok": True,
            "synced_from_notes": synced_notes,
            "synced_from_annotations": synced_anns,
            "total_synced": synced_notes + synced_anns,
            "stats": self.study_stats(),
        }

    def study_stats(self) -> Dict[str, Any]:
        now = now_utc_iso()
        today_prefix = now[:10]
        with self.db._lock:
            rows = self.db._conn.execute("SELECT state, deck, due_at, suspended, stability FROM flashcards").fetchall()
            revs = self.db._conn.execute("SELECT rating, reviewed_at FROM flashcard_reviews ORDER BY reviewed_at DESC LIMIT 500").fetchall()

        total = len(rows)
        due_now = sum(1 for r in rows if not r["suspended"] and (not r["due_at"] or str(r["due_at"]) <= now))
        by_state = Counter(str(r["state"]) for r in rows)
        by_deck = Counter(str(r["deck"]) for r in rows)
        mastered = sum(1 for r in rows if float(r["stability"] or 0.0) >= 21.0)

        reviewed_today = sum(1 for rv in revs if str(rv["reviewed_at"]).startswith(today_prefix))
        good_revs = sum(1 for rv in revs if int(rv["rating"]) >= 2)
        retention_rate = round(100.0 * good_revs / len(revs), 1) if revs else 100.0

        # Tính chuỗi ngày ôn tập liên tiếp (Streak)
        rev_days = sorted({str(rv["reviewed_at"])[:10] for rv in revs if rv["reviewed_at"]}, reverse=True)
        streak = 0
        cur_day = dt.date.today()
        for day_str in rev_days:
            try:
                d = dt.date.fromisoformat(day_str)
            except ValueError:
                continue
            if d == cur_day or (streak == 0 and d == cur_day - dt.timedelta(days=1)):
                streak += 1
                cur_day = d - dt.timedelta(days=1)
            elif d < cur_day:
                break

        return {
            "ok": True,
            "total_cards": total,
            "due_now": due_now,
            "mastered": mastered,
            "reviewed_today": reviewed_today,
            "total_reviews": len(revs),
            "retention_rate": retention_rate,
            "streak_days": streak,
            "by_state": dict(by_state),
            "decks": [{"deck": k, "count": v} for k, v in by_deck.most_common()],
        }

    def export_anki_tsv(self, deck: str = "") -> str:
        """Xuất bộ thẻ ôn tập sang định dạng TSV chuẩn nhập trực tiếp vào Anki."""
        cards = self.list_cards(deck=deck, limit=1000)
        lines = []
        for c in cards:
            f = c["front_md"].replace("\t", " ").replace("\n", "<br>")
            b = c["back_md"].replace("\t", " ").replace("\n", "<br>")
            tgs = " ".join(c.get("tags") or [])
            lines.append(f"{f}\t{b}\t{tgs}")
        return "\n".join(lines) + ("\n" if lines else "")
