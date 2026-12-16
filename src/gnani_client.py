"""
Gnani.ai (Vachana) Indic Voice Client
Provides Speech-to-Text (STT) and Text-to-Speech (TTS) for Indian Languages (Tamil, Hindi, English).
Uses official Gnani Vachana endpoints with X-API-Key-ID authentication.
"""

import os
import logging
from typing import Optional, Dict, Any
import httpx

logger = logging.getLogger("gnani_client")
logging.basicConfig(level=logging.INFO)


class GnaniVoiceClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
    ):
        self.api_key = api_key or os.getenv("GNANI_API_KEY", "")
        self.base_url = (base_url or os.getenv("GNANI_BASE_URL", "https://api.vachana.ai")).rstrip("/")
        self.headers = {
            "X-API-Key-ID": self.api_key,
            "Content-Type": "application/json",
            "User-Agent": "DispatchBot-IndicVoice/1.0",
        }

    def synthesize_speech(
        self,
        text: str,
        voice: str = "Chitra",
        model: str = "timbre-v2.5",
        sample_rate: int = 48000,
    ) -> Optional[bytes]:
        """
        Synthesizes text into high-fidelity Indic voice note audio (WAV bytes).
        Voices available: Chitra, Deepak, Ambuja, Roopesh, Nalini, Bhavna, etc.
        """
        url = f"{self.base_url}/api/v1/tts/inference"
        payload = {
            "text": text,
            "model": model,
            "voice": voice,
            "audio_config": {
                "encoding": "linear_pcm",
                "container": "wav",
                "num_channels": 1,
                "sample_rate": sample_rate,
                "sample_width": 2,
            },
        }

        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(url, headers=self.headers, json=payload)
                if resp.status_code == 200 and resp.content[:4] == b"RIFF":
                    logger.info(f"[GNANI TTS] Successfully synthesized {len(resp.content)} bytes of speech for text: '{text[:30]}...'")
                    return resp.content
                else:
                    logger.error(f"[GNANI TTS] Error {resp.status_code}: {resp.text[:200]}")
                    return None
        except Exception as e:
            logger.error(f"[GNANI TTS] Request failed: {e}")
            return None
