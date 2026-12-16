"""
Kipps.AI Client SDK
Official Integration Wrapper for the Kipps.AI Platform
Supporting Contacts (CMS), Campaigns, WhatsApp Agents, and OmniVoice.
Includes an intelligent Mock Mode for offline testing & benchmark evaluation.
"""

import os
import uuid
import logging
from typing import Dict, Any, List, Optional
import httpx

logger = logging.getLogger("kipps_client")
logging.basicConfig(level=logging.INFO)


class KippsClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        mock_mode: bool = False,
    ):
        self.api_key = api_key or os.getenv("KIPPS_API_KEY", "")
        self.base_url = (base_url or os.getenv("KIPPS_API_BASE_URL", "https://backend.kipps.ai")).rstrip("/")
        self.mock_mode = mock_mode or os.getenv("KIPPS_MOCK_MODE", "true").lower() in ("true", "1", "yes")

        # In-memory store for mock operations
        self._mock_contacts: Dict[str, Dict[str, Any]] = {}
        self._mock_leads: Dict[str, Dict[str, Any]] = {}
        self._mock_calls: List[Dict[str, Any]] = []

        self.headers = {
            "Authorization": f"Api-Key {self.api_key}",
            "User-Agent": "Mozilla/5.0 (compatible; DispatchBot/1.0)",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    # -------------------------------------------------------------
    # 1. Contacts / CMS API (Mandatory Step 1: SAVE)
    # -------------------------------------------------------------

    def save_contact(
        self,
        phone_number: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        email: Optional[str] = None,
        tags: Optional[List[str]] = None,
        custom_fields: Optional[Dict[str, Any]] = None,
        source: str = "WHATSAPP",
    ) -> Dict[str, Any]:
        """
        Creates or saves a contact in Kipps Contacts API.
        Maps to POST /api/v1/contacts/contacts/
        """
        payload = {
            "phone_number": phone_number,
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
            "tags": tags or [],
            "custom_fields": custom_fields or {},
            "source": source,
        }

        if self.mock_mode:
            contact_id = str(uuid.uuid4())
            stored_contact = {
                "id": contact_id,
                **payload,
                "created_at": "2026-12-13T20:00:00Z",
                "updated_at": "2026-12-13T20:00:00Z",
            }
            self._mock_contacts[phone_number] = stored_contact
            logger.info(f"[MOCK KIPPS] Saved contact for {phone_number} (ID: {contact_id}) with tags: {tags}")
            return stored_contact

        url = f"{self.base_url}/api/v1/contacts/contacts/"
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, headers=self.headers, json=payload)
            resp.raise_for_status()
            return resp.json()

    def update_contact_fields(
        self,
        contact_id: str,
        phone_number: Optional[str] = None,
        tags: Optional[List[str]] = None,
        custom_fields: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Partially updates an existing contact.
        Maps to PATCH /api/v1/contacts/contacts/{id}/
        """
        payload: Dict[str, Any] = {}
        if tags is not None:
            payload["tags"] = tags
        if custom_fields is not None:
            payload["custom_fields"] = custom_fields

        if self.mock_mode:
            key = phone_number or contact_id
            contact = self._mock_contacts.get(key, {})
            if "custom_fields" in payload:
                contact.setdefault("custom_fields", {}).update(payload["custom_fields"])
            if "tags" in payload:
                existing_tags = set(contact.get("tags", []))
                existing_tags.update(payload["tags"])
                contact["tags"] = list(existing_tags)
            logger.info(f"[MOCK KIPPS] Updated contact {contact_id} fields: {payload}")
            return contact

        url = f"{self.base_url}/api/v1/contacts/contacts/{contact_id}/"
        with httpx.Client(timeout=10.0) as client:
            resp = client.patch(url, headers=self.headers, json=payload)
            resp.raise_for_status()
            return resp.json()

    def get_contact_by_phone(self, phone_number: str) -> Optional[Dict[str, Any]]:
        """
        Retrieves contact details by phone number.
        Maps to GET /api/v1/contacts/view-details/{phone_number}/
        """
        if self.mock_mode:
            return self._mock_contacts.get(phone_number)

        url = f"{self.base_url}/api/v1/contacts/view-details/{phone_number}/"
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(url, headers=self.headers)
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return resp.json()

    # -------------------------------------------------------------
    # 2. Campaigns & Inbound Webhooks (Mandatory Step 2: ACTION)
    # -------------------------------------------------------------

    def trigger_campaign_webhook(
        self,
        campaign_uuid: str,
        lead_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Triggers a campaign workflow via external inbound webhook.
        Maps to POST /campaign/webhook/{campaign_uuid}/inbound/
        """
        if self.mock_mode:
            logger.info(f"[MOCK KIPPS] Triggered inbound campaign {campaign_uuid} for: {lead_data.get('phone_number')}")
            return {
                "status": "success",
                "message": "Workflow started in Temporal",
                "campaign_uuid": campaign_uuid,
                "execution_id": str(uuid.uuid4()),
            }

        url = f"{self.base_url}/campaign/webhook/{campaign_uuid}/inbound/"
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, headers=self.headers, json=lead_data)
            resp.raise_for_status()
            return resp.json()

    def create_campaign_lead(
        self,
        campaign_uuid: str,
        phone_number: str,
        name: Optional[str] = None,
        lead_status: str = "Warm",
        extra_info: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Creates and registers a lead directly into a campaign.
        Maps to POST /campaign/leads/
        """
        payload = {
            "campaign": campaign_uuid,
            "phone_number": phone_number,
            "name": name,
            "lead_status": lead_status,
            "source": "WORKFLOW_WEBHOOK",
            "extra_info": extra_info or {},
        }

        if self.mock_mode:
            lead_uuid = str(uuid.uuid4())
            result = {"uuid": lead_uuid, **payload, "status": "Not Contacted"}
            self._mock_leads[lead_uuid] = result
            logger.info(f"[MOCK KIPPS] Created campaign lead {lead_uuid} for {phone_number}")
            return result

        url = f"{self.base_url}/campaign/leads/"
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, headers=self.headers, json=payload)
            resp.raise_for_status()
            return resp.json()

    # -------------------------------------------------------------
    # 3. OmniVoice Fallback (Bonus: Voicebot Outbound Call)
    # -------------------------------------------------------------

    def trigger_voicebot_fallback_call(
        self,
        voicebot_id: str,
        technician_phone: str,
        technician_name: str,
        job_summary: str,
    ) -> Dict[str, Any]:
        """
        Triggers an automated voice call to an unresponsive technician.
        Maps to POST /speech/voicebot-templates/{id}/instantiate/ or voicebot session
        """
        payload = {
            "phone_number": technician_phone,
            "recipient_name": technician_name,
            "variables": {
                "worker_name": technician_name,
                "job_summary": job_summary,
            },
        }

        call_record = {
            "call_id": str(uuid.uuid4()),
            "voicebot_id": voicebot_id,
            "technician_phone": technician_phone,
            "status": "QUEUED",
            "job_summary": job_summary,
        }
        self._mock_calls.append(call_record)

        if self.mock_mode:
            logger.info(f"[MOCK KIPPS OmniVoice] Initiated automated IVR nudge call to {technician_name} ({technician_phone})")
            return {"status": "initiated", "call_id": call_record["call_id"]}

        url = f"{self.base_url}/speech/voicebot/{voicebot_id}/"
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, headers=self.headers, json=payload)
            resp.raise_for_status()
            return resp.json()
