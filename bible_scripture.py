"""
Bible Scripture Reference Parser, Preload Indexer, and Verse Fetcher
for Sermon Live Translator (Solutions 1 & 2):
  - Full 66-book Chinese Union Version (和合本) + English book name normalization
  - Spoken Chinese numeral parser (e.g. "罗马书第八章二十八节", "诗篇一百一十九篇一零五节")
  - Preloaded passage parser (indexes pasted ESV/NIV/etc. verses for instant 0ms verbatim lookup)
  - Async fetcher priority:
      1. Crossway ESV API (when ESV_API_KEY is set & ESV selected)
      2. API.Bible official REST API (when API_BIBLE_KEY is set & translation is enabled on app, e.g. NIV/NLT/NASB/NKJV/BSB)
      3. Free zero-key fallback: bible-api.com (BSB / KJV / WEB)
"""

from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger("sermon-live-translator.scripture")

BIBLE_VERSIONS: list[dict[str, str]] = [
    {"id": "NIV", "label": "NIV · New International Version（北美华人教会最常用）", "full_name": "New International Version"},
    {"id": "ESV", "label": "ESV · English Standard Version（严谨直译推荐）", "full_name": "English Standard Version"},
    {"id": "KJV", "label": "KJV · King James Version（古典公版 / 免 Key 直拉）", "full_name": "King James Version"},
    {"id": "WEB", "label": "WEB · World English Bible（现代公版 / 免 Key 直拉）", "full_name": "World English Bible"},
]

BIBLE_VERSION_MAP: dict[str, dict[str, str]] = {v["id"]: v for v in BIBLE_VERSIONS}

# Canonical English book name -> USFM 3-letter book code (for API.Bible / standard Bible APIs)
BOOK_TO_USFM: dict[str, str] = {
    # Old Testament (39)
    "Genesis": "GEN",
    "Exodus": "EXO",
    "Leviticus": "LEV",
    "Numbers": "NUM",
    "Deuteronomy": "DEU",
    "Joshua": "JOS",
    "Judges": "JDG",
    "Ruth": "RUT",
    "1 Samuel": "1SA",
    "2 Samuel": "2SA",
    "1 Kings": "1KI",
    "2 Kings": "2KI",
    "1 Chronicles": "1CH",
    "2 Chronicles": "2CH",
    "Ezra": "EZR",
    "Nehemiah": "NEH",
    "Esther": "EST",
    "Job": "JOB",
    "Psalms": "PSA",
    "Proverbs": "PRO",
    "Ecclesiastes": "ECC",
    "Song of Solomon": "SNG",
    "Isaiah": "ISA",
    "Jeremiah": "JER",
    "Lamentations": "LAM",
    "Ezekiel": "EZK",
    "Daniel": "DAN",
    "Hosea": "HOS",
    "Joel": "JOL",
    "Amos": "AMO",
    "Obadiah": "OBA",
    "Jonah": "JON",
    "Micah": "MIC",
    "Nahum": "NAM",
    "Habakkuk": "HAB",
    "Zephaniah": "ZEP",
    "Haggai": "HAG",
    "Zechariah": "ZEC",
    "Malachi": "MAL",
    # New Testament (27)
    "Matthew": "MAT",
    "Mark": "MRK",
    "Luke": "LUK",
    "John": "JHN",
    "Acts": "ACT",
    "Romans": "ROM",
    "1 Corinthians": "1CO",
    "2 Corinthians": "2CO",
    "Galatians": "GAL",
    "Ephesians": "EPH",
    "Philippians": "PHP",
    "Colossians": "COL",
    "1 Thessalonians": "1TH",
    "2 Thessalonians": "2TH",
    "1 Timothy": "1TI",
    "2 Timothy": "2TI",
    "Titus": "TIT",
    "Philemon": "PHM",
    "Hebrews": "HEB",
    "James": "JAS",
    "1 Peter": "1PE",
    "2 Peter": "2PE",
    "1 John": "1JN",
    "2 John": "2JN",
    "3 John": "3JN",
    "Jude": "JUD",
    "Revelation": "REV",
}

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

# Canonical Protestant book number (1..66) for Chinese Union Version Simplified (getbible.net/v2/cus)
BOOK_TO_NUMBER: dict[str, int] = {
    _canonical: _idx for _idx, (_canonical, _) in enumerate(_BOOK_ALIASES, start=1)
}
# Canonical English book name -> standard Chinese Union Version (和合本简体) book name
BOOK_TO_ZH: dict[str, str] = {
    _canonical: _aliases[0] for _canonical, _aliases in _BOOK_ALIASES
}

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
#   - 罗马书第八章第一节 / 罗马书8章1到4节 / 罗马书第八章，第一节到第二节
#   - 罗马书 第八章。 第一节、第二节、第三节 / 创世纪 一章一到二节 / 约翰福音 3:16-17
_ZH_REF_RE = re.compile(
    rf"(?P<book>{_ZH_BOOK_PAT})[，,。.、\s]*"
    rf"(?:"
    rf"第?(?P<ch1>{_ZH_NUM_CHARS})\s*[章篇][，,。.、\s]*"
    rf"(?:第?(?P<v1>{_ZH_NUM_CHARS})\s*节?"
    rf"(?:(?:[，,、\s]*(?:到|至|[-–—~]|和|、)\s*第?(?P<v2>{_ZH_NUM_CHARS})\s*节?)+)?)?"
    rf"|"
    rf"(?P<ch2>\d{{1,3}})\s*[:：]\s*(?P<v3>\d{{1,3}})(?:\s*[-–—~]\s*(?P<v4>\d{{1,3}}))?"
    rf")"
)

_EN_NUM_WORDS: dict[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}

_EN_NUM_TOKEN_PAT = (
    r"(?:\d{1,3}|"
    r"(?:one\s+hundred(?:\s+and)?\s+)?"
    r"(?:(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:[-\s]+(?:one|two|three|four|five|six|seven|eight|nine))?"
    r"|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen"
    r"|one|two|three|four|five|six|seven|eight|nine))"
)

# English spoken/written reference patterns:
#   - Romans 8:1-4 / 1 Corinthians 13:4
#   - John chapter 3 verse 16 / John chapter three, verse sixteen
#   - Romans. chapter eight. verses one, two, three / Romans 8, verse 1 / Psalm 23 verses 1 to 3
_EN_REF_RE = re.compile(
    rf"\b(?P<book>{_EN_BOOK_PAT})[.,\s]+"
    rf"(?:"
    rf"(?P<ch1>\d{{1,3}})\s*:\s*(?P<v1>\d{{1,3}})(?:\s*[-–—]\s*(?P<v2>\d{{1,3}}))?"
    rf"|"
    rf"(?:chapter\s+)?(?P<ch2>{_EN_NUM_TOKEN_PAT})[.,\s]+verses?\s+(?P<v3>{_EN_NUM_TOKEN_PAT})"
    rf"(?:(?:\s*(?:to|through|thru|and|-|–|,)\s*(?P<v4>{_EN_NUM_TOKEN_PAT}))+)?"
    rf"|"
    rf"chapter\s+(?P<ch3>{_EN_NUM_TOKEN_PAT})"
    rf")\b",
    re.IGNORECASE,
)


def parse_en_number(token: str | None) -> int | None:
    """Parse an Arabic integer or spoken English number word (1..199, e.g. 'twenty-three' -> 23)."""
    if not token:
        return None
    s = token.strip().lower()
    if not s:
        return None
    if s.isdigit():
        val = int(s)
        return val if 1 <= val <= 199 else None
    words = [w for w in re.split(r"[\s-]+", s) if w and w != "and"]
    if not words:
        return None
    total = 0
    for w in words:
        if w == "hundred":
            total = (total or 1) * 100
        elif w in _EN_NUM_WORDS:
            total += _EN_NUM_WORDS[w]
        else:
            return None
    return total if 1 <= total <= 199 else None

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
    def zh_canonical(self) -> str:
        zh_book = BOOK_TO_ZH.get(self.book, self.book)
        if self.verse_start is None:
            return f"{zh_book} {self.chapter}章"
        if self.verse_end and self.verse_end > self.verse_start:
            capped_end = min(self.verse_end, self.verse_start + 7)
            return f"{zh_book} {self.chapter}:{self.verse_start}-{capped_end}"
        return f"{zh_book} {self.chapter}:{self.verse_start}"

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

    matches_with_pos: list[tuple[int, str, int | None, int | None, int | None]] = []

    for m in _ZH_REF_RE.finditer(text):
        if m.group("ch1"):
            ch = parse_zh_number(m.group("ch1"))
            v1 = parse_zh_number(m.group("v1"))
            v2 = parse_zh_number(m.group("v2"))
        else:
            ch = parse_zh_number(m.group("ch2"))
            v1 = parse_zh_number(m.group("v3"))
            v2 = parse_zh_number(m.group("v4"))
        matches_with_pos.append((m.start(), m.group("book"), ch, v1, v2))

    for m in _EN_REF_RE.finditer(text):
        if m.group("ch1"):
            ch = parse_en_number(m.group("ch1"))
            v1 = parse_en_number(m.group("v1"))
            v2 = parse_en_number(m.group("v2"))
        elif m.group("ch2"):
            ch = parse_en_number(m.group("ch2"))
            v1 = parse_en_number(m.group("v3"))
            v2 = parse_en_number(m.group("v4"))
        else:
            ch = parse_en_number(m.group("ch3"))
            v1 = None
            v2 = None
        matches_with_pos.append((m.start(), m.group("book"), ch, v1, v2))

    # Preserve original left-to-right order across mixed Chinese + English references
    matches_with_pos.sort(key=lambda item: item[0])
    for _, book_raw, ch, v1, v2 in matches_with_pos:
        _add(book_raw, ch, v1, v2)

    return found


def parse_batch_references(text: str, max_refs: int = 12) -> list[BibleReference]:
    """
    Parse one or multiple Bible references from user input separated by commas, semicolons,
    newlines, or spaces — e.g. '罗马书 8:1-2，约翰福音 3:16；Psalm 23:1-3' or 'Romans 8; John 3:16'.
    Preserves input order and deduplicates overlapping identical references.
    """
    if not text or not text.strip():
        return []

    chapter_only_re = re.compile(
        rf"^\s*(?P<book>{_EN_BOOK_PAT})\.?\s+(?P<ch>\d{{1,3}})\s*$",
        re.IGNORECASE,
    )
    segments = [seg.strip() for seg in re.split(r"[;；,，、\n|/]+", text) if seg.strip()]
    collected: list[BibleReference] = []
    seen: set[str] = set()

    for seg in segments:
        refs = extract_bible_references(seg, require_verse=False)
        if not refs:
            m_ch = chapter_only_re.match(seg)
            if m_ch:
                book = _ALIAS_TO_BOOK.get(m_ch.group("book").strip().lower())
                ch = int(m_ch.group("ch"))
                if book and 1 <= ch <= 150:
                    refs = [BibleReference(book=book, chapter=ch)]
        for ref in refs:
            key = ref.query_ref.lower()
            if key not in seen:
                seen.add(key)
                collected.append(ref)
                if len(collected) >= max_refs:
                    return collected

    return collected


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

    # Line-by-line pass first (handles "[Romans 8:1] text", "[约翰福音 3:16] text", and headers)
    explicit_line_re = re.compile(
        rf"^\s*\[?\s*(?P<book>{_EN_BOOK_PAT}|{_ZH_BOOK_PAT})\.?\s*(?P<ch>\d{{1,3}})\s*[:：]\s*(?P<v>\d{{1,3}})\s*\]?\s*[:：\-–—]?\s*(?P<body>.+)$",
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


def to_usfm_passage_id(ref: BibleReference) -> str | None:
    """Convert a normalized BibleReference into an API.Bible USFM passage ID (e.g. ROM.8.1-ROM.8.4)."""
    usfm = BOOK_TO_USFM.get(ref.book)
    if not usfm:
        return None
    v1 = ref.verse_start or 1
    if ref.verse_start is None:
        v2 = 3
    elif ref.verse_end and ref.verse_end > v1:
        v2 = min(ref.verse_end, v1 + 15)
    else:
        v2 = v1
    if v2 > v1:
        return f"{usfm}.{ref.chapter}.{v1}-{usfm}.{ref.chapter}.{v2}"
    return f"{usfm}.{ref.chapter}.{v1}"


def _format_numbered_passage(raw_text: str, ref: BibleReference | None, fallback_ref: str) -> tuple[str, str]:
    """
    Clean plain-text passage containing `[1] ... [2] ...` verse markers (from API.Bible or ESV API)
    into `(card_text, preload_text)` where `preload_text` has one `[Book ch:v] text` line per verse.
    """
    cleaned = re.sub(r"[¶\u00b6]", "", raw_text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return "", ""

    parts = re.split(r"\[(\d{1,3})\]\s*", cleaned)
    verses_found: list[tuple[int, str]] = []
    if len(parts) >= 3:
        for i in range(1, len(parts) - 1, 2):
            v_num = int(parts[i])
            body = parts[i + 1].strip()
            if body:
                verses_found.append((v_num, body))

    if verses_found and ref is not None:
        card_parts = [
            f"[{v}] {body}" if len(verses_found) > 1 else body
            for v, body in verses_found[:8]
        ]
        preload_lines = [
            f"[{ref.book} {ref.chapter}:{v}] {body}"
            for v, body in verses_found[:16]
        ]
        return " ".join(card_parts), "\n".join(preload_lines)

    # Single verse without bracketed number
    card_text = cleaned
    ref_label = ref.canonical if ref else fallback_ref
    preload_text = f"[{ref_label}] {cleaned}"
    return card_text, preload_text


def _classify_api_bible_version(entry: dict[str, Any]) -> tuple[str, int] | None:
    """
    Map an API.Bible `/v1/bibles` catalog record to `(canonical_version_id, priority_score)`.
    Higher priority wins when multiple editions exist for the same translation.
    """
    abbr_local = str(entry.get("abbreviationLocal") or "").strip().upper()
    abbr = str(entry.get("abbreviation") or "").strip().upper()
    name = str(entry.get("name") or "").strip().lower()
    bible_id = str(entry.get("id") or "").strip()

    # Exact / primary checks first
    if abbr_local == "NIV" or abbr in ("NIV", "NIV11", "NIV84") or "new international version" in name:
        score = 100 if ("2011" in name or abbr == "NIV11") else 90
        return ("NIV", score)
    if abbr_local == "NLT" or abbr in ("NLT", "ENGNLT") or "new living translation" in name:
        return ("NLT", 100)
    if abbr_local == "ESV" or abbr in ("ESV", "ENGESV") or "english standard version" in name:
        return ("ESV", 100)
    if abbr_local.startswith("NASB") or abbr.startswith("NASB") or "new american standard" in name:
        score = 100 if "2020" in name or "1995" in name else 90
        return ("NASB", score)
    if abbr_local == "NKJV" or abbr in ("NKJV", "ENGNKJV") or "new king james" in name:
        return ("NKJV", 100)
    if abbr_local == "BSB" or abbr == "BSB" or "berean standard bible" in name:
        score = 100 if bible_id == "bba9f40183526463-01" else 90
        return ("BSB", score)
    if abbr_local == "KJV" or abbr == "ENGKJV":
        score = 100 if bible_id.endswith("-01") else 90
        return ("KJV", score)
    if abbr_local in ("WEB", "WEBUS") or abbr in ("WEB", "ENGWEBUS"):
        score = 100 if bible_id.endswith("-01") else 85
        return ("WEB", score)
    return None


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in (text or ""))


class ScriptureResolver:
    """
    Resolves Bible references into authoritative verses with multi-tier lookup:
      - In zh-en mode: English authoritative verse (Preloaded -> ESV API -> API.Bible NIV -> bible-api KJV/WEB)
      - In en-zh mode: Simplified Chinese Union Version (Preloaded 和合本 -> free Public Domain 和合本简体)
    """

    def __init__(self) -> None:
        self.version: str = "ESV"
        self.direction: str = "zh-en"
        self.preloaded_verses: dict[tuple[str, int, int], str] = {}
        self._cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._cuv_chapters: dict[tuple[str, int], dict[int, str]] = {}
        self._api_bible_catalog: dict[str, str] = {}
        self._api_bible_catalog_key: str = ""
        self._api_bible_catalog_ts: float = 0.0

    def configure(
        self,
        version: str = "ESV",
        passage_text: str = "",
        direction: str = "zh-en",
    ) -> int:
        clean_ver = (version or "ESV").strip().upper()
        self.version = clean_ver if clean_ver in BIBLE_VERSION_MAP else "ESV"
        self.direction = "en-zh" if direction == "en-zh" else "zh-en"
        self.preloaded_verses = index_preloaded_scripture(passage_text)
        return len(self.preloaded_verses)

    def lookup_preloaded(self, ref: BibleReference) -> dict[str, Any] | None:
        if not self.preloaded_verses:
            return None
        v_start = ref.verse_start or 1
        v_end = min(ref.verse_end or v_start, v_start + 7)
        if ref.verse_start is None:
            v_end = v_start + 2
        want_zh = self.direction == "en-zh"
        collected: list[str] = []
        for v in range(v_start, v_end + 1):
            txt = self.preloaded_verses.get((ref.book, ref.chapter, v))
            if txt and (_has_cjk(txt) == want_zh):
                collected.append(f"[{v}] {txt}" if v_end > v_start else txt)
        if not collected:
            return None
        if want_zh:
            zh_book = BOOK_TO_ZH.get(ref.book, ref.book)
            ref_label = ref.zh_canonical if ref.verse_start else f"{zh_book} {ref.chapter}:1-{len(collected)}"
            return {
                "reference": ref_label,
                "version": "和合本",
                "text": " ".join(collected),
                "source": "preloaded",
            }
        return {
            "reference": ref.canonical if ref.verse_start else f"{ref.book} {ref.chapter}:1-{len(collected)}",
            "version": self.version,
            "text": " ".join(collected),
            "source": "preloaded",
        }

    async def _get_api_bible_catalog(self, api_key: str) -> dict[str, str]:
        """Discover all English translations currently enabled on this API.Bible key (cached 10 min)."""
        now = time.monotonic()
        if (
            self._api_bible_catalog_key == api_key
            and self._api_bible_catalog
            and (now - self._api_bible_catalog_ts) < 600.0
        ):
            return self._api_bible_catalog

        catalog: dict[str, str] = {}
        scores: dict[str, int] = {}
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(
                "https://rest.api.bible/v1/bibles",
                headers={"api-key": api_key},
                params={"language": "eng"},
            )
            if resp.status_code != 200:
                logger.warning("API.Bible /v1/bibles returned HTTP %s", resp.status_code)
                return catalog
            items = resp.json().get("data") or []
            for entry in items:
                classified = _classify_api_bible_version(entry)
                if not classified:
                    continue
                ver_id, score = classified
                bible_id = str(entry.get("id") or "").strip()
                if bible_id and score > scores.get(ver_id, -1):
                    scores[ver_id] = score
                    catalog[ver_id] = bible_id

        self._api_bible_catalog = catalog
        self._api_bible_catalog_key = api_key
        self._api_bible_catalog_ts = now
        logger.info("API.Bible catalog discovered: %s", sorted(catalog.keys()))
        return catalog

    async def _fetch_via_api_bible(
        self, ref: BibleReference, ver: str, api_key: str
    ) -> dict[str, Any] | None:
        passage_id = to_usfm_passage_id(ref)
        if not passage_id:
            return None
        catalog = await self._get_api_bible_catalog(api_key)
        bible_id = catalog.get(ver)
        if not bible_id:
            return None

        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(
                f"https://rest.api.bible/v1/bibles/{bible_id}/passages/{passage_id}",
                headers={"api-key": api_key},
                params={
                    "content-type": "text",
                    "include-notes": "false",
                    "include-titles": "false",
                    "include-chapter-numbers": "false",
                    "include-verse-numbers": "true",
                    "include-verse-spans": "false",
                },
            )
            if resp.status_code != 200:
                logger.warning("API.Bible passage %s (%s) returned HTTP %s", passage_id, ver, resp.status_code)
                return None
            payload = resp.json().get("data") or {}
            raw_content = str(payload.get("content") or "")
            card_text, preload_text = _format_numbered_passage(raw_content, ref, ref.query_ref)
            if not card_text:
                return None
            return {
                "reference": str(payload.get("reference") or ref.query_ref).strip(),
                "version": ver,
                "requested_version": ver,
                "text": card_text,
                "preload_text": preload_text,
                "source": "api_bible",
            }

    def _parse_single_ref(self, ref_str: str) -> BibleReference | None:
        refs = extract_bible_references(ref_str, require_verse=False)
        if refs:
            return refs[0]
        m_ch = re.match(
            rf"^\s*(?P<book>{_EN_BOOK_PAT}|{_ZH_BOOK_PAT})\.?\s*(?P<ch>\d{{1,3}})\s*$",
            ref_str.strip(),
            re.IGNORECASE,
        )
        if m_ch:
            book = _ALIAS_TO_BOOK.get(m_ch.group("book").strip().lower())
            ch = int(m_ch.group("ch"))
            if book and 1 <= ch <= 150:
                return BibleReference(book=book, chapter=ch)
        return None

    async def fetch_cuv_remote(self, ref_str: str) -> dict[str, Any]:
        """Fetch Simplified Chinese Union Version (和合本简体) passage for en-zh mode."""
        parsed_ref = self._parse_single_ref(ref_str)
        if parsed_ref is None:
            raise ValueError(f"无法识别经文引用「{ref_str}」（如 John 3:16 或 罗马书 8:1-2）")

        cache_key = ("CUV", parsed_ref.query_ref.lower())
        if cache_key in self._cache:
            return self._cache[cache_key]

        chapter_map = await self.fetch_cuv_chapter(parsed_ref.book, parsed_ref.chapter)
        if not chapter_map:
            raise RuntimeError(f"暂无法获取中文和合本「{parsed_ref.zh_canonical}」，请检查网络连接")

        v_start = parsed_ref.verse_start or 1
        v_end = (
            min(parsed_ref.verse_end, v_start + 15)
            if parsed_ref.verse_end and parsed_ref.verse_end >= v_start
            else (v_start if parsed_ref.verse_start is not None else v_start + 2)
        )
        zh_book = BOOK_TO_ZH.get(parsed_ref.book, parsed_ref.book)
        picked: list[tuple[int, str]] = []
        for v in range(v_start, v_end + 1):
            txt = chapter_map.get(v)
            if txt:
                picked.append((v, txt))

        if not picked:
            raise RuntimeError(f"和合本中未找到「{parsed_ref.zh_canonical}」")

        card_text = " ".join(
            f"[{v}] {txt}" if len(picked) > 1 else txt for v, txt in picked[:8]
        )
        preload_text = "\n".join(
            f"[{zh_book} {parsed_ref.chapter}:{v}] {txt}" for v, txt in picked[:16]
        )
        ref_label = (
            parsed_ref.zh_canonical
            if parsed_ref.verse_start is not None
            else f"{zh_book} {parsed_ref.chapter}:{picked[0][0]}-{picked[-1][0]}"
        )
        result = {
            "reference": ref_label,
            "version": "和合本",
            "requested_version": "CUV",
            "text": card_text,
            "preload_text": preload_text,
            "source": "cuv_api",
        }
        self._cache[cache_key] = result
        return result

    async def fetch_remote(
        self,
        ref_str: str,
        version: str | None = None,
        direction: str | None = None,
    ) -> dict[str, Any]:
        if (direction or "").strip().lower() == "en-zh" or (version or "").strip().upper() == "CUV":
            return await self.fetch_cuv_remote(ref_str)

        ver = (version or self.version or "ESV").strip().upper()
        if ver not in BIBLE_VERSION_MAP:
            ver = "ESV"

        # Normalize Chinese or English reference string (including chapter-only English like "Romans 8")
        parsed_ref = self._parse_single_ref(ref_str)
        query_ref = parsed_ref.query_ref if parsed_ref else ref_str.strip()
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
                        raw_esv = "\n".join(p.strip() for p in passages if p.strip()).strip()
                        card_text, preload_text = _format_numbered_passage(
                            raw_esv, parsed_ref, data.get("canonical") or query_ref
                        )
                        if card_text:
                            result = {
                                "reference": data.get("canonical") or query_ref,
                                "version": "ESV",
                                "requested_version": "ESV",
                                "text": card_text,
                                "preload_text": preload_text,
                                "source": "esv_api",
                            }
                            self._cache[cache_key] = result
                            return result
            except Exception as exc:
                logger.warning("ESV API fetch failed, trying next source: %s", exc)

        # 2. Official API.Bible REST API when API_BIBLE_KEY is configured & version is enabled
        api_bible_key = os.getenv("API_BIBLE_KEY", "").strip()
        if api_bible_key and parsed_ref is not None:
            try:
                res_ab = await self._fetch_via_api_bible(parsed_ref, ver, api_bible_key)
                if res_ab:
                    self._cache[cache_key] = res_ab
                    return res_ab
            except Exception as exc:
                logger.warning("API.Bible fetch failed for %s (%s), falling back: %s", query_ref, ver, exc)

        # 3. Free public-domain fallback (bible-api.com: BSB / KJV / WEB)
        if ver == "BSB":
            api_trans, api_label = "bsb", "BSB"
        elif ver in ("KJV", "NKJV"):
            api_trans, api_label = "kjv", "KJV"
        else:
            api_trans, api_label = "web", "WEB"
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

    async def fetch_many_remote(
        self,
        ref_str: str,
        version: str | None = None,
        direction: str | None = None,
    ) -> dict[str, Any]:
        """
        Fetch one or multiple Bible passages in a single call (different books/chapters supported)
        and deduplicate any overlapping verse lines in order.
        """
        import asyncio

        refs = parse_batch_references(ref_str)
        if len(refs) <= 1:
            single_query = refs[0].query_ref if refs else ref_str.strip()
            data = await self.fetch_remote(single_query, version, direction=direction)
            return {
                **data,
                "references": [data["reference"]],
                "count": 1,
                "failed": [],
            }

        # Fetch all distinct passages concurrently while preserving input order
        tasks = [self.fetch_remote(r.query_ref, version, direction=direction) for r in refs]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        succeeded: list[dict[str, Any]] = []
        failed: list[str] = []
        for ref_obj, res in zip(refs, results):
            if isinstance(res, Exception):
                failed.append(f"{ref_obj.canonical}: {res}")
            else:
                succeeded.append(res)

        if not succeeded:
            raise RuntimeError("；".join(failed) if failed else "未能拉取任何经文，请检查章节格式")

        # Deduplicate preload lines by canonical `[Book ch:v]` key while preserving order
        seen_line_keys: set[str] = set()
        merged_preload_lines: list[str] = []
        ref_labels: list[str] = []
        card_blocks: list[str] = []
        verse_key_re = re.compile(r"^\[\s*([^\]]+?)\s*\]")

        for item in succeeded:
            ref_labels.append(item["reference"])
            card_blocks.append(f"{item['reference']} — {item['text']}")
            block = item.get("preload_text") or f"[{item['reference']}] {item['text']}"
            for raw_line in block.splitlines():
                line = raw_line.strip()
                if not line:
                    continue
                m_key = verse_key_re.match(line)
                norm_key = (
                    re.sub(r"\s+", " ", m_key.group(1).strip().lower())
                    if m_key
                    else line.lower()
                )
                if norm_key not in seen_line_keys:
                    seen_line_keys.add(norm_key)
                    merged_preload_lines.append(line)

        first = succeeded[0]
        return {
            "reference": " · ".join(ref_labels),
            "references": ref_labels,
            "count": len(succeeded),
            "version": first["version"],
            "requested_version": first.get("requested_version", first["version"]),
            "text": "\n".join(card_blocks),
            "preload_text": "\n".join(merged_preload_lines),
            "source": first.get("source", "bible_api"),
            "failed": failed,
        }

    async def resolve_for_live_card(self, ref: BibleReference) -> dict[str, Any] | None:
        # 1. Instant 0ms match against today's preloaded passage (language-matched to active direction)
        preloaded = self.lookup_preloaded(ref)
        if preloaded:
            return preloaded
        # 2. Live remote fetch (cached): Chinese CUV for en-zh, English NIV/ESV/KJV/WEB for zh-en
        try:
            if self.direction == "en-zh":
                return await self.fetch_cuv_remote(ref.query_ref)
            return await self.fetch_remote(ref.query_ref, self.version, direction="zh-en")
        except Exception as exc:
            logger.debug("Live scripture lookup skipped for %s: %s", ref.canonical, exc)
            return None

    async def fetch_cuv_chapter(self, book: str, chapter: int) -> dict[int, str]:
        """
        Fetch Simplified Chinese Union Version (和合本简体, Public Domain) verses for a chapter.
        Cached per (book, chapter) in memory so repeated Qwen sessions incur 0 network overhead.
        """
        cache_key = (book, chapter)
        if cache_key in self._cuv_chapters:
            return self._cuv_chapters[cache_key]

        book_nr = BOOK_TO_NUMBER.get(book)
        if not book_nr or chapter < 1 or chapter > 150:
            return {}

        verses: dict[int, str] = {}
        url = f"https://api.getbible.net/v2/cus/{book_nr}/{chapter}.json"
        try:
            async with httpx.AsyncClient(timeout=4.5) as client:
                resp = await client.get(url)
                if resp.status_code == 200:
                    payload = resp.json()
                    raw_verses = payload.get("verses") or []
                    if isinstance(raw_verses, dict):
                        iterable = raw_verses.values()
                    else:
                        iterable = raw_verses
                    for item in iterable:
                        if not isinstance(item, dict):
                            continue
                        v_num = int(item.get("verse") or 0)
                        raw_txt = str(item.get("text") or "")
                        # getbible CUV Simplified often puts spaces between CJK characters
                        cleaned = re.sub(r"\s+", "", raw_txt).strip("「」『』“”\"' ")
                        if v_num > 0 and cleaned:
                            verses[v_num] = cleaned
        except Exception as exc:
            logger.warning("Failed to fetch CUV Simplified chapter %s %s: %s", book, chapter, exc)

        if verses:
            self._cuv_chapters[cache_key] = verses
        return verses

    async def build_qwen_scripture_phrases(
        self,
        passage_text: str,
        direction: str = "zh-en",
        max_pairs: int = 60,
        max_term_chars: int = 190,
    ) -> dict[str, str]:
        """
        Build aligned Chinese Union Version (和合本简体) <-> Preloaded English (NIV/ESV/etc.)
        phrase pairs for Qwen3.8 `translation.corpus.phrases`.

        Since Qwen3.8 LiveTranslate does not accept free-text system_instruction, pairing
        each preloaded verse with its CUV Simplified counterpart guides Qwen3.8 to emit the
        chosen English Bible translation wording during live speech translation.
        """
        import asyncio

        indexed = index_preloaded_scripture(passage_text)
        if not indexed:
            return {}

        # Split indexed verses into English vs Chinese preloaded entries
        en_entries: dict[tuple[str, int, int], str] = {}
        zh_entries: dict[tuple[str, int, int], str] = {}
        for k, txt in indexed.items():
            if _has_cjk(txt):
                zh_entries[k] = txt
            else:
                en_entries[k] = txt

        # Fetch missing Simplified CUV chapters for English preloaded verses
        cuv_by_chapter: dict[tuple[str, int], dict[int, str]] = {}
        if en_entries:
            chapters = sorted({(book, ch) for book, ch, _ in en_entries.keys()})[:12]
            chap_results = await asyncio.gather(
                *(self.fetch_cuv_chapter(book, ch) for book, ch in chapters),
                return_exceptions=True,
            )
            for key, res in zip(chapters, chap_results):
                if isinstance(res, dict) and res:
                    cuv_by_chapter[key] = res

        # Fetch missing English verses when user preloaded Chinese 和合本 verses (e.g. in en-zh mode)
        en_fetched: dict[tuple[str, int, int], str] = {}
        if zh_entries:
            zh_keys = list(zh_entries.keys())[:24]
            en_results = await asyncio.gather(
                *(
                    self.fetch_remote(f"{book} {ch}:{v}", self.version, direction="zh-en")
                    for book, ch, v in zh_keys
                ),
                return_exceptions=True,
            )
            for k, res in zip(zh_keys, en_results):
                if isinstance(res, dict) and res.get("text"):
                    en_fetched[k] = str(res["text"])

        phrases: dict[str, str] = {}

        def _add_pair(src: str, tgt: str) -> None:
            s = src.strip()
            t = tgt.strip()
            if not s or not t:
                return
            if len(s) > max_term_chars or len(t) > max_term_chars:
                return
            if len(phrases) < max_pairs:
                phrases[s] = t

        for key in indexed.keys():
            book, ch, v = key
            en_raw = en_entries.get(key) or en_fetched.get(key)
            zh_raw = zh_entries.get(key) or cuv_by_chapter.get((book, ch), {}).get(v)
            if not en_raw or not zh_raw:
                continue
            en_clean = re.sub(r"\s+", " ", en_raw).strip().strip('"“”')
            zh_clean = zh_raw.strip()

            src, tgt = (zh_clean, en_clean) if direction == "zh-en" else (en_clean, zh_clean)
            if len(src) <= max_term_chars and len(tgt) <= max_term_chars:
                _add_pair(src, tgt)
            else:
                # If a verse exceeds Qwen's ~200-char phrase ceiling, split only when
                # sentence/clause counts match so alignment stays accurate
                zh_parts = [p.strip() for p in re.split(r"[。；！？]+", zh_clean) if p.strip()]
                en_parts = [p.strip() for p in re.split(r"[.;!?]+", en_clean) if p.strip()]
                if len(zh_parts) == len(en_parts) and len(zh_parts) > 1:
                    for zp, ep in zip(zh_parts, en_parts):
                        ps, pt = (zp, ep) if direction == "zh-en" else (ep, zp)
                        _add_pair(ps, pt)

            if len(phrases) >= max_pairs:
                break

        return phrases
