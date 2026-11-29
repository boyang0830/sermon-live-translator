"""
Bible Scripture Reference Parser, Preload Indexer, and Verse Fetcher
for Sermon Live Translator (Solutions 1 & 2):
  - Full 66-book Chinese Union Version (和合本) + English book name normalization
  - Spoken Chinese numeral parser (e.g. "罗马书第八章二十八节", "诗篇一百一十九篇一零五节")
  - Preloaded passage parser (indexes pasted ESV/NIV/etc. verses for instant 0ms verbatim lookup)
  - Async fallback fetcher: Crossway ESV API (when ESV_API_KEY is set) -> bible-api.com (KJV/WEB)
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger("sermon-live-translator.scripture")

BIBLE_VERSIONS: list[dict[str, str]] = [
    {"id": "ESV", "label": "ESV (English Standard Version · 推荐)", "full_name": "English Standard Version"},
    {"id": "NIV", "label": "NIV (New International Version)", "full_name": "New International Version"},
    {"id": "NASB", "label": "NASB (New American Standard Bible)", "full_name": "New American Standard Bible"},
    {"id": "NKJV", "label": "NKJV (New King James Version)", "full_name": "New King James Version"},
    {"id": "KJV", "label": "KJV (King James Version · 免费全文库)", "full_name": "King James Version"},
    {"id": "WEB", "label": "WEB (World English Bible · 免费现代英文)", "full_name": "World English Bible"},
]

BIBLE_VERSION_MAP: dict[str, dict[str, str]] = {v["id"]: v for v in BIBLE_VERSIONS}

# Canonical English book name -> list of Chinese (和合本 + common spoken variants) & English aliases
_BOOK_ALIASES: list[tuple[str, list[str]]] = [
    # Old Testament (39)
    ("Genesis", ["创世记", "创世纪", "Genesis", "Gen"]),
    ("Exodus", ["出埃及记", "出埃及", "Exodus", "Exod"]),
    ("Leviticus", ["利未记", "Leviticus", "Lev"]),
    ("Numbers", ["民数记", "Numbers", "Num"]),
    ("Deuteronomy", ["申命记", "Deuteronomy", "Deut"]),
    ("Joshua", ["约书亚记", "Joshua", "Josh"]),
    ("Judges", ["士师记", "Judges", "Judg"]),
    ("Ruth", ["路得记", "Ruth"]),
    ("1 Samuel", ["撒母耳记上", "撒上", "1 Samuel", "First Samuel", "1 Sam"]),
    ("2 Samuel", ["撒母耳记下", "撒下", "2 Samuel", "Second Samuel", "2 Sam"]),
    ("1 Kings", ["列王纪上", "列王记上", "王上", "1 Kings", "First Kings", "1 Kgs"]),
    ("2 Kings", ["列王纪下", "列王记下", "王下", "2 Kings", "Second Kings", "2 Kgs"]),
    ("1 Chronicles", ["历代志上", "代上", "1 Chronicles", "First Chronicles", "1 Chr"]),
    ("2 Chronicles", ["历代志下", "代下", "2 Chronicles", "Second Chronicles", "2 Chr"]),
    ("Ezra", ["以斯拉记", "Ezra"]),
    ("Nehemiah", ["尼希米记", "Nehemiah", "Neh"]),
    ("Esther", ["以斯帖记", "Esther", "Esth"]),
    ("Job", ["约伯记", "Job"]),
    ("Psalms", ["诗篇", "Psalms", "Psalm", "Psa", "Ps"]),
    ("Proverbs", ["箴言", "Proverbs", "Prov"]),
    ("Ecclesiastes", ["传道书", "Ecclesiastes", "Eccl"]),
    ("Song of Solomon", ["雅歌", "Song of Solomon", "Song of Songs"]),
    ("Isaiah", ["以赛亚书", "以赛亚", "Isaiah", "Isa"]),
    ("Jeremiah", ["耶利米书", "耶利米", "Jeremiah", "Jer"]),
    ("Lamentations", ["耶利米哀歌", "哀歌", "Lamentations", "Lam"]),
    ("Ezekiel", ["以西结书", "以西结", "Ezekiel", "Ezek"]),
    ("Daniel", ["但以理书", "但以理", "Daniel", "Dan"]),
    ("Hosea", ["何西阿书", "Hosea", "Hos"]),
    ("Joel", ["约珥书", "Joel"]),
    ("Amos", ["阿摩司书", "Amos"]),
    ("Obadiah", ["俄巴底亚书", "Obadiah", "Obad"]),
    ("Jonah", ["约拿书", "Jonah"]),
    ("Micah", ["弥迦书", "Micah"]),
    ("Nahum", ["那鸿书", "Nahum"]),
    ("Habakkuk", ["哈巴谷书", "Habakkuk", "Hab"]),
    ("Zephaniah", ["西番雅书", "Zephaniah", "Zeph"]),
    ("Haggai", ["哈该书", "Haggai", "Hag"]),
    ("Zechariah", ["撒迦利亚书", "Zechariah", "Zech"]),
    ("Malachi", ["玛拉基书", "Malachi", "Mal"]),
    # New Testament (27)
    ("Matthew", ["马太福音", "太福音", "Matthew", "Matt"]),
    ("Mark", ["马可福音", "Mark"]),
    ("Luke", ["路加福音", "Luke"]),
    ("John", ["约翰福音", "约福音", "John"]),
    ("Acts", ["使徒行传", "徒行传", "Acts"]),
    ("Romans", ["罗马书", "Romans", "Rom"]),
    ("1 Corinthians", ["哥林多前书", "林前", "1 Corinthians", "First Corinthians", "1 Cor"]),
    ("2 Corinthians", ["哥林多后书", "林后", "2 Corinthians", "Second Corinthians", "2 Cor"]),
    ("Galatians", ["加拉太书", "Galatians", "Gal"]),
    ("Ephesians", ["以弗所书", "Ephesians", "Eph"]),
    ("Philippians", ["腓立比书", "Philippians", "Phil"]),
    ("Colossians", ["歌罗西书", "Colossians", "Col"]),
    ("1 Thessalonians", ["帖撒罗尼迦前书", "帖前", "1 Thessalonians", "First Thessalonians", "1 Thess"]),
    ("2 Thessalonians", ["帖撒罗尼迦后书", "帖后", "2 Thessalonians", "Second Thessalonians", "2 Thess"]),
    ("1 Timothy", ["提摩太前书", "提前", "1 Timothy", "First Timothy", "1 Tim"]),
    ("2 Timothy", ["提摩太后书", "提后", "2 Timothy", "Second Timothy", "2 Tim"]),
    ("Titus", ["提多书", "Titus"]),
    ("Philemon", ["腓利门书", "Philemon", "Phlm"]),
    ("Hebrews", ["希伯来书", "Hebrews", "Heb"]),
    ("James", ["雅各书", "James", "Jas"]),
    ("1 Peter", ["彼得前书", "彼前", "1 Peter", "First Peter", "1 Pet"]),
    ("2 Peter", ["彼得后书", "彼后", "2 Peter", "Second Peter", "2 Pet"]),
    ("1 John", ["约翰一书", "约一", "1 John", "First John"]),
    ("2 John", ["约翰二书", "约二", "2 John", "Second John"]),
    ("3 John", ["约翰三书", "约三", "3 John", "Third John"]),
    ("Jude", ["犹大书", "Jude"]),
    ("Revelation", ["启示录", "Revelation", "Revelations", "Rev"]),
]

_ALIAS_TO_BOOK: dict[str, str] = {}
_ZH_ALIASES: list[str] = []
_EN_ALIASES: list[str] = []

for _canonical, _aliases in _BOOK_ALIASES:
    _ALIAS_TO_BOOK[_canonical.lower()] = _canonical
    for _al in _aliases:
        _ALIAS_TO_BOOK[_al.lower()] = _canonical
        if any("\u4e00" <= ch <= "\u9fff" for ch in _al):
            _ZH_ALIASES.append(_al)
        else:
            _EN_ALIASES.append(_al)

# Longest match first so "约翰一书" matches before "约翰福音", "1 Corinthians" before "Corinthians"
_ZH_ALIASES.sort(key=len, reverse=True)
_EN_ALIASES.sort(key=len, reverse=True)

_ZH_NUM_CHARS = r"[零〇一二两三四五六七八九十百\d]+"
_ZH_BOOK_PAT = "|".join(re.escape(a) for a in _ZH_ALIASES)
_EN_BOOK_PAT = "|".join(re.escape(a) for a in _EN_ALIASES)

# Chinese spoken/written reference patterns:
#   - 罗马书第八章第一节 / 罗马书8章1到4节 / 诗篇二十三篇1-3节 / 约翰福音 3:16-17
_ZH_REF_RE = re.compile(
    rf"(?P<book>{_ZH_BOOK_PAT})\s*"
    rf"(?:"
    rf"第?(?P<ch1>{_ZH_NUM_CHARS})\s*[章篇]\s*(?:第?(?P<v1>{_ZH_NUM_CHARS})(?:\s*(?:到|至|[-–—~])\s*第?(?P<v2>{_ZH_NUM_CHARS}))?\s*节)?"
    rf"|"
    rf"(?P<ch2>\d{{1,3}})\s*[:：]\s*(?P<v3>\d{{1,3}})(?:\s*[-–—~]\s*(?P<v4>\d{{1,3}}))?"
    rf")"
)

# English spoken/written reference patterns:
#   - Romans 8:1-4 / 1 Corinthians 13:4 / John chapter 3 verse 16 / Psalm 23 verse 1 to 3
_EN_REF_RE = re.compile(
    rf"\b(?P<book>{_EN_BOOK_PAT})\.?\s*"
    rf"(?:"
    rf"(?P<ch1>\d{{1,3}})\s*:\s*(?P<v1>\d{{1,3}})(?:\s*[-–—]\s*(?P<v2>\d{{1,3}}))?"
    rf"|"
    rf"chapter\s+(?P<ch2>\d{{1,3}})(?:\s*,?\s*verses?\s+(?P<v3>\d{{1,3}})(?:\s*(?:to|through|-|–)\s*(?P<v4>\d{{1,3}}))?)?"
    rf")\b",
    re.IGNORECASE,
)

_ZH_DIGITS = {
    "零": 0, "〇": 0,
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}


def parse_zh_number(token: str | None) -> int | None:
    """Parse an Arabic or spoken Chinese integer (1..199, e.g. '二十八' -> 28, '一百一十九' -> 119)."""
    if not token:
        return None
    s = token.strip()
    if not s:
        return None
    if s.isdigit():
        val = int(s)
        return val if 1 <= val <= 199 else None

    # Handle spoken digit-by-digit like "一零五" -> 105
    if all(ch in _ZH_DIGITS for ch in s) and len(s) >= 2:
        val = int("".join(str(_ZH_DIGITS[ch]) for ch in s))
        return val if 1 <= val <= 199 else None

    total = 0
    current = 0
    for ch in s:
        if ch in _ZH_DIGITS:
            current = _ZH_DIGITS[ch]
        elif ch == "百":
            total += (current or 1) * 100
            current = 0
        elif ch == "十":
            total += (current or 1) * 10
            current = 0
        else:
            return None
    total += current
    return total if 1 <= total <= 199 else None


@dataclass(frozen=True)
class BibleReference:
    book: str
    chapter: int
    verse_start: int | None = None
    verse_end: int | None = None

    @property
    def canonical(self) -> str:
        if self.verse_start is None:
            return f"{self.book} {self.chapter}"
        if self.verse_end and self.verse_end > self.verse_start:
            # Cap range to at most 8 verses for clean live cards
            capped_end = min(self.verse_end, self.verse_start + 7)
            return f"{self.book} {self.chapter}:{self.verse_start}-{capped_end}"
        return f"{self.book} {self.chapter}:{self.verse_start}"

    @property
    def query_ref(self) -> str:
        """Concrete verse reference for live card lookup (defaults chapter-only mention to v1-3)."""
        if self.verse_start is None:
            return f"{self.book} {self.chapter}:1-3"
        return self.canonical


def extract_bible_references(text: str, require_verse: bool = False) -> list[BibleReference]:
    """Extract normalized Bible references from Chinese or English sermon text."""
    if not text:
        return []

    found: list[BibleReference] = []
    seen: set[str] = set()

    def _add(book_raw: str, ch: int | None, v1: int | None, v2: int | None) -> None:
        if not ch or ch < 1 or ch > 150:
            return
        if require_verse and v1 is None:
            return
        book = _ALIAS_TO_BOOK.get(book_raw.strip().lower())
        if not book:
            return
        if v1 is not None and (v1 < 1 or v1 > 176):
            return
        if v2 is not None and (v2 < (v1 or 1) or v2 > 176):
            v2 = None
        ref = BibleReference(book=book, chapter=ch, verse_start=v1, verse_end=v2)
        if ref.canonical not in seen:
            seen.add(ref.canonical)
            found.append(ref)

    for m in _ZH_REF_RE.finditer(text):
        if m.group("ch1"):
            ch = parse_zh_number(m.group("ch1"))
            v1 = parse_zh_number(m.group("v1"))
            v2 = parse_zh_number(m.group("v2"))
        else:
            ch = parse_zh_number(m.group("ch2"))
            v1 = parse_zh_number(m.group("v3"))
            v2 = parse_zh_number(m.group("v4"))
        _add(m.group("book"), ch, v1, v2)

    for m in _EN_REF_RE.finditer(text):
        if m.group("ch1"):
            ch = parse_zh_number(m.group("ch1"))
            v1 = parse_zh_number(m.group("v1"))
            v2 = parse_zh_number(m.group("v2"))
        else:
            ch = parse_zh_number(m.group("ch2"))
            v1 = parse_zh_number(m.group("v3"))
            v2 = parse_zh_number(m.group("v4"))
        _add(m.group("book"), ch, v1, v2)

    return found


def index_preloaded_scripture(passage_text: str) -> dict[tuple[str, int, int], str]:
    """
    Parse user-preloaded ESV/NIV/etc. scripture text into a fast (book, chapter, verse) -> text map.
    Supports common formats pasted from BibleGateway / YouVersion / our Fetch button:
      - "[Romans 8:1] There is therefore now no condemnation..."
      - "Romans 8:1 There is therefore now..."
      - Header "Romans 8:1-4" followed by numbered verses "1 There is... 2 For the law..."
    """
    verses: dict[tuple[str, int, int], str] = {}
    if not passage_text or not passage_text.strip():
        return verses

    current_book: str | None = None
    current_chapter: int | None = None

    # Line-by-line pass first (handles "[Romans 8:1] text", "Romans 8:1 text", and headers)
    explicit_line_re = re.compile(
        rf"^\s*\[?\s*(?P<book>{_EN_BOOK_PAT})\.?\s+(?P<ch>\d{{1,3}})\s*:\s*(?P<v>\d{{1,3}})\s*\]?\s*[:\-–—]?\s*(?P<body>.+)$",
        re.IGNORECASE,
    )
    en_chapter_header_re = re.compile(
        rf"^\s*(?P<book>{_EN_BOOK_PAT})\.?\s+(?P<ch>\d{{1,3}})(?:\s*[:\-–—]\s*\d{{1,3}}(?:\s*[-–—]\s*\d{{1,3}})?)?(?:\s*[\(\[]?[A-Za-z0-9\s]+[\)\]]?)?\s*$",
        re.IGNORECASE,
    )
    numbered_line_re = re.compile(r"^\s*\[?(?P<v>\d{1,3})\]?[\.\)\s]+(?P<body>.+)$")

    unmatched_chunks: list[str] = []
    for raw_line in passage_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        m_exp = explicit_line_re.match(line)
        if m_exp:
            book = _ALIAS_TO_BOOK.get(m_exp.group("book").strip().lower())
            if book:
                ch = int(m_exp.group("ch"))
                v = int(m_exp.group("v"))
                current_book, current_chapter = book, ch
                verses[(book, ch, v)] = m_exp.group("body").strip()
                continue

        # Detect header like "Romans 8", "Romans 8:1-17 (ESV)", or "罗马书 8:1-17"
        refs = extract_bible_references(line, require_verse=False)
        if refs and len(line) <= 60:
            current_book = refs[0].book
            current_chapter = refs[0].chapter
            continue

        m_hdr = en_chapter_header_re.match(line)
        if m_hdr and len(line) <= 60:
            book = _ALIAS_TO_BOOK.get(m_hdr.group("book").strip().lower())
            ch = int(m_hdr.group("ch"))
            if book and 1 <= ch <= 150:
                current_book = book
                current_chapter = ch
                continue

        if current_book and current_chapter:
            m_num = numbered_line_re.match(line)
            if m_num:
                v = int(m_num.group("v"))
                if 1 <= v <= 176:
                    verses[(current_book, current_chapter, v)] = m_num.group("body").strip()
                    continue
            unmatched_chunks.append(line)

    # Fallback: inline BibleGateway style paragraph with embedded verse numbers ("1 There is... 2 For the law...")
    if current_book and current_chapter and not verses and unmatched_chunks:
        blob = " ".join(unmatched_chunks)
        parts = re.split(r"(?:^|\s)\[?(\d{1,3})\]?\s+", blob)
        # parts = [prefix, v1, body1, v2, body2, ...]
        for i in range(1, len(parts) - 1, 2):
            v = int(parts[i])
            body = parts[i + 1].strip()
            if 1 <= v <= 176 and body:
                verses[(current_book, current_chapter, v)] = body

    return verses


class ScriptureResolver:
    """
    Resolves Bible references into authoritative English verses with 3-tier lookup:
      1. Today's preloaded passage map (0ms, 100% verbatim ESV/NIV/etc. pasted by soundbooth)
      2. In-memory LRU cache (0ms for repeated mentions during a sermon)
      3. Live async fetch: Crossway ESV API (if ESV_API_KEY set & ESV selected) -> bible-api.com (KJV/WEB)
    """

    def __init__(self) -> None:
        self.version: str = "ESV"
        self.preloaded_verses: dict[tuple[str, int, int], str] = {}
        self._cache: dict[tuple[str, str], dict[str, Any]] = {}

    def configure(self, version: str = "ESV", passage_text: str = "") -> int:
        clean_ver = (version or "ESV").strip().upper()
        self.version = clean_ver if clean_ver in BIBLE_VERSION_MAP else "ESV"
        self.preloaded_verses = index_preloaded_scripture(passage_text)
        return len(self.preloaded_verses)

    def lookup_preloaded(self, ref: BibleReference) -> dict[str, Any] | None:
        if not self.preloaded_verses:
            return None
        v_start = ref.verse_start or 1
        v_end = min(ref.verse_end or v_start, v_start + 7)
        if ref.verse_start is None:
            v_end = v_start + 2
        collected: list[str] = []
        for v in range(v_start, v_end + 1):
            txt = self.preloaded_verses.get((ref.book, ref.chapter, v))
            if txt:
                collected.append(f"[{v}] {txt}" if v_end > v_start else txt)
        if not collected:
            return None
        return {
            "reference": ref.canonical if ref.verse_start else f"{ref.book} {ref.chapter}:1-{len(collected)}",
            "version": self.version,
            "text": " ".join(collected),
            "source": "preloaded",
        }

    async def fetch_remote(self, ref_str: str, version: str | None = None) -> dict[str, Any]:
        ver = (version or self.version or "ESV").strip().upper()
        if ver not in BIBLE_VERSION_MAP:
            ver = "ESV"

        # Normalize Chinese or English reference string
        refs = extract_bible_references(ref_str, require_verse=False)
        query_ref = refs[0].query_ref if refs else ref_str.strip()
        if not query_ref:
            raise ValueError("请输入有效的圣经经文引用（例如 罗马书 8:1-4 或 Romans 8:1-4）")

        cache_key = (ver, query_ref.lower())
        if cache_key in self._cache:
            return self._cache[cache_key]

        # 1. Official Crossway ESV API when ESV_API_KEY is configured
        esv_key = os.getenv("ESV_API_KEY", "").strip()
        if ver == "ESV" and esv_key:
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(
                        "https://api.esv.org/v3/passage/text/",
                        headers={"Authorization": f"Token {esv_key}"},
                        params={
                            "q": query_ref,
                            "include-headings": "false",
                            "include-footnotes": "false",
                            "include-verse-numbers": "true",
                            "include-short-copyright": "false",
                            "include-passage-references": "false",
                        },
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        passages = data.get("passages") or []
                        text = "\n".join(p.strip() for p in passages if p.strip()).strip()
                        if text:
                            result = {
                                "reference": data.get("canonical") or query_ref,
                                "version": "ESV",
                                "text": text,
                                "source": "esv_api",
                            }
                            self._cache[cache_key] = result
                            return result
            except Exception as exc:
                logger.warning("ESV API fetch failed, falling back to public Bible API: %s", exc)

        # 2. Free public-domain fallback (bible-api.com: KJV for KJV/NKJV, WEB for modern English)
        api_trans = "kjv" if ver in ("KJV", "NKJV") else "web"
        api_label = "KJV" if api_trans == "kjv" else "WEB"
        from urllib.parse import quote

        url = f"https://bible-api.com/{quote(query_ref, safe='')}?translation={api_trans}"
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                raise RuntimeError(f"未找到经文「{query_ref}」(HTTP {resp.status_code})")
            data = resp.json()

        verses_list = data.get("verses") or []
        if verses_list:
            formatted_lines = [
                f"[{v['book_name']} {v['chapter']}:{v['verse']}] {str(v.get('text', '')).strip()}"
                for v in verses_list[:16]
            ]
            # Compact text for live card + line-formatted text for preload textarea
            card_text = " ".join(
                f"[{v['verse']}] {str(v.get('text', '')).strip()}"
                if len(verses_list) > 1
                else str(v.get("text", "")).strip()
                for v in verses_list[:8]
            )
            preload_text = "\n".join(formatted_lines)
        else:
            raw_text = (data.get("text") or "").strip()
            card_text = raw_text
            preload_text = f"[{data.get('reference') or query_ref}] {raw_text}"

        if not card_text:
            raise RuntimeError(f"经文「{query_ref}」返回为空")

        result = {
            "reference": data.get("reference") or query_ref,
            "version": api_label if ver != api_label else ver,
            "requested_version": ver,
            "text": card_text,
            "preload_text": preload_text,
            "source": "bible_api",
        }
        self._cache[cache_key] = result
        return result

    async def resolve_for_live_card(self, ref: BibleReference) -> dict[str, Any] | None:
        # 1. Instant 0ms match against today's preloaded ESV/NIV passage
        preloaded = self.lookup_preloaded(ref)
        if preloaded:
            return preloaded
        # 2. Live remote fetch (cached)
        try:
            return await self.fetch_remote(ref.query_ref, self.version)
        except Exception as exc:
            logger.debug("Live scripture lookup skipped for %s: %s", ref.canonical, exc)
            return None
