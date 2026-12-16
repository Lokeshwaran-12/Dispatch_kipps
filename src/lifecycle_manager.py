"""
Job Lifecycle Manager & State Machine
Coordinates transitions across the 9 stages:
NEW -> TRIAGED -> OFFERED -> ASSIGNED -> EN_ROUTE -> DONE -> VERIFIED / ESCALATED / REOPENED
Directly updates Kipps Contacts (CMS) tags and custom fields at every milestone.
"""

import os
import time
import uuid
import logging
from typing import Dict, Any, Optional, List
from enum import Enum
from pydantic import BaseModel, Field

from src.kipps_client import KippsClient
from src.nlp_parser import DispatchIntakeResult
from src.roster_engine import RosterEngine, WorkerProfile
from src.lock_manager import LockManager
from src.sheets_sync import GoogleSheetsSync
from src.whatsapp_gateway import WhatsAppGateway

logger = logging.getLogger("lifecycle_manager")
logging.basicConfig(level=logging.INFO)


class JobStage(str, Enum):
    NEW = "NEW"
    TRIAGED = "TRIAGED"
    OFFERED = "OFFERED"
    ASSIGNED = "ASSIGNED"
    EN_ROUTE = "EN_ROUTE"
    DONE = "DONE"
    VERIFIED = "VERIFIED"
    ESCALATED = "ESCALATED"
    REOPENED = "REOPENED"


class DispatchJob(BaseModel):
    job_id: str = Field(default_factory=lambda: f"JOB_{uuid.uuid4().hex[:8].upper()}")
    customer_phone: str
    customer_name: Optional[str] = None
    kipps_contact_id: Optional[str] = None
    category: str
    issue: str
    location_area: Optional[str] = None
    urgency: str = "MEDIUM"
    stage: JobStage = JobStage.NEW
    assigned_worker_id: Optional[str] = None
    contacted_workers: List[str] = Field(default_factory=list)
    declined_workers: List[str] = Field(default_factory=list)
    escalation_reason: Optional[str] = None
    customer_feedback: Optional[str] = None
    customer_lat: Optional[float] = None
    customer_lng: Optional[float] = None
    assigned_worker_distance_km: Optional[float] = None
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class JobLifecycleManager:
    def __init__(
        self,
        kipps_client: KippsClient,
        roster_engine: RosterEngine,
        lock_manager: LockManager,
    ):
        self.kipps = kipps_client
        self.roster = roster_engine
        self.locks = lock_manager
        self.sheets_sync = GoogleSheetsSync()
        self.whatsapp = WhatsAppGateway()
        self.owner_phone = os.getenv("OWNER_PHONE_NUMBER", "+917548818921")
        self.jobs: Dict[str, DispatchJob] = {}

    def intake_and_save(
        self,
        customer_phone: str,
        parsed_result: DispatchIntakeResult,
        customer_name: Optional[str] = None,
        customer_lat: Optional[float] = None,
        customer_lng: Optional[float] = None,
    ) -> DispatchJob:
        """
        Step 1: SAVE
        Ingests the request, creates the job record, and saves it to Kipps Contacts CMS.
        """
        job = DispatchJob(
            customer_phone=customer_phone,
            customer_name=customer_name,
            category=parsed_result.service_category,
            issue=parsed_result.issue_description,
            location_area=parsed_result.location_area,
            customer_lat=customer_lat,
            customer_lng=customer_lng,
            urgency=parsed_result.urgency,
            stage=JobStage.TRIAGED,
        )

        # Save to Kipps Contacts (CRM)
        contact = self.kipps.save_contact(
            phone_number=customer_phone,
            first_name=customer_name or "Valued Customer",
            tags=["DISPATCH_CUSTOMER", f"STAGE_{JobStage.TRIAGED.value}", f"CAT_{job.category}"],
            custom_fields={
                "job_id": job.job_id,
                "job_stage": JobStage.TRIAGED.value,
                "issue_description": job.issue,
                "service_area": job.location_area or "Unspecified",
                "urgency_level": job.urgency,
            },
        )
        job.kipps_contact_id = contact.get("id")
        self.jobs[job.job_id] = job
        self.sheets_sync.sync_job(job.model_dump())
        logger.info(f"[LIFECYCLE] Step 1 (SAVE) complete for Job {job.job_id} | Stage: TRIAGED")
        return job

    def dispatch_next_worker(self, job_id: str) -> Dict[str, Any]:
        """
        Step 2: ACTION
        Ranks available technicians, locks the job offer, and dispatches offer via WhatsApp.
        """
        job = self.jobs.get(job_id)
        if not job:
            return {"success": False, "reason": "JOB_NOT_FOUND"}

        # Rank remaining technicians who haven't declined yet
        ranked = self.roster.rank_workers(
            service_category=job.category,
            location_area=job.location_area,
            urgency=job.urgency,
            excluded_worker_ids=job.declined_workers,
            customer_lat=job.customer_lat,
            customer_lng=job.customer_lng,
        )

        if not ranked:
            # No available technicians found -> Escalate immediately to owner in Kipps Inbox
            return self.escalate_job(job_id, reason="NO_WORKERS_AVAILABLE_OR_ALL_DECLINED")

        best_candidate: WorkerProfile = ranked[0]["worker"]
        distance_km = ranked[0].get("distance_km")
        job.assigned_worker_distance_km = distance_km

        # Acquire 10-minute hold lock
        acquired = self.locks.acquire_offer_lock(job_id, best_candidate.id, timeout_seconds=600)
        if not acquired:
            return {"success": False, "reason": "LOCK_ACQUISITION_FAILED"}

        job.stage = JobStage.OFFERED
        if best_candidate.id not in job.contacted_workers:
            job.contacted_workers.append(best_candidate.id)
        job.updated_at = time.time()

        # Update stage in Kipps Contacts
        if job.kipps_contact_id:
            self.kipps.update_contact_fields(
                contact_id=job.kipps_contact_id,
                phone_number=job.customer_phone,
                tags=[f"STAGE_{JobStage.OFFERED.value}"],
                custom_fields={
                    "job_stage": JobStage.OFFERED.value,
                    "offered_worker": best_candidate.name,
                },
            )
        self.sheets_sync.sync_job(job.model_dump())
        
        # 3-Party WhatsApp: Dispatch Job Offer to Technician with Distance Badge & Clickable Buttons
        dist_badge = f" ({distance_km} km)" if distance_km is not None else ""
        self.whatsapp.send_message(
            best_candidate.phone_number,
            f"🚨 *NEW JOB #{job.job_id}*{dist_badge}\n"
            f"👤 {job.customer_name or 'Customer'} ({job.customer_phone})\n"
            f"📍 *Area:* {job.location_area}\n"
            f"🔧 *Issue:* {job.issue} ({job.urgency})",
            buttons=[
                {"id": "1", "title": "✅ Accept Job"},
                {"id": "2", "title": "❌ Decline Job"},
            ],
        )
        logger.info(f"[LIFECYCLE] Step 2 (ACTION) offered Job {job.job_id} to {best_candidate.name} ({best_candidate.id})")
        return {
            "success": True,
            "status": "OFFERED",
            "candidate": best_candidate,
            "job": job,
        }

    def handle_worker_accept(self, job_id: str, worker_id: str) -> Dict[str, Any]:
        """
        Handles technician acceptance with atomic lock confirmation.
        """
        job = self.jobs.get(job_id)
        if not job:
            return {"success": False, "reason": "JOB_NOT_FOUND"}

        claim_result = self.locks.claim_job_atomically(job_id, worker_id)
        if not claim_result.get("success"):
            logger.warning(f"Worker {worker_id} could not claim job {job_id}: {claim_result.get('message')}")
            return claim_result

        # Success - Transition to ASSIGNED
        job.stage = JobStage.ASSIGNED
        job.assigned_worker_id = worker_id
        job.updated_at = time.time()
        self.roster.increment_worker_load(worker_id)

        worker = self.roster.get_worker_by_id(worker_id)
        worker_name = worker.name if worker else "Assigned Technician"

        # Update Kipps Contacts
        if job.kipps_contact_id:
            self.kipps.update_contact_fields(
                contact_id=job.kipps_contact_id,
                phone_number=job.customer_phone,
                tags=[f"STAGE_{JobStage.ASSIGNED.value}", f"WORKER_{worker_id}"],
                custom_fields={
                    "job_stage": JobStage.ASSIGNED.value,
                    "assigned_worker_id": worker_id,
                    "assigned_worker_name": worker_name,
                },
            )
        self.sheets_sync.sync_job(job.model_dump())
        
        # 3-Party WhatsApp: Notify Customer
        self.whatsapp.send_message(
            job.customer_phone,
            f"🎉 *Technician Assigned!* (#{job.job_id})\n"
            f"👨‍🔧 *{worker_name}* ({worker.phone_number if worker else ''})\n"
            f"📍 Heading to *{job.location_area}* for *{job.issue}*."
        )
        logger.info(f"[LIFECYCLE] Job {job_id} successfully ASSIGNED to {worker_name}")
        return {
            "success": True,
            "stage": JobStage.ASSIGNED.value,
            "worker_name": worker_name,
            "job": job,
        }

    def handle_worker_decline(self, job_id: str, worker_id: str) -> Dict[str, Any]:
        """
        Handles technician refusal, releases hold lock, and cascades to the next candidate.
        """
        job = self.jobs.get(job_id)
        if not job:
            return {"success": False, "reason": "JOB_NOT_FOUND"}

        if worker_id not in job.declined_workers:
            job.declined_workers.append(worker_id)

        self.locks.release_offer_lock(job_id, worker_id)
        logger.info(f"[LIFECYCLE] Worker {worker_id} declined Job {job_id}. Cascading to next candidate...")
        return self.dispatch_next_worker(job_id)

    def handle_worker_timeout_or_silence(self, job_id: str, worker_id: str) -> Dict[str, Any]:
        """
        Bonus: Initiates a voice nudge call via Kipps OmniVoice before reassigning.
        """
        job = self.jobs.get(job_id)
        worker = self.roster.get_worker_by_id(worker_id)
        if worker:
            # Trigger voice fallback call
            self.kipps.trigger_voicebot_fallback_call(
                voicebot_id="voice-bot-dispatch-01",
                technician_phone=worker.phone_number,
                technician_name=worker.name,
                job_summary=f"{job.issue} at {job.location_area}",
            )

        # Release lock and cascade to next technician
        return self.handle_worker_decline(job_id, worker_id)

    def mark_en_route(self, job_id: str) -> Dict[str, Any]:
        job = self.jobs.get(job_id)
        if not job or job.stage != JobStage.ASSIGNED:
            return {"success": False, "reason": "INVALID_STATE"}

        job.stage = JobStage.EN_ROUTE
        job.updated_at = time.time()
        if job.kipps_contact_id:
            self.kipps.update_contact_fields(
                contact_id=job.kipps_contact_id,
                phone_number=job.customer_phone,
                tags=[f"STAGE_{JobStage.EN_ROUTE.value}"],
                custom_fields={"job_stage": JobStage.EN_ROUTE.value},
            )
        self.sheets_sync.sync_job(job.model_dump())
        
        # 3-Party WhatsApp: Alert Customer technician is on the way
        worker = self.roster.get_worker_by_id(job.assigned_worker_id) if job.assigned_worker_id else None
        worker_name = worker.name if worker else "Your Technician"
        self.whatsapp.send_message(
            job.customer_phone,
            f"🚗 *Technician On the Way!* (#{job.job_id})\n"
            f"*{worker_name}* is now en route to *{job.location_area}*."
        )
        logger.info(f"[LIFECYCLE] Job {job_id} is now EN_ROUTE")
        return {"success": True, "stage": JobStage.EN_ROUTE.value}

    def mark_done(self, job_id: str) -> Dict[str, Any]:
        job = self.jobs.get(job_id)
        if not job:
            return {"success": False, "reason": "JOB_NOT_FOUND"}

        job.stage = JobStage.DONE
        job.updated_at = time.time()
        if job.assigned_worker_id:
            self.roster.decrement_worker_load(job.assigned_worker_id)

        if job.kipps_contact_id:
            self.kipps.update_contact_fields(
                contact_id=job.kipps_contact_id,
                phone_number=job.customer_phone,
                tags=[f"STAGE_{JobStage.DONE.value}"],
                custom_fields={"job_stage": JobStage.DONE.value},
            )
        self.sheets_sync.sync_job(job.model_dump())
        
        # 3-Party WhatsApp: Follow-up & Verification prompt to Customer with Clickable Buttons
        self.whatsapp.send_message(
            job.customer_phone,
            f"🔧 *Repair Complete!* (#{job.job_id})\n"
            f"Is your *{job.issue}* fully resolved?",
            buttons=[
                {"id": "RESOLVED", "title": "✅ Issue Resolved"},
                {"id": "NOT_FIXED", "title": "⚠️ Still Not Fixed"},
            ],
        )
        logger.info(f"[LIFECYCLE] Job {job_id} marked DONE. Queuing verification check...")
        return {"success": True, "stage": JobStage.DONE.value}

    def mark_verified(self, job_id: str, feedback: str) -> Dict[str, Any]:
        """
        Step 3: FOLLOW-UP (Resolved)
        Customer confirms resolution -> Job marked VERIFIED & Closed.
        """
        job = self.jobs.get(job_id)
        if not job:
            return {"success": False, "reason": "JOB_NOT_FOUND"}

        job.stage = JobStage.VERIFIED
        job.customer_feedback = feedback
        job.updated_at = time.time()

        if job.kipps_contact_id:
            self.kipps.update_contact_fields(
                contact_id=job.kipps_contact_id,
                phone_number=job.customer_phone,
                tags=[f"STAGE_{JobStage.VERIFIED.value}", "TICKET_RESOLVED"],
                custom_fields={
                    "job_stage": JobStage.VERIFIED.value,
                    "resolution_verified": True,
                    "customer_feedback": feedback,
                },
            )
        self.sheets_sync.sync_job(job.model_dump())
        logger.info(f"[LIFECYCLE] Step 3 (FOLLOW-UP): Job {job_id} VERIFIED and closed!")
        return {"success": True, "stage": JobStage.VERIFIED.value}

    def reopen_job(self, job_id: str, feedback: str, reason: str = "CUSTOMER_UNRESOLVED") -> Dict[str, Any]:
        """
        Step 3: FOLLOW-UP (Doubtful / Incomplete fix)
        Customer reports problem not fixed -> Reopens ticket and escalates to Kipps Inbox.
        """
        job = self.jobs.get(job_id)
        if not job:
            return {"success": False, "reason": "JOB_NOT_FOUND"}

        job.stage = JobStage.REOPENED
        job.customer_feedback = feedback
        job.escalation_reason = reason
        job.updated_at = time.time()

        if job.kipps_contact_id:
            self.kipps.update_contact_fields(
                contact_id=job.kipps_contact_id,
                phone_number=job.customer_phone,
                tags=[f"STAGE_{JobStage.REOPENED.value}", "ACTION_REQUIRED", "KIPPS_INBOX_ESCALATION"],
                custom_fields={
                    "job_stage": JobStage.REOPENED.value,
                    "reopen_reason": reason,
                    "customer_feedback": feedback,
                },
            )
        self.sheets_sync.sync_job(job.model_dump())
        
        # Notify only the assigned technician for this job if reopened
        if job.assigned_worker_id:
            assigned_worker = self.roster.get_worker_by_id(job.assigned_worker_id)
            if assigned_worker:
                self.whatsapp.send_message(
                    assigned_worker.phone_number,
                    f"🚨 *REOPENED JOB ALERT [{job.job_id}]*\n"
                    f"👤 *Customer:* {job.customer_name or 'Customer'} ({job.customer_phone})\n"
                    f"📍 *Location:* {job.location_area}\n"
                    f"🔧 *Issue:* {job.issue}\n"
                    f"💬 *Customer Feedback:* \"{feedback}\"\n"
                    f"Please follow up with the customer immediately."
                )
        logger.warning(f"[LIFECYCLE] Step 3 (FOLLOW-UP): Job {job_id} REOPENED! Escalated to Kipps Inbox.")
        return {"success": True, "stage": JobStage.REOPENED.value, "reason": reason}

    def escalate_job(self, job_id: str, reason: str) -> Dict[str, Any]:
        """
        Handoff to Kipps Unified Inbox when automation cannot safely resolve.
        """
        job = self.jobs.get(job_id)
        if not job:
            return {"success": False, "reason": "JOB_NOT_FOUND"}

        job.stage = JobStage.ESCALATED
        job.escalation_reason = reason
        job.updated_at = time.time()

        if job.kipps_contact_id:
            self.kipps.update_contact_fields(
                contact_id=job.kipps_contact_id,
                phone_number=job.customer_phone,
                tags=[f"STAGE_{JobStage.ESCALATED.value}", "OWNER_ATTENTION_REQUIRED"],
                custom_fields={
                    "job_stage": JobStage.ESCALATED.value,
                    "escalation_reason": reason,
                    "attempted_workers": ", ".join(job.contacted_workers),
                },
            )
        logger.warning(f"[LIFECYCLE] Job {job_id} ESCALATED to Kipps Inbox: {reason}")
        return {"success": True, "stage": JobStage.ESCALATED.value, "reason": reason}

    def handle_technician_shift_message(
        self,
        worker_phone: str,
        message_text: str,
        lat: Optional[float] = None,
        lng: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Handles daily WhatsApp shift check-in / check-out from field technicians.
        Technician can text 'Start shift, at Guindy' or share a WhatsApp location pin.
        """
        worker = self.roster.get_worker_by_phone(worker_phone)
        if not worker:
            return {"success": False, "message": "Technician phone not registered in roster"}

        lower = message_text.lower().strip()

        # Check for Check-out intent
        if any(w in lower for w in ["end shift", "off duty", "bye", "going home", "stop shift", "offline"]):
            res = self.roster.check_out_worker(worker.id)
            self.whatsapp.send_message(
                worker.phone_number,
                f"🛑 Shift Ended! You are marked OFF DUTY. You will not receive new dispatches until your next shift."
            )
            return res

        # Check for Check-in / Location update intent
        # Extract area name if provided e.g. "at Guindy", "in Velachery"
        area = None
        for a_key in ["guindy", "velachery", "t. nagar", "t nagar", "adyar", "mylapore", "anna nagar", "tambaram", "omr", "porur"]:
            if a_key in lower:
                area = a_key.title()
                break

        res = self.roster.check_in_worker(
            worker_id=worker.id,
            area_name=area or worker.current_area,
            lat=lat,
            lng=lng
        )

        loc_desc = res.get("current_area") or "Current Location"
        self.whatsapp.send_message(
            worker.phone_number,
            f"✅ Good morning {worker.name}!\n"
            f"📍 Shift Started: ON DUTY at {loc_desc}.\n"
            f"⚡ Ready to receive nearby dispatches!"
        )
        return res

