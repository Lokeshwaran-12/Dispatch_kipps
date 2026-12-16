"""
Meta WhatsApp Cloud API Client
Direct integration with official Meta Graph API (v21.0)
Free 1,000 service conversations per month.
"""

import os
import logging
from typing import Optional, Dict, Any, List
import httpx
from dotenv import load_dotenv

# Ensure environment variables are loaded
load_dotenv()

logger = logging.getLogger("meta_whatsapp_client")
logging.basicConfig(level=logging.INFO)


class MetaWhatsAppClient:
    def __init__(
        self,
        access_token: Optional[str] = None,
        phone_number_id: Optional[str] = None,
    ):
        self._access_token = access_token
        self._phone_number_id = phone_number_id
        self.api_version = os.getenv("META_GRAPH_API_VERSION", "v21.0")

    @property
    def access_token(self) -> str:
        load_dotenv(override=True)
        return self._access_token or os.getenv("META_WHATSAPP_TOKEN", "")

    @property
    def phone_number_id(self) -> str:
        load_dotenv(override=True)
        return self._phone_number_id or os.getenv("META_PHONE_NUMBER_ID", "")

    @property
    def base_url(self) -> str:
        return f"https://graph.facebook.com/{self.api_version}"

    def send_text_message(
        self,
        to_phone: str,
        message: str,
        context_msg_id: Optional[str] = None,
        phone_number_id: Optional[str] = None,
        buttons: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        """Sends an outbound WhatsApp message (with optional interactive reply buttons) via Meta Graph API."""
        token = self.access_token
        active_phone_id = phone_number_id or self.phone_number_id

        if not token or not active_phone_id:
            logger.warning("[META WHATSAPP] Missing META_WHATSAPP_TOKEN or META_PHONE_NUMBER_ID. Simulating send.")
            return {"simulated": True, "to": to_phone, "message": message}

        # Meta expects phone number without '+' prefix (e.g. 917548818921)
        clean_to = to_phone.replace("+", "").replace(" ", "").replace("-", "")
        url = f"{self.base_url}/{active_phone_id}/messages"

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        if buttons and len(buttons) <= 3:
            payload: Dict[str, Any] = {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": clean_to,
                "type": "interactive",
                "interactive": {
                    "type": "button",
                    "body": {"text": message[:1024]},
                    "action": {
                        "buttons": [
                            {
                                "type": "reply",
                                "reply": {
                                    "id": str(b["id"])[:256],
                                    "title": str(b["title"])[:20],
                                },
                            }
                            for b in buttons
                        ]
                    },
                },
            }
        else:
            payload = {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": clean_to,
                "type": "text",
                "text": {"preview_url": False, "body": message},
            }

        if context_msg_id:
            payload["context"] = {"message_id": context_msg_id}

        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(url, headers=headers, json=payload)
                if resp.status_code in [200, 201]:
                    logger.info(f"[META WHATSAPP SUCCESS] Sent to {clean_to} via {active_phone_id}")
                    return resp.json()
                else:
                    logger.error(f"[META WHATSAPP ERROR] {resp.status_code}: {resp.text}")
                    return {"error": resp.text, "status_code": resp.status_code}
        except Exception as e:
            logger.error(f"[META WHATSAPP EXCEPTION] Failed to send message: {e}")
            return {"error": str(e)}

    def download_and_transcribe_audio(self, media_id: str) -> Optional[str]:
        """
        Downloads a WhatsApp voice note (.ogg/opus) from Meta Graph API by media_id,
        and transcribes Indian English, Tamil, Tanglish, Hindi, or Hinglish speech using
        Gemini 2.5 Flash Multimodal Audio (with ffmpeg + SpeechRecognition fallback).
        """
        import base64

        token = self.access_token
        if not token or not media_id:
            return None

        headers = {"Authorization": f"Bearer {token}"}
        try:
            with httpx.Client(timeout=20.0, follow_redirects=True) as client:
                # 1. Fetch temporary download URL for media_id
                meta_resp = client.get(f"{self.base_url}/{media_id}", headers=headers)
                if meta_resp.status_code != 200:
                    logger.error(f"[META AUDIO] Failed to get media URL ({meta_resp.status_code}): {meta_resp.text}")
                    return None
                media_info = meta_resp.json()
                media_url = media_info.get("url")
                mime_type = (media_info.get("mime_type") or "audio/ogg").split(";")[0].strip()
                if not media_url:
                    return None

                # 2. Download raw audio bytes (.ogg / opus)
                audio_resp = client.get(media_url, headers=headers)
                if audio_resp.status_code != 200:
                    logger.error(f"[META AUDIO] Failed to download audio bytes ({audio_resp.status_code})")
                    return None
                audio_bytes = audio_resp.content

                # 3. Primary STT: Gemini 2.5 Flash Multimodal Audio (understands Tamil, Tanglish, Indian English, Hindi)
                gemini_key = os.getenv("GEMINI_API_KEY", "")
                if gemini_key:
                    try:
                        b64_audio = base64.b64encode(audio_bytes).decode("utf-8")
                        g_url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}"
                        g_payload = {
                            "contents": [
                                {
                                    "role": "user",
                                    "parts": [
                                        {"inlineData": {"mimeType": mime_type, "data": b64_audio}},
                                        {
                                            "text": (
                                                "Transcribe this WhatsApp voice note accurately. "
                                                "The speaker may speak in Indian English, Tamil, Tanglish, or Hindi, "
                                                "mentioning a person name, a location/neighborhood (such as Guindy, Velachery, "
                                                "T. Nagar, Anna Nagar, Adyar, Tambaram, Karunya Nagar, Coimbatore), "
                                                "and a service/repair request or skill (such as bike repair, bike puncture, "
                                                "car repair, car not starting, AC not cooling, AC mechanic, electrical, plumbing). "
                                                "If spoken in Tamil or Hindi script, transliterate or translate into clear English/Tanglish text. "
                                                "Output ONLY the transcribed text, nothing else."
                                            )
                                        },
                                    ],
                                }
                            ],
                            "generationConfig": {
                                "temperature": 0.0,
                                "thinkingConfig": {"thinkingBudget": 0},
                            },
                        }
                        g_resp = client.post(g_url, json=g_payload)
                        if g_resp.status_code == 200:
                            g_data = g_resp.json()
                            parts = g_data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                            for part in parts:
                                if "text" in part and part["text"].strip():
                                    transcript = part["text"].strip().strip('"').strip("'")
                                    logger.info(f"[META AUDIO GEMINI TRANSCRIBED]: '{transcript}'")
                                    return transcript
                        else:
                            logger.warning(f"[META AUDIO GEMINI WARNING] {g_resp.status_code}: {g_resp.text[:200]}")
                    except Exception as ge:
                        logger.warning(f"[META AUDIO GEMINI FALLBACK] {ge}")

            # 4. Fallback STT: ffmpeg + SpeechRecognition
            import tempfile
            import subprocess
            import speech_recognition as sr

            ffmpeg_bin = "/opt/homebrew/bin/ffmpeg" if os.path.exists("/opt/homebrew/bin/ffmpeg") else "ffmpeg"
            with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as f_ogg:
                f_ogg.write(audio_bytes)
                ogg_path = f_ogg.name
            wav_path = ogg_path + ".wav"

            try:
                subprocess.run(
                    [ffmpeg_bin, "-y", "-i", ogg_path, "-ar", "16000", "-ac", "1", wav_path],
                    capture_output=True,
                    check=True,
                )
                recognizer = sr.Recognizer()
                with sr.AudioFile(wav_path) as source:
                    audio_data = recognizer.record(source)

                for lang in ["en-IN", "ta-IN", "hi-IN"]:
                    try:
                        transcript = recognizer.recognize_google(audio_data, language=lang)
                        if transcript and transcript.strip():
                            logger.info(f"[META AUDIO TRANSCRIBED ({lang})]: '{transcript}'")
                            return transcript.strip()
                    except Exception:
                        continue
            finally:
                for p in [ogg_path, wav_path]:
                    if os.path.exists(p):
                        try:
                            os.remove(p)
                        except Exception:
                            pass
        except Exception as e:
            logger.error(f"[META AUDIO EXCEPTION] {e}")
        return None
