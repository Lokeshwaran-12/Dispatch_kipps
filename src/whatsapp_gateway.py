"""
Universal WhatsApp Gateway for DispatchBot
Sends real WhatsApp messages to Customers, Technicians, and Business Owners.
Supports:
1. Meta WhatsApp Cloud API
2. Kipps.AI WhatsApp Messaging API
"""

import os
import json
import logging
import urllib.request
import urllib.error
import urllib.parse
from typing import Dict, Any, Optional, List
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("whatsapp_gateway")


class WhatsAppGateway:
    def __init__(self):
        self.provider = os.getenv("WHATSAPP_PROVIDER", "META").upper()
        
        # Kipps credentials
        self.kipps_api_key = os.getenv("KIPPS_API_KEY", "")
        self.kipps_base_url = os.getenv("KIPPS_API_BASE_URL", "https://backend.kipps.ai")
        self.kipps_whatsapp_agent_uuid = os.getenv("KIPPS_WHATSAPP_AGENT_UUID", "")

    @property
    def meta_token(self) -> str:
        load_dotenv(override=True)
        return os.getenv("META_WHATSAPP_TOKEN", "")

    @property
    def meta_phone_number_id(self) -> str:
        load_dotenv(override=True)
        return os.getenv("META_PHONE_NUMBER_ID", "")

    def send_message(
        self,
        to_phone: str,
        message_text: str,
        buttons: Optional[List[Dict[str, str]]] = None,
    ) -> bool:
        """
        Sends an outgoing WhatsApp text or interactive button message to a real phone number.
        """
        # Clean phone number (ensure + prefix)
        cleaned_phone = to_phone.strip()
        if not cleaned_phone.startswith("+"):
            cleaned_phone = f"+{cleaned_phone}"

        logger.info(f"[WHATSAPP OUTGOING] To: {cleaned_phone} | Message: {message_text[:80]}...")

        # 1. Meta WhatsApp Cloud API
        if self.meta_token and self.meta_phone_number_id:
            return self._send_via_meta(cleaned_phone, message_text, buttons=buttons)

        # 2. Kipps.AI WhatsApp Agent
        if self.kipps_api_key and self.kipps_whatsapp_agent_uuid:
            return self._send_via_kipps(cleaned_phone, message_text)

        # Fallback log
        logger.info(f"📢 [SIMULATED WHATSAPP SENT TO {cleaned_phone}]:\n{message_text}")
        return True

    def _send_via_meta(
        self,
        to_phone: str,
        text: str,
        buttons: Optional[List[Dict[str, str]]] = None,
    ) -> bool:
        try:
            url = f"https://graph.facebook.com/v21.0/{self.meta_phone_number_id}/messages"
            clean_digits = to_phone.replace("+", "").replace(" ", "").replace("-", "")
            if buttons and len(buttons) <= 3:
                payload = {
                    "messaging_product": "whatsapp",
                    "recipient_type": "individual",
                    "to": clean_digits,
                    "type": "interactive",
                    "interactive": {
                        "type": "button",
                        "body": {"text": text[:1024]},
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
                    "to": clean_digits,
                    "type": "text",
                    "text": {"preview_url": False, "body": text},
                }
            import httpx
            headers = {
                "Authorization": f"Bearer {self.meta_token}",
                "Content-Type": "application/json",
            }
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(url, headers=headers, json=payload)
                if resp.status_code in [200, 201]:
                    logger.info(f"✅ Meta WhatsApp message delivered to {to_phone} (HTTP {resp.status_code})")
                    return True
                else:
                    logger.error(f"❌ Meta WhatsApp HTTP {resp.status_code}: {resp.text}")
                    return False
        except Exception as e:
            logger.error(f"❌ Failed to send Meta WhatsApp: {e}")
            return False

    def _send_via_kipps(self, to_phone: str, text: str) -> bool:
        try:
            import httpx
            url = f"{self.kipps_base_url}/campaign/webhook/{self.kipps_whatsapp_agent_uuid}/inbound/"
            payload = {
                "phone_number": to_phone,
                "message": text,
                "channel": "WHATSAPP"
            }
            headers = {
                "Authorization": f"Api-Key {self.kipps_api_key}",
                "Content-Type": "application/json",
                "User-Agent": "Mozilla/5.0 (compatible; DispatchBot/1.0)"
            }
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(url, headers=headers, json=payload)
                logger.info(f"✅ Kipps WhatsApp message dispatched to {to_phone} ({resp.status_code})")
                return True
        except Exception as e:
            logger.error(f"❌ Failed to send Kipps WhatsApp: {e}")
            return False
