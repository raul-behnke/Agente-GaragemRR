"""Transcrição de áudio do WhatsApp Gateway via Whisper (OpenAI).

Quando o lead manda áudio pelo WhatsApp, o webhook do GHL chega com
`body == "> voice note <"` e o attachment fica na conversa. Buscamos pelo
GHL API, baixamos com curl_cffi (bypass Cloudflare) e mandamos pro Whisper.
"""
from __future__ import annotations

import time

import httpx
from curl_cffi.requests import Session
from loguru import logger

from app.config import get_settings
from services.usage_tracker import record_llm_usage

_VOICE_NOTE_MARKERS = {"> voice note <", "voice note"}
AUDIO_EXTENSIONS = (".ogg", ".mp3", ".wav", ".m4a", ".mp4", ".webm")

_MIME_MAP = {
    ".ogg": "audio/ogg",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".webm": "audio/webm",
}

_OGG_MAGIC = b"OggS"
_FALLBACK_MSG = "[Áudio recebido — transcrição indisponível]"


def is_voice_note(body: str) -> bool:
    return (body or "").strip().lower() in _VOICE_NOTE_MARKERS


def _detect_mime(url: str) -> tuple[str, str]:
    ext = "." + url.split("/")[-1].split("?")[0].rsplit(".", 1)[-1].lower()
    mime = _MIME_MAP.get(ext, "audio/mp4")
    return f"audio{ext}", mime


def _download_audio(audio_url: str) -> bytes | None:
    """Baixa áudio do GHL usando curl_cffi (impersona Chrome p/ bypass Cloudflare)."""
    try:
        with Session(impersonate="chrome", timeout=30) as s:
            resp = s.get(audio_url)
            resp.raise_for_status()
            return resp.content
    except Exception as e:
        logger.error(f"[transcription] download falhou: {e}")
        return None


def extract_audio_url_from_messages(messages: list[dict]) -> str | None:
    """Procura uma URL de áudio em attachments de msgs inbound recentes."""
    for msg in reversed(messages):
        if msg.get("direction") != "inbound":
            continue
        atts = msg.get("attachments") or []
        for att in atts:
            url = att if isinstance(att, str) else att.get("url", "")
            if url and any(url.lower().endswith(ext) for ext in AUDIO_EXTENSIONS):
                return url
    return None


async def transcrever_audio(audio_url: str) -> str:
    """Baixa o áudio e transcreve via Whisper. Retorna texto ou mensagem de fallback."""
    s = get_settings()
    if not s.OPENAI_KEY:
        logger.error("[transcription] OPENAI_KEY ausente")
        return _FALLBACK_MSG

    filename, mime = _detect_mime(audio_url)
    logger.info(f"[transcription] iniciando | file={filename} | mime={mime}")

    audio_data = _download_audio(audio_url)
    if not audio_data:
        return _FALLBACK_MSG

    size = len(audio_data)
    logger.info(f"[transcription] baixado | bytes={size}")
    if size < 100:
        logger.warning(f"[transcription] arquivo suspeito {size}b")
        return _FALLBACK_MSG

    # Corrige MIME: GHL às vezes serve .mp4 mas conteúdo real é OGG
    if audio_data[:4] == _OGG_MAGIC and mime != "audio/ogg":
        logger.info("[transcription] OGG dentro de .mp4 — ajustando MIME")
        mime = "audio/ogg"
        filename = "audio.ogg"

    # Duração aproximada (sem parser): bytes / bitrate típico do opus WhatsApp.
    approx_seconds = max(1.0, size / float(s.WHISPER_APPROX_BYTES_PER_SEC))

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            files = {
                "file": (filename, audio_data, mime),
                "model": (None, "whisper-1"),
            }
            headers = {"Authorization": f"Bearer {s.OPENAI_KEY}"}
            _t0 = time.perf_counter()
            resp = await client.post(
                "https://api.openai.com/v1/audio/transcriptions",
                headers=headers,
                files=files,
            )
            _latency_ms = int((time.perf_counter() - _t0) * 1000)
            resp.raise_for_status()
            await record_llm_usage(
                model="whisper-1",
                call_type="whisper",
                audio_seconds=approx_seconds,
                audio_seconds_estimated=True,
                latency_ms=_latency_ms,
            )
            text = resp.json().get("text", "").strip()
            logger.info(f"[transcription] OK chars={len(text)} preview={text[:80]!r}")
            return text or _FALLBACK_MSG
    except httpx.HTTPStatusError as e:
        logger.error(f"[transcription] HTTP {e.response.status_code}: {e.response.text[:200]}")
    except Exception as e:
        logger.error(f"[transcription] erro: {e}")
    return _FALLBACK_MSG
