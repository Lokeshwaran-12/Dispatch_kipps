"""
DispatchBot Conversational State Manager
Manages multi-turn WhatsApp conversation flows for:
1. Field Technicians:
   - Self-onboarding / Registration (Name, Phone, Base Area, Skills)
   - Shift check-in & Live Location tracking
   - Live location expiry alerts & reshare prompts
   - Shift completion ('logout', 'duty complete')
   - Job offer acceptance ('1'), decline ('2'), en route, done
2. Customers:
   - Registration (Name, Phone, Address / GPS Pin)
   - Service request intake for Electrical, Vehicles (Bike/Car), Appliances, Plumbing
   - Job dispatch status & live updates
   - Verification & Feedback
"""

import re
import time
import logging
from typing import Dict, Any, Optional, Tuple, List
from pydantic import BaseModel, Field

from src.roster_engine import RosterEngine, WorkerProfile
from src.kipps_client import KippsClient
from src.nlp_parser import IndicNLPParser, DispatchIntakeResult

logger = logging.getLogger("conversation_manager")
logging.basicConfig(level=logging.INFO)


class TechOnboardingSession(BaseModel):
    phone_number: str
    step: str = "AWAITING_ROLE"  # AWAITING_ROLE, AWAITING_DETAILS, REGISTERED
    role: Optional[str] = None
    name: Optional[str] = None
    area: Optional[str] = None
    skills: List[str] = Field(default_factory=list)
    created_at: float = Field(default_factory=time.time)


class CustomerOnboardingSession(BaseModel):
    phone_number: str
    step: str = "AWAITING_ROLE"  # AWAITING_ROLE, AWAITING_DETAILS, ACTIVE_JOB
    role: Optional[str] = None
    name: Optional[str] = None
    area: Optional[str] = None
    category: Optional[str] = None
    issue: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    created_at: float = Field(default_factory=time.time)


class ConversationManager:
    def __init__(self, roster_engine: RosterEngine, kipps_client: KippsClient, nlp_parser: IndicNLPParser):
        self.roster = roster_engine
        self.kipps = kipps_client
        self.nlp = nlp_parser
        self.user_sessions: Dict[str, Dict[str, Any]] = {}
        self.tech_sessions: Dict[str, TechOnboardingSession] = {}
        self.customer_sessions: Dict[str, CustomerOnboardingSession] = {}

    def get_role_selection_prompt(self, name: Optional[str] = None) -> str:
        greeting = f"👋 Hi *{name}*!" if name and name not in ["WhatsApp User", "Valued Customer"] else "👋 *Welcome to DispatchBot!*"
        return (
            f"{greeting} Instant doorstep repair dispatch.\n\n"
            f"1️⃣ *Customer* — Book Bike, Car, AC, Electrical or Plumbing\n"
            f"2️⃣ *Technician* — Register or Start Shift"
        )

    def is_tech_registration_intent(self, text: str) -> bool:
        lower = text.lower().strip()
        if lower == "register_tech":
            return True
        keywords = [
            "register as tech", "join as tech", "technician reg", "register me as", 
            "i am an electrician", "i am a mechanic", "i am plumber", "i am technician", 
            "work registration", "tech register", "new registration", "new tech",
            "update profile", "name:", "skills:", "work:"
        ]
        return any(k in lower for k in keywords)

    def is_shift_start_intent(self, text: str) -> bool:
        lower = text.lower().strip()
        keywords = [
            "start shift", "start_shift", "start the work", "start work", "start duty",
            "duty start", "available for today", "available today",
            "online", "on duty", "logged in", "ready for work", "shift checkin", "check in"
        ]
        return any(k in lower for k in keywords)

    def is_shift_end_intent(self, text: str) -> bool:
        lower = text.lower().strip()
        keywords = [
            "logout", "log out", "duty complete", "shift complete", "shift end",
            "end shift", "off duty", "going home", "duty over", "shift over"
        ]
        return any(k in lower for k in keywords)

    def _extract_shift_inline_area(self, text: str) -> Optional[str]:
        """Checks if a 'start shift' message also contains an inline location e.g. 'Start shift at Karunya Nagar'."""
        cleaned = text.strip()
        lower = cleaned.lower()
        # If it's just the button ID or bare phrase, no inline area is present
        bare_phrases = {
            "start shift", "start_shift", "start the work", "start work", "start duty",
            "duty start", "available for today", "available today", "available",
            "online", "on duty", "logged in", "ready for work", "shift checkin", "check in",
            "🟢 start shift"
        }
        if lower in bare_phrases:
            return None
        for marker in [" at ", " in ", " from ", " near ", "- ", ": "]:
            if marker in lower:
                idx = lower.find(marker) + len(marker)
                candidate = cleaned[idx:].strip()
                if len(candidate) >= 3:
                    return candidate
        return None

    def handle_unified_inbound(
        self,
        phone: str,
        text: str,
        sender_name: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        is_live_location: bool = False,
        is_audio: bool = False
    ) -> Dict[str, Any]:
        """
        Unified multi-turn conversational router for WhatsApp messages.
        """
        clean_phone = phone.strip()
        lower = text.lower().strip()
        worker = self.roster.get_worker_by_phone(clean_phone)
        session = self.user_sessions.get(clean_phone)

        role_buttons = [
            {"id": "1", "title": "1️⃣ Customer"},
            {"id": "2", "title": "2️⃣ Technician"},
        ]

        # 1. Check for explicit reset / clear commands first (instant response)
        if lower in ["reset", "clear", "restart", "start over"]:
            self.user_sessions.pop(clean_phone, None)
            self.tech_sessions.pop(clean_phone, None)
            self.customer_sessions.pop(clean_phone, None)
            self.user_sessions[clean_phone] = {"state": "AWAITING_ROLE", "sender_name": sender_name}
            return {
                "type": "ROLE_SELECTION",
                "reply": (
                    "🔄 *Session Cleared & Reset!*\n\n"
                    + self.get_role_selection_prompt(sender_name)
                ),
                "buttons": role_buttons,
            }

        # 2. Handle Greeting ('hi', 'hello', 'hey', 'start', 'menu', 'help', or QR scan greeting)
        is_greeting = (
            any(w == lower for w in ["hi", "hello", "hey", "vanakkam", "namaste", "start", "menu", "help", "good morning", "hii"])
            or "interested in learning more" in lower
        )
        if is_greeting:
            self.user_sessions[clean_phone] = {"state": "AWAITING_ROLE", "sender_name": sender_name}
            return {
                "type": "ROLE_SELECTION",
                "reply": self.get_role_selection_prompt(sender_name),
                "buttons": role_buttons,
            }

        # 3. Handle explicit profile re-registration button ('REGISTER_TECH' / 'update profile')
        if lower in ["register_tech", "update profile", "register as tech"]:
            self.user_sessions[clean_phone] = {"state": "TECH_AWAITING_DETAILS", "sender_name": sender_name}
            return {
                "type": "TECH_REGISTRATION_PROMPT",
                "reply": (
                    "🔧 *Technician Registration*\n"
                    "Reply with your details (or send a 🎙️ *Voice Note*):\n"
                    "1️⃣ *Name*\n"
                    "2️⃣ *Area* (e.g., Guindy, Velachery, Coimbatore)\n"
                    "3️⃣ *Skills* (Bike, Car, AC, Electrical, Plumbing)"
                ),
            }

        # 4. Handle Role Selection if session waiting for role OR if user directly replied "1" or "2"
        is_role_1 = lower in ["1", "1️⃣ customer", "customer", "need repair", "booking", "service", "client"]
        is_role_2 = lower in ["2", "2️⃣ technician", "technician", "tech", "worker", "partner"]

        if (session and session.get("state") == "AWAITING_ROLE") or (not session and (is_role_1 or is_role_2)):
            if is_role_1:
                self.user_sessions[clean_phone] = {"state": "CUSTOMER_AWAITING_DETAILS", "sender_name": sender_name}
                return {
                    "type": "CUSTOMER_REGISTRATION_PROMPT",
                    "reply": (
                        "📋 *Book Doorstep Repair*\n"
                        "Reply with your details (or send a 🎙️ *Voice Note*):\n"
                        "1️⃣ *Name*\n"
                        "2️⃣ *Area* (or share 📍 *Location Pin*)\n"
                        "3️⃣ *Problem* (Bike, Car, AC, Electrical, Plumbing)"
                    ),
                }
            elif is_role_2:
                if worker:
                    self.user_sessions.pop(clean_phone, None)
                    skills_display = ", ".join(s.replace("_", " ").title() for s in worker.skills)
                    return {
                        "type": "EXISTING_TECH_WELCOME",
                        "reply": (
                            f"🔧 *Hi {worker.name}!*\n"
                            f"📍 *Area:* {worker.current_area} | *Status:* {worker.shift_status}\n"
                            f"🛠️ *Skills:* {skills_display}"
                        ),
                        "buttons": [
                            {"id": "START_SHIFT", "title": "🟢 Start Shift"},
                            {"id": "REGISTER_TECH", "title": "🔄 Update Profile"},
                            {"id": "LOGOUT", "title": "🛑 End Shift"},
                        ],
                    }
                self.user_sessions[clean_phone] = {"state": "TECH_AWAITING_DETAILS", "sender_name": sender_name}
                return {
                    "type": "TECH_REGISTRATION_PROMPT",
                    "reply": (
                        "🔧 *Technician Registration*\n"
                        "Reply with your details (or send a 🎙️ *Voice Note*):\n"
                        "1️⃣ *Name*\n"
                        "2️⃣ *Area* (e.g., Guindy, Velachery, Coimbatore)\n"
                        "3️⃣ *Skills* (Bike, Car, AC, Electrical, Plumbing)"
                    ),
                }

        # 5. Check if technician is currently in state TECH_AWAITING_SHIFT_LOCATION (waiting for location after 'Start shift')
        if session and session.get("state") == "TECH_AWAITING_SHIFT_LOCATION" and worker:
            if self.is_shift_end_intent(lower):
                self.user_sessions.pop(clean_phone, None)
                return self.handle_technician_message(clean_phone, text, sender_name=sender_name, lat=lat, lng=lng, is_live_location=is_live_location)

            area_input = None
            if lat is not None and lng is not None:
                if text and not text.startswith("Location pin at"):
                    area_input = text.strip()
                else:
                    area_input = worker.current_area or f"GPS ({round(lat, 4)}, {round(lng, 4)})"
            else:
                area_input = text.strip()

            self.user_sessions.pop(clean_phone, None)
            self.roster.check_in_worker(
                worker_id=worker.id,
                area_name=area_input,
                lat=lat,
                lng=lng,
            )
            if area_input and area_input not in worker.service_areas:
                worker.service_areas = [area_input]

            skills_display = ", ".join(s.replace("_", " ").title() for s in worker.skills)
            return {
                "type": "SHIFT_CHECKIN",
                "worker": worker.model_dump(),
                "reply": (
                    f"🟢 *ON DUTY — {worker.name}*\n"
                    f"📍 *Area:* {worker.current_area}\n"
                    f"🛠️ *Skills:* {skills_display}\n"
                    f"Ready for nearby job alerts!"
                ),
                "buttons": [
                    {"id": "LOGOUT", "title": "🛑 End Shift"},
                ],
            }

        # 6. Check if in middle of TECH registration (before checking shift start, in case registration text says 'work')
        if (session and session.get("state") == "TECH_AWAITING_DETAILS") or self.is_tech_registration_intent(text):
            res = self.handle_technician_message(clean_phone, text, sender_name=sender_name, lat=lat, lng=lng, is_live_location=is_live_location)
            if res.get("type") in ["TECH_REGISTERED", "REGISTRATION_COMPLETE"]:
                self.user_sessions.pop(clean_phone, None)
            return res

        # 7. Direct intents: Shift start ('start shift', 'start the work') or Shift logout or Live Location pin from tech
        if self.is_shift_start_intent(lower) or self.is_shift_end_intent(lower) or (worker and (is_live_location or lat is not None) and (not session or session.get("state") not in ["CUSTOMER_AWAITING_DETAILS", "CUSTOMER_AWAITING_LOCATION", "CUSTOMER_AWAITING_ISSUE"])):
            if not worker:
                self.user_sessions[clean_phone] = {"state": "TECH_AWAITING_DETAILS", "sender_name": sender_name}
                return {
                    "type": "TECH_REGISTRATION_PROMPT",
                    "reply": (
                        "🔧 *Technician Registration*\n"
                        "Please register first:\n"
                        "1️⃣ *Name*\n"
                        "2️⃣ *Area* (e.g., Guindy, Coimbatore)\n"
                        "3️⃣ *Skills* (Bike, Car, AC, Electrical, Plumbing)"
                    ),
                }

            # If technician says "Start shift" / "Start the work" WITHOUT an inline location or GPS pin -> Ask for location!
            if self.is_shift_start_intent(lower) and lat is None:
                inline_area = self._extract_shift_inline_area(text)
                if not inline_area:
                    self.user_sessions[clean_phone] = {"state": "TECH_AWAITING_SHIFT_LOCATION", "sender_name": sender_name}
                    return {
                        "type": "TECH_SHIFT_LOCATION_PROMPT",
                        "reply": (
                            f"📍 *Start Shift — Share Location*\n"
                            f"Type your *current area* (e.g., *{worker.current_area}*) or share a WhatsApp *Location Pin* 📍 to go *ON DUTY*."
                        ),
                    }

            return self.handle_technician_message(clean_phone, text, sender_name=sender_name, lat=lat, lng=lng, is_live_location=is_live_location)

        # 8A. Check if Customer was previously asked for location (NEED_LOCATION) and is now replying with location
        if session and session.get("state") == "CUSTOMER_AWAITING_LOCATION":
            saved_parsed: DispatchIntakeResult = session["parsed"]
            saved_name = session.get("customer_name") or sender_name or "Valued Customer"
            loc_area = text.strip() if (text and not text.startswith("Location pin at")) else f"GPS ({round(lat, 4)}, {round(lng, 4)})"
            saved_parsed.location_area = loc_area
            self.user_sessions.pop(clean_phone, None)
            return {
                "type": "CUSTOMER_INTAKE_READY",
                "customer_name": saved_name,
                "customer_phone": clean_phone,
                "location_area": loc_area,
                "parsed": saved_parsed,
                "lat": lat,
                "lng": lng,
            }

        # 8B. Check if Customer previously gave location first (CUSTOMER_AWAITING_ISSUE) and is now replying with problem
        if session and session.get("state") == "CUSTOMER_AWAITING_ISSUE":
            saved_loc = session.get("location_area")
            saved_lat = session.get("lat") or lat
            saved_lng = session.get("lng") or lng
            saved_name = session.get("customer_name") or sender_name or "Valued Customer"
            res = self.handle_customer_message(clean_phone, f"{text} at {saved_loc}" if saved_loc else text, name=saved_name, lat=saved_lat, lng=saved_lng)
            if res.get("type") == "CUSTOMER_INTAKE_READY":
                if saved_loc:
                    res["location_area"] = saved_loc
                    res["parsed"].location_area = saved_loc
                self.user_sessions.pop(clean_phone, None)
            return res

        # 9. Customer intake
        res = self.handle_customer_message(clean_phone, text, name=sender_name, lat=lat, lng=lng)
        if res.get("type") == "CUSTOMER_INTAKE_READY":
            self.user_sessions.pop(clean_phone, None)
        elif res.get("type") == "NEED_LOCATION":
            self.user_sessions[clean_phone] = {
                "state": "CUSTOMER_AWAITING_LOCATION",
                "parsed": res["parsed"],
                "customer_name": res.get("customer_name") or sender_name,
            }
        elif res.get("type") == "NEED_ISSUE":
            self.user_sessions[clean_phone] = {
                "state": "CUSTOMER_AWAITING_ISSUE",
                "location_area": res.get("location_area"),
                "lat": lat,
                "lng": lng,
                "customer_name": res.get("customer_name") or sender_name,
            }
        return res

    def handle_technician_message(
        self,
        phone: str,
        text: str,
        sender_name: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        is_live_location: bool = False
    ) -> Dict[str, Any]:
        """
        Processes messages arriving on the Technician channel.
        Handles: Registration, Shift Check-in, Live Location, Shift Logout.
        """
        clean_phone = phone.strip()
        worker = self.roster.get_worker_by_phone(clean_phone)
        lower = text.lower().strip()

        # 1. Registration Flow
        if not worker or self.is_tech_registration_intent(text) or len([ln for ln in text.splitlines() if ln.strip()]) >= 2:
            # Check if this is the initial registration request or user sending details
            has_details = (
                any(k in lower for k in ["name", "area", "skill", "repair", "mechanic", "electric", "bike", "car", "plumb", "ac"])
                or len(text.split()) >= 3
            )

            if lower in ["register_tech", "update profile", "register as tech"] or (not has_details and not any(k in lower for k in ["name:", "skill:"])):
                return {
                    "type": "REGISTRATION_PROMPT",
                    "reply": (
                        "🔧 *Technician Registration*\n"
                        "Reply with your details (or send a 🎙️ *Voice Note*):\n"
                        "1️⃣ *Name*\n"
                        "2️⃣ *Area* (e.g., Guindy, Velachery, Coimbatore)\n"
                        "3️⃣ *Skills* (Bike, Car, AC, Electrical, Plumbing)"
                    )
                }

            # Parse registration details from text/audio transcript (supports labeled, multi-line, and comma-separated input)
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            name = self._extract_field(text, ["name:", "name is", "i am", "myself"])
            area = self._extract_field(text, ["area:", "address:", "location:"], split_comma=False)

            if len(lines) >= 2:
                if not name:
                    first_line = re.sub(r"^(1️⃣|1\.|1\)|-|\*|name\s*:)\s*", "", lines[0], flags=re.IGNORECASE).strip()
                    if first_line and not any(k in first_line.lower() for k in ["repair", "electric", "plumb", "mechanic"]):
                        name = first_line
                if not area:
                    second_line = re.sub(r"^(2️⃣|2\.|2\)|-|\*|area\s*:|address\s*:|location\s*:)\s*", "", lines[1], flags=re.IGNORECASE).strip()
                    if second_line:
                        area = second_line
            elif "," in text and (not name or not area):
                parts = [p.strip() for p in text.split(",") if p.strip()]
                if len(parts) >= 3:
                    if not name:
                        name = parts[0]
                    if not area:
                        area = ", ".join(parts[1:-1])

            if not area:
                area = self._extract_field(text, [" at ", " in ", " from "], split_comma=False)
            if not area:
                area = self.nlp._extract_location(lower)
                if area and not name and len(lines) == 1:
                    loc_pos = lower.find(area.lower())
                    if loc_pos > 0:
                        prefix_words = text[:loc_pos].strip(" ,.-").strip()
                        if prefix_words and len(prefix_words.split()) <= 3 and not any(w in prefix_words.lower() for w in ["my", "in", "at", "from", "repair", "area"]):
                            name = prefix_words

            clean_sender = sender_name if (sender_name and sender_name not in ["WhatsApp User", "Valued Customer"]) else None
            name = name or (worker.name if worker else clean_sender) or "Field Technician"
            area = area or (worker.current_area if worker else "Karunya Nagar, Coimbatore")

            skills = []
            if any(w in lower for w in ["electric", "wiring", "light", "motor", "fan", "switch"]):
                skills.append("ELECTRICAL")
            if re.search(r'\bbike\b', lower) or any(w in lower for w in ["two wheeler", "2 wheeler", "scooter", "puncture", "activa", "pulsar"]):
                skills.append("BIKE_REPAIR")
            if re.search(r'\bcar\b', lower) or any(w in lower for w in ["automobile", "four wheeler", "4 wheeler", "jumpstart", "car battery"]):
                skills.append("CAR_REPAIR")
            if re.search(r'\bac\b', lower) or any(w in lower for w in ["air condition", "hvac", "cooling"]):
                skills.append("AC_REPAIR")
            if any(w in lower for w in ["fridge", "refrigerator", "washing machine", "appliance", "microwave"]):
                skills.append("APPLIANCE")
            if any(w in lower for w in ["plumb", "pipe", "water", "leak", "tap"]):
                skills.append("PLUMBING")

            if not skills:
                if "mechanic" in lower:
                    skills = ["CAR_REPAIR", "BIKE_REPAIR"]
                elif len(lines) < 2 and "," not in text:
                    return {
                        "type": "TECH_MISSING_SKILLS",
                        "reply": (
                            "⚠️ *Missing Area or Skills*\n"
                            "Please reply with *Name, Area, and Skills*.\n"
                            "Example: *Ravi, Guindy, Bike & Car repair*"
                        ),
                    }
                else:
                    skills = ["ELECTRICAL", "BIKE_REPAIR", "CAR_REPAIR"]

            # Register in RosterEngine
            worker = self.roster.register_worker(
                name=name,
                phone_number=clean_phone,
                skills=skills,
                base_area=area,
                lat=lat,
                lng=lng,
            )

            # Sync to Kipps Contacts CMS
            try:
                name_parts = name.split(maxsplit=1)
                first = name_parts[0]
                last = name_parts[1] if len(name_parts) > 1 else ""
                self.kipps.save_contact(
                    phone_number=clean_phone,
                    first_name=first,
                    last_name=last,
                    tags=["TECHNICIAN", "DISPATCHBOT", *skills],
                    custom_fields={
                        "role": "technician",
                        "skills": ", ".join(skills),
                        "base_area": area,
                    }
                )
            except Exception as e:
                logger.warning(f"Kipps sync note: {e}")

            skills_display = ", ".join(s.replace("_", " ").title() for s in skills)
            return {
                "type": "REGISTRATION_COMPLETE",
                "worker": worker.model_dump(),
                "reply": (
                    f"✅ *Registered: {worker.name}*\n"
                    f"📍 *Area:* {area}\n"
                    f"🛠️ *Skills:* {skills_display}\n\n"
                    f"Tap *🟢 Start Shift* when ready for jobs!"
                ),
                "buttons": [
                    {"id": "START_SHIFT", "title": "🟢 Start Shift"},
                    {"id": "LOGOUT", "title": "🛑 End Shift"},
                ],
            }

        # 2. Shift Logout / Duty Complete
        if self.is_shift_end_intent(text):
            self.roster.check_out_worker(worker.id)
            return {
                "type": "SHIFT_LOGOUT",
                "worker_id": worker.id,
                "reply": (
                    f"🛑 *OFF DUTY — {worker.name}*\n"
                    f"Shift ended. Tap *🟢 Start Shift* anytime to go back online!"
                ),
                "buttons": [
                    {"id": "START_SHIFT", "title": "🟢 Start Shift"},
                ],
            }

        # 3. Shift Start with inline location or GPS pin
        if self.is_shift_start_intent(text) or lat is not None or "available" in lower or "location" in lower:
            inline_area = self._extract_shift_inline_area(text)
            coords = (lat, lng) if (lat and lng) else None
            area_name = inline_area
            if not area_name:
                for key in ["karunya nagar", "coimbatore", "gandhipuram", "rs puram", "peelamedu", "guindy", "velachery", "t. nagar", "t nagar", "adyar", "mylapore", "anna nagar", "tambaram", "omr", "porur"]:
                    if key in lower:
                        area_name = key.title()
                        break

            if not area_name and coords:
                area_name = worker.current_area or f"GPS ({round(lat, 4)}, {round(lng, 4)})"
            elif not area_name:
                area_name = worker.current_area

            self.roster.check_in_worker(
                worker_id=worker.id,
                area_name=area_name,
                lat=lat,
                lng=lng,
            )

            skills_display = ", ".join(s.replace("_", " ").title() for s in worker.skills)
            return {
                "type": "SHIFT_CHECKIN",
                "worker": worker.model_dump(),
                "reply": (
                    f"🟢 *ON DUTY — {worker.name}*\n"
                    f"📍 *Area:* {area_name}\n"
                    f"🛠️ *Skills:* {skills_display}\n"
                    f"Ready for nearby job alerts!"
                ),
                "buttons": [
                    {"id": "LOGOUT", "title": "🛑 End Shift"},
                ],
            }

        # 4. Fallback status
        return {
            "type": "TECH_GENERAL",
            "reply": (
                f"🔧 *{worker.name}* ({worker.shift_status})\n"
                f"📍 *Area:* {worker.current_area}"
            ),
            "buttons": [
                {"id": "START_SHIFT", "title": "🟢 Start Shift"},
                {"id": "REGISTER_TECH", "title": "🔄 Update Profile"},
                {"id": "LOGOUT", "title": "🛑 End Shift"},
            ],
        }

    def handle_customer_message(
        self,
        phone: str,
        text: str,
        name: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Processes messages arriving on the Customer channel.
        Extracts Name, Address/GPS, Issue Category (Electrical, Vehicles, Appliance, Plumbing).
        Supports both multi-line (Name / Area / Problem) and single-line messages.
        """
        clean_phone = phone.strip()
        lower = text.lower().strip()
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

        explicit_name = self._extract_field(text, ["name:", "name is", "i am", "myself"])
        explicit_area = self._extract_field(text, ["area:", "address:", "location:"], split_comma=False)
        problem_text = text

        if len(lines) >= 3:
            if not explicit_name:
                first_line = re.sub(r"^(1️⃣|1\.|1\)|-|\*|name\s*:)\s*", "", lines[0], flags=re.IGNORECASE).strip()
                if first_line:
                    explicit_name = first_line
            if not explicit_area:
                second_line = re.sub(r"^(2️⃣|2\.|2\)|-|\*|area\s*:|address\s*:|location\s*:)\s*", "", lines[1], flags=re.IGNORECASE).strip()
                if second_line:
                    explicit_area = second_line
            third_line = re.sub(r"^(3️⃣|3\.|3\)|-|\*|problem\s*:|issue\s*:)\s*", "", " ".join(lines[2:]), flags=re.IGNORECASE).strip()
            if third_line:
                problem_text = third_line
        elif len(lines) == 2:
            # Could be Area on line 1 and Problem on line 2, or Name on line 1 and Problem+Area on line 2
            first_line = re.sub(r"^(1️⃣|1\.|1\)|-|\*)\s*", "", lines[0]).strip()
            second_line = re.sub(r"^(2️⃣|2\.|2\)|-|\*)\s*", "", lines[1]).strip()
            if any(k in second_line.lower() for k in ["car", "bike", "ac", "cool", "electric", "plumb", "puncture", "start", "repair", "not working", "fault", "leak"]):
                if not explicit_area:
                    explicit_area = first_line
                problem_text = second_line

        # Parse issue and category with Indic NLP
        parsed = self.nlp.parse_message(problem_text if len(lines) >= 2 else text)

        # Ensure deterministic keyword override if LLM missed obvious Car / AC / Bike category
        check_lower = (problem_text if len(lines) >= 2 else text).lower()
        if re.search(r'\bac\b', check_lower) or any(w in check_lower for w in ["air condition", "cooling", "compressor", "ac mechanic", "ac repair"]):
            parsed.service_category = "AC_REPAIR"
            if not parsed.issue_description or parsed.issue_description == "General inquiry or unknown issue":
                parsed.issue_description = problem_text.strip()
        elif re.search(r'\bcar\b', check_lower) or any(w in check_lower for w in ["four wheeler", "4 wheeler", "automobile", "jumpstart", "car battery", "car repair"]):
            parsed.service_category = "CAR_REPAIR"
            if not parsed.issue_description or parsed.issue_description == "General inquiry or unknown issue":
                parsed.issue_description = problem_text.strip()
        elif re.search(r'\bbike\b', check_lower) or any(w in check_lower for w in ["two wheeler", "2 wheeler", "scooter", "puncture", "flat tyre", "bike repair"]):
            parsed.service_category = "BIKE_REPAIR"
            if not parsed.issue_description or parsed.issue_description == "General inquiry or unknown issue":
                parsed.issue_description = problem_text.strip()

        # Resolve location (prefer explicit_area from customer's text over LLM guess)
        location_area = explicit_area or parsed.location_area
        if not location_area:
            location_area = self._extract_field(text, [" at ", " in ", " near "], split_comma=False)
        if not location_area:
            location_area = self.nlp._extract_location(lower)
        if not location_area and lat and lng:
            location_area = f"GPS ({round(lat, 4)}, {round(lng, 4)})"

        parsed.location_area = location_area

        # Extract customer name (prefer explicit name in message, then WhatsApp profile name)
        cust_name = explicit_name or name
        if not cust_name or cust_name in ["Valued Customer", "Customer", "WhatsApp User", ""]:
            cust_name = "Valued Customer"

        # Handle unsupported / out-of-scope service requests cleanly
        unsupported_keywords = ["painting", "lawyer", "driver", "cab ", "taxi", "pest control", "carpenter"]
        if parsed.service_category == "UNSUPPORTED" or any(w in lower for w in unsupported_keywords):
            return {
                "type": "UNSUPPORTED_SERVICE",
                "reply": (
                    "⚠️ *Unsupported Service*\n"
                    "We only cover *Bike, Car, AC, Electrical, Plumbing & Appliances*.\n"
                    "👉 Reply with a supported repair issue!"
                )
            }

        # If customer shared location first without a repair issue -> prompt only for the problem!
        is_greeting = any(w == lower for w in ["hi", "hello", "vanakkam", "namaste", "hey", "help", "good morning", "need repair"])
        if parsed.service_category == "UNKNOWN" and (location_area or (lat and lng)) and not is_greeting:
            return {
                "type": "NEED_ISSUE",
                "location_area": location_area or f"GPS ({round(lat, 4)}, {round(lng, 4)})",
                "customer_name": cust_name,
                "reply": (
                    f"📍 *Location saved:* {location_area or 'GPS Pin'}\n"
                    f"🔧 *What needs repair?* (e.g., Bike puncture, Car won't start, AC not cooling, Power trip, Water leak)"
                )
            }

        # Check if critical details missing (e.g. greeting without problem)
        if parsed.service_category == "UNKNOWN":
            return {
                "type": "CUSTOMER_REGISTRATION_PROMPT",
                "reply": (
                    "📋 *Book Doorstep Repair*\n"
                    "Reply with your details (or send a 🎙️ *Voice Note*):\n"
                    "1️⃣ *Name*\n"
                    "2️⃣ *Area* (or share 📍 *Location Pin*)\n"
                    "3️⃣ *Problem* (Bike, Car, AC, Electrical, Plumbing)"
                )
            }

        if not location_area and not (lat and lng):
            return {
                "type": "NEED_LOCATION",
                "parsed": parsed,
                "customer_name": cust_name,
                "reply": (
                    f"🔧 *Noted:* {parsed.issue_description}\n"
                    f"📍 Please reply with your *Area name* (or share a WhatsApp *Location Pin* 📍) to dispatch a technician."
                )
            }

        return {
            "type": "CUSTOMER_INTAKE_READY",
            "customer_name": cust_name,
            "customer_phone": clean_phone,
            "location_area": location_area,
            "parsed": parsed,
            "lat": lat,
            "lng": lng,
        }

    def _extract_field(self, text: str, prefixes: List[str], split_comma: bool = True) -> Optional[str]:
        lower = text.lower()
        delims = ["\n", ";", "phone:", "skills:", "skill:", "work:", "area:", "address:", "problem:", "issue:"]
        if split_comma:
            delims.extend([",", "."])
        for p in prefixes:
            if p in lower:
                idx = lower.find(p) + len(p)
                sub = text[idx:].strip()
                end = len(sub)
                for delim in delims:
                    d_pos = sub.lower().find(delim)
                    if 0 < d_pos < end:
                        end = d_pos
                val = sub[:end].strip().strip(":").strip()
                if val:
                    return val
        return None
