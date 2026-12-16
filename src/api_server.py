"""
DispatchBot FastAPI Webhook Server
Handles incoming webhooks from Kipps.AI WhatsApp Agent, n8n orchestrator, and field technicians.
Exposes REST endpoints for the complete dispatch lifecycle.
"""

import os
import logging
from typing import Dict, Any, Optional
from dotenv import load_dotenv

# Ensure .env is loaded before initializing any clients
load_dotenv()

from fastapi import FastAPI, HTTPException, Request, BackgroundTasks
from fastapi.responses import HTMLResponse, FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from src.web_ui import HTML_PAGE
from src.sheets_sync import CSV_FILE_PATH

from src.kipps_client import KippsClient
from src.nlp_parser import IndicNLPParser
from src.roster_engine import RosterEngine
from src.lock_manager import LockManager
from src.lifecycle_manager import JobLifecycleManager, JobStage
from src.verification_classifier import VerificationClassifier
from src.conversation_manager import ConversationManager
from src.meta_whatsapp_client import MetaWhatsAppClient

logger = logging.getLogger("api_server")
logging.basicConfig(level=logging.INFO)

app = FastAPI(
    title="DispatchBot Engine API",
    description="Autonomous WhatsApp Dispatch Agent for Small Service Teams · Kipps.AI Hackathon Season 2",
    version="1.0.0",
)

# Initialize core singletons
kipps_client = KippsClient()
nlp_parser = IndicNLPParser(use_bedrock=True)
roster_engine = RosterEngine()
lock_manager = LockManager()
lifecycle_manager = JobLifecycleManager(kipps_client, roster_engine, lock_manager)
verification_classifier = VerificationClassifier()
conversation_manager = ConversationManager(roster_engine, kipps_client, nlp_parser)
meta_whatsapp_client = MetaWhatsAppClient()


# --- Pydantic Schemas for Webhooks ---

class CustomerIntakeWebhook(BaseModel):
    phone_number: str
    message_text: str
    customer_name: Optional[str] = None
    media_url: Optional[str] = None
    channel: str = "WHATSAPP"


class WorkerResponseWebhook(BaseModel):
    job_id: str
    worker_id: str
    action: str = Field(..., description="ACCEPT or DECLINE")


class JobStatusUpdateWebhook(BaseModel):
    job_id: str
    status: str = Field(..., description="EN_ROUTE or DONE")


class VerificationFeedbackWebhook(BaseModel):
    job_id: str
    customer_reply: str


class TechShiftWebhook(BaseModel):
    phone_number: str
    message: str
    lat: Optional[float] = None
    lng: Optional[float] = None


class ConversationalMessageRequest(BaseModel):
    phone_number: str
    message: str
    name: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    is_live_location: bool = False
    is_audio: bool = False


# --- Endpoints ---

@app.get("/", response_class=HTMLResponse)
def get_web_simulator():
    """Interactive 3-party WhatsApp Web Simulator for live hackathon testing."""
    return HTML_PAGE


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "mock_mode": kipps_client.mock_mode,
        "total_jobs": len(lifecycle_manager.jobs),
    }


@app.get("/api/n8n/workflow")
def get_n8n_workflow():
    """Returns the production n8n JSON workflow file for direct download/viewing."""
    workflow_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "workflows", "dispatchbot_n8n.json")
    if os.path.exists(workflow_path):
        return FileResponse(workflow_path, media_type="application/json", filename="dispatchbot_n8n.json")
    raise HTTPException(status_code=404, detail="Workflow file not found")


@app.get("/api/roster")
def get_technician_roster():
    """Returns real-time status and GPS coordinates of all field technicians."""
    return [w.model_dump() for w in roster_engine.roster]


@app.post("/api/technician/shift")
def update_technician_shift(payload: TechShiftWebhook):
    """Updates technician shift status (ON_DUTY / OFF_DUTY) and live GPS location."""
    return lifecycle_manager.handle_technician_shift_message(
        worker_phone=payload.phone_number,
        message_text=payload.message,
        lat=payload.lat,
        lng=payload.lng,
    )


@app.post("/webhook/kipps/customer-intake")
async def handle_customer_intake(payload: CustomerIntakeWebhook):
    """
    Inbound webhook triggered when a customer sends a WhatsApp text or voice note transcript.
    Executes:
      1. SAVE: Entity extraction + Kipps Contacts CMS profile creation.
      2. ACTION: Worker ranking + 10-minute timed WhatsApp offer dispatch.
    """
    raw_text = payload.message_text.strip()
    if not raw_text:
        raise HTTPException(status_code=400, detail="Empty message received.")

    # 1. Indic NLP Entity Extraction
    parsed = nlp_parser.parse_message(raw_text)

    # If out of scope (e.g. car repair for an AC business)
    if not parsed.is_serviceable:
        return {
            "status": "UNSUPPORTED",
            "message": "We currently specialize in AC, plumbing, and electrical repairs. We do not service this request.",
            "detected_category": parsed.service_category,
        }

    # If missing location or critical detail, request follow-up
    if "location_area" in parsed.missing_fields:
        return {
            "status": "NEED_MORE_INFO",
            "reply_prompt": "Thanks for contacting us! Could you please share your neighborhood or area (e.g., T. Nagar, Anna Nagar) so we can dispatch the closest technician?",
            "parsed": parsed.model_dump(),
        }

    # 2. SAVE: Create / Update Kipps Contacts CMS
    job = lifecycle_manager.intake_and_save(
        customer_phone=payload.phone_number,
        parsed_result=parsed,
        customer_name=payload.customer_name,
    )

    # 3. ACTION: Rank workers and dispatch job offer
    dispatch_result = lifecycle_manager.dispatch_next_worker(job.job_id)

    candidate = dispatch_result.get("candidate")
    return {
        "status": "DISPATCHED",
        "job_id": job.job_id,
        "category": job.category,
        "issue": job.issue,
        "location_area": job.location_area,
        "urgency": job.urgency,
        "candidate_offered": {
            "id": candidate.id,
            "name": candidate.name,
            "phone": candidate.phone_number,
        } if candidate else None,
        "dispatch_details": {
            "candidate_name": candidate.name if candidate else None,
            "offer_status": dispatch_result.get("status"),
        },
    }


@app.post("/webhook/kipps/worker-response")
async def handle_worker_response(payload: WorkerResponseWebhook):
    """
    Inbound webhook when a field technician replies ACCEPT or DECLINE to a WhatsApp offer.
    Enforces atomic concurrency locking to guarantee 0.0% double assignments.
    """
    job = lifecycle_manager.jobs.get(payload.job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job ID not found.")

    action = payload.action.upper().strip()

    if action == "ACCEPT":
        result = lifecycle_manager.handle_worker_accept(payload.job_id, payload.worker_id)
        if not result.get("success"):
            return {
                "status": "CONFLICT",
                "message": result.get("message"),
                "assigned_to": result.get("assigned_to"),
            }
        return {
            "status": "SUCCESS",
            "message": f"Job {payload.job_id} assigned to {result.get('worker_name')}",
            "job_stage": "ASSIGNED",
        }

    elif action == "DECLINE":
        result = lifecycle_manager.handle_worker_decline(payload.job_id, payload.worker_id)
        return {
            "status": "DECLINED_CASCADED",
            "next_status": result.get("status"),
            "next_candidate": result.get("candidate").name if result.get("candidate") else None,
        }

    else:
        raise HTTPException(status_code=400, detail="Invalid action. Must be ACCEPT or DECLINE.")


@app.post("/webhook/kipps/job-status-update")
async def handle_job_status_update(payload: JobStatusUpdateWebhook):
    """
    Technician status updates over WhatsApp: EN_ROUTE or DONE.
    """
    status = payload.status.upper().strip()
    if status == "EN_ROUTE":
        res = lifecycle_manager.mark_en_route(payload.job_id)
        return res
    elif status == "DONE":
        res = lifecycle_manager.mark_done(payload.job_id)
        return res
    else:
        raise HTTPException(status_code=400, detail="Status must be EN_ROUTE or DONE.")


@app.post("/webhook/kipps/verification-feedback")
async def handle_verification_feedback(payload: VerificationFeedbackWebhook):
    """
    Step 3: FOLLOW-UP (Post-service verification).
    Customer replies with feedback.
    Detects doubtful or unresolved issues and escalates to Kipps Inbox immediately.
    """
    classified = verification_classifier.classify_feedback(payload.customer_reply)

    if classified.recommended_action == "CLOSE":
        res = lifecycle_manager.mark_verified(payload.job_id, payload.customer_reply)
        return {
            "status": "VERIFIED_AND_CLOSED",
            "sentiment": classified.sentiment,
            "reasoning": classified.reasoning,
        }
    else:
        res = lifecycle_manager.reopen_job(
            job_id=payload.job_id,
            feedback=payload.customer_reply,
            reason=classified.reasoning,
        )
        return {
            "status": "REOPENED_AND_ESCALATED",
            "sentiment": classified.sentiment,
            "reasoning": classified.reasoning,
            "escalated_to": "KIPPS_UNIFIED_INBOX",
        }


@app.post("/api/technician/message")
async def post_technician_message(payload: ConversationalMessageRequest):
    """
    Dedicated endpoint for Technician WhatsApp channel.
    Accepts text, voice note transcripts, and live location pins.
    Handles self-registration, shift check-in, live location updates, job actions, and shift logout.
    """
    phone = payload.phone_number.strip()
    body = payload.message.strip()
    worker = roster_engine.get_worker_by_phone(phone)
    lower = body.lower()

    # Check for pending job offer replies
    if worker:
        pending_job = None
        for j in lifecycle_manager.jobs.values():
            if j.stage == JobStage.OFFERED and worker.id in j.contacted_workers and worker.id not in j.declined_workers:
                pending_job = j
                break

        if pending_job and body in ["1", "ACCEPT", "accept", "Yes", "yes"]:
            res = lifecycle_manager.handle_worker_accept(pending_job.job_id, worker.id)
            return {"type": "TECH_ACCEPTED", "reply": f"✅ Offer accepted for Job {pending_job.job_id}! Head to customer location.", "result": res}
        elif pending_job and body in ["2", "DECLINE", "decline", "No", "no"]:
            res = lifecycle_manager.handle_worker_decline(pending_job.job_id, worker.id)
            return {"type": "TECH_DECLINED", "reply": f"❌ Job offer declined. Cascading to next nearest technician.", "result": res}

        # Check for active assigned jobs
        assigned_job = None
        for j in lifecycle_manager.jobs.values():
            if j.assigned_worker_id == worker.id and j.stage in [JobStage.ASSIGNED, JobStage.EN_ROUTE]:
                assigned_job = j
                break

        if assigned_job:
            if any(w in lower for w in ["en route", "enroute", "on the way", "started", "traveling"]):
                res = lifecycle_manager.mark_en_route(assigned_job.job_id)
                return {"type": "TECH_EN_ROUTE", "reply": "🚗 Status updated to EN ROUTE! Customer notified.", "result": res}
            elif any(w in lower for w in ["done", "complete", "finished", "solved", "fixed"]):
                res = lifecycle_manager.mark_done(assigned_job.job_id)
                return {"type": "TECH_JOB_DONE", "reply": "🎉 Repair marked COMPLETE! Customer verification triggered.", "result": res}

    # Pass to ConversationManager for registration, shift check-in, live location, logout
    conv_res = conversation_manager.handle_technician_message(
        phone=phone,
        text=body,
        lat=payload.lat,
        lng=payload.lng,
        is_live_location=payload.is_live_location,
    )
    return conv_res


@app.post("/api/customer/message")
async def post_customer_message(payload: ConversationalMessageRequest):
    """
    Dedicated endpoint for Customer WhatsApp channel.
    Accepts text, voice note transcripts, and location pins.
    Handles customer registration, problem intake (electrical, vehicles, appliances, plumbing), and dispatch.
    """
    phone = payload.phone_number.strip()
    body = payload.message.strip()

    # Check if this customer has a completed job waiting for verification feedback
    waiting_job = None
    clean_target = phone.replace("+", "")
    for j in lifecycle_manager.jobs.values():
        if j.customer_phone.replace("+", "") == clean_target and j.stage == JobStage.DONE:
            waiting_job = j
            break

    if waiting_job:
        classified = verification_classifier.classify_feedback(body)
        if classified.recommended_action == "CLOSE":
            res = lifecycle_manager.mark_verified(waiting_job.job_id, body)
            return {
                "type": "VERIFIED_AND_CLOSED",
                "reply": "🙏 Thank you for your feedback! We're delighted everything is working properly. Have a wonderful day!",
                "result": res,
            }
        else:
            res = lifecycle_manager.reopen_job(job_id=waiting_job.job_id, feedback=body, reason=classified.reasoning)
            return {
                "type": "REOPENED_AND_ESCALATED",
                "reply": "⚠️ We are sorry the issue was not fully resolved. We have escalated this to our lead supervisor and will contact you immediately.",
                "result": res,
            }

    # Handle intake / registration via ConversationManager
    conv_res = conversation_manager.handle_customer_message(
        phone=phone,
        text=body,
        name=payload.name,
        lat=payload.lat,
        lng=payload.lng,
    )

    if conv_res["type"] in ["CUSTOMER_REGISTRATION_PROMPT", "NEED_LOCATION"]:
        return conv_res

    # Customer Intake Ready -> Execute SAVE & ACTION
    parsed = conv_res["parsed"]
    job = lifecycle_manager.intake_and_save(
        customer_phone=phone,
        parsed_result=parsed,
        customer_name=conv_res["customer_name"],
        customer_lat=conv_res["lat"],
        customer_lng=conv_res["lng"],
    )

    dispatch_res = lifecycle_manager.dispatch_next_worker(job.job_id)
    candidate = dispatch_res.get("candidate")
    candidate_name = candidate.name if candidate else "Nearest Available Technician"

    booking_reply = (
        f"✅ *Repair Request Booked!* (Job #{job.job_id})\n\n"
        f"👤 *Customer:* {job.customer_name}\n"
        f"📍 *Location:* {job.location_area}\n"
        f"🛠️ *Issue:* {job.issue} ({job.category})\n"
        f"⚡ *Urgency:* {job.urgency}\n\n"
        f"📲 *Assigned Tech Candidate:* {candidate_name}\n"
        f"Offer card sent to technician's WhatsApp. You will receive live updates as they accept and head to your doorstep!"
    )

    return {
        "type": "JOB_DISPATCHED",
        "job_id": job.job_id,
        "reply": booking_reply,
        "candidate": candidate_name,
        "stage": job.stage,
    }


# --- Meta WhatsApp Cloud API Webhook (Official Free Meta Tier) ---

@app.get("/webhook/meta/inbound")
def verify_meta_webhook(request: Request):
    """
    Verification endpoint required by Meta WhatsApp Cloud API.
    Handles 'hub.challenge' challenge-response handshake when registering webhook URL.
    """
    mode = request.query_params.get("hub.mode")
    token = request.query_params.get("hub.verify_token")
    challenge = request.query_params.get("hub.challenge")

    expected_token = os.getenv("META_VERIFY_TOKEN", "dispatchbot_verify_token_2026")

    if mode == "subscribe" and token == expected_token:
        logger.info("[META WEBHOOK] Handshake verified successfully!")
        return PlainTextResponse(challenge, status_code=200)

    logger.warning(f"[META WEBHOOK] Verification failed. Token: '{token}', Expected: '{expected_token}'")
    raise HTTPException(status_code=403, detail="Verification token mismatch")


@app.post("/webhook/meta/inbound")
async def handle_meta_inbound(request: Request):
    """
    Inbound message receiver for official Meta WhatsApp Cloud API.
    Parses real incoming messages, audio notes, and location pins sent from real mobile phones.
    """
    try:
        data = await request.json()
    except Exception:
        return {"status": "INVALID_JSON"}

    # Meta webhook structure
    entries = data.get("entry", [])
    for entry in entries:
        changes = entry.get("changes", [])
        for change in changes:
            val = change.get("value", {})
            metadata = val.get("metadata", {})
            inbound_phone_id = metadata.get("phone_number_id")
            messages = val.get("messages", [])
            statuses = val.get("statuses", [])
            contacts = val.get("contacts", [])
            if messages:
                logger.info(f"[META WEBHOOK] Received {len(messages)} inbound message(s) on Phone ID {inbound_phone_id}")
            elif statuses:
                status_info = statuses[0].get("status") if statuses else "unknown"
                errors = statuses[0].get("errors", [])
                logger.info(f"[META WEBHOOK STATUS] Delivery update: {status_info} | Errors: {errors} | WAMID: {statuses[0].get('id')}")
            sender_name = contacts[0].get("profile", {}).get("name", "WhatsApp User") if contacts else "WhatsApp User"

            for msg in messages:
                from_number = msg.get("from")  # e.g. '917548818921'
                phone_formatted = f"+{from_number}"
                msg_type = msg.get("type")
                
                body = ""
                lat = None
                lng = None
                is_audio = False
                voice_transcript_note = ""

                if msg_type == "text":
                    body = msg.get("text", {}).get("body", "")
                elif msg_type == "interactive":
                    inter = msg.get("interactive", {})
                    inter_type = inter.get("type")
                    if inter_type == "button_reply":
                        body = inter.get("button_reply", {}).get("id") or inter.get("button_reply", {}).get("title", "")
                    elif inter_type == "list_reply":
                        body = inter.get("list_reply", {}).get("id") or inter.get("list_reply", {}).get("title", "")
                elif msg_type == "button":
                    body = msg.get("button", {}).get("payload") or msg.get("button", {}).get("text", "")
                elif msg_type == "location":
                    loc = msg.get("location", {})
                    lat = loc.get("latitude")
                    lng = loc.get("longitude")
                    body = f"Location pin at ({lat}, {lng})"
                elif msg_type in ["audio", "voice"]:
                    is_audio = True
                    audio_obj = msg.get("audio") or msg.get("voice") or {}
                    media_id = audio_obj.get("id")
                    transcript = meta_whatsapp_client.download_and_transcribe_audio(media_id) if media_id else None
                    if transcript:
                        body = transcript
                        voice_transcript_note = f"🎙️ *Voice Note Heard:* _\"{transcript}\"_\n\n"
                    else:
                        body = ""
                else:
                    body = f"Received {msg_type} message"

                logger.info(f"[META INBOUND] From: {phone_formatted} ({sender_name}) | Body: '{body}' | is_audio={is_audio}")

                if is_audio and not body:
                    msg_id = msg.get("id")
                    meta_whatsapp_client.send_text_message(
                        from_number,
                        "🎙️ *Sorry, I couldn't hear that voice note clearly.*\nPlease speak a bit louder and clearer, or type your details in text!",
                        context_msg_id=msg_id,
                        phone_number_id=inbound_phone_id,
                    )
                    continue

                lower_body = body.strip().lower()
                reply_text = ""
                reply_buttons = None

                # A. Check if sender is a technician with a pending job offer (1=ACCEPT, 2=DECLINE) or active job (EN ROUTE / DONE)
                worker = roster_engine.get_worker_by_phone(phone_formatted)
                if worker and lower_body not in ["reset", "clear", "hi", "hello", "start", "menu", "register_tech", "start_shift"]:
                    pending_job = next(
                        (j for j in lifecycle_manager.jobs.values()
                         if j.stage == JobStage.OFFERED and worker.id in j.contacted_workers and worker.id not in j.declined_workers),
                        None
                    )
                    if pending_job and lower_body in ["1", "accept", "✅ accept job", "yes"]:
                        accept_res = lifecycle_manager.handle_worker_accept(pending_job.job_id, worker.id)
                        if accept_res.get("success"):
                            reply_text = (
                                f"✅ *Job #{pending_job.job_id} Assigned to You!*\n"
                                f"👤 {pending_job.customer_name} ({pending_job.customer_phone})\n"
                                f"📍 {pending_job.location_area} | 🔧 {pending_job.issue}"
                            )
                            reply_buttons = [
                                {"id": "EN_ROUTE", "title": "🚗 En Route"},
                                {"id": "DONE", "title": "🎉 Job Done"},
                            ]
                        else:
                            reply_text = f"⚠️ *Job #{pending_job.job_id} was already claimed.* Stand by for the next alert!"
                    elif pending_job and lower_body in ["2", "decline", "❌ decline job", "no"]:
                        cascade_res = lifecycle_manager.handle_worker_decline(pending_job.job_id, worker.id)
                        next_cand = cascade_res.get("candidate")
                        if next_cand:
                            reply_text = f"❌ *Declined #{pending_job.job_id}.* Reassigned to *{next_cand.name}*."
                        else:
                            reply_text = f"❌ *Declined #{pending_job.job_id}.* Escalated to priority desk."
                    else:
                        assigned_job = next(
                            (j for j in lifecycle_manager.jobs.values()
                             if j.assigned_worker_id == worker.id and j.stage in [JobStage.ASSIGNED, JobStage.EN_ROUTE]),
                            None
                        )
                        if assigned_job:
                            if lower_body == "en_route" or any(w in lower_body for w in ["en route", "enroute", "on the way", "started", "traveling"]):
                                lifecycle_manager.mark_en_route(assigned_job.job_id)
                                reply_text = (
                                    f"🚗 *Marked EN ROUTE* (#{assigned_job.job_id})\n"
                                    f"Customer notified. Tap *🎉 Job Done* once finished!"
                                )
                                reply_buttons = [
                                    {"id": "DONE", "title": "🎉 Job Done"},
                                ]
                            elif lower_body == "done" or any(w in lower_body for w in ["done", "complete", "finished", "solved", "fixed"]):
                                lifecycle_manager.mark_done(assigned_job.job_id)
                                reply_text = (
                                    f"🎉 *Job #{assigned_job.job_id} Completed!*\n"
                                    f"Sent verification check to *{assigned_job.customer_name}*."
                                )

                # B. Check if sender is a customer replying to a post-service verification prompt (JobStage.DONE)
                if not reply_text and lower_body not in ["reset", "clear", "hi", "hello", "start", "menu", "1", "2"]:
                    clean_target = phone_formatted.replace("+", "")
                    waiting_job = next(
                        (j for j in lifecycle_manager.jobs.values()
                         if j.customer_phone.replace("+", "") == clean_target and j.stage == JobStage.DONE),
                        None
                    )
                    if waiting_job:
                        if lower_body in ["resolved", "✅ issue resolved", "yes", "fixed", "good", "done"]:
                            lifecycle_manager.mark_verified(waiting_job.job_id, body)
                            reply_text = f"🙏 *Thank you!* Job #{waiting_job.job_id} is verified & closed."
                        elif lower_body in ["not_fixed", "⚠️ still not fixed", "no", "not working", "bad"]:
                            lifecycle_manager.reopen_job(waiting_job.job_id, body, "Customer reported issue still not fixed")
                            reply_text = f"⚠️ *Ticket #{waiting_job.job_id} Reopened!* We alerted your technician & priority desk for immediate follow-up."
                        else:
                            classified = verification_classifier.classify_feedback(body)
                            if classified.recommended_action == "CLOSE":
                                lifecycle_manager.mark_verified(waiting_job.job_id, body)
                                reply_text = f"🙏 *Thank you!* Job #{waiting_job.job_id} is verified & closed."
                            else:
                                lifecycle_manager.reopen_job(waiting_job.job_id, body, classified.reasoning)
                                reply_text = f"⚠️ *Ticket #{waiting_job.job_id} Reopened!* We alerted your technician & priority desk for immediate follow-up."

                # C. Otherwise route via ConversationManager's Unified Inbound Handler
                if not reply_text:
                    res = conversation_manager.handle_unified_inbound(
                        phone=phone_formatted,
                        text=body,
                        sender_name=sender_name,
                        lat=lat,
                        lng=lng,
                        is_live_location=bool(lat and lng and not body),
                        is_audio=is_audio
                    )

                    reply_text = res.get("reply", "")
                    reply_buttons = res.get("buttons")

                    # If customer intake is ready, trigger SAVE & ACTION (dispatch job)
                    if res.get("type") == "CUSTOMER_INTAKE_READY":
                        parsed = res["parsed"]
                        job = lifecycle_manager.intake_and_save(
                            customer_phone=phone_formatted,
                            parsed_result=parsed,
                            customer_name=res["customer_name"],
                            customer_lat=res["lat"],
                            customer_lng=res["lng"],
                        )
                        dispatch_res = lifecycle_manager.dispatch_next_worker(job.job_id)
                        candidate = dispatch_res.get("candidate")
                        if candidate:
                            reply_text = (
                                f"✅ *Booking Confirmed!* (#{job.job_id})\n"
                                f"📍 {job.location_area} | 🛠️ {job.issue}\n"
                                f"👨‍🔧 *Matched Tech:* {candidate.name}\n"
                                f"Waiting for technician to accept..."
                            )
                        else:
                            reply_text = (
                                f"⏳ *Request Logged!* (#{job.job_id})\n"
                                f"📍 {job.location_area} | 🛠️ {job.issue}\n"
                                f"All technicians are busy. Escalated to priority desk!"
                            )

                # Send real outbound reply via Meta Cloud API (with context message ID and interactive buttons)
                if reply_text:
                    if voice_transcript_note:
                        reply_text = voice_transcript_note + reply_text
                    msg_id = msg.get("id")
                    send_res = meta_whatsapp_client.send_text_message(
                        from_number,
                        reply_text,
                        context_msg_id=msg_id,
                        phone_number_id=inbound_phone_id,
                        buttons=reply_buttons,
                    )
                    logger.info(f"[META SEND RESULT] to {from_number}: {send_res}")

    return {"status": "SUCCESS"}


@app.get("/api/jobs")
def list_all_jobs():
    """
    Returns all registered jobs and metrics for owner dashboard or Google Sheets sync.
    """
    return [j.model_dump() for j in lifecycle_manager.jobs.values()]


@app.get("/api/export/csv")
def download_live_csv():
    """Downloads the real-time Google Sheets / CSV sync file."""
    if os.path.exists(CSV_FILE_PATH):
        return FileResponse(CSV_FILE_PATH, media_type="text/csv", filename="dispatches_live.csv")
    raise HTTPException(status_code=404, detail="No dispatches recorded yet.")
