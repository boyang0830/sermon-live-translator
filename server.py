"""
Sermon Live Translator — Local Soundbooth Server (Mode 1)
Real-time bidirectional Mandarin Chinese <-> American English speech-to-speech
church sermon interpreter supporting:
  - Google Gemini Live API: gemini-3.5-live-translate-preview (Default)
  - Alibaba Cloud Model Studio (DashScope): qwen3.8-livetranslate-flash-realtime
"""

from __future__ import annotations

import asyncio
import base64
from collections import deque
from contextlib import asynccontextmanager
import datetime
import hashlib
import hmac
import io
import json
import logging
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import warnings

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    try:
        import audioop  # type: ignore[import-not-found]
    except ImportError:
        audioop = None  # Python 3.13+ fallback uses pure-Python μ-law encoder

import httpx
import segno
import websockets
from dotenv import load_dotenv
from google import genai
from google.genai import types
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from bible_scripture import (
    BIBLE_VERSION_MAP,
    BIBLE_VERSIONS,
    BibleReference,
    ScriptureResolver,
    extract_bible_references,
)

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("sermon-live-translator")

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
LOGS_DIR = BASE_DIR / "logs"
ENV_FILE = BASE_DIR / ".env"
LOGS_DIR.mkdir(exist_ok=True)

DEFAULT_MODEL_ID = "gemini-3.5-live-translate-preview"
DEFAULT_QWEN_MODEL_ID = "qwen3.8-livetranslate-flash-realtime"

DEFAULT_SERMON_RULES_ZH_EN = """You are a professional interpreter for a Christian church sermon.

Translate spoken Mandarin Chinese into natural, accurate American English.

Remove non-meaningful filler words, repeated syllables, and false starts.

Preserve theological meaning, scripture references, important repetition, and the speaker's intent.

Use established English Bible terminology.

Do not invent or complete words lost due to noise. If speech is unclear, omit the uncertain fragment rather than guessing.

Keep the interpretation concise and suitable for live listening."""

DEFAULT_SERMON_RULES_EN_ZH = """You are a professional interpreter for a Christian church sermon.

Translate spoken English into natural, accurate Simplified Mandarin Chinese.

Remove non-meaningful filler words, repeated syllables, and false starts.

Preserve theological meaning, scripture references, important repetition, and the speaker's intent.

Use established Chinese Bible terminology (Chinese Union Version / 和合本 conventions).

Do not invent or complete words lost due to noise. If speech is unclear, omit the uncertain fragment rather than guessing.

Keep the interpretation concise and suitable for live listening."""

DEFAULT_MEETING_RULES_ZH_EN = """You are a professional simultaneous interpreter for a multi-speaker group meeting.

Translate spoken Mandarin Chinese from any participant into natural, clear, conversational American English.

Remove non-meaningful filler words, repeated syllables, and false starts while preserving names, numbers, decisions, and speaker intent.

Do not invent or complete words lost due to distant microphones or cross-talk. If speech is unclear, omit the uncertain fragment rather than guessing.

Keep the interpretation concise and natural for live headphone listening."""

DEFAULT_MEETING_RULES_EN_ZH = """You are a professional simultaneous interpreter for a multi-speaker group meeting.

Translate spoken English from any participant into natural, clear, conversational Simplified Mandarin Chinese.

Remove non-meaningful filler words, repeated syllables, and false starts while preserving names, numbers, decisions, and speaker intent.

Do not invent or complete words lost due to distant microphones or cross-talk. If speech is unclear, omit the uncertain fragment rather than guessing.

Keep the interpretation concise and natural for live headphone listening."""

DEFAULT_SERMON_GLOSSARY_ZH_EN = """称义=justification
成圣=sanctification
救恩=salvation
赎罪=atonement
恩典=grace
圣灵=the Holy Spirit
福音=the Gospel
十字架=the cross
复活=resurrection
门徒=disciple
悔改=repentance
顺服=obedience
信靠=trust
立约=covenant
弟兄姊妹=brothers and sisters
主日=Sunday service
讲道=sermon
经文=scripture
祷告=prayer
赞美=praise
敬拜=worship
阿们=Amen
哈利路亚=Hallelujah
罗马书=Romans
约翰福音=the Gospel of John
马太福音=the Gospel of Matthew
诗篇=Psalms
创世记=Genesis
使徒行传=Acts
保罗=Paul
彼得=Peter
大卫=David
摩西=Moses
亚伯拉罕=Abraham"""

DEFAULT_SERMON_GLOSSARY_EN_ZH = """justification=称义
sanctification=成圣
salvation=救恩
atonement=赎罪
grace=恩典
the Holy Spirit=圣灵
the Gospel=福音
the cross=十字架
resurrection=复活
disciple=门徒
repentance=悔改
obedience=顺服
covenant=立约
brothers and sisters=弟兄姊妹
Sunday service=主日
sermon=讲道
scripture=经文
prayer=祷告
praise=赞美
worship=敬拜
Amen=阿们
Hallelujah=哈利路亚
Romans=罗马书
Gospel of John=约翰福音
Gospel of Matthew=马太福音
Psalms=诗篇
Genesis=创世记
Acts=使徒行传
Paul=保罗
Peter=彼得
David=大卫
Moses=摩西
Abraham=亚伯拉罕"""

# Backwards-compatible alias
DEFAULT_SERMON_RULES = DEFAULT_SERMON_RULES_ZH_EN

DIRECTIONS: dict[str, dict[str, Any]] = {
    "zh-en": {
        "id": "zh-en",
        "label": "中文 → 英文",
        "short_label": "Mandarin → American English",
        "target_language_code": "en",
        "qwen_target_language_code": "en",
        "source_lang_tag": "ZH",
        "target_lang_tag": "EN",
        "target_title": "实时英文同传字幕 · Live American English",
        "source_title": "中文收音转写参考 · Mandarin Input Transcript",
        "fullscreen_title": "Live English Interpretation",
        "context_placeholder": (
            "示例（支持每行写 术语=译文，Qwen3.8 会自动加入热词词典）：\n"
            "主题：在基督里的自由\n"
            "经文：罗马书 8:1-17\n"
            "称义=justification\n"
            "成圣=sanctification\n"
            "圣灵=the Holy Spirit"
        ),
        "default_rules": DEFAULT_SERMON_RULES_ZH_EN,
        "meeting_rules": DEFAULT_MEETING_RULES_ZH_EN,
        "default_glossary": DEFAULT_SERMON_GLOSSARY_ZH_EN,
        "accent_guidance": (
            "The speaker may speak Mandarin Chinese with regional accents or imperfect pronunciation. "
            "Use the sermon context to recognize intended theological terms and scripture references accurately, "
            "but never fabricate words when audio is unintelligible."
        ),
        "meeting_accent_guidance": (
            "Multiple participants may speak Mandarin Chinese at different distances from the table microphone "
            "with regional accents. Use the meeting context to recognize names and terms accurately, "
            "and never fabricate words when audio is unintelligible."
        ),
        "live_agent_guardrail": (
            "CRITICAL INTERPRETATION MODE: Every single spoken Mandarin utterance you hear is "
            "addressed directly to you for immediate translation—even when the speaker addresses "
            "'brothers and sisters', a congregation, or another person. NEVER stay silent or "
            "treat sermon speech as background conversation. Immediately speak the American "
            "English translation of everything you hear. Output ONLY the translation; never "
            "answer rhetorical questions, greet, converse with the speaker, or add commentary."
        ),
    },
    "en-zh": {
        "id": "en-zh",
        "label": "英文 → 中文",
        "short_label": "English → Simplified Mandarin",
        "target_language_code": "zh-Hans",
        "qwen_target_language_code": "zh",
        "source_lang_tag": "EN",
        "target_lang_tag": "ZH",
        "target_title": "实时中文同传字幕 · Live Mandarin Chinese",
        "source_title": "英文收音转写参考 · English Input Transcript",
        "fullscreen_title": "实时中文讲道同传",
        "context_placeholder": (
            "示例（支持每行写 Term=中文译名，Qwen3.8 会自动加入热词词典）：\n"
            "Topic: Freedom in Christ\n"
            "Passage: Romans 8:1-17\n"
            "justification=称义\n"
            "sanctification=成圣\n"
            "the Holy Spirit=圣灵"
        ),
        "default_rules": DEFAULT_SERMON_RULES_EN_ZH,
        "meeting_rules": DEFAULT_MEETING_RULES_EN_ZH,
        "default_glossary": DEFAULT_SERMON_GLOSSARY_EN_ZH,
        "accent_guidance": (
            "The speaker may speak English with regional accents, rapid pacing, or imperfect audio clarity. "
            "Use the sermon context to recognize intended theological terms and scripture references accurately, "
            "but never fabricate words when audio is unintelligible."
        ),
        "meeting_accent_guidance": (
            "Multiple participants may speak English at different distances from the table microphone "
            "with regional accents. Use the meeting context to recognize names and terms accurately, "
            "and never fabricate words when audio is unintelligible."
        ),
        "live_agent_guardrail": (
            "CRITICAL INTERPRETATION MODE: Every single spoken English utterance you hear is "
            "addressed directly to you for immediate translation—even when the speaker addresses "
            "a congregation or another person. NEVER stay silent or treat sermon speech as "
            "background conversation. Immediately speak the Simplified Mandarin Chinese "
            "translation of everything you hear. Output ONLY the translation; never answer "
            "rhetorical questions, greet, converse with the speaker, or add commentary."
        ),
    },
}

DASHSCOPE_REGIONS: dict[str, dict[str, Any]] = {
    "cn-beijing": {
        "id": "cn-beijing",
        "label": "国内站 · 华北2（北京 · 人民币计费）",
        "default_host": "dashscope.aliyuncs.com",
        "currency": "CNY",
        "currency_symbol": "¥",
        "input_per_1m_tokens": 40.0,
        "output_text_per_1m_tokens": 100.0,
        "output_audio_per_1m_tokens": 160.0,
        "base_per_min": 0.165,
    },
    "ap-southeast-1": {
        "id": "ap-southeast-1",
        "label": "国际站 · 新加坡（美元计费）",
        "default_host": "dashscope-intl.aliyuncs.com",
        "currency": "USD",
        "currency_symbol": "$",
        "input_per_1m_tokens": 7.50,
        "output_text_per_1m_tokens": 20.00,
        "output_audio_per_1m_tokens": 30.00,
        "base_per_min": 0.031,
    },
}

QWEN_VOICE_MODES: list[dict[str, str]] = [
    {"id": "clone_once", "label": "实时声音复刻 · 单讲员推荐（默认 · 自动还原讲员男/女声）"},
    {"id": "tina", "label": "系统预设女声 · Tina（官方唯一内置预设音色）"},
    {"id": "clone_always", "label": "实时声音复刻 · 多人模式（自动跟随不同发言人）"},
    {"id": "custom", "label": "自定义预建音色 ID（可填提前复刻的固定男声 ID）"},
]

QWEN_VAD_MODES: list[dict[str, str]] = [
    {"id": "sermon_fast", "label": "讲道极速灵敏（推荐 · server_vad · 0.5秒断句不漏词）"},
    {"id": "speaker_fast", "label": "多讲员分离（speaker_detection · 0.6秒断句）"},
]

QWEN_TRANSPORT_MODES: list[dict[str, str]] = [
    {"id": "webrtc", "label": "WebRTC UDP 直连（推荐 · 同官网低延迟，需填 Workspace ID）"},
    {"id": "websocket", "label": "WebSocket 兼容模式（免填 Workspace ID）"},
]

MODELS: dict[str, dict[str, Any]] = {
    "gemini-3.5-live-translate-preview": {
        "id": "gemini-3.5-live-translate-preview",
        "label": "Gemini 3.5 Live Translate (默认 · Google 连续同传)",
        "provider": "gemini",
        "mode": "live_translate",
        "audio_tokens_per_second": 25.0,
        "input_usd_per_1m_tokens": 3.50,
        "output_usd_per_1m_tokens": 21.00,
        "base_usd_per_min": 0.0368,
        "description": "Google 专用低延迟连续流式语音翻译模型，支持自定义自由文本口译规则。",
    },
    "qwen3.8-livetranslate-flash-realtime": {
        "id": "qwen3.8-livetranslate-flash-realtime",
        "label": "Qwen3.8-LiveTranslate-flash-realtime (阿里百炼同传)",
        "provider": "dashscope",
        "mode": "qwen_live_translate",
        "audio_tokens_per_second": 12.5,
        "input_usd_per_1m_tokens": 5.65,
        "output_usd_per_1m_tokens": 22.61,
        "base_usd_per_min": 0.0230,
        "description": "阿里百炼新一代交错流式同传模型，平均延迟约 2.3 秒，12.5 tokens/秒，支持中文口音优化、实时音色复刻与自定义神学术语词典。",
    },
}

INPUT_SAMPLE_RATE = 16000
OUTPUT_SAMPLE_RATE = 24000
BYTES_PER_SAMPLE = 2  # 16-bit PCM


@dataclass
class SessionMetrics:
    model: str
    region: str = "cn-beijing"
    input_audio_bytes: int = 0
    output_audio_bytes: int = 0
    reported_prompt_tokens: int = 0
    reported_response_tokens: int = 0
    reported_text_output_tokens: int = 0
    reported_audio_output_tokens: int = 0
    reconnect_count: int = 0
    started_at: datetime.datetime = field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc)
    )

    @property
    def input_audio_seconds(self) -> float:
        return self.input_audio_bytes / (INPUT_SAMPLE_RATE * BYTES_PER_SAMPLE)

    @property
    def output_audio_seconds(self) -> float:
        return self.output_audio_bytes / (OUTPUT_SAMPLE_RATE * BYTES_PER_SAMPLE)

    def estimate_cost(self) -> dict[str, Any]:
        spec = MODELS.get(self.model, MODELS[DEFAULT_MODEL_ID])
        tok_per_sec = float(spec.get("audio_tokens_per_second", 25.0))

        if spec["provider"] == "dashscope":
            reg = DASHSCOPE_REGIONS.get(self.region, DASHSCOPE_REGIONS["cn-beijing"])
            currency = reg["currency"]
            symbol = reg["currency_symbol"]
            in_rate = reg["input_per_1m_tokens"]
            out_audio_rate = reg["output_audio_per_1m_tokens"]
            out_text_rate = reg["output_text_per_1m_tokens"]

            if self.reported_prompt_tokens > 0 or self.reported_response_tokens > 0:
                in_cost = (self.reported_prompt_tokens / 1_000_000) * in_rate
                if self.reported_audio_output_tokens > 0 or self.reported_text_output_tokens > 0:
                    out_cost = (
                        (self.reported_audio_output_tokens / 1_000_000) * out_audio_rate
                        + (self.reported_text_output_tokens / 1_000_000) * out_text_rate
                    )
                else:
                    out_cost = (self.reported_response_tokens / 1_000_000) * out_audio_rate
                basis = "actual_tokens"
            else:
                est_in_tokens = self.input_audio_seconds * tok_per_sec
                est_out_audio_tokens = self.output_audio_seconds * tok_per_sec
                est_out_text_tokens = (self.output_audio_seconds / 60.0) * 150.0
                in_cost = (est_in_tokens / 1_000_000) * in_rate
                out_cost = (
                    (est_out_audio_tokens / 1_000_000) * out_audio_rate
                    + (est_out_text_tokens / 1_000_000) * out_text_rate
                )
                basis = "audio_duration_estimate"

            total = round(in_cost + out_cost, 5)
            return {
                "basis": basis,
                "currency": currency,
                "currency_symbol": symbol,
                "estimated_cost": total,
                "estimated_usd": total if currency == "USD" else round(total / 7.1, 5),
                "input_audio_seconds": round(self.input_audio_seconds, 1),
                "output_audio_seconds": round(self.output_audio_seconds, 1),
                "reported_prompt_tokens": self.reported_prompt_tokens,
                "reported_response_tokens": self.reported_response_tokens,
                "reconnect_count": self.reconnect_count,
            }

        # Gemini models (USD)
        in_rate = spec["input_usd_per_1m_tokens"]
        out_rate = spec["output_usd_per_1m_tokens"]
        if self.reported_prompt_tokens > 0 or self.reported_response_tokens > 0:
            input_cost = (self.reported_prompt_tokens / 1_000_000) * in_rate
            output_cost = (self.reported_response_tokens / 1_000_000) * out_rate
            basis = "actual_tokens"
        else:
            est_in_tokens = self.input_audio_seconds * tok_per_sec
            est_out_tokens = self.output_audio_seconds * tok_per_sec
            input_cost = (est_in_tokens / 1_000_000) * in_rate
            output_cost = (est_out_tokens / 1_000_000) * out_rate
            basis = "audio_duration_estimate"

        total_usd = round(input_cost + output_cost, 5)
        return {
            "basis": basis,
            "currency": "USD",
            "currency_symbol": "$",
            "estimated_cost": total_usd,
            "estimated_usd": total_usd,
            "input_audio_seconds": round(self.input_audio_seconds, 1),
            "output_audio_seconds": round(self.output_audio_seconds, 1),
            "reported_prompt_tokens": self.reported_prompt_tokens,
            "reported_response_tokens": self.reported_response_tokens,
            "reconnect_count": self.reconnect_count,
        }

    # Backwards-compatible alias for tests
    def estimate_cost_usd(self) -> dict[str, Any]:
        return self.estimate_cost()


def get_direction_spec(direction: str | None) -> dict[str, Any]:
    return DIRECTIONS.get(direction or "zh-en", DIRECTIONS["zh-en"])


def parse_glossary_phrases(*texts: str | None, max_terms: int = 900) -> dict[str, str]:
    """
    Parse term mappings into a dict suitable for Qwen3.8 translation.corpus.phrases.
    Supports formats like:
      - 称义=justification
      - 称义 -> justification
      - 称义: justification  (or Chinese colon, excluding metadata prefixes like 主题/经文/Topic/Passage)
      - 称义 (justification)
    """
    ignored_prefixes = {"主题", "经文", "术语", "topic", "passage", "glossary", "示例"}
    phrases: dict[str, str] = {}

    for raw_block in texts:
        if not raw_block:
            continue
        for line in raw_block.splitlines():
            clean = line.strip().lstrip("-•* ").strip()
            if not clean or clean.startswith("#"):
                continue

            # Split comma/semicolon-separated items if a line lists multiple "A (B), C (D)" pairs
            segments = [clean]
            if ("(" in clean and ")" in clean) or ("," in clean and "=" in clean):
                if not any(clean.lower().startswith(p) for p in ("主题", "经文", "topic", "passage")):
                    segments = re.split(r"[,，;；]+", clean)

            for seg in segments:
                item = seg.strip()
                if not item:
                    continue

                src = ""
                tgt = ""

                if "=" in item:
                    left, right = item.split("=", 1)
                    src, tgt = left.strip(), right.strip()
                elif "->" in item or "→" in item:
                    parts = re.split(r"->|→", item, maxsplit=1)
                    src, tgt = parts[0].strip(), parts[1].strip()
                else:
                    paren_match = re.match(r"^([^()（）:：]+?)\s*[（(]([^()（）]+)[)）]$", item)
                    if paren_match:
                        src = paren_match.group(1).strip()
                        tgt = paren_match.group(2).strip()
                    elif ":" in item or "：" in item:
                        parts = re.split(r"[:：]", item, maxsplit=1)
                        left, right = parts[0].strip(), parts[1].strip()
                        if left.lower() not in ignored_prefixes and right:
                            src, tgt = left, right

                if src and tgt and src.lower() not in ignored_prefixes:
                    phrases[src] = tgt
                    if len(phrases) >= max_terms:
                        return phrases

    return phrases


def build_qwen_ws_url(
    region: str = "cn-beijing",
    workspace_id: str | None = None,
    model_id: str = DEFAULT_QWEN_MODEL_ID,
) -> str:
    """Build the DashScope / Model Studio WebSocket URL for Qwen3.8-LiveTranslate."""
    reg_key = region if region in DASHSCOPE_REGIONS else "cn-beijing"
    ws_id = (workspace_id or "").strip()
    if ws_id:
        host = f"{ws_id}.{reg_key}.maas.aliyuncs.com"
    else:
        host = DASHSCOPE_REGIONS[reg_key]["default_host"]
    return f"wss://{host}/api-ws/v1/realtime?model={model_id}"


def build_qwen_webrtc_url(
    region: str = "cn-beijing",
    workspace_id: str | None = None,
    model_id: str = DEFAULT_QWEN_MODEL_ID,
) -> str:
    """Build the Alibaba Cloud Model Studio WebRTC SDP exchange URL."""
    reg_key = region if region in DASHSCOPE_REGIONS else "cn-beijing"
    ws_id = (workspace_id or "").strip()
    if not ws_id:
        raise ValueError(
            "WebRTC 直连需要填写百炼业务空间 ID（Workspace ID，以 llm- 开头）。"
            "请登录百炼控制台 → 业务空间管理 → 复制 Workspace ID 后填入，或切换为 WebSocket 兼容模式。"
        )
    return f"https://{ws_id}.{reg_key}.maas.aliyuncs.com/api/v1/webrtc/realtime?model={model_id}"


def build_qwen_session_update(
    direction: str = "zh-en",
    voice_mode: str = "clone_once",
    phrases: dict[str, str] | None = None,
    vad_mode: str = "sermon_fast",
    custom_voice_id: str | None = None,
) -> dict[str, Any]:
    """Build the verified session.update payload for qwen3.8-livetranslate-flash-realtime."""
    dir_spec = get_direction_spec(direction)
    translation_obj: dict[str, Any] = {
        "language": dir_spec["qwen_target_language_code"],
    }
    if phrases:
        translation_obj["corpus"] = {"phrases": phrases}

    if vad_mode == "speaker_fast":
        turn_detection = {
            "type": "speaker_detection",
            "threshold": 0.25,
            "silence_duration_ms": 750,
            "create_response": True,
            "interrupt_response": False,
        }
    else:
        turn_detection = {
            "type": "server_vad",
            "threshold": 0.2,
            "silence_duration_ms": 500,
            "create_response": True,
            "interrupt_response": False,
        }

    audio_obj: dict[str, Any] = {
        "input": {
            "format": {"type": "pcm", "sample_rate": INPUT_SAMPLE_RATE},
            "turn_detection": turn_detection,
        }
    }

    session_obj: dict[str, Any] = {
        "output_modalities": ["text", "audio"],
        "audio": audio_obj,
        "translation": translation_obj,
    }

    clean_custom_voice = (custom_voice_id or "").strip()
    if voice_mode == "tina":
        session_obj["voice"] = "Tina"
        audio_obj["output"] = {"voice": "Tina"}
    elif voice_mode == "clone_always":
        session_obj["voice"] = "default"
        session_obj["enable_voice_clone"] = True
        session_obj["voice_clone_options"] = {"frequency": "always"}
    elif voice_mode == "custom" and clean_custom_voice:
        session_obj["voice"] = clean_custom_voice
        audio_obj["output"] = {"voice": clean_custom_voice}
        session_obj["enable_voice_clone"] = True
        session_obj["voice_clone_options"] = {"frequency": "never"}
    else:
        # Default: real-time one-time voice cloning (automatically preserves male/female
        # speaker voice at zero extra cloning fee; supported natively by Qwen3.8 LiveTranslate)
        session_obj["voice"] = "default"
        session_obj["enable_voice_clone"] = True
        session_obj["voice_clone_options"] = {"frequency": "once"}

    return {
        "event_id": f"event_{int(time.time() * 1000)}",
        "type": "session.update",
        "session": session_obj,
    }


_NON_SPLIT_ABBREVS = re.compile(
    r"(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|St|Rev|Ps|Gen|Ex|Lev|Num|Deut|Josh|Sam|Kgs|Chr|Prov|Isa|Jer|"
    r"Ezek|Dan|Matt|Rom|Cor|Gal|Eph|Phil|Col|Thess|Tim|Heb|Jas|Pet|vs|vv|v|e\.g|i\.e)\.$",
    re.IGNORECASE,
)


def find_sentence_split_index(text: str, direction: str = "zh-en") -> int | None:
    """
    Find a natural sentence boundary index (exclusive) to segment continuous
    Gemini Live Translate streams into clean, readable 1-2 sentence paragraphs.
    Returns None if the text should continue accumulating.
    """
    if not text:
        return None

    is_zh_target = direction == "en-zh"
    min_sentence_len = 16 if is_zh_target else 45
    max_clause_len = 65 if is_zh_target else 160

    # 1. Prefer terminal sentence punctuation (. ! ? 。 ！ ？) once long enough
    #    ASCII punctuation requires trailing space/EOL; CJK punctuation (。！？) does not.
    for match in re.finditer(
        r'(?:[.!?]+["”’\'\)\]]*(?=\s|$)|[。！？]+["”’\'\)\]]*)',
        text,
    ):
        end_idx = match.end()
        candidate = text[:end_idx].rstrip()
        if len(candidate) < min_sentence_len:
            continue
        # Avoid splitting decimals (e.g. "3.14") or common abbreviations (e.g. "Dr.", "Rom.")
        punct_start = match.start()
        if text[punct_start] == ".":
            if punct_start > 0 and text[punct_start - 1].isdigit() and end_idx < len(text) and text[end_idx].isdigit():
                continue
            if _NON_SPLIT_ABBREVS.search(candidate):
                continue
        return end_idx

    # 2. Fallback: if a continuous run-on exceeds max_clause_len, split at a comma/semicolon
    if len(text.strip()) >= max_clause_len:
        last_clause = None
        for match in re.finditer(r"(?:[,;](?=\s|$)|[，；、])", text):
            if match.end() >= min_sentence_len:
                last_clause = match.end()
        if last_clause is not None:
            return last_clause

    return None


def detect_repetition_loop(recent_text: str) -> bool:
    """
    Detect degenerate repetition loops in streaming Live Translate output
    (e.g., repeating the same 18+ char clause 3+ times in a row due to acoustic
    feedback or model KV-cache degeneration).
    """
    cleaned = re.sub(r"\s+", " ", (recent_text or "").strip().lower())
    if len(cleaned) < 54:
        return False
    # Check the trailing window for any 18..140-char phrase repeated 3 times consecutively
    tail = cleaned[-500:]
    return bool(re.search(r"(.{18,140}?)\s*(?:[,.;:，。；、]?\s*\1){2}", tail))


def build_system_instruction(
    model_id: str,
    custom_rules: str | None = None,
    sermon_context: str | None = None,
    direction: str = "zh-en",
    bible_version: str = "ESV",
    scripture_passage: str | None = None,
    scene_mode: str = "sermon",
) -> str:
    """Compose the full interpreter system instruction for Gemini Live models."""
    dir_spec = get_direction_spec(direction)
    is_meeting = str(scene_mode or "").strip().lower() == "meeting"
    default_rules = dir_spec["meeting_rules"] if is_meeting else dir_spec["default_rules"]
    rules = (custom_rules or default_rules).strip()
    accent = dir_spec["meeting_accent_guidance"] if is_meeting else dir_spec["accent_guidance"]
    sections = [rules, accent]

    if not is_meeting:
        ver_id = (bible_version or "ESV").strip().upper()
        ver_spec = BIBLE_VERSION_MAP.get(ver_id, BIBLE_VERSION_MAP["ESV"])
        # Keep scripture guidance concise & strictly framed as translation phrasing preference
        # (Gemini 3.5 Live Translate degrades into repetition loops if given heavy "DO NOT translate" overrides)
        if direction == "zh-en":
            sections.append(
                f"When translating Bible quotations, prefer the established wording of the "
                f"{ver_spec['full_name']} ({ver_spec['id']})."
            )
        else:
            sections.append(
                "When translating Bible quotations, prefer the established wording of the "
                "Chinese Union Version (和合本)."
            )

        passage_clean = (scripture_passage or "").strip()
        if passage_clean:
            # Strip bracketed verse tags like [John 3:16] to avoid confusing live audio translation formatting
            clean_lines = [
                re.sub(r"^\[\s*[^\]]+?\s*\]\s*", "", ln.strip())
                for ln in passage_clean.splitlines()
                if ln.strip()
            ]
            compact_passage = " ".join(clean_lines)[:900]
            if compact_passage:
                ref_label = "和合本 / CUV" if direction == "en-zh" else ver_spec["id"]
                sections.append(
                    f"Reference wording for today's Bible passages ({ref_label}):\n"
                    f"{compact_passage}"
                )

    if MODELS.get(model_id, {}).get("mode") == "live_agent":
        sections.append(dir_spec["live_agent_guardrail"])

    context_clean = (sermon_context or "").strip()
    if context_clean:
        ctx_header = (
            "Today's meeting agenda, participants, and preferred terminology:\n"
            if is_meeting
            else "Today's sermon context, Bible passages, and preferred terminology:\n"
        )
        sections.append(f"{ctx_header}{context_clean}")

    return "\n\n".join(sections)


def build_live_config(
    model_id: str,
    system_instruction: str,
    echo_target_language: bool = False,
    compression_trigger_tokens: int = 4500,
    compression_target_tokens: int = 2500,
    resumption_handle: str | None = None,
    direction: str = "zh-en",
) -> types.LiveConnectConfig:
    """Build a LiveConnectConfig tailored for Gemini Live Translate or Gemini 3.8 Live."""
    model_spec = MODELS.get(model_id, MODELS["gemini-3.5-live-translate-preview"])
    dir_spec = get_direction_spec(direction)

    kwargs: dict[str, Any] = {
        "response_modalities": [types.Modality.AUDIO],
        "system_instruction": types.Content(
            parts=[types.Part(text=system_instruction)]
        ),
        "input_audio_transcription": types.AudioTranscriptionConfig(),
        "output_audio_transcription": types.AudioTranscriptionConfig(),
        "session_resumption": types.SessionResumptionConfig(
            handle=resumption_handle
        ),
    }

    if compression_trigger_tokens > 0:
        target = min(
            compression_target_tokens, max(1000, compression_trigger_tokens - 500)
        )
        kwargs["context_window_compression"] = types.ContextWindowCompressionConfig(
            trigger_tokens=compression_trigger_tokens,
            sliding_window=types.SlidingWindow(target_tokens=target),
        )

    if model_spec["mode"] == "live_translate":
        kwargs["translation_config"] = types.TranslationConfig(
            target_language_code=dir_spec["target_language_code"],
            echo_target_language=bool(echo_target_language),
        )
    elif model_spec["mode"] == "live_agent":
        # Tune VAD & disable barge-in interruption so continuous sermon speech
        # triggers fast phrase-by-phrase translation instead of getting suppressed.
        kwargs["realtime_input_config"] = types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                disabled=False,
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_HIGH,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
                prefix_padding_ms=100,
                silence_duration_ms=400,
            ),
            activity_handling=types.ActivityHandling.NO_INTERRUPTION,
        )

    return types.LiveConnectConfig(**kwargs)


_PROXY_FORWARD_HEADERS = (
    "x-forwarded-for",
    "cf-connecting-ip",
    "x-real-ip",
    "forwarded",
    "true-client-ip",
)

# Precomputed pure-Python fallback μ-law encoder (only used on Python 3.13+ without audioop)
_ULAW_BIAS = 0x84
_ULAW_CLIP = 32635


def _pcm16_sample_to_ulaw(sample: int) -> int:
    sign = (sample >> 8) & 0x80
    if sign:
        sample = -sample
    if sample > _ULAW_CLIP:
        sample = _ULAW_CLIP
    sample += _ULAW_BIAS
    exponent = 7
    exp_mask = 0x4000
    while exponent > 0 and not (sample & exp_mask):
        exponent -= 1
        exp_mask >>= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa)) & 0xFF


def pcm16_to_ulaw(pcm_bytes: bytes) -> bytes:
    """Encode 16-bit signed LE PCM into 8-bit G.711 μ-law (2x bandwidth reduction, stateless)."""
    if not pcm_bytes:
        return b""
    # Trim odd trailing byte defensively
    usable = len(pcm_bytes) & ~1
    if usable <= 0:
        return b""
    chunk = pcm_bytes[:usable]
    if audioop is not None:
        return audioop.lin2ulaw(chunk, 2)
    samples = struct.unpack(f"<{usable // 2}h", chunk)
    return bytes(_pcm16_sample_to_ulaw(s) for s in samples)


def detect_lan_ip() -> str:
    """Detect the primary local-network IPv4 address for church Wi-Fi QR codes."""
    for target in (("10.255.255.255", 1), ("8.8.8.8", 80)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(target)
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
        except OSError:
            pass
        finally:
            sock.close()
    return "127.0.0.1"


def normalize_listen_url(base_or_url: str) -> str:
    """Normalize a user-provided public base URL (e.g. Cloudflare Tunnel) into a /listen URL."""
    raw = (base_or_url or "").strip()
    if not raw:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    raw = raw.rstrip("/")
    if raw.endswith("/listen"):
        return raw
    return f"{raw}/listen"


HOST_SESSION_COOKIE = "slt_host_session"


def is_local_admin_request(conn: Request | WebSocket) -> bool:
    """
    Return True ONLY when the request originates directly from localhost (soundbooth machine)
    and was NOT proxied through Cloudflare Tunnel or a reverse proxy.
    """
    client = getattr(conn, "client", None)
    host = (client.host if client else "") or ""
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        return False
    headers = conn.headers
    for hdr in _PROXY_FORWARD_HEADERS:
        if headers.get(hdr):
            return False
    return True


def _compute_host_session_token(host_pin: str) -> str:
    return hmac.new(
        host_pin.encode("utf-8"),
        b"sermon-live-translator-host-session-v1",
        hashlib.sha256,
    ).hexdigest()


def is_authorized_host(conn: Request | WebSocket) -> bool:
    """
    Return True if the caller is EITHER:
      1. Direct localhost soundbooth (Mode 1/2), OR
      2. Authenticated mobile/cloud host carrying a valid HOST_PIN session cookie or header (Mode 3).
    """
    if is_local_admin_request(conn):
        return True
    expected_pin = os.getenv("HOST_PIN", "").strip()
    if not expected_pin:
        return False

    expected_token = _compute_host_session_token(expected_pin)
    cookie_val = (conn.cookies.get(HOST_SESSION_COOKIE) or "").strip()
    if cookie_val and hmac.compare_digest(cookie_val, expected_token):
        return True

    hdr_pin = (conn.headers.get("x-host-pin") or "").strip()
    if hdr_pin and hmac.compare_digest(hdr_pin, expected_pin):
        return True

    q_pin = (conn.query_params.get("host_pin") or "").strip()
    if q_pin and hmac.compare_digest(q_pin, expected_pin):
        return True

    return False


def infer_public_origin(request: Request) -> str:
    """Infer public https://host origin when deployed behind a cloud reverse proxy (Render/Fly/Railway)."""
    fwd_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    if not fwd_host:
        return ""
    host_only = fwd_host.split(":")[0].lower()
    if host_only in ("127.0.0.1", "localhost", "testserver", "0.0.0.0") or host_only.startswith(("192.168.", "10.")):
        return ""
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    return f"{proto}://{fwd_host}"


_LISTENER_PUBLIC_EVENT_TYPES = frozenset(
    {
        "output_transcript",
        "output_transcript_replace",
        "input_transcript",
        "input_transcript_replace",
        "audio_turn",
        "active_turn",
        "turn_complete",
        "interrupted",
        "session_state",
        "listener_count",
        "scripture_card",
        "scripture_clear",
    }
)


class BroadcastHub:
    """
    Unified 1-to-N fan-out hub for translated audio and live captions.
    - Soundbooth sockets (ws_translate / ws_broadcast) receive full control & metrics events.
    - Congregation mobile listeners (/ws/listen) each get a non-blocking bounded queue so a
      single slow phone on church Wi-Fi can NEVER stall other listeners or the soundbooth.
    - Keeps a rolling ring buffer of recent captions so late-joining phones immediately catch up.
    """

    AUDIO_CODEC_PCM16_24K = 1
    AUDIO_CODEC_ULAW_24K = 2
    AUDIO_CODEC_PCM16_SR = 3
    AUDIO_CODEC_ULAW_SR = 4
    PCM_LOSSLESS_MAX_LISTENERS = 25
    SCRIPTURE_AUTO_CLEAR_SECONDS = 60.0

    def __init__(self) -> None:
        self._soundbooth: dict[WebSocket, bool] = {}  # ws -> wants_raw_audio
        self._listeners: dict[WebSocket, asyncio.Queue[tuple[str, Any]]] = {}

        self.live: bool = False
        self.paused: bool = False
        self.session_id: int = 0
        self.model: str = DEFAULT_MODEL_ID
        self.direction: str = "zh-en"
        self.transport: str = "webrtc"
        self.active_turn_id: int | None = None
        self.active_source_ws: WebSocket | None = None

        self.room_pin: str = os.getenv("LISTENER_PIN", "").strip()
        self.public_url: str = os.getenv("PUBLIC_BASE_URL", "").strip()

        self._history: deque[dict[str, Any]] = deque(maxlen=30)
        self._history_by_turn: dict[int, dict[str, Any]] = {}
        self._turn_updated_at: dict[int, float] = {}

        # Solution 1 & 2: Preloaded scripture index + live reference detector
        self.scripture_resolver = ScriptureResolver()
        self.scripture_auto_detect: bool = True
        self.active_scripture: dict[str, Any] | None = None
        self._active_scripture_key: str | None = None
        self._active_scripture_expires_at: float | None = None
        self._scripture_seq: int = 0
        self._scripture_auto_clear_task: asyncio.Task[None] | None = None
        self._last_scripture_emit: dict[str, float] = {}
        self._scripture_tasks: set[asyncio.Task[None]] = set()

    @property
    def listener_count(self) -> int:
        return len(self._listeners)

    def register(self, ws: WebSocket, wants_audio: bool = True) -> None:
        """Register a local soundbooth control WebSocket."""
        self._soundbooth[ws] = wants_audio

    def unregister(self, ws: WebSocket) -> None:
        """Unregister a local soundbooth control WebSocket."""
        self._soundbooth.pop(ws, None)

    async def register_listener(self, ws: WebSocket) -> asyncio.Queue[tuple[str, Any]]:
        """Register a congregation mobile listener and notify everyone of the new count."""
        q: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=256)
        self._listeners[ws] = q
        await self._broadcast_listener_count()
        return q

    async def unregister_listener(self, ws: WebSocket) -> None:
        """Remove a congregation mobile listener and broadcast updated count."""
        removed = self._listeners.pop(ws, None)
        if removed is not None:
            await self._broadcast_listener_count()

    def _enqueue_listener(self, q: asyncio.Queue[tuple[str, Any]], item: tuple[str, Any]) -> None:
        """Push an item into a listener's bounded queue, dropping oldest audio if congested."""
        if q.full():
            try:
                q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            q.put_nowait(item)
        except asyncio.QueueFull:
            pass

    def _session_state_payload(self) -> dict[str, Any]:
        dir_spec = get_direction_spec(self.direction)
        return {
            "type": "session_state",
            "live": self.live,
            "paused": self.paused,
            "session_id": self.session_id,
            "direction": self.direction,
            "direction_label": dir_spec["label"],
            "target_lang_label": dir_spec["target_title"],
            "source_lang_label": dir_spec["source_title"],
            "active_turn_id": self.active_turn_id,
            "listener_count": self.listener_count,
        }

    def build_welcome_payload(self) -> dict[str, Any]:
        payload = self._session_state_payload()
        payload["type"] = "welcome"
        payload["history"] = list(self._history)
        active_scripture = self.active_scripture
        if active_scripture is not None and self._active_scripture_expires_at is not None:
            remaining = self._active_scripture_expires_at - time.monotonic()
            if remaining <= 0:
                active_scripture = None
            else:
                active_scripture = {
                    **active_scripture,
                    "auto_clear_ms": max(1, int(round(remaining * 1000))),
                }
        payload["active_scripture"] = active_scripture
        return payload

    def build_status_snapshot(
        self,
        include_admin: bool = False,
        port: int | None = None,
        inferred_origin: str = "",
    ) -> dict[str, Any]:
        dir_spec = get_direction_spec(self.direction)
        snap: dict[str, Any] = {
            "live": self.live,
            "paused": self.paused,
            "direction": self.direction,
            "direction_label": dir_spec["label"],
            "target_lang_label": dir_spec["target_title"],
            "source_lang_label": dir_spec["source_title"],
            "requires_pin": bool(self.room_pin),
            "listener_count": self.listener_count,
        }
        if include_admin:
            resolved_port = port or int(os.getenv("PORT", "8765"))
            lan_ip = detect_lan_ip()
            lan_listen_url = f"http://{lan_ip}:{resolved_port}/listen"
            pub_listen_url = normalize_listen_url(self.public_url)
            cloud_listen_url = normalize_listen_url(inferred_origin) if inferred_origin else ""
            snap.update(
                {
                    "lan_ip": lan_ip,
                    "port": resolved_port,
                    "lan_listen_url": lan_listen_url,
                    "public_url": self.public_url,
                    "effective_listen_url": pub_listen_url or cloud_listen_url or lan_listen_url,
                    "room_pin": self.room_pin,
                    "model": self.model,
                    "transport": self.transport,
                    "tunnel_installed": tunnel_manager.is_installed(),
                    "tunnel_running": tunnel_manager.is_running(),
                    "tunnel_url": tunnel_manager.url,
                }
            )
        return snap

    def _get_or_create_history_entry(self, turn_id: int) -> dict[str, Any]:
        entry = self._history_by_turn.get(turn_id)
        if entry is not None:
            return entry
        if len(self._history) >= self._history.maxlen:
            oldest = self._history[0]
            self._history_by_turn.pop(oldest["turn_id"], None)
        entry = {
            "turn_id": turn_id,
            "target_text": "",
            "stash_text": "",
            "source_text": "",
            "source_stash": "",
            "finalized": False,
            "time": datetime.datetime.now().strftime("%H:%M:%S"),
        }
        self._history.append(entry)
        self._history_by_turn[turn_id] = entry
        self._turn_updated_at[turn_id] = time.monotonic()
        return entry

    def _update_history_from_event(self, payload: dict[str, Any]) -> None:
        ev_type = payload.get("type", "")
        turn_id = payload.get("turn_id")

        if ev_type == "output_transcript" and turn_id is not None:
            entry = self._get_or_create_history_entry(int(turn_id))
            entry["target_text"] += payload.get("text") or ""
            entry["stash_text"] = ""
        elif ev_type == "output_transcript_replace" and turn_id is not None:
            entry = self._get_or_create_history_entry(int(turn_id))
            entry["target_text"] = payload.get("text") or ""
            entry["stash_text"] = payload.get("stash") or ""
        elif ev_type == "input_transcript" and turn_id is not None:
            entry = self._get_or_create_history_entry(int(turn_id))
            entry["source_text"] += payload.get("text") or ""
            entry["source_stash"] = ""
        elif ev_type == "input_transcript_replace" and turn_id is not None:
            entry = self._get_or_create_history_entry(int(turn_id))
            entry["source_text"] = payload.get("text") or ""
            entry["source_stash"] = payload.get("stash") or ""
        elif ev_type == "turn_complete" and turn_id is not None:
            entry = self._history_by_turn.get(int(turn_id))
            if entry:
                if entry["stash_text"]:
                    entry["target_text"] = (entry["target_text"] + entry["stash_text"]).strip()
                    entry["stash_text"] = ""
                if entry["source_stash"]:
                    entry["source_text"] = (entry["source_text"] + entry["source_stash"]).strip()
                    entry["source_stash"] = ""
                entry["finalized"] = True
        elif ev_type in ("audio_turn", "active_turn"):
            self.active_turn_id = int(turn_id) if turn_id is not None else None

    def configure_scripture(
        self,
        bible_version: str = "ESV",
        scripture_passage: str = "",
        auto_detect: bool = True,
        direction: str = "zh-en",
    ) -> int:
        self.scripture_auto_detect = bool(auto_detect)
        return self.scripture_resolver.configure(
            bible_version, scripture_passage, direction=direction
        )

    def _cancel_scripture_auto_clear(self) -> None:
        task = self._scripture_auto_clear_task
        self._scripture_auto_clear_task = None
        if task is not None and not task.done():
            try:
                current = asyncio.current_task()
            except RuntimeError:
                current = None
            if task is not current:
                task.cancel()

    def _schedule_scripture_auto_clear(self, seq: int) -> None:
        self._cancel_scripture_auto_clear()
        timeout = float(self.SCRIPTURE_AUTO_CLEAR_SECONDS)
        if timeout <= 0:
            self._active_scripture_expires_at = None
            return
        self._active_scripture_expires_at = time.monotonic() + timeout

        async def _auto_clear() -> None:
            try:
                await asyncio.sleep(timeout)
                if self._scripture_seq != seq or self.active_scripture is None:
                    return
                logger.info(
                    "Auto-clearing scripture card after %.1fs without new scripture",
                    timeout,
                )
                await self.clear_scripture()
            except asyncio.CancelledError:
                return

        try:
            self._scripture_auto_clear_task = asyncio.create_task(_auto_clear())
        except RuntimeError:
            self._scripture_auto_clear_task = None

    async def clear_scripture(self) -> None:
        self._scripture_seq += 1
        self._cancel_scripture_auto_clear()
        self.active_scripture = None
        self._active_scripture_key = None
        self._active_scripture_expires_at = None
        payload = {"type": "scripture_clear"}
        await self._broadcast_to_soundbooth_json(payload)
        await self._broadcast_to_listeners_json(payload)

    async def _resolve_and_emit_scripture(self, ref: BibleReference) -> None:
        session_id = self.session_id
        card = await self.scripture_resolver.resolve_for_live_card(ref)
        if not card:
            logger.info(
                "Scripture ref %s (%s) detected but could not resolve text",
                ref.canonical,
                self.direction,
            )
            return
        if self.session_id != session_id:
            return
        logger.info(
            "Emitting live scripture card: %s (%s, source=%s)",
            card.get("reference"),
            card.get("version"),
            card.get("source"),
        )
        self._scripture_seq += 1
        seq = self._scripture_seq
        self.active_scripture = card
        self._active_scripture_key = ref.query_ref
        self._schedule_scripture_auto_clear(seq)
        payload = {"type": "scripture_card", **card}
        if self.SCRIPTURE_AUTO_CLEAR_SECONDS > 0:
            payload["auto_clear_ms"] = max(
                1, int(round(float(self.SCRIPTURE_AUTO_CLEAR_SECONDS) * 1000))
            )
        await self._broadcast_to_soundbooth_json(payload)
        await self._broadcast_to_listeners_json(payload)

    def _maybe_detect_scripture(self, payload: dict[str, Any]) -> None:
        if not self.scripture_auto_detect:
            return
        ev_type = payload.get("type", "")
        if ev_type not in (
            "input_transcript",
            "input_transcript_replace",
            "output_transcript",
            "output_transcript_replace",
        ):
            return
        turn_id = payload.get("turn_id")
        if turn_id is None:
            return
        tid = int(turn_id)
        entry = self._history_by_turn.get(tid)
        if not entry:
            return

        now = time.monotonic()
        self._turn_updated_at[tid] = now

        # Build a rolling cross-turn window (last 3 turns within 18s) including tentative stash,
        # because Qwen3.8 fast-VAD often splits "创世纪" + "一章一到二节" or
        # "Romans" + "chapter eight." + "verses one, two, three." across adjacent turns!
        recent_entries = [
            e
            for e in list(self._history)[-3:]
            if (now - self._turn_updated_at.get(e["turn_id"], now)) <= 18.0
        ]
        if not recent_entries:
            recent_entries = [entry]

        recent_source = " ".join(
            f"{e.get('source_text', '')}{e.get('source_stash', '')}".strip()
            for e in recent_entries
            if (e.get("source_text") or e.get("source_stash"))
        )
        recent_target = " ".join(
            f"{e.get('target_text', '')}{e.get('stash_text', '')}".strip()
            for e in recent_entries
            if (e.get("target_text") or e.get("stash_text"))
        )

        # Scan both source & target rolling windows for explicit Bible references
        # (require_verse=False allows explicit chapter mentions like "创世记第一章" / "Genesis chapter 1"
        # while still safely ignoring bare book names like "John" or "Mark")
        refs = extract_bible_references(f"{recent_source}\n{recent_target}", require_verse=False)
        if not refs:
            return

        latest_ref = refs[-1]
        dedup_key = latest_ref.query_ref
        if self._active_scripture_key == dedup_key:
            return
        last_ts = self._last_scripture_emit.get(dedup_key, 0.0)
        if now - last_ts < 12.0:
            return
        self._last_scripture_emit[dedup_key] = now

        try:
            task = asyncio.create_task(self._resolve_and_emit_scripture(latest_ref))
            self._scripture_tasks.add(task)
            task.add_done_callback(self._scripture_tasks.discard)
        except RuntimeError:
            pass

    async def start_session(
        self,
        model: str,
        direction: str,
        transport: str = "websocket",
        source_ws: WebSocket | None = None,
    ) -> None:
        self.live = True
        self.paused = False
        self.session_id += 1
        self.model = model
        self.direction = direction if direction in DIRECTIONS else "zh-en"
        self.transport = transport
        self.active_turn_id = None
        self.active_source_ws = source_ws
        self._scripture_seq += 1
        self._cancel_scripture_auto_clear()
        self.active_scripture = None
        self._active_scripture_key = None
        self._active_scripture_expires_at = None
        self._last_scripture_emit.clear()
        self._history.clear()
        self._history_by_turn.clear()
        self._turn_updated_at.clear()
        await self._broadcast_to_listeners_json(self._session_state_payload())

    async def set_paused(self, paused: bool) -> None:
        self.paused = bool(paused)
        if self.paused:
            self.active_turn_id = None
        await self._broadcast_to_listeners_json(self._session_state_payload())

    async def stop_session(self, source_ws: WebSocket | None = None) -> None:
        if source_ws is not None and self.active_source_ws is not None and source_ws is not self.active_source_ws:
            return
        self.live = False
        self.paused = False
        self.active_turn_id = None
        self.active_source_ws = None
        await self._broadcast_to_listeners_json(self._session_state_payload())

    async def _broadcast_listener_count(self) -> None:
        payload = {"type": "listener_count", "count": self.listener_count}
        await self._broadcast_to_soundbooth_json(payload)
        await self._broadcast_to_listeners_json(payload)

    async def _broadcast_to_soundbooth_json(self, payload: dict[str, Any]) -> None:
        if not self._soundbooth:
            return
        text = json.dumps(payload, ensure_ascii=False)
        stale: list[WebSocket] = []
        for ws in list(self._soundbooth):
            try:
                await ws.send_text(text)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self._soundbooth.pop(ws, None)

    async def _broadcast_to_listeners_json(self, payload: dict[str, Any]) -> None:
        if not self._listeners:
            return
        text = json.dumps(payload, ensure_ascii=False)
        for q in list(self._listeners.values()):
            self._enqueue_listener(q, ("text", text))

    async def broadcast_audio(
        self,
        pcm_bytes: bytes,
        turn_id: int | None = None,
        sample_rate: int = 24000,
    ) -> None:
        if not pcm_bytes:
            return
        # 1. Soundbooth local WS playback (raw 24kHz Int16 PCM)
        stale: list[WebSocket] = []
        for ws, wants_audio in list(self._soundbooth.items()):
            if not wants_audio:
                continue
            try:
                await ws.send_bytes(pcm_bytes)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self._soundbooth.pop(ws, None)

        # 2. Congregation mobile listeners (7-byte header: uint8 codec + uint32 turnId + uint16 sampleRate):
        #    - <= 25 listeners: lossless Int16 PCM (codec 3) with exact sampleRate for 100% timbre & pitch parity
        #    - > 25 listeners: G.711 μ-law (codec 4, 2x smaller) with exact sampleRate to protect church Wi-Fi
        listener_count = len(self._listeners)
        if listener_count > 0:
            effective_turn = turn_id if turn_id is not None else (self.active_turn_id or 0)
            safe_rate = max(8000, min(48000, int(sample_rate or 24000)))
            usable = len(pcm_bytes) & ~1
            if usable > 0:
                clean_pcm = pcm_bytes[:usable]
                if listener_count <= self.PCM_LOSSLESS_MAX_LISTENERS:
                    frame = (
                        struct.pack(
                            "<BIH",
                            self.AUDIO_CODEC_PCM16_SR,
                            max(0, int(effective_turn)),
                            safe_rate,
                        )
                        + clean_pcm
                    )
                else:
                    ulaw_payload = pcm16_to_ulaw(clean_pcm)
                    frame = (
                        struct.pack(
                            "<BIH",
                            self.AUDIO_CODEC_ULAW_SR,
                            max(0, int(effective_turn)),
                            safe_rate,
                        )
                        + ulaw_payload
                    )
                for q in list(self._listeners.values()):
                    self._enqueue_listener(q, ("bytes", frame))

    async def broadcast_event(self, payload: dict[str, Any], include_soundbooth: bool = True) -> None:
        self._update_history_from_event(payload)
        self._maybe_detect_scripture(payload)
        if include_soundbooth:
            await self._broadcast_to_soundbooth_json(payload)
        ev_type = payload.get("type", "")
        if ev_type in _LISTENER_PUBLIC_EVENT_TYPES:
            await self._broadcast_to_listeners_json(payload)


_TRYCLOUDFLARE_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
_LHR_LIFE_RE = re.compile(r"https://[a-zA-Z0-9.-]+\.lhr\.life")


class CloudflaredTunnelManager:
    """
    Manages one-click 5G / cellular HTTPS+WSS public access for congregation phones:
      1. Named Cloudflare Tunnel (when CLOUDFLARE_TUNNEL_TOKEN + PUBLIC_BASE_URL are set in .env)
      2. Cloudflare Free Quick Tunnel (trycloudflare.com) with instant 429 fast-fail detection
      3. Automatic fallback to built-in SSH TLS tunnel (localhost.run -> *.lhr.life) when Cloudflare
         Quick Tunnel returns HTTP 429 rate-limit or cloudflared is unavailable
    """

    def __init__(self) -> None:
        self._proc: asyncio.subprocess.Process | None = None
        self._drain_task: asyncio.Task[None] | None = None
        self.url: str = ""
        self.provider: str = ""
        self._lock = asyncio.Lock()

    def find_binary(self) -> str | None:
        for candidate in (
            shutil.which("cloudflared"),
            shutil.which("cloudflared.exe"),
            "/opt/homebrew/bin/cloudflared",
            "/usr/local/bin/cloudflared",
            str(BASE_DIR / ".venv" / "bin" / "cloudflared"),
            str(BASE_DIR / ".venv" / "Scripts" / "cloudflared.exe"),
            r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
            r"C:\Program Files\cloudflared\cloudflared.exe",
        ):
            if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
        return None

    def find_ssh_binary(self) -> str | None:
        for candidate in (
            shutil.which("ssh"),
            shutil.which("ssh.exe"),
            "/usr/bin/ssh",
            r"C:\Windows\System32\OpenSSH\ssh.exe",
        ):
            if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
        return None

    def is_installed(self) -> bool:
        return self.find_binary() is not None or self.find_ssh_binary() is not None

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def _spawn_and_capture_url(
        self,
        cmd: list[str],
        url_re: re.Pattern[str],
        timeout: float,
        provider_name: str,
    ) -> str:
        await self._stop_unlocked()

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._proc = proc
        self.url = ""
        self.provider = provider_name

        found_event = asyncio.Event()
        recent_lines: deque[str] = deque(maxlen=15)

        async def drain(stream: asyncio.StreamReader | None) -> None:
            if stream is None:
                return
            try:
                while True:
                    line_bytes = await stream.readline()
                    if not line_bytes:
                        break
                    text = line_bytes.decode("utf-8", errors="ignore").strip()
                    if text:
                        recent_lines.append(text)
                        match = url_re.search(text)
                        if match and not self.url:
                            self.url = match.group(0)
                            found_event.set()
            except asyncio.CancelledError:
                return
            except Exception:
                return

        async def drain_all() -> None:
            await asyncio.gather(
                drain(proc.stderr),
                drain(proc.stdout),
                return_exceptions=True,
            )

        self._drain_task = asyncio.create_task(drain_all())

        # Race URL discovery against early process exit (e.g. Cloudflare 429 fails in <1s!)
        url_waiter = asyncio.create_task(found_event.wait())
        exit_waiter = asyncio.create_task(proc.wait())
        try:
            done, pending = await asyncio.wait(
                {url_waiter, exit_waiter},
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

            if self.url:
                return self.url

            # Give drain a tiny moment to flush final stderr lines on early exit
            await asyncio.sleep(0.05)
            detail = " | ".join(list(recent_lines)[-3:])
            await self._stop_unlocked()
            if exit_waiter in done:
                raise RuntimeError(f"{provider_name} 提前退出：{detail or f'exit {proc.returncode}'}")
            raise RuntimeError(f"{provider_name} 启动超时：{detail or '请检查网络连接'}")
        except BaseException:
            url_waiter.cancel()
            exit_waiter.cancel()
            raise

    async def start(self, port: int = 8765, timeout: float = 18.0) -> str:
        async with self._lock:
            if self.is_running() and self.url:
                broadcast_hub.public_url = self.url
                return self.url

            # 1. Production Named Cloudflare Tunnel (permanent church domain, never 429 rate-limited)
            cf_token = os.getenv("CLOUDFLARE_TUNNEL_TOKEN", "").strip()
            cf_bin = self.find_binary()
            if cf_token and cf_bin:
                fixed_base = os.getenv("PUBLIC_BASE_URL", "").strip()
                await self._stop_unlocked()
                proc = await asyncio.create_subprocess_exec(
                    cf_bin,
                    "tunnel",
                    "--no-autoupdate",
                    "run",
                    "--token",
                    cf_token,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                self._proc = proc
                self.provider = "cloudflare-named"
                self.url = fixed_base or broadcast_hub.public_url
                if self.url:
                    broadcast_hub.public_url = self.url
                logger.info("Named Cloudflare Tunnel started (fixed URL=%s)", self.url or "(configured in dashboard)")
                return self.url

            errors: list[str] = []

            # 2. Primary free tunnel: Cloudflare Quick Tunnel (fast-fails immediately on HTTP 429)
            if cf_bin:
                try:
                    url = await self._spawn_and_capture_url(
                        [cf_bin, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                        _TRYCLOUDFLARE_RE,
                        timeout=timeout,
                        provider_name="Cloudflare Quick Tunnel",
                    )
                    broadcast_hub.public_url = url
                    logger.info("Cloudflare 5G Quick Tunnel active: %s -> http://127.0.0.1:%d", url, port)
                    return url
                except RuntimeError as exc:
                    errors.append(str(exc))
                    logger.warning("Cloudflare Quick Tunnel unavailable, trying fallback: %s", exc)

            # 3. Automatic fallback: localhost.run SSH TLS tunnel (works natively on macOS & Windows 10/11)
            ssh_bin = self.find_ssh_binary()
            if ssh_bin:
                try:
                    url = await self._spawn_and_capture_url(
                        [
                            ssh_bin,
                            "-T",
                            "-o",
                            "StrictHostKeyChecking=no",
                            "-o",
                            f"UserKnownHostsFile={os.devnull}",
                            "-o",
                            "ServerAliveInterval=30",
                            "-o",
                            "ConnectTimeout=10",
                            "-R",
                            f"80:127.0.0.1:{port}",
                            "nokey@localhost.run",
                        ],
                        _LHR_LIFE_RE,
                        timeout=timeout,
                        provider_name="localhost.run 备用隧道",
                    )
                    broadcast_hub.public_url = url
                    logger.info("Fallback 5G Tunnel (localhost.run) active: %s -> http://127.0.0.1:%d", url, port)
                    return url
                except RuntimeError as exc:
                    errors.append(str(exc))
                    logger.warning("Fallback localhost.run tunnel failed: %s", exc)

            if not cf_bin and not ssh_bin:
                raise RuntimeError("本机未找到 cloudflared 或 ssh，无法建立 5G 公网隧道。")
            raise RuntimeError("；".join(errors) or "无法建立 5G 公网隧道，请稍后重试。")

    async def _stop_unlocked(self) -> None:
        old_url = self.url
        self.url = ""
        self.provider = ""
        if self._proc is not None:
            proc = self._proc
            self._proc = None
            if proc.returncode is None:
                try:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        if self._drain_task is not None:
            self._drain_task.cancel()
            try:
                await self._drain_task
            except asyncio.CancelledError:
                pass
            self._drain_task = None
        if old_url and broadcast_hub.public_url == old_url:
            broadcast_hub.public_url = os.getenv("PUBLIC_BASE_URL", "").strip()

    async def stop(self) -> None:
        async with self._lock:
            await self._stop_unlocked()


# Global Mode 2 broadcast hub & 5G public tunnel manager
tunnel_manager = CloudflaredTunnelManager()
broadcast_hub = BroadcastHub()


class TranscriptLogger:
    """Writes live bilingual sermon transcripts to logs/ when enabled."""

    def __init__(
        self,
        enabled: bool = True,
        model_id: str = "",
        direction: str = "zh-en",
    ) -> None:
        self.enabled = enabled
        self.path: Path | None = None
        if enabled:
            try:
                LOGS_DIR.mkdir(parents=True, exist_ok=True)
                stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                self.path = LOGS_DIR / f"sermon_{direction}_{stamp}.txt"
                header = (
                    f"# Sermon Live Translation Transcript\n"
                    f"# Started: {datetime.datetime.now().isoformat(timespec='seconds')}\n"
                    f"# Model: {model_id}\n"
                    f"# Direction: {direction}\n\n"
                )
                self.path.write_text(header, encoding="utf-8")
            except OSError as exc:
                logger.warning("Transcript file logging disabled (non-writable logs dir): %s", exc)
                self.enabled = False
                self.path = None

    def log(self, speaker: str, text: str) -> None:
        if not self.enabled or not self.path or not text.strip():
            return
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        try:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(f"[{ts}] {speaker}: {text.strip()}\n")
        except OSError:
            self.enabled = False


class QwenLiveTranslationBridge:
    """Manages an Alibaba Cloud Model Studio (DashScope) Qwen3.8-LiveTranslate session."""

    def __init__(
        self,
        hub: BroadcastHub,
        api_key: str,
        model_id: str,
        direction: str,
        region: str,
        workspace_id: str,
        voice_mode: str,
        vad_mode: str,
        phrases: dict[str, str],
        save_transcript: bool,
        custom_voice_id: str = "",
    ) -> None:
        self.hub = hub
        self.api_key = api_key
        self.model_id = model_id
        self.direction = direction
        self.dir_spec = get_direction_spec(direction)
        self.region = region if region in DASHSCOPE_REGIONS else "cn-beijing"
        self.workspace_id = workspace_id.strip()
        self.voice_mode = voice_mode
        self.vad_mode = vad_mode
        self.custom_voice_id = custom_voice_id.strip()
        self.phrases = phrases
        self.metrics = SessionMetrics(model=model_id, region=self.region)
        self.transcript_logger = TranscriptLogger(
            enabled=save_transcript,
            model_id=model_id,
            direction=direction,
        )

        self._audio_queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=200)
        self._stop_event = asyncio.Event()
        self._runner_task: asyncio.Task[None] | None = None
        self._turn_id: int = 1

    def start(self) -> None:
        self._runner_task = asyncio.create_task(self._run_loop())

    async def push_audio(self, pcm_bytes: bytes) -> None:
        if self._stop_event.is_set():
            return
        if self._audio_queue.full():
            try:
                self._audio_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        await self._audio_queue.put(pcm_bytes)

    async def notify_audio_pause(self) -> None:
        # Qwen3.8 speaker_detection VAD gracefully handles silence without explicit commit
        return

    async def stop(self) -> None:
        self._stop_event.set()
        try:
            self._audio_queue.put_nowait(None)
        except asyncio.QueueFull:
            pass
        if self._runner_task:
            self._runner_task.cancel()
            try:
                await self._runner_task
            except asyncio.CancelledError:
                pass

    async def _run_loop(self) -> None:
        ws_url = build_qwen_ws_url(
            region=self.region,
            workspace_id=self.workspace_id,
            model_id=self.model_id,
        )
        headers: dict[str, str] = {"Authorization": f"Bearer {self.api_key}"}
        if self.workspace_id:
            headers["X-DashScope-WorkSpace"] = self.workspace_id

        consecutive_errors = 0
        while not self._stop_event.is_set():
            try:
                reg_label = DASHSCOPE_REGIONS[self.region]["label"]
                await self.hub.broadcast_event(
                    {
                        "type": "status",
                        "state": "connecting",
                        "message": f"正在连接 {self.model_id}（{self.dir_spec['label']} · {reg_label}）...",
                    }
                )

                async with websockets.connect(
                    ws_url,
                    additional_headers=headers,
                    open_timeout=15,
                    ping_interval=20,
                    ping_timeout=20,
                    max_size=16 * 1024 * 1024,
                ) as qwen_ws:
                    # 1. Wait for initial session.created
                    first_raw = await asyncio.wait_for(qwen_ws.recv(), timeout=15)
                    first_ev = json.loads(first_raw)
                    if first_ev.get("type") == "error":
                        err_info = first_ev.get("error", {})
                        raise RuntimeError(
                            err_info.get("message") or str(first_ev)
                        )

                    # 2. Send mandatory session.update before streaming any audio
                    update_payload = build_qwen_session_update(
                        direction=self.direction,
                        voice_mode=self.voice_mode,
                        phrases=self.phrases,
                        vad_mode=self.vad_mode,
                        custom_voice_id=self.custom_voice_id,
                    )
                    await qwen_ws.send(json.dumps(update_payload, ensure_ascii=False))

                    # 3. Wait for session.updated acknowledgment
                    ack_raw = await asyncio.wait_for(qwen_ws.recv(), timeout=15)
                    ack_ev = json.loads(ack_raw)
                    if ack_ev.get("type") == "error":
                        err_info = ack_ev.get("error", {})
                        raise RuntimeError(
                            err_info.get("message") or str(ack_ev)
                        )

                    consecutive_errors = 0
                    phrase_count = len(self.phrases)
                    await self.hub.broadcast_event(
                        {
                            "type": "status",
                            "state": "live",
                            "model": self.model_id,
                            "direction": self.direction,
                            "log_file": str(self.transcript_logger.path.name)
                            if self.transcript_logger.path
                            else None,
                            "message": f"Qwen3.8 实时翻译已连接（{self.dir_spec['label']} · 已加载 {phrase_count} 条术语）",
                        }
                    )

                    sender = asyncio.create_task(self._send_loop(qwen_ws))
                    receiver = asyncio.create_task(self._receive_loop(qwen_ws))
                    stats_reporter = asyncio.create_task(self._stats_loop())

                    done, pending = await asyncio.wait(
                        {sender, receiver, stats_reporter},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)

                    for task in done:
                        exc = task.exception()
                        if exc and not isinstance(exc, asyncio.CancelledError):
                            raise exc

                    if not self._stop_event.is_set():
                        self.metrics.reconnect_count += 1
                        logger.info(
                            "Qwen3.8 WebSocket closed by server; reconnecting (count=%d)",
                            self.metrics.reconnect_count,
                        )
                        await asyncio.sleep(1.0)
                        continue

            except asyncio.CancelledError:
                break
            except Exception as exc:
                consecutive_errors += 1
                err_msg = str(exc)
                logger.exception("Qwen3.8 LiveTranslate error: %s", err_msg)

                lower_err = err_msg.lower()
                is_fatal = any(
                    keyword in lower_err
                    for keyword in (
                        "invalidapikey",
                        "api key",
                        "api_key",
                        "401",
                        "403",
                        "unauthorized",
                        "forbidden",
                        "invalid_value",
                        "workspace",
                    )
                )

                await self.hub.broadcast_event(
                    {
                        "type": "error",
                        "fatal": is_fatal or consecutive_errors >= 3,
                        "message": f"Qwen3.8 实时连接异常：{err_msg}",
                    }
                )

                if is_fatal or consecutive_errors >= 3 or self._stop_event.is_set():
                    break

                await asyncio.sleep(min(2.0 * consecutive_errors, 5.0))

        await self.hub.broadcast_event(
            {
                "type": "status",
                "state": "stopped",
                "stats": self.metrics.estimate_cost(),
                "message": "翻译会话已结束",
            }
        )

    async def _send_loop(self, qwen_ws: Any) -> None:
        while not self._stop_event.is_set():
            try:
                chunk = await asyncio.wait_for(self._audio_queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue

            if chunk is None:
                return

            self.metrics.input_audio_bytes += len(chunk)
            await qwen_ws.send(
                json.dumps(
                    {
                        "type": "input_audio_buffer.append",
                        "audio": base64.b64encode(chunk).decode("ascii"),
                    }
                )
            )

    async def _receive_loop(self, qwen_ws: Any) -> None:
        src_tag = self.dir_spec["source_lang_tag"]
        tgt_tag = self.dir_spec["target_lang_tag"]
        input_buf: list[str] = []
        output_buf: list[str] = []
        last_sent_audio_turn_id: int | None = None
        turn_has_output = False
        turn_saw_audio_transcript = False

        # Qwen3.8 LiveTranslate reports session-cumulative usage per connection;
        # snapshot prior connection totals so reconnects add cleanly without double-counting.
        base_in_tok = self.metrics.reported_prompt_tokens
        base_out_tok = self.metrics.reported_response_tokens
        base_text_out = self.metrics.reported_text_output_tokens
        base_audio_out = self.metrics.reported_audio_output_tokens

        async for raw_msg in qwen_ws:
            if self._stop_event.is_set():
                return
            if not isinstance(raw_msg, str):
                continue

            try:
                ev = json.loads(raw_msg)
            except json.JSONDecodeError:
                continue

            ev_type = ev.get("type", "")

            if ev_type == "error":
                err_info = ev.get("error", {})
                err_text = err_info.get("message") or str(ev)
                await self.hub.broadcast_event(
                    {
                        "type": "error",
                        "fatal": False,
                        "message": f"Qwen3.8 服务端提示：{err_text}",
                    }
                )
                continue

            # 1. Translated PCM audio stream (24kHz 16-bit mono)
            if ev_type == "response.audio.delta":
                b64_delta = ev.get("delta", "")
                if b64_delta:
                    audio_bytes = base64.b64decode(b64_delta)
                    if last_sent_audio_turn_id != self._turn_id:
                        await self.hub.broadcast_event(
                            {"type": "audio_turn", "turn_id": self._turn_id}
                        )
                        last_sent_audio_turn_id = self._turn_id
                    turn_has_output = True
                    self.metrics.output_audio_bytes += len(audio_bytes)
                    await self.hub.broadcast_audio(audio_bytes, turn_id=self._turn_id)
                continue

            # 2. Translated target subtitle stream (supports both text+stash and delta)
            if ev_type in ("response.audio_transcript.text", "response.text.text"):
                confirmed = ev.get("text") or ""
                stash = ev.get("stash") or ""
                if confirmed or stash:
                    turn_saw_audio_transcript = True
                    turn_has_output = True
                    output_buf.clear()
                    output_buf.append(confirmed + stash)
                    await self.hub.broadcast_event(
                        {
                            "type": "output_transcript_replace",
                            "turn_id": self._turn_id,
                            "text": confirmed,
                            "stash": stash,
                        }
                    )
                continue

            if ev_type == "response.audio_transcript.delta":
                delta = ev.get("delta", "")
                if delta:
                    turn_saw_audio_transcript = True
                    turn_has_output = True
                    output_buf.append(delta)
                    await self.hub.broadcast_event(
                        {
                            "type": "output_transcript",
                            "turn_id": self._turn_id,
                            "text": delta,
                        }
                    )
                continue

            if ev_type == "response.text.delta" and not turn_saw_audio_transcript:
                delta = ev.get("delta", "")
                if delta:
                    turn_has_output = True
                    output_buf.append(delta)
                    await self.hub.broadcast_event(
                        {
                            "type": "output_transcript",
                            "turn_id": self._turn_id,
                            "text": delta,
                        }
                    )
                continue

            # 3. Source speech ASR transcript events (supports text+stash, delta, completed)
            if ev_type == "conversation.item.input_audio_transcription.text":
                confirmed = ev.get("text") or ""
                stash = ev.get("stash") or ""
                if confirmed or stash:
                    input_buf.clear()
                    input_buf.append(confirmed + stash)
                    await self.hub.broadcast_event(
                        {
                            "type": "input_transcript_replace",
                            "turn_id": self._turn_id,
                            "text": confirmed,
                            "stash": stash,
                        }
                    )
                continue

            if ev_type in (
                "conversation.item.input_audio_transcription.delta",
                "input_audio_transcription.delta",
            ):
                delta = ev.get("delta") or ev.get("text") or ""
                if delta:
                    input_buf.append(delta)
                    await self.hub.broadcast_event(
                        {
                            "type": "input_transcript",
                            "turn_id": self._turn_id,
                            "text": delta,
                        }
                    )
                continue

            if ev_type == "conversation.item.input_audio_transcription.completed":
                completed = ev.get("transcript") or ev.get("text") or ""
                if completed:
                    input_buf.clear()
                    input_buf.append(completed)
                    await self.hub.broadcast_event(
                        {
                            "type": "input_transcript_replace",
                            "turn_id": self._turn_id,
                            "text": completed,
                            "stash": "",
                        }
                    )
                continue

            # 4. Turn completion & usage reporting
            if ev_type == "response.done":
                resp_obj = ev.get("response") or {}
                usage = resp_obj.get("usage") or ev.get("usage") or {}
                if usage:
                    in_details = (
                        usage.get("input_tokens_details")
                        or usage.get("input_token_details")
                        or {}
                    )
                    out_details = (
                        usage.get("output_tokens_details")
                        or usage.get("output_token_details")
                        or {}
                    )
                    in_audio = int(in_details.get("audio_tokens") or 0)
                    in_tok = in_audio or int(usage.get("input_tokens") or 0)
                    out_tok = int(usage.get("output_tokens") or 0)
                    text_out = int(out_details.get("text_tokens") or 0)
                    audio_out = int(out_details.get("audio_tokens") or 0)
                    if in_tok:
                        self.metrics.reported_prompt_tokens = max(
                            self.metrics.reported_prompt_tokens, base_in_tok + in_tok
                        )
                    if out_tok:
                        self.metrics.reported_response_tokens = max(
                            self.metrics.reported_response_tokens, base_out_tok + out_tok
                        )
                    if text_out:
                        self.metrics.reported_text_output_tokens = max(
                            self.metrics.reported_text_output_tokens, base_text_out + text_out
                        )
                    if audio_out:
                        self.metrics.reported_audio_output_tokens = max(
                            self.metrics.reported_audio_output_tokens, base_audio_out + audio_out
                        )

                if input_buf:
                    self.transcript_logger.log(src_tag, "".join(input_buf))
                    input_buf.clear()
                if output_buf:
                    self.transcript_logger.log(tgt_tag, "".join(output_buf))
                    output_buf.clear()

                await self.hub.broadcast_event(
                    {"type": "turn_complete", "turn_id": self._turn_id}
                )
                if turn_has_output:
                    self._turn_id += 1
                    turn_has_output = False
                    turn_saw_audio_transcript = False
                    last_sent_audio_turn_id = None

    async def _stats_loop(self) -> None:
        while not self._stop_event.is_set():
            await asyncio.sleep(2.0)
            await self.hub.broadcast_event(
                {
                    "type": "stats",
                    "stats": self.metrics.estimate_cost(),
                }
            )


class LiveTranslationBridge:
    """Manages a resilient Google Gemini Live API session with automatic resumption."""

    def __init__(
        self,
        hub: BroadcastHub,
        api_key: str,
        model_id: str,
        direction: str,
        system_instruction: str,
        echo_target_language: bool,
        compression_trigger_tokens: int,
        compression_target_tokens: int,
        save_transcript: bool,
    ) -> None:
        self.hub = hub
        self.api_key = api_key
        self.model_id = model_id
        self.direction = direction
        self.dir_spec = get_direction_spec(direction)
        self.system_instruction = system_instruction
        self.echo_target_language = echo_target_language
        self.compression_trigger_tokens = compression_trigger_tokens
        self.compression_target_tokens = compression_target_tokens
        self.metrics = SessionMetrics(model=model_id)
        self.transcript_logger = TranscriptLogger(
            enabled=save_transcript,
            model_id=model_id,
            direction=direction,
        )

        self._audio_queue: asyncio.Queue[bytes | str | None] = asyncio.Queue(maxsize=200)
        self._stop_event = asyncio.Event()
        self._resumption_handle: str | None = None
        self._runner_task: asyncio.Task[None] | None = None
        self._turn_id: int = 1

    def start(self) -> None:
        self._runner_task = asyncio.create_task(self._run_loop())

    async def push_audio(self, pcm_bytes: bytes) -> None:
        if self._stop_event.is_set():
            return
        if self._audio_queue.full():
            try:
                self._audio_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        await self._audio_queue.put(pcm_bytes)

    async def notify_audio_pause(self) -> None:
        if not self._stop_event.is_set():
            await self._audio_queue.put("AUDIO_STREAM_END")

    async def stop(self) -> None:
        self._stop_event.set()
        try:
            self._audio_queue.put_nowait(None)
        except asyncio.QueueFull:
            pass
        if self._runner_task:
            self._runner_task.cancel()
            try:
                await self._runner_task
            except asyncio.CancelledError:
                pass

    async def _run_loop(self) -> None:
        client = genai.Client(
            api_key=self.api_key,
            http_options={"api_version": "v1beta"},
        )

        consecutive_errors = 0
        while not self._stop_event.is_set():
            config = build_live_config(
                model_id=self.model_id,
                system_instruction=self.system_instruction,
                echo_target_language=self.echo_target_language,
                compression_trigger_tokens=self.compression_trigger_tokens,
                compression_target_tokens=self.compression_target_tokens,
                resumption_handle=self._resumption_handle,
                direction=self.direction,
            )

            try:
                await self.hub.broadcast_event(
                    {
                        "type": "status",
                        "state": "connecting",
                        "message": (
                            "正在无缝重连 Gemini Live 会话..."
                            if self._resumption_handle
                            else f"正在连接 {self.model_id}（{self.dir_spec['label']}）..."
                        ),
                    }
                )

                async with client.aio.live.connect(
                    model=self.model_id,
                    config=config,
                ) as session:
                    consecutive_errors = 0
                    await self.hub.broadcast_event(
                        {
                            "type": "status",
                            "state": "live",
                            "model": self.model_id,
                            "direction": self.direction,
                            "log_file": str(self.transcript_logger.path.name)
                            if self.transcript_logger.path
                            else None,
                            "message": f"实时翻译已连接（{self.dir_spec['label']}）",
                        }
                    )

                    reconnect_requested = asyncio.Event()
                    sender = asyncio.create_task(
                        self._send_loop(session, reconnect_requested)
                    )
                    receiver = asyncio.create_task(
                        self._receive_loop(session, reconnect_requested)
                    )
                    stats_reporter = asyncio.create_task(
                        self._stats_loop(reconnect_requested)
                    )

                    done, pending = await asyncio.wait(
                        {sender, receiver, stats_reporter},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)

                    for task in done:
                        exc = task.exception()
                        if exc and not isinstance(exc, asyncio.CancelledError):
                            raise exc

                    if reconnect_requested.is_set() and not self._stop_event.is_set():
                        self.metrics.reconnect_count += 1
                        logger.info(
                            "Reconnecting Live API session cleanly (count=%d)",
                            self.metrics.reconnect_count,
                        )
                        continue

            except asyncio.CancelledError:
                break
            except Exception as exc:
                consecutive_errors += 1
                err_msg = str(exc)
                logger.exception("Gemini Live session error: %s", err_msg)

                lower_err = err_msg.lower()
                is_fatal = any(
                    keyword in lower_err
                    for keyword in (
                        "api key",
                        "api_key",
                        "permission",
                        "unauthorized",
                        "401",
                        "403",
                        "invalid argument",
                        "not found",
                    )
                )

                await self.hub.broadcast_event(
                    {
                        "type": "error",
                        "fatal": is_fatal or consecutive_errors >= 3,
                        "message": f"Gemini Live 连接异常：{err_msg}",
                    }
                )

                if is_fatal or consecutive_errors >= 3 or self._stop_event.is_set():
                    break

                if consecutive_errors >= 2:
                    self._resumption_handle = None

                await asyncio.sleep(min(2.0 * consecutive_errors, 5.0))

        await self.hub.broadcast_event(
            {
                "type": "status",
                "state": "stopped",
                "stats": self.metrics.estimate_cost(),
                "message": "翻译会话已结束",
            }
        )

    async def _send_loop(
        self,
        session: Any,
        reconnect_requested: asyncio.Event,
    ) -> None:
        while not self._stop_event.is_set() and not reconnect_requested.is_set():
            try:
                item = await asyncio.wait_for(self._audio_queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue

            if item is None:
                return

            if item == "AUDIO_STREAM_END":
                await session.send_realtime_input(audio_stream_end=True)
                continue

            self.metrics.input_audio_bytes += len(item)
            await session.send_realtime_input(
                audio=types.Blob(data=item, mime_type="audio/pcm;rate=16000")
            )

    async def _receive_loop(
        self,
        session: Any,
        reconnect_requested: asyncio.Event,
    ) -> None:
        input_buf: list[str] = []
        output_buf: list[str] = []
        rolling_output_window = ""
        last_sent_audio_turn_id: int | None = None
        turn_has_output = False
        last_output_text_at: float = 0.0
        src_tag = self.dir_spec["source_lang_tag"]
        tgt_tag = self.dir_spec["target_lang_tag"]

        def drain_audio_queue() -> None:
            while not self._audio_queue.empty():
                try:
                    self._audio_queue.get_nowait()
                except asyncio.QueueEmpty:
                    break

        def flush_logs() -> None:
            if input_buf:
                self.transcript_logger.log(src_tag, "".join(input_buf))
                input_buf.clear()
            if output_buf:
                self.transcript_logger.log(tgt_tag, "".join(output_buf))
                output_buf.clear()

        async def advance_segment() -> None:
            nonlocal turn_has_output, last_sent_audio_turn_id
            flush_logs()
            await self.hub.broadcast_event(
                {"type": "turn_complete", "turn_id": self._turn_id}
            )
            if turn_has_output:
                self._turn_id += 1
                turn_has_output = False
                last_sent_audio_turn_id = None

        try:
            # IMPORTANT: google-genai's AsyncSession.receive() breaks after each
            # turn_complete / interaction_complete, so we MUST loop across turns!
            while not self._stop_event.is_set() and not reconnect_requested.is_set():
                got_any = False
                async for response in session.receive():
                    got_any = True
                    if self._stop_event.is_set():
                        return

                    resumption = getattr(response, "session_resumption_update", None)
                    if resumption and getattr(resumption, "resumable", False) and getattr(
                        resumption, "new_handle", None
                    ):
                        self._resumption_handle = resumption.new_handle

                    go_away = getattr(response, "go_away", None)
                    if go_away:
                        time_left = getattr(go_away, "time_left", None)
                        await self.hub.broadcast_event(
                            {
                                "type": "go_away",
                                "time_left": str(time_left) if time_left is not None else "",
                                "message": "服务端即将轮换连接，正在准备无缝恢复会话...",
                            }
                        )
                        reconnect_requested.set()
                        return

                    usage = getattr(response, "usage_metadata", None)
                    if usage:
                        prompt_tokens = getattr(usage, "prompt_token_count", None) or 0
                        response_tokens = getattr(usage, "response_token_count", None) or 0
                        if prompt_tokens:
                            self.metrics.reported_prompt_tokens += int(prompt_tokens)
                        if response_tokens:
                            self.metrics.reported_response_tokens += int(response_tokens)

                    content = getattr(response, "server_content", None)
                    if not content:
                        continue

                    model_turn = getattr(content, "model_turn", None)
                    if model_turn and getattr(model_turn, "parts", None):
                        for part in model_turn.parts:
                            inline_data = getattr(part, "inline_data", None)
                            if inline_data and getattr(inline_data, "data", None):
                                if last_sent_audio_turn_id != self._turn_id:
                                    await self.hub.broadcast_event(
                                        {
                                            "type": "audio_turn",
                                            "turn_id": self._turn_id,
                                        }
                                    )
                                    last_sent_audio_turn_id = self._turn_id
                                turn_has_output = True
                                audio_bytes = inline_data.data
                                self.metrics.output_audio_bytes += len(audio_bytes)
                                await self.hub.broadcast_audio(audio_bytes, turn_id=self._turn_id)

                    in_tr = getattr(content, "input_transcription", None)
                    if in_tr and getattr(in_tr, "text", None):
                        text = in_tr.text
                        input_buf.append(text)
                        await self.hub.broadcast_event(
                            {
                                "type": "input_transcript",
                                "turn_id": self._turn_id,
                                "text": text,
                            }
                        )

                    out_tr = getattr(content, "output_transcription", None)
                    if out_tr and getattr(out_tr, "text", None):
                        now_mono = time.monotonic()
                        # Natural speech pause (>= 2.2s gap) starts a fresh paragraph cleanly
                        if (
                            output_buf
                            and last_output_text_at > 0
                            and (now_mono - last_output_text_at) >= 2.2
                        ):
                            await advance_segment()

                        last_output_text_at = now_mono
                        incoming = out_tr.text
                        rolling_output_window = (rolling_output_window + incoming)[-600:]
                        if detect_repetition_loop(rolling_output_window):
                            logger.warning(
                                "Detected Gemini Live Translate repetition loop; resetting session cleanly"
                            )
                            self._resumption_handle = None
                            drain_audio_queue()
                            await advance_segment()
                            await self.hub.broadcast_event(
                                {"type": "interrupted", "turn_id": self._turn_id}
                            )
                            reconnect_requested.set()
                            return

                        combined = "".join(output_buf) + incoming
                        split_idx = find_sentence_split_index(combined, self.direction)

                        if split_idx is not None:
                            prev_len = len("".join(output_buf))
                            # Part of incoming that finishes the current paragraph
                            cut_in_incoming = max(0, split_idx - prev_len)
                            head = incoming[:cut_in_incoming]
                            tail = incoming[cut_in_incoming:].lstrip()

                            if head:
                                output_buf.append(head)
                                turn_has_output = True
                                await self.hub.broadcast_event(
                                    {
                                        "type": "output_transcript",
                                        "turn_id": self._turn_id,
                                        "text": head,
                                    }
                                )

                            await advance_segment()

                            if tail:
                                output_buf.append(tail)
                                turn_has_output = True
                                await self.hub.broadcast_event(
                                    {
                                        "type": "output_transcript",
                                        "turn_id": self._turn_id,
                                        "text": tail,
                                    }
                                )
                        else:
                            output_buf.append(incoming)
                            turn_has_output = True
                            await self.hub.broadcast_event(
                                {
                                    "type": "output_transcript",
                                    "turn_id": self._turn_id,
                                    "text": incoming,
                                }
                            )

                    if getattr(content, "interrupted", False):
                        flush_logs()
                        await self.hub.broadcast_event(
                            {"type": "interrupted", "turn_id": self._turn_id}
                        )
                        if turn_has_output:
                            self._turn_id += 1
                            turn_has_output = False
                            last_sent_audio_turn_id = None

                    if getattr(content, "turn_complete", False) or getattr(
                        content, "generation_complete", False
                    ):
                        await advance_segment()

                if not got_any:
                    # Underlying WebSocket closed cleanly
                    return
        finally:
            flush_logs()

    async def _stats_loop(self, reconnect_requested: asyncio.Event) -> None:
        while not self._stop_event.is_set() and not reconnect_requested.is_set():
            await asyncio.sleep(2.0)
            await self.hub.broadcast_event(
                {
                    "type": "stats",
                    "stats": self.metrics.estimate_cost(),
                }
            )


async def homepage(request: Request) -> Response:
    if not is_local_admin_request(request):
        return RedirectResponse(url="/listen", status_code=302)
    return FileResponse(STATIC_DIR / "index.html")


async def host_page(_request: Request) -> FileResponse:
    return FileResponse(STATIC_DIR / "host.html")


async def listen_page(_request: Request) -> FileResponse:
    return FileResponse(STATIC_DIR / "listen.html")


async def service_worker(_request: Request) -> FileResponse:
    return FileResponse(
        STATIC_DIR / "sw.js",
        media_type="application/javascript",
        headers={
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        },
    )


async def favicon(_request: Request) -> FileResponse:
    return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")


async def api_health(_request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


async def api_host_status(request: Request) -> JSONResponse:
    is_local = is_local_admin_request(request)
    return JSONResponse(
        {
            "authorized": is_authorized_host(request),
            "is_local": is_local,
            "host_pin_configured": bool(os.getenv("HOST_PIN", "").strip()),
        }
    )


async def api_host_login(request: Request) -> JSONResponse:
    expected_pin = os.getenv("HOST_PIN", "").strip()
    if is_local_admin_request(request):
        return JSONResponse({"status": "ok", "authorized": True, "is_local": True})
    if not expected_pin:
        return JSONResponse(
            {
                "error": "服务端尚未配置 HOST_PIN 主持人口令。请在云平台环境变量中设置 HOST_PIN 后再从手机主持。"
            },
            status_code=403,
        )
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "无效的请求"}, status_code=400)

    provided = str(payload.get("pin") or "").strip()
    if not provided or not hmac.compare_digest(provided, expected_pin):
        return JSONResponse({"error": "主持人口令不正确"}, status_code=401)

    token = _compute_host_session_token(expected_pin)
    is_https = (
        request.url.scheme == "https"
        or (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower() == "https"
    )
    resp = JSONResponse({"status": "ok", "authorized": True, "is_local": False})
    resp.set_cookie(
        key=HOST_SESSION_COOKIE,
        value=token,
        max_age=7 * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )
    return resp


async def api_host_logout(_request: Request) -> JSONResponse:
    resp = JSONResponse({"status": "ok", "authorized": False})
    resp.delete_cookie(key=HOST_SESSION_COOKIE, path="/")
    return resp


async def api_config(request: Request) -> JSONResponse:
    if not is_authorized_host(request):
        return JSONResponse({"error": "需要音控台本机访问或主持人口令登录"}, status_code=403)
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    has_gemini_key = bool(
        gemini_key and gemini_key != "your_google_ai_studio_api_key_here"
    )
    dashscope_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    has_dashscope_key = bool(
        dashscope_key and dashscope_key != "your_dashscope_api_key_here"
    )
    default_region = os.getenv("DASHSCOPE_REGION", "cn-beijing").strip() or "cn-beijing"
    if default_region not in DASHSCOPE_REGIONS:
        default_region = "cn-beijing"

    return JSONResponse(
        {
            "has_env_api_key": has_gemini_key,
            "has_env_gemini_key": has_gemini_key,
            "has_env_dashscope_key": has_dashscope_key,
            "has_env_workspace_id": bool(os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip()),
            "has_env_esv_key": bool(os.getenv("ESV_API_KEY", "").strip()),
            "has_env_api_bible_key": bool(os.getenv("API_BIBLE_KEY", "").strip()),
            "default_model": DEFAULT_MODEL_ID,
            "default_direction": "zh-en",
            "default_bible_version": "ESV",
            "default_dashscope_region": default_region,
            "models": list(MODELS.values()),
            "directions": list(DIRECTIONS.values()),
            "bible_versions": BIBLE_VERSIONS,
            "dashscope_regions": list(DASHSCOPE_REGIONS.values()),
            "qwen_voice_modes": QWEN_VOICE_MODES,
            "qwen_vad_modes": QWEN_VAD_MODES,
            "qwen_transport_modes": QWEN_TRANSPORT_MODES,
            "default_rules": DEFAULT_SERMON_RULES_ZH_EN,
            "defaults": {
                "echo_target_language": False,
                "compression_trigger_tokens": 4500,
                "compression_target_tokens": 2500,
                "save_transcript": True,
                "qwen_voice_mode": "clone_once",
                "qwen_vad_mode": "sermon_fast",
                "qwen_transport_mode": "webrtc",
            },
        }
    )


async def ws_translate(websocket: WebSocket) -> None:
    if not is_authorized_host(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    hub = broadcast_hub
    hub.register(websocket, wants_audio=True)
    bridge: LiveTranslationBridge | QwenLiveTranslationBridge | None = None

    try:
        await websocket.send_text(
            json.dumps({"type": "listener_count", "count": hub.listener_count})
        )
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break

            if message.get("bytes") is not None:
                if bridge:
                    await bridge.push_audio(message["bytes"])
                continue

            raw_text = message.get("text")
            if not raw_text:
                continue

            try:
                payload = json.loads(raw_text)
            except json.JSONDecodeError:
                await websocket.send_text(
                    json.dumps(
                        {"type": "error", "fatal": False, "message": "无效的 JSON 消息"}
                    )
                )
                continue

            msg_type = payload.get("type")

            if msg_type == "set_monitor_audio":
                hub.register(websocket, wants_audio=bool(payload.get("enabled", True)))
                continue

            if msg_type == "start":
                if bridge:
                    await bridge.stop()
                    bridge = None

                wants_audio = not bool(payload.get("mute_soundbooth_audio", False))
                hub.register(websocket, wants_audio=wants_audio)

                model_id = payload.get("model") or DEFAULT_MODEL_ID
                if model_id not in MODELS:
                    model_id = DEFAULT_MODEL_ID
                model_spec = MODELS[model_id]

                direction = payload.get("direction") or "zh-en"
                if direction not in DIRECTIONS:
                    direction = "zh-en"

                save_transcript = bool(payload.get("save_transcript", True))
                scene_mode = (
                    "meeting"
                    if str(payload.get("scene_mode") or "").strip().lower() == "meeting"
                    else "sermon"
                )
                bible_version = (payload.get("bible_version") or "ESV").strip().upper()
                scripture_passage = "" if scene_mode == "meeting" else (payload.get("scripture_passage") or "")
                scripture_auto_detect = (
                    False
                    if scene_mode == "meeting"
                    else bool(payload.get("scripture_auto_detect", True))
                )
                hub.configure_scripture(
                    bible_version=bible_version,
                    scripture_passage=scripture_passage,
                    auto_detect=scripture_auto_detect,
                    direction=direction,
                )

                if model_spec["provider"] == "dashscope":
                    dashscope_key = (
                        (payload.get("dashscope_api_key") or "").strip()
                        or os.getenv("DASHSCOPE_API_KEY", "").strip()
                    )
                    if not dashscope_key or dashscope_key == "your_dashscope_api_key_here":
                        await websocket.send_text(
                            json.dumps(
                                {
                                    "type": "error",
                                    "fatal": True,
                                    "message": "未检测到 DASHSCOPE_API_KEY。请在页面设置中填入，或在项目根目录 .env 文件中配置。",
                                },
                                ensure_ascii=False,
                            )
                        )
                        continue

                    region = (
                        (payload.get("dashscope_region") or "").strip()
                        or os.getenv("DASHSCOPE_REGION", "cn-beijing").strip()
                        or "cn-beijing"
                    )
                    workspace_id = (
                        (payload.get("dashscope_workspace_id") or "").strip()
                        or os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip()
                    )
                    voice_mode = payload.get("qwen_voice_mode") or "clone_once"
                    vad_mode = payload.get("qwen_vad_mode") or "sermon_fast"
                    custom_voice_id = (payload.get("qwen_custom_voice_id") or "").strip()
                    phrases = parse_glossary_phrases(
                        payload.get("glossary"),
                        payload.get("sermon_context"),
                    )
                    if scripture_passage:
                        try:
                            scripture_phrases = await hub.scripture_resolver.build_qwen_scripture_phrases(
                                scripture_passage, direction=direction
                            )
                            if scripture_phrases:
                                phrases.update(scripture_phrases)
                                logger.info(
                                    "Injected %d CUV<->English scripture phrase pairs into Qwen WS session",
                                    len(scripture_phrases),
                                )
                        except Exception as exc:
                            logger.warning("Failed to build Qwen WS scripture phrases: %s", exc)

                    await hub.start_session(
                        model=model_id,
                        direction=direction,
                        transport="websocket",
                        source_ws=websocket,
                    )
                    bridge = QwenLiveTranslationBridge(
                        hub=hub,
                        api_key=dashscope_key,
                        model_id=model_id,
                        direction=direction,
                        region=region,
                        workspace_id=workspace_id,
                        voice_mode=voice_mode,
                        vad_mode=vad_mode,
                        phrases=phrases,
                        save_transcript=save_transcript,
                        custom_voice_id=custom_voice_id,
                    )
                    bridge.start()
                else:
                    gemini_key = (
                        (payload.get("api_key") or "").strip()
                        or os.getenv("GEMINI_API_KEY", "").strip()
                    )
                    if not gemini_key or gemini_key == "your_google_ai_studio_api_key_here":
                        await websocket.send_text(
                            json.dumps(
                                {
                                    "type": "error",
                                    "fatal": True,
                                    "message": "未检测到 GEMINI_API_KEY。请在页面设置中填入，或在项目根目录 .env 文件中配置。",
                                },
                                ensure_ascii=False,
                            )
                        )
                        continue

                    system_instruction = build_system_instruction(
                        model_id=model_id,
                        custom_rules=payload.get("rules"),
                        sermon_context=payload.get("sermon_context"),
                        direction=direction,
                        bible_version=bible_version,
                        scripture_passage=scripture_passage,
                        scene_mode=scene_mode,
                    )

                    await hub.start_session(
                        model=model_id,
                        direction=direction,
                        transport="websocket",
                        source_ws=websocket,
                    )
                    bridge = LiveTranslationBridge(
                        hub=hub,
                        api_key=gemini_key,
                        model_id=model_id,
                        direction=direction,
                        system_instruction=system_instruction,
                        echo_target_language=bool(payload.get("echo_target_language", False)),
                        compression_trigger_tokens=int(
                            payload.get("compression_trigger_tokens", 4500)
                        ),
                        compression_target_tokens=int(
                            payload.get("compression_target_tokens", 2500)
                        ),
                        save_transcript=save_transcript,
                    )
                    bridge.start()

            elif msg_type == "pause":
                if bridge:
                    await bridge.notify_audio_pause()
                    await hub.set_paused(True)
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "status",
                                "state": "paused",
                                "message": "已暂停收音（唱诗/祷告静音中，不发送音频）",
                            },
                            ensure_ascii=False,
                        )
                    )

            elif msg_type == "resume":
                if bridge:
                    await hub.set_paused(False)
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "status",
                                "state": "live",
                                "message": "已恢复实时收音翻译",
                            },
                            ensure_ascii=False,
                        )
                    )

            elif msg_type == "stop":
                if bridge:
                    await bridge.stop()
                    bridge = None
                await hub.stop_session(source_ws=websocket)

    except WebSocketDisconnect:
        logger.info("Soundbooth client disconnected")
    finally:
        if bridge:
            await bridge.stop()
        await hub.stop_session(source_ws=websocket)
        hub.unregister(websocket)


async def api_qwen_webrtc_sdp(request: Request) -> JSONResponse:
    """Proxy WebRTC Offer/Answer SDP exchange to Alibaba Cloud Model Studio."""
    if not is_authorized_host(request):
        return JSONResponse({"error": "需要音控台本机访问或主持人口令登录"}, status_code=403)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "无效的请求体（需要 JSON）"}, status_code=400)

    offer_sdp = (payload.get("sdp") or "").strip()
    if not offer_sdp:
        return JSONResponse({"error": "缺少 WebRTC Offer SDP"}, status_code=400)

    model_id = payload.get("model") or DEFAULT_QWEN_MODEL_ID
    if model_id not in MODELS or MODELS[model_id]["provider"] != "dashscope":
        model_id = DEFAULT_QWEN_MODEL_ID

    direction = payload.get("direction") or "zh-en"
    if direction not in DIRECTIONS:
        direction = "zh-en"
    dir_spec = get_direction_spec(direction)

    api_key = (
        (payload.get("dashscope_api_key") or "").strip()
        or os.getenv("DASHSCOPE_API_KEY", "").strip()
    )
    if not api_key or api_key == "your_dashscope_api_key_here":
        return JSONResponse(
            {"error": "未检测到 DASHSCOPE_API_KEY，请在页面设置或 .env 中配置。"},
            status_code=400,
        )

    region = (
        (payload.get("dashscope_region") or "").strip()
        or os.getenv("DASHSCOPE_REGION", "cn-beijing").strip()
        or "cn-beijing"
    )
    workspace_id = (
        (payload.get("dashscope_workspace_id") or "").strip()
        or os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip()
    )

    try:
        webrtc_url = build_qwen_webrtc_url(
            region=region,
            workspace_id=workspace_id,
            model_id=model_id,
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)

    voice_mode = payload.get("qwen_voice_mode") or "clone_once"
    vad_mode = payload.get("qwen_vad_mode") or "sermon_fast"
    custom_voice_id = (payload.get("qwen_custom_voice_id") or "").strip()
    phrases = parse_glossary_phrases(
        payload.get("glossary"),
        payload.get("sermon_context"),
    )
    scripture_passage = (payload.get("scripture_passage") or "").strip()
    scripture_phrase_count = 0
    if scripture_passage:
        try:
            scripture_phrases = await broadcast_hub.scripture_resolver.build_qwen_scripture_phrases(
                scripture_passage, direction=direction
            )
            if scripture_phrases:
                phrases.update(scripture_phrases)
                scripture_phrase_count = len(scripture_phrases)
                logger.info(
                    "Injected %d CUV<->English scripture phrase pairs into Qwen WebRTC session",
                    scripture_phrase_count,
                )
        except Exception as exc:
            logger.warning("Failed to build Qwen WebRTC scripture phrases: %s", exc)

    session_update = build_qwen_session_update(
        direction=direction,
        voice_mode=voice_mode,
        phrases=phrases,
        vad_mode=vad_mode,
        custom_voice_id=custom_voice_id,
    )

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/sdp",
    }

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                webrtc_url,
                headers=headers,
                content=offer_sdp.encode("utf-8"),
            )
    except httpx.HTTPError as exc:
        return JSONResponse(
            {"error": f"连接阿里云 WebRTC 网关失败（请检查 Workspace ID 是否正确）：{exc}"},
            status_code=502,
        )

    if resp.status_code >= 400:
        detail = resp.text.strip()[:400] or f"HTTP {resp.status_code}"
        return JSONResponse(
            {"error": f"阿里云 WebRTC SDP 交换被拒绝 ({resp.status_code})：{detail}"},
            status_code=resp.status_code,
        )

    answer_sdp = resp.text
    log_file: str | None = None
    if bool(payload.get("save_transcript", True)):
        tl = TranscriptLogger(enabled=True, model_id=f"{model_id} (WebRTC)", direction=direction)
        log_file = tl.path.name if tl.path else None

    return JSONResponse(
        {
            "answer_sdp": answer_sdp,
            "session_update": session_update,
            "phrase_count": len(phrases),
            "scripture_phrase_count": scripture_phrase_count,
            "direction_label": dir_spec["label"],
            "log_file": log_file,
        }
    )


def update_env_var(key_name: str, value: str, env_path: Path | None = None) -> None:
    """Persist or clear a single environment variable in local .env and os.environ."""
    target = env_path or ENV_FILE
    clean_val = value.strip()

    if clean_val:
        os.environ[key_name] = clean_val
    else:
        os.environ.pop(key_name, None)

    lines: list[str] = []
    if target.exists():
        lines = target.read_text(encoding="utf-8").splitlines()

    prefix = f"{key_name}="
    replaced = False
    new_lines: list[str] = []
    for line in lines:
        if line.startswith(prefix):
            new_lines.append(f"{prefix}{clean_val}")
            replaced = True
        else:
            new_lines.append(line)

    if not replaced:
        new_lines.append(f"{prefix}{clean_val}")

    target.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


async def api_keys(request: Request) -> JSONResponse:
    """Save or clear GEMINI_API_KEY / DASHSCOPE_API_KEY locally in .env."""
    if not is_local_admin_request(request):
        return JSONResponse({"error": "仅限本机音控台访问"}, status_code=403)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "无效的 JSON 请求"}, status_code=400)

    provider = (payload.get("provider") or "").strip().lower()
    action = (payload.get("action") or "").strip().lower()
    key_map = {
        "gemini": "GEMINI_API_KEY",
        "dashscope": "DASHSCOPE_API_KEY",
        "workspace_id": "DASHSCOPE_WORKSPACE_ID",
        "api_bible": "API_BIBLE_KEY",
    }
    if provider not in key_map:
        return JSONResponse({"error": "不支持的 provider"}, status_code=400)
    if action not in ("save", "clear"):
        return JSONResponse({"error": "不支持的 action"}, status_code=400)

    env_key_name = key_map[provider]
    if action == "clear":
        update_env_var(env_key_name, "")
    else:
        api_key = (payload.get("api_key") or "").strip()
        if not api_key:
            return JSONResponse({"error": "配置值不能为空"}, status_code=400)
        update_env_var(env_key_name, api_key)

    gemini_val = os.getenv("GEMINI_API_KEY", "").strip()
    dashscope_val = os.getenv("DASHSCOPE_API_KEY", "").strip()
    workspace_val = os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip()
    api_bible_val = os.getenv("API_BIBLE_KEY", "").strip()
    return JSONResponse(
        {
            "status": "ok",
            "provider": provider,
            "action": action,
            "has_env_gemini_key": bool(
                gemini_val and gemini_val != "your_google_ai_studio_api_key_here"
            ),
            "has_env_dashscope_key": bool(
                dashscope_val and dashscope_val != "your_dashscope_api_key_here"
            ),
            "has_env_workspace_id": bool(workspace_val),
            "has_env_api_bible_key": bool(api_bible_val),
        }
    )


async def api_transcript_log(request: Request) -> JSONResponse:
    """Append a finalized bilingual line from a WebRTC session to its logs/ file."""
    if not is_local_admin_request(request):
        return JSONResponse({"error": "仅限本机音控台访问"}, status_code=403)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid json"}, status_code=400)

    log_file = os.path.basename((payload.get("log_file") or "").strip())
    speaker = (payload.get("speaker") or "").strip()
    text = (payload.get("text") or "").strip()
    if not log_file or not log_file.startswith("sermon_") or not log_file.endswith(".txt"):
        return JSONResponse({"error": "invalid log_file"}, status_code=400)
    if not speaker or not text:
        return JSONResponse({"status": "skipped"})

    target_path = (LOGS_DIR / log_file).resolve()
    if target_path.parent != LOGS_DIR.resolve():
        return JSONResponse({"error": "invalid path"}, status_code=400)

    ts = datetime.datetime.now().strftime("%H:%M:%S")
    with target_path.open("a", encoding="utf-8") as fh:
        fh.write(f"[{ts}] {speaker}: {text}\n")
    return JSONResponse({"status": "ok"})


async def api_broadcast_status(request: Request) -> JSONResponse:
    """Return current Mode 2/3 broadcast status (public fields + host/admin fields when authorized)."""
    is_host = is_authorized_host(request)
    req_port = request.url.port or int(os.getenv("PORT", "8765"))
    inferred = infer_public_origin(request)
    return JSONResponse(
        broadcast_hub.build_status_snapshot(
            include_admin=is_host,
            port=req_port,
            inferred_origin=inferred,
        )
    )


async def api_broadcast_settings(request: Request) -> JSONResponse:
    """Update Mode 2/3 room PIN or public tunnel URL from the soundbooth or authorized mobile host."""
    if not is_authorized_host(request):
        return JSONResponse({"error": "需要音控台本机访问或主持人口令登录"}, status_code=403)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "无效的 JSON 请求"}, status_code=400)

    is_local = is_local_admin_request(request)

    if "room_pin" in payload:
        pin = str(payload.get("room_pin") or "").strip()
        if pin and (len(pin) < 4 or len(pin) > 12 or not re.fullmatch(r"[A-Za-z0-9]+", pin)):
            return JSONResponse(
                {"error": "房间口令需为 4–12 位数字或字母，或留空关闭口令验证"},
                status_code=400,
            )
        broadcast_hub.room_pin = pin
        if is_local:
            update_env_var("LISTENER_PIN", pin)

    if "public_url" in payload and is_local:
        pub = str(payload.get("public_url") or "").strip()
        if pub and not re.match(r"^https?://", pub, re.IGNORECASE):
            pub = f"https://{pub}"
        if pub and len(pub) > 300:
            return JSONResponse({"error": "公网地址过长"}, status_code=400)
        broadcast_hub.public_url = pub.rstrip("/")
        update_env_var("PUBLIC_BASE_URL", broadcast_hub.public_url)

    req_port = request.url.port or int(os.getenv("PORT", "8765"))
    return JSONResponse(
        broadcast_hub.build_status_snapshot(
            include_admin=True,
            port=req_port,
            inferred_origin=infer_public_origin(request),
        )
    )


async def api_qrcode(request: Request) -> Response:
    """Generate an offline crisp SVG QR code for congregation phones to scan."""
    raw_url = (request.query_params.get("url") or "").strip()
    if not raw_url:
        req_port = request.url.port or int(os.getenv("PORT", "8765"))
        raw_url = broadcast_hub.build_status_snapshot(
            include_admin=True,
            port=req_port,
            inferred_origin=infer_public_origin(request),
        )["effective_listen_url"]

    if not raw_url.startswith(("http://", "https://")) or len(raw_url) > 512:
        return JSONResponse({"error": "无效的二维码 URL"}, status_code=400)

    qr = segno.make(raw_url, error="M")
    buf = io.BytesIO()
    qr.save(buf, kind="svg", scale=7, border=2, dark="#0f172a", light="#ffffff")
    return Response(
        content=buf.getvalue(),
        media_type="image/svg+xml",
        headers={"Cache-Control": "no-store"},
    )


async def ws_broadcast(websocket: WebSocket) -> None:
    """
    Authorized host uplink WebSocket used by Qwen3.8 WebRTC mode to feed
    translated 24kHz PCM audio + live captions into BroadcastHub for N congregation phones.
    """
    if not is_authorized_host(websocket):
        await websocket.close(code=4403)
        return

    await websocket.accept()
    broadcast_hub.register(websocket, wants_audio=False)

    try:
        await websocket.send_text(
            json.dumps({"type": "listener_count", "count": broadcast_hub.listener_count})
        )
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break

            raw_bytes = message.get("bytes")
            if raw_bytes is not None:
                if len(raw_bytes) >= 8:
                    turn_id, sample_rate = struct.unpack("<IH", raw_bytes[:6])
                    pcm_bytes = raw_bytes[6:]
                    await broadcast_hub.broadcast_audio(
                        pcm_bytes,
                        turn_id=turn_id or None,
                        sample_rate=sample_rate or 24000,
                    )
                continue

            raw_text = message.get("text")
            if not raw_text:
                continue

            try:
                payload = json.loads(raw_text)
            except json.JSONDecodeError:
                continue

            msg_type = payload.get("type")
            if msg_type == "broadcast_start":
                b_direction = payload.get("direction") or "zh-en"
                broadcast_hub.configure_scripture(
                    bible_version=(payload.get("bible_version") or "ESV").strip().upper(),
                    scripture_passage=payload.get("scripture_passage") or "",
                    auto_detect=bool(payload.get("scripture_auto_detect", True)),
                    direction=b_direction,
                )
                await broadcast_hub.start_session(
                    model=payload.get("model") or DEFAULT_MODEL_ID,
                    direction=b_direction,
                    transport=payload.get("transport") or "webrtc",
                    source_ws=websocket,
                )
            elif msg_type == "pause_state":
                await broadcast_hub.set_paused(bool(payload.get("paused")))
            elif msg_type == "broadcast_stop":
                await broadcast_hub.stop_session(source_ws=websocket)
            elif msg_type in _LISTENER_PUBLIC_EVENT_TYPES:
                await broadcast_hub.broadcast_event(payload, include_soundbooth=False)

    except WebSocketDisconnect:
        logger.info("Soundbooth WebRTC broadcast uplink disconnected")
    finally:
        await broadcast_hub.stop_session(source_ws=websocket)
        broadcast_hub.unregister(websocket)


async def ws_listen(websocket: WebSocket) -> None:
    """Congregation mobile listener WebSocket: streams live translated audio + captions."""
    await websocket.accept()

    expected_pin = broadcast_hub.room_pin
    provided_pin = (websocket.query_params.get("pin") or "").strip()
    if expected_pin and provided_pin != expected_pin:
        await websocket.send_text(
            json.dumps(
                {
                    "type": "auth_required",
                    "message": "请输入音控台显示的房间口令",
                },
                ensure_ascii=False,
            )
        )
        await websocket.close(code=4401)
        return

    queue = await broadcast_hub.register_listener(websocket)

    async def writer_loop() -> None:
        try:
            while True:
                kind, data = await queue.get()
                if kind == "bytes":
                    await websocket.send_bytes(data)
                else:
                    await websocket.send_text(data)
        except Exception:
            return

    writer_task: asyncio.Task[None] | None = None
    try:
        # Send welcome state + rolling recent caption history immediately
        await websocket.send_text(
            json.dumps(broadcast_hub.build_welcome_payload(), ensure_ascii=False)
        )
        writer_task = asyncio.create_task(writer_loop())

        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            raw_text = message.get("text")
            if raw_text:
                try:
                    req = json.loads(raw_text)
                    if req.get("type") == "ping":
                        await websocket.send_text(json.dumps({"type": "pong"}))
                except json.JSONDecodeError:
                    pass
    except WebSocketDisconnect:
        pass
    finally:
        if writer_task:
            writer_task.cancel()
            try:
                await writer_task
            except asyncio.CancelledError:
                pass
        await broadcast_hub.unregister_listener(websocket)


async def api_broadcast_tunnel_start(request: Request) -> JSONResponse:
    """Start a free Cloudflare Quick Tunnel so phones on 5G cellular can connect via HTTPS/WSS."""
    if not is_local_admin_request(request):
        return JSONResponse({"error": "仅限本机音控台访问"}, status_code=403)
    req_port = request.url.port or int(os.getenv("PORT", "8765"))
    try:
        await tunnel_manager.start(port=req_port)
    except Exception as exc:
        logger.exception("Failed to start Cloudflare 5G tunnel: %s", exc)
        return JSONResponse({"error": f"启动 5G 公网隧道失败：{exc}"}, status_code=500)
    return JSONResponse(
        broadcast_hub.build_status_snapshot(include_admin=True, port=req_port)
    )


async def api_broadcast_tunnel_stop(request: Request) -> JSONResponse:
    """Stop the running Cloudflare Quick Tunnel and fall back to LAN Wi-Fi."""
    if not is_local_admin_request(request):
        return JSONResponse({"error": "仅限本机音控台访问"}, status_code=403)
    await tunnel_manager.stop()
    req_port = request.url.port or int(os.getenv("PORT", "8765"))
    return JSONResponse(
        broadcast_hub.build_status_snapshot(include_admin=True, port=req_port)
    )


async def api_scripture_fetch(request: Request) -> JSONResponse:
    """Fetch English Bible passage text for 1-click preload before a sermon."""
    if not is_authorized_host(request):
        return JSONResponse({"error": "需要音控台本机访问或主持人口令登录"}, status_code=403)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "无效的 JSON 请求"}, status_code=400)

    ref_str = (payload.get("reference") or "").strip()
    version = (payload.get("version") or "ESV").strip().upper()
    direction = (payload.get("direction") or "zh-en").strip().lower()
    if not ref_str:
        return JSONResponse({"error": "请输入经文引用（如 罗马书 8:1-4 或 Romans 8:1-4）"}, status_code=400)

    try:
        data = await broadcast_hub.scripture_resolver.fetch_many_remote(
            ref_str, version, direction=direction
        )
        return JSONResponse(data)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


async def api_scripture_clear(request: Request) -> JSONResponse:
    """Clear the active live scripture card across soundbooth and all listener phones."""
    if not is_authorized_host(request):
        return JSONResponse({"error": "需要音控台本机访问或主持人口令登录"}, status_code=403)
    await broadcast_hub.clear_scripture()
    return JSONResponse({"status": "ok"})


GITHUB_REPO_OWNER = "boyang0830"
GITHUB_REPO_NAME = "sermon-live-translator"
GITHUB_MAIN_ZIP_URL = (
    f"https://github.com/{GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME}/archive/refs/heads/main.zip"
)
GITHUB_LATEST_COMMIT_API = (
    f"https://api.github.com/repos/{GITHUB_REPO_OWNER}/{GITHUB_REPO_NAME}/commits/main"
)
_UPDATE_PRESERVE_NAMES = frozenset(
    {".env", ".venv", "logs", ".git", "__pycache__", ".pytest_cache"}
)


def _get_local_git_sha(base_dir: Path) -> str | None:
    if not (base_dir / ".git").exists() or not shutil.which("git"):
        return None
    try:
        proc = subprocess.run(
            ["git", "-C", str(base_dir), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            sha = proc.stdout.strip()
            return sha or None
    except Exception:
        pass
    return None


def _file_sha256(path: Path) -> str:
    if not path.exists():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _apply_zip_bytes_update(zip_bytes: bytes, base_dir: Path) -> int:
    """Extract GitHub archive ZIP over base_dir while preserving local .env, .venv, logs, .git."""
    copied = 0
    with tempfile.TemporaryDirectory(prefix="sermon-update-") as tmp:
        tmp_path = Path(tmp)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            zf.extractall(tmp_path)
            if os.name != "nt":
                for info in zf.infolist():
                    unix_mode = (info.external_attr >> 16) & 0o777
                    if unix_mode:
                        extracted = tmp_path / info.filename
                        if extracted.exists() and not extracted.is_symlink():
                            try:
                                extracted.chmod(unix_mode)
                            except OSError:
                                pass
        roots = [p for p in tmp_path.iterdir() if p.is_dir()]
        src_root = roots[0] if len(roots) == 1 else tmp_path
        for item in src_root.iterdir():
            if item.name in _UPDATE_PRESERVE_NAMES:
                continue
            dest = base_dir / item.name
            if item.is_dir():
                shutil.copytree(item, dest, dirs_exist_ok=True)
            else:
                shutil.copy2(item, dest)
                if os.name != "nt" and dest.suffix in (".sh", ".command"):
                    try:
                        dest.chmod(dest.stat().st_mode | 0o755)
                    except OSError:
                        pass
            copied += 1
    return copied


def _find_uv_binary() -> str | None:
    candidates = [
        shutil.which("uv"),
        str(Path.home() / ".local" / "bin" / "uv"),
        str(Path.home() / ".local" / "bin" / "uv.exe"),
        str(Path.home() / ".cargo" / "bin" / "uv"),
        str(Path.home() / ".cargo" / "bin" / "uv.exe"),
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return None


def _sync_python_deps(base_dir: Path) -> None:
    req_file = base_dir / "requirements.txt"
    if not req_file.exists():
        return
    uv_bin = _find_uv_binary()
    if uv_bin:
        proc = subprocess.run(
            [uv_bin, "pip", "install", "--python", sys.executable, "-r", str(req_file)],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if proc.returncode == 0:
            return
    proc = subprocess.run(
        [sys.executable, "-m", "pip", "install", "-r", str(req_file)],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"更新 Python 依赖失败：{proc.stderr.strip() or proc.stdout.strip()}")


async def perform_self_update(base_dir: Path | None = None) -> dict[str, Any]:
    """Pull latest code from GitHub (git pull or ZIP overlay) and refresh deps if requirements changed."""
    target_dir = base_dir or BASE_DIR
    req_before = _file_sha256(target_dir / "requirements.txt")
    method = "zip"
    changed = True

    if (target_dir / ".git").exists() and shutil.which("git"):
        before_sha = _get_local_git_sha(target_dir)
        proc = await asyncio.to_thread(
            subprocess.run,
            ["git", "-C", str(target_dir), "pull", "--ff-only"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode != 0:
            err_detail = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(f"Git 更新失败（可能存在本地未提交改动或网络异常）：{err_detail}")
        after_sha = _get_local_git_sha(target_dir)
        method = "git"
        changed = bool(after_sha and before_sha and after_sha != before_sha)
    else:
        async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as client:
            resp = await client.get(GITHUB_MAIN_ZIP_URL)
            resp.raise_for_status()
            zip_bytes = resp.content
        await asyncio.to_thread(_apply_zip_bytes_update, zip_bytes, target_dir)
        method = "zip"
        changed = True

    req_after = _file_sha256(target_dir / "requirements.txt")
    deps_updated = False
    if req_after and req_after != req_before:
        await asyncio.to_thread(_sync_python_deps, target_dir)
        deps_updated = True

    return {
        "method": method,
        "changed": changed,
        "deps_updated": deps_updated,
        "current_sha": _get_local_git_sha(target_dir),
    }


async def api_system_update_status(request: Request) -> JSONResponse:
    """Check local version vs latest GitHub main commit (local soundbooth only)."""
    if not is_local_admin_request(request):
        return JSONResponse({"error": "仅限本机音控台访问"}, status_code=403)

    current_sha = await asyncio.to_thread(_get_local_git_sha, BASE_DIR)
    install_mode = "git" if current_sha else "zip"
    latest_sha: str | None = None
    latest_message = ""
    try:
        async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
            resp = await client.get(
                GITHUB_LATEST_COMMIT_API,
                headers={"Accept": "application/vnd.github+json"},
            )
            if resp.status_code == 200:
                data = resp.json()
                full_sha = str(data.get("sha") or "")
                latest_sha = full_sha[:7] if full_sha else None
                latest_message = (
                    str((data.get("commit") or {}).get("message") or "").splitlines()[0][:80]
                )
    except Exception:
        pass

    update_available: bool | None = None
    if current_sha and latest_sha:
        update_available = not latest_sha.startswith(current_sha) and not current_sha.startswith(latest_sha)

    return JSONResponse(
        {
            "install_mode": install_mode,
            "current_sha": current_sha,
            "latest_sha": latest_sha,
            "latest_message": latest_message,
            "update_available": update_available,
            "supervised": os.getenv("SERMON_SUPERVISED") == "1",
        }
    )


async def api_system_update(request: Request) -> JSONResponse:
    """One-click self-update from GitHub main branch (local soundbooth only)."""
    if not is_local_admin_request(request):
        return JSONResponse({"error": "仅限本机音控台访问"}, status_code=403)
    if broadcast_hub.live:
        return JSONResponse(
            {"error": "当前正在进行实时翻译，请先点击「停止」后再执行一键更新。"},
            status_code=409,
        )

    try:
        result = await perform_self_update(BASE_DIR)
    except Exception as exc:
        logger.exception("Self-update failed: %s", exc)
        return JSONResponse({"error": str(exc)}, status_code=500)

    if not result["changed"]:
        return JSONResponse(
            {
                "status": "up_to_date",
                "message": "当前已经是最新版本，无需重启。",
                **result,
            }
        )

    supervised = os.getenv("SERMON_SUPERVISED") == "1"
    if supervised:
        async def _delayed_restart() -> None:
            await asyncio.sleep(0.8)
            os._exit(42)

        asyncio.create_task(_delayed_restart())
        return JSONResponse(
            {
                "status": "restarting",
                "message": "已拉取最新版本，正在自动重启本地服务...",
                **result,
            }
        )

    return JSONResponse(
        {
            "status": "updated",
            "message": "已拉取最新版本！请重启本地服务以生效。",
            **result,
        }
    )


MEETING_SINGLE_PASS_MAX_CHARS = 28000
MEETING_CHUNK_MAX_CHARS = 22000
MEETING_CHUNK_OVERLAP_LINES = 4
MEETING_TRANSLATE_CHUNK_MAX_CHARS = 20000
_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_LATIN_CHAR_RE = re.compile(r"[A-Za-z]")
_TIME_PREFIX_RE = re.compile(r"^(\[\d{1,2}:\d{2}(?::\d{2})?\]\s*)(.*)$")


def compact_meeting_transcript(transcript: str, language: str = "zh") -> str:
    """
    Remove redundant bilingual duplication (`[HH:MM] source  ||  target`) before AI summarization
    so 3-4 hour meetings keep 100% of spoken content at ~30% of the raw character footprint.
    """
    lang = (language or "zh").strip().lower()
    raw = (transcript or "").strip()
    if not raw:
        return ""

    out_lines: list[str] = []
    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if "||" not in line:
            out_lines.append(line)
            continue

        prefix = ""
        body = line
        m = _TIME_PREFIX_RE.match(line)
        if m:
            prefix, body = m.group(1), m.group(2)

        parts = [p.strip() for p in body.split("||", 1)]
        left = parts[0] if len(parts) > 0 else ""
        right = parts[1] if len(parts) > 1 else ""
        if not left or not right:
            out_lines.append(f"{prefix}{left or right}")
            continue
        if left.lower() == right.lower():
            out_lines.append(f"{prefix}{left}")
            continue

        if lang == "bilingual":
            out_lines.append(line)
            continue

        left_cjk = len(_CJK_CHAR_RE.findall(left))
        right_cjk = len(_CJK_CHAR_RE.findall(right))
        if lang == "zh":
            if left_cjk > 0 and right_cjk == 0:
                chosen = left
            elif right_cjk > 0 and left_cjk == 0:
                chosen = right
            elif left_cjk > 0 and right_cjk > 0:
                chosen = left if left_cjk >= right_cjk else right
            else:
                # English-only turn during a Chinese meeting: preserve original utterance
                chosen = left
            out_lines.append(f"{prefix}{chosen}")
        elif lang == "en":
            left_latin = len(_LATIN_CHAR_RE.findall(left))
            right_latin = len(_LATIN_CHAR_RE.findall(right))
            if right_latin > 0 and right_cjk == 0 and left_cjk > 0:
                chosen = right
            elif left_latin > 0 and left_cjk == 0 and right_cjk > 0:
                chosen = left
            elif right_latin > left_latin:
                chosen = right
            else:
                chosen = left
            out_lines.append(f"{prefix}{chosen}")
        else:
            out_lines.append(line)

    return "\n".join(out_lines)


def split_transcript_into_chunks(
    transcript: str,
    *,
    max_chars: int = MEETING_CHUNK_MAX_CHARS,
    overlap_lines: int = MEETING_CHUNK_OVERLAP_LINES,
) -> list[str]:
    """Split a long meeting transcript cleanly along line boundaries with slight overlap."""
    text = (transcript or "").strip()
    if not text:
        return []
    limit = max(1000, int(max_chars))
    if len(text) <= limit:
        return [text]

    raw_lines = [ln for ln in text.splitlines() if ln.strip()]
    # Expand any single overlong line (e.g. unformatted pasted paragraph) without losing chars
    lines: list[str] = []
    for ln in raw_lines:
        if len(ln) <= limit:
            lines.append(ln)
        else:
            start = 0
            while start < len(ln):
                lines.append(ln[start : start + limit])
                start += limit

    chunks: list[str] = []
    idx = 0
    n = len(lines)
    safe_overlap = max(0, int(overlap_lines))
    while idx < n:
        cur: list[str] = []
        cur_len = 0
        start_idx = idx
        while idx < n:
            ln = lines[idx]
            add_len = len(ln) + (1 if cur else 0)
            if cur and cur_len + add_len > limit:
                break
            cur.append(ln)
            cur_len += add_len
            idx += 1
        chunks.append("\n".join(cur))
        if idx >= n:
            break
        if safe_overlap > 0 and idx - start_idx > safe_overlap:
            idx = idx - safe_overlap
    return chunks


def _meeting_language_template(
    language: str,
    meeting_title: str = "",
    meeting_date: str = "",
) -> tuple[str, str]:
    """Return (lang_instruction, template_block) for meeting minutes prompts."""
    lang = (language or "bilingual").strip().lower()
    if lang not in ("bilingual", "zh", "en"):
        lang = "bilingual"

    date_str = (meeting_date or "").strip() or datetime.date.today().isoformat()
    title_str = (meeting_title or "").strip() or "执事会会议纪要"

    if lang == "zh":
        lang_instruction = (
            "请全程使用简洁、自然、端庄的【简体中文】输出，参考教会执事会纪要风格，"
            "纯文本排版（不要使用 #、##、** 等 Markdown 符号或代码块围栏），方便直接复制到微信群、Word 或邮件发送。"
        )
        template_block = f"""请参考以下教会执事会纪要风格输出（可根据实际讨论灵活调整，不要死板凑条，也不要输出多余寒暄或 Markdown 符号）：

{title_str}
{date_str}

现场出席：（从记录或背景中提取，未提及留空即可）
线上出席：（未提及留空即可）
请假/缺席：（未提及留空即可）
记录人：（未提及留空即可）

1. （按讨论议题顺序编号整理：使用「XX牧师」「XX弟兄」「XX姊妹」等教会自然称呼，简洁记录分享内容、具体金额、日期安排与执事会共识/决议；若某一议题含多项内容，可用 1) 2) 及 • 分层列出）
2. ...

待办事项：
- 【负责人（未提及填待定）】具体待办事项（时间节点，未提及可省略）"""
    elif lang == "en":
        lang_instruction = (
            "Write the entire meeting minutes in clear, concise, natural church American English "
            "(plain text only—no Markdown #, ##, ** symbols, or code fences), ready to paste into email, Word, or WeChat."
        )
        en_title = title_str if any("a" <= c.lower() <= "z" for c in title_str) else "Deacon Meeting Minutes"
        template_block = f"""Follow this clean church Deacon Meeting Minutes style (adapt flexibly to what was actually discussed; no Markdown symbols or extra chatter):

{en_title}
{date_str}

In-person Attendee: (fill in if mentioned in transcript/context; otherwise leave blank)
Zoom Attendee: (leave blank if not mentioned)
Absentee: (leave blank if not mentioned)
Recorder: (leave blank if not mentioned)

1. (Numbered discussion topics in natural church style using titles like Pastor / Brother / Sister when mentioned; preserve exact amounts, dates, schedules, and agreed decisions. Use sub-items 1), 2) and • when a topic has multiple points.)
2. ...

Action Items:
- [Owner / TBD] Specific follow-up task (due date if mentioned)"""
    else:
        lang_instruction = (
            "请使用【中英双语对照】输出（纯文本排版，不要使用 #、##、** 等 Markdown 符号或代码块围栏），"
            "方便中文执事与英文同工在微信群、邮件或文档中共同阅读、修改和跟进。"
        )
        template_block = f"""请参考以下教会执事会中英双语纪要风格输出（按实际讨论灵活整理，不要输出代码块围栏或多余寒暄）：

{title_str} / Deacon Meeting Minutes
{date_str}

现场出席 / In-person Attendee:
线上出席 / Zoom Attendee:
请假缺席 / Absentee:
记录人 / Recorder:

1. 中文议题要点（简洁记录分享内容、称呼、金额、日期与决议）
   English summary of the same agenda item (preserving names/titles, amounts, dates, and decisions; use 1) 2) and • for sub-items if needed).
2. ...

待办事项 / Action Items:
- 【负责人 / Owner】中文待办事项 / English action item（时间节点 / Due if mentioned）"""

    return lang_instruction, template_block


def build_meeting_summary_prompt(
    transcript: str,
    *,
    language: str = "bilingual",
    meeting_title: str = "",
    meeting_date: str = "",
    context: str = "",
) -> str:
    """Build a structured, church-deacon-board-ready meeting minutes & action items prompt."""
    lang_instruction, template_block = _meeting_language_template(
        language, meeting_title=meeting_title, meeting_date=meeting_date
    )
    ctx_str = (context or "").strip()
    ctx_section = f"\n会议背景/参与者/术语参考：\n{ctx_str}\n" if ctx_str else ""
    clean_transcript = (transcript or "").strip()

    return (
        "你是一位专业、严谨的教会执事会会议记录同工（Church Deacon Board Secretary）。\n"
        "以下是实时同传过程中记录的会议文字记录（可能包含口语重复、少量语音识别错别字或中英双语片段）。\n"
        "请仔细阅读并提炼出简洁清晰、完整无遗漏、实用易读的教会执事会会议纪要与待办事项。\n\n"
        "重要原则：\n"
        "1. 严格忠实于会议记录，绝不编造未提及的人名、出席名单、数字、金额、日期或决议。\n"
        "2. 完整覆盖从会议开始到结束的全部议题，不要遗漏前段或中段的讨论内容；自动合并零碎重复的口语发言，按议题自然归类编号（1. 2. 3. ...），同一大议题下的多个要点可用 1) 2) 和 • 层次展开。\n"
        "3. 保留真实称呼（如 XX牧师 / XX弟兄 / XX姊妹 / Pastor / Brother / Sister）及关键细节（金额、预算、比例、日期、地点、决议），并在文末简明汇总全部待办事项与负责人。\n"
        "4. 使用干净的纯文本排版，不要输出 `#`、`##`、`**` 等 Markdown 标记符号。\n"
        f"5. {lang_instruction}\n"
        f"{ctx_section}\n"
        f"{template_block}\n\n"
        "=== 会议原始记录 ===\n"
        f"{clean_transcript}\n"
    )


def build_meeting_chunk_prompt(
    chunk_text: str,
    *,
    chunk_index: int,
    total_chunks: int,
    language: str = "zh",
    context: str = "",
) -> str:
    """Stage-1 (Map) prompt: faithfully extract EVERY topic, number, decision, and action item from one segment."""
    lang = (language or "zh").strip().lower()
    ctx_str = (context or "").strip()
    ctx_section = f"\n会议背景/参与者/术语参考：\n{ctx_str}\n" if ctx_str else ""
    output_lang = "English" if lang == "en" else "简体中文"

    return (
        f"你是一位严谨的教会执事会会议记录同工。当前是一场长会议的第 {chunk_index}/{total_chunks} 段原始记录。\n"
        f"请用【{output_lang}】完整、忠实地整理本段中出现的所有实质信息（供下一步汇总整场会议纪要使用，宁可详尽，切勿遗漏）。\n\n"
        "整理要求：\n"
        "1. 列出本段提到的出席/请假/线上/记录人信息（如本段未提及则跳过）。\n"
        "2. 按讨论顺序逐条记录本段的每一个议题与要点，完整保留：人名与称呼（牧师/弟兄/姊妹）、具体数字/金额/预算、日期/时间/地点、不同意见、最终共识或表决决议。\n"
        "3. 单独列出本段出现的所有待办事项、负责人与截止时间。\n"
        "4. 仅去除口语重复和无意义语气词，绝不编造，也不要省略任何一个实质议题。\n"
        "5. 使用纯文本排版，不要使用 Markdown 符号（# / **）。\n"
        f"{ctx_section}\n"
        f"=== 第 {chunk_index}/{total_chunks} 段会议记录 ===\n"
        f"{(chunk_text or '').strip()}\n"
    )


def build_meeting_merge_prompt(
    chunk_summaries: list[str],
    *,
    language: str = "zh",
    meeting_title: str = "",
    meeting_date: str = "",
    context: str = "",
) -> str:
    """Stage-2 (Reduce) prompt: merge all chronological segment notes into one complete Deacon Meeting Minutes."""
    lang_instruction, template_block = _meeting_language_template(
        language, meeting_title=meeting_title, meeting_date=meeting_date
    )
    ctx_str = (context or "").strip()
    ctx_section = f"\n会议背景/参与者/术语参考：\n{ctx_str}\n" if ctx_str else ""
    total = len(chunk_summaries)
    joined_segments = "\n\n".join(
        f"--- 第 {i}/{total} 段整理要点 ---\n{seg.strip()}"
        for i, seg in enumerate(chunk_summaries, start=1)
        if seg and seg.strip()
    )

    return (
        f"你是一位专业、严谨的教会执事会会议记录同工（Church Deacon Board Secretary）。\n"
        f"本次会议较长，已按时间顺序完整切分为 {total} 段并逐段提取了全部讨论要点。\n"
        "请将以下各段要点完整合并为一份条理清晰、结构统一的最终教会执事会会议纪要与待办事项。\n\n"
        "合并要求：\n"
        "1. 【严禁遗漏】必须完整保留第 1 段到最后一段的每一个实质议题、具体数字/金额、日期安排、共识决议与待办事项，不可因为内容较多而删减前段或中段议题。\n"
        "2. 【跨段去重与归并】若同一议题跨越多段（或因分段边界产生少量重复），请自然合并到同一编号下并保持时间逻辑清晰，不重复罗列。\n"
        "3. 汇总所有段落中提到的现场出席、线上出席、请假/缺席与记录人信息；未提及的字段留空，绝不编造。\n"
        "4. 在文末汇总整场会议的全部待办事项（去重后逐条列出负责人与时间节点）。\n"
        "5. 使用干净的纯文本排版，不要输出 `#`、`##`、`**` 等 Markdown 标记符号。\n"
        f"6. {lang_instruction}\n"
        f"{ctx_section}\n"
        f"{template_block}\n\n"
        "=== 全程分段要点 ===\n"
        f"{joined_segments}\n"
    )


GEMINI_TEXT_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-flash-latest",
    "gemini-3.5-flash",
)


async def _call_gemini_text(
    api_key: str,
    prompt: str,
    *,
    temperature: float = 0.2,
    max_output_tokens: int = 8192,
) -> tuple[str, str]:
    """Call current Gemini text models with automatic fallback across available model aliases."""
    client = genai.Client(api_key=api_key)
    last_err: Exception | None = None
    for model_name in GEMINI_TEXT_MODELS:
        try:
            resp = await client.aio.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                ),
            )
            text = (getattr(resp, "text", None) or "").strip()
            if text:
                return text, model_name
        except Exception as exc:
            last_err = exc
            logger.warning("Gemini text model %s failed: %s", model_name, exc)
    raise RuntimeError(str(last_err) if last_err else "Gemini 返回空内容")


async def _call_text_llm(
    prompt: str,
    *,
    system_role: str,
    temperature: float = 0.2,
    max_output_tokens: int = 8192,
    gemini_api_key: str = "",
    dashscope_api_key: str = "",
    dashscope_region: str = "cn-beijing",
    timeout_seconds: float = 90.0,
) -> tuple[str, str, str]:
    """Call Gemini Flash (primary) or DashScope Qwen-Plus (fallback), returning (text, provider, model)."""
    g_key = (gemini_api_key or os.getenv("GEMINI_API_KEY", "")).strip()
    if g_key == "your_google_ai_studio_api_key_here":
        g_key = ""
    d_key = (dashscope_api_key or os.getenv("DASHSCOPE_API_KEY", "")).strip()
    if d_key == "your_dashscope_api_key_here":
        d_key = ""

    if not g_key and not d_key:
        raise ValueError("未检测到 GEMINI_API_KEY 或 DASHSCOPE_API_KEY，无法调用 AI 文本模型。")

    errors: list[str] = []

    if g_key:
        try:
            text, used_model = await _call_gemini_text(
                g_key,
                prompt,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
            )
            return text, "gemini", used_model
        except Exception as exc:
            logger.warning("Gemini text generation failed: %s", exc)
            errors.append(f"Gemini: {exc}")

    if d_key:
        reg_key = dashscope_region if dashscope_region in DASHSCOPE_REGIONS else "cn-beijing"
        base_host = DASHSCOPE_REGIONS[reg_key]["default_host"]
        url = f"https://{base_host}/compatible-mode/v1/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as http_client:
                resp = await http_client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {d_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": "qwen-plus",
                        "temperature": temperature,
                        "max_tokens": max_output_tokens,
                        "messages": [
                            {"role": "system", "content": system_role},
                            {"role": "user", "content": prompt},
                        ],
                    },
                )
                if resp.status_code >= 400:
                    raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
                data = resp.json()
                text = (
                    (data.get("choices") or [{}])[0]
                    .get("message", {})
                    .get("content", "")
                    .strip()
                )
                if text:
                    return text, "dashscope", "qwen-plus"
                errors.append("Qwen-Plus 返回空内容")
        except Exception as exc:
            logger.warning("DashScope text generation failed: %s", exc)
            errors.append(f"Qwen-Plus: {exc}")

    raise RuntimeError("AI 生成失败：" + "；".join(errors))


async def generate_meeting_summary(
    transcript: str,
    *,
    language: str = "bilingual",
    meeting_title: str = "",
    meeting_date: str = "",
    context: str = "",
    gemini_api_key: str = "",
    dashscope_api_key: str = "",
    dashscope_region: str = "cn-beijing",
) -> dict[str, Any]:
    """
    Generate structured meeting minutes using current Gemini Flash or DashScope Qwen-Plus.
    Automatically compacts bilingual redundancy and switches to Map-Reduce chunked summarization
    for long meetings (e.g., 3-4+ hours) so zero early/middle topics are silently truncated.
    """
    compacted = compact_meeting_transcript(transcript, language=language)
    if not compacted:
        compacted = (transcript or "").strip()

    system_role = "You are a concise, accurate bilingual church deacon board meeting secretary."

    if len(compacted) <= MEETING_SINGLE_PASS_MAX_CHARS:
        prompt = build_meeting_summary_prompt(
            compacted,
            language=language,
            meeting_title=meeting_title,
            meeting_date=meeting_date,
            context=context,
        )
        text, provider, used_model = await _call_text_llm(
            prompt,
            system_role=system_role,
            temperature=0.2,
            max_output_tokens=8192,
            gemini_api_key=gemini_api_key,
            dashscope_api_key=dashscope_api_key,
            dashscope_region=dashscope_region,
            timeout_seconds=90.0,
        )
        return {
            "summary": text,
            "provider": provider,
            "model": used_model,
            "chunk_count": 1,
        }

    # Long meeting (e.g., 2-6 hours): Map-Reduce chunked summarization with bounded concurrency
    chunks = split_transcript_into_chunks(
        compacted,
        max_chars=MEETING_CHUNK_MAX_CHARS,
        overlap_lines=MEETING_CHUNK_OVERLAP_LINES,
    )
    total_chunks = len(chunks)
    logger.info(
        "Long meeting transcript (%d raw chars -> %d compacted chars): running %d-chunk Map-Reduce summary",
        len(transcript or ""),
        len(compacted),
        total_chunks,
    )

    sem = asyncio.Semaphore(3)

    async def _summarize_one_chunk(idx: int, chunk_body: str) -> str:
        chunk_prompt = build_meeting_chunk_prompt(
            chunk_body,
            chunk_index=idx,
            total_chunks=total_chunks,
            language=language,
            context=context,
        )
        async with sem:
            seg_text, _, _ = await _call_text_llm(
                chunk_prompt,
                system_role=system_role,
                temperature=0.15,
                max_output_tokens=4096,
                gemini_api_key=gemini_api_key,
                dashscope_api_key=dashscope_api_key,
                dashscope_region=dashscope_region,
                timeout_seconds=90.0,
            )
            return seg_text

    chunk_notes = list(
        await asyncio.gather(
            *(_summarize_one_chunk(i, body) for i, body in enumerate(chunks, start=1))
        )
    )

    # Hierarchical reduce if an ultra-long meeting (e.g. 8+ hours) produces very long intermediate notes
    while sum(len(s) for s in chunk_notes) > MEETING_SINGLE_PASS_MAX_CHARS and len(chunk_notes) > 2:
        grouped_notes: list[str] = []
        group_size = 3
        for g_start in range(0, len(chunk_notes), group_size):
            batch = chunk_notes[g_start : g_start + group_size]
            if len(batch) == 1:
                grouped_notes.append(batch[0])
                continue
            combined_batch = "\n\n".join(batch)
            group_prompt = build_meeting_chunk_prompt(
                combined_batch,
                chunk_index=(g_start // group_size) + 1,
                total_chunks=(len(chunk_notes) + group_size - 1) // group_size,
                language=language,
                context=context,
            )
            merged_part, _, _ = await _call_text_llm(
                group_prompt,
                system_role=system_role,
                temperature=0.15,
                max_output_tokens=6144,
                gemini_api_key=gemini_api_key,
                dashscope_api_key=dashscope_api_key,
                dashscope_region=dashscope_region,
                timeout_seconds=90.0,
            )
            grouped_notes.append(merged_part)
        chunk_notes = grouped_notes

    merge_prompt = build_meeting_merge_prompt(
        chunk_notes,
        language=language,
        meeting_title=meeting_title,
        meeting_date=meeting_date,
        context=context,
    )
    final_text, provider, used_model = await _call_text_llm(
        merge_prompt,
        system_role=system_role,
        temperature=0.2,
        max_output_tokens=8192,
        gemini_api_key=gemini_api_key,
        dashscope_api_key=dashscope_api_key,
        dashscope_region=dashscope_region,
        timeout_seconds=120.0,
    )
    return {
        "summary": final_text,
        "provider": provider,
        "model": used_model,
        "chunk_count": total_chunks,
    }


async def api_meeting_summarize(request: Request) -> JSONResponse:
    """Generate editable church deacon board meeting minutes & action items from transcript."""
    if not is_authorized_host(request):
        return JSONResponse({"error": "需要音控台本机访问或主持人口令登录"}, status_code=403)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "无效的 JSON 请求"}, status_code=400)

    transcript = str(payload.get("transcript") or "").strip()
    if len(transcript) < 10:
        return JSONResponse(
            {"error": "会议记录内容太短，请先进行一段会议同传后再生成总结。"},
            status_code=400,
        )

    language = str(payload.get("language") or "zh").strip().lower()
    meeting_title = str(payload.get("title") or "").strip()
    meeting_date = str(payload.get("date") or "").strip()
    context = str(payload.get("context") or "").strip()
    region = (
        str(payload.get("dashscope_region") or "").strip()
        or os.getenv("DASHSCOPE_REGION", "cn-beijing").strip()
        or "cn-beijing"
    )

    try:
        result = await generate_meeting_summary(
            transcript,
            language=language,
            meeting_title=meeting_title,
            meeting_date=meeting_date,
            context=context,
            gemini_api_key=str(payload.get("gemini_api_key") or ""),
            dashscope_api_key=str(payload.get("dashscope_api_key") or ""),
            dashscope_region=region,
        )
        return JSONResponse({"status": "ok", **result})
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        logger.exception("Meeting summary generation failed: %s", exc)
        return JSONResponse({"error": str(exc)}, status_code=502)


async def translate_meeting_minutes(
    text: str,
    *,
    target_language: str = "en",
    gemini_api_key: str = "",
    dashscope_api_key: str = "",
    dashscope_region: str = "cn-beijing",
) -> dict[str, str]:
    """Translate edited church deacon board meeting minutes faithfully (default: ZH -> EN)."""
    tgt = (target_language or "en").strip().lower()
    clean_text = (text or "").strip()
    system_role = "You are a precise bilingual translator for church deacon board meeting minutes."

    def _build_translate_prompt(segment: str) -> str:
        if tgt == "zh":
            return (
                "请将以下教会执事会会议纪要准确、自然地翻译为【简体中文】。\n"
                "严格保留原有的纯文本排版结构（标题、日期、现场出席/线上出席/请假缺席/记录人、编号 1. 2. 及子项 1) 2) / •、待办事项）、"
                "教会称呼（牧师/弟兄/姊妹）、人名、金额、日期与全部决议细节，不要遗漏或编造，不要输出 Markdown 符号（# / **）、多余说明或代码块围栏：\n\n"
                f"{segment}"
            )
        return (
            "Translate the following church deacon board meeting minutes faithfully into clear, concise, natural church American English.\n"
            "Use clean plain-text Deacon Meeting Minutes conventions (e.g., 'Deacon Meeting Minutes', 'In-person Attendee:', "
            "'Zoom Attendee:', 'Absentee:', 'Recorder:', 'Action Items:', and natural church titles like Pastor / Brother / Sister).\n"
            "Strictly preserve all numbering (1., 2., 1), 2), •), names, amounts, dates, and decisions. "
            "Do not omit or invent any details, and do not add Markdown symbols (#, **), commentary, or code fences:\n\n"
            f"{segment}"
        )

    segments = (
        split_transcript_into_chunks(
            clean_text,
            max_chars=MEETING_TRANSLATE_CHUNK_MAX_CHARS,
            overlap_lines=0,
        )
        if len(clean_text) > MEETING_TRANSLATE_CHUNK_MAX_CHARS
        else [clean_text]
    )

    translated_parts: list[str] = []
    used_provider = "gemini"
    used_model = ""
    for seg in segments:
        out, used_provider, used_model = await _call_text_llm(
            _build_translate_prompt(seg),
            system_role=system_role,
            temperature=0.15,
            max_output_tokens=8192,
            gemini_api_key=gemini_api_key,
            dashscope_api_key=dashscope_api_key,
            dashscope_region=dashscope_region,
            timeout_seconds=90.0,
        )
        translated_parts.append(out)

    return {
        "translation": "\n\n".join(translated_parts).strip(),
        "provider": used_provider,
        "model": used_model,
    }


async def api_meeting_translate(request: Request) -> JSONResponse:
    """Translate edited meeting minutes into English (or Chinese) for bilingual sharing."""
    if not is_authorized_host(request):
        return JSONResponse({"error": "需要音控台本机访问或主持人口令登录"}, status_code=403)
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"error": "无效的 JSON 请求"}, status_code=400)

    text = str(payload.get("text") or "").strip()
    if len(text) < 5:
        return JSONResponse({"error": "请先生成或输入会议总结内容，再进行英文翻译。"}, status_code=400)

    target_language = str(payload.get("target_language") or "en").strip().lower()
    region = (
        str(payload.get("dashscope_region") or "").strip()
        or os.getenv("DASHSCOPE_REGION", "cn-beijing").strip()
        or "cn-beijing"
    )

    try:
        result = await translate_meeting_minutes(
            text,
            target_language=target_language,
            gemini_api_key=str(payload.get("gemini_api_key") or ""),
            dashscope_api_key=str(payload.get("dashscope_api_key") or ""),
            dashscope_region=region,
        )
        return JSONResponse({"status": "ok", **result})
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except Exception as exc:
        logger.exception("Meeting minutes translation failed: %s", exc)
        return JSONResponse({"error": str(exc)}, status_code=502)


routes = [
    Route("/", homepage),
    Route("/host", host_page),
    Route("/listen", listen_page),
    Route("/sw.js", service_worker),
    Route("/favicon.ico", favicon),
    Route("/api/health", api_health),
    Route("/api/host/status", api_host_status),
    Route("/api/host/login", api_host_login, methods=["POST"]),
    Route("/api/host/logout", api_host_logout, methods=["POST"]),
    Route("/api/config", api_config),
    Route("/api/keys", api_keys, methods=["POST"]),
    Route("/api/system/update-status", api_system_update_status),
    Route("/api/system/update", api_system_update, methods=["POST"]),
    Route("/api/meeting/summarize", api_meeting_summarize, methods=["POST"]),
    Route("/api/meeting/translate", api_meeting_translate, methods=["POST"]),
    Route("/api/qwen/webrtc-sdp", api_qwen_webrtc_sdp, methods=["POST"]),
    Route("/api/transcript/log", api_transcript_log, methods=["POST"]),
    Route("/api/scripture/fetch", api_scripture_fetch, methods=["POST"]),
    Route("/api/scripture/clear", api_scripture_clear, methods=["POST"]),
    Route("/api/broadcast/status", api_broadcast_status),
    Route("/api/broadcast/settings", api_broadcast_settings, methods=["POST"]),
    Route("/api/broadcast/tunnel/start", api_broadcast_tunnel_start, methods=["POST"]),
    Route("/api/broadcast/tunnel/stop", api_broadcast_tunnel_stop, methods=["POST"]),
    Route("/api/qrcode", api_qrcode),
    WebSocketRoute("/ws/translate", ws_translate),
    WebSocketRoute("/ws/broadcast", ws_broadcast),
    WebSocketRoute("/ws/listen", ws_listen),
    Mount("/static", app=StaticFiles(directory=STATIC_DIR), name="static"),
]

class NoCacheStaticMiddleware(BaseHTTPMiddleware):
    """Prevent Chrome & iOS Safari from serving stale cached JS/AudioWorklet modules."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path in ("/", "/host", "/listen", "/sw.js") or path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
        return response


@asynccontextmanager
async def lifespan(_app: Starlette):
    try:
        yield
    finally:
        await tunnel_manager.stop()


app = Starlette(
    routes=routes,
    lifespan=lifespan,
    middleware=[Middleware(NoCacheStaticMiddleware)],
)

if __name__ == "__main__":
    import uvicorn

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8765"))
    uvicorn.run("server:app", host=host, port=port, reload=False)
