"""
Comprehensive Cross-Validation Test Suite for All Edge Cases & Hackathon Requirements:
- Concise WhatsApp Messages (<= 6 lines) & Interactive Reply Buttons
- Multi-Turn Customer & Technician Onboarding Variations
- Problem-First (NEED_LOCATION) & Location-First (NEED_ISSUE) Multi-Turn Recovery
- Out-of-Scope Guardrail (UNSUPPORTED_SERVICE)
- Shift Check-In (Two-step 'Start shift' -> Location & One-step 'Start shift at <Area>')
- Strict Multi-Phone Skill & Proximity Routing (Car/Bike -> Lokeshwaran, AC -> Shahiil)
- 3-Step Autonomous Workflow (SAVE -> ACTION -> FOLLOW-UP)
- Atomic Concurrency Lock (0% Double Booking)
- Decline Cascade & Human Escalation to Kipps Unified Inbox
"""

import pytest
from src.kipps_client import KippsClient
from src.nlp_parser import IndicNLPParser
from src.roster_engine import RosterEngine
from src.lock_manager import LockManager
from src.lifecycle_manager import JobLifecycleManager, JobStage
from src.conversation_manager import ConversationManager


def _count_non_empty_lines(text: str) -> int:
    return len([line for line in text.strip().splitlines() if line.strip()])


def test_greeting_and_role_selection_buttons():
    kipps = KippsClient(mock_mode=True)
    nlp = IndicNLPParser(use_bedrock=False)
    roster = RosterEngine(persist=False)
    conv = ConversationManager(roster, kipps, nlp)

    phone = "+919000000001"
    res = conv.handle_unified_inbound(phone, "Hi", sender_name="TestUser")
    assert res["type"] == "ROLE_SELECTION"
    assert len(res.get("buttons", [])) == 2
    assert res["buttons"][0]["id"] == "1"
    assert res["buttons"][1]["id"] == "2"
    assert _count_non_empty_lines(res["reply"]) <= 4


def test_technician_registration_variations_and_shift_flows():
    kipps = KippsClient(mock_mode=True)
    nlp = IndicNLPParser(use_bedrock=False)
    roster = RosterEngine(persist=False)
    conv = ConversationManager(roster, kipps, nlp)

    # 1. Multi-line registration (Karunya Nagar, Coimbatore -> Bike & Car repair)
    tech1_phone = "+917548818921"
    # Ensure clean slate for test
    existing = roster.get_worker_by_phone(tech1_phone)
    if existing:
        roster.roster.remove(existing)

    conv.handle_unified_inbound(tech1_phone, "hi")
    res_role = conv.handle_unified_inbound(tech1_phone, "2")
    assert res_role["type"] == "TECH_REGISTRATION_PROMPT"
    assert _count_non_empty_lines(res_role["reply"]) <= 5

    res_reg1 = conv.handle_unified_inbound(
        tech1_phone,
        "Lokeshwaran\nKarunya nagar, coimbatore\nBike and car repair",
        sender_name="Lokeshwaran",
    )
    assert res_reg1["type"] == "REGISTRATION_COMPLETE"
    w1 = res_reg1["worker"]
    assert w1["name"] == "Lokeshwaran"
    assert "karunya nagar" in w1["current_area"].lower()
    assert "BIKE_REPAIR" in w1["skills"]
    assert "CAR_REPAIR" in w1["skills"]
    assert len(res_reg1.get("buttons", [])) == 2
    assert _count_non_empty_lines(res_reg1["reply"]) <= 5

    # 2. Technician sends "Start the work" WITHOUT location -> asks for location
    res_shift_ask = conv.handle_unified_inbound(tech1_phone, "Start the work")
    assert res_shift_ask["type"] == "TECH_SHIFT_LOCATION_PROMPT"
    assert conv.user_sessions[tech1_phone]["state"] == "TECH_AWAITING_SHIFT_LOCATION"
    assert _count_non_empty_lines(res_shift_ask["reply"]) <= 3

    # Technician replies with location text "Guindy"
    res_shift_loc = conv.handle_unified_inbound(tech1_phone, "Guindy")
    assert res_shift_loc["type"] == "SHIFT_CHECKIN"
    assert res_shift_loc["worker"]["current_area"] == "Guindy"

    # 3. Comma-separated single-line registration (Shahiil, Velachery, AC repair)
    tech2_phone = "+919994388773"
    existing2 = roster.get_worker_by_phone(tech2_phone)
    if existing2:
        roster.roster.remove(existing2)

    conv.handle_unified_inbound(tech2_phone, "2")
    res_reg2 = conv.handle_unified_inbound(
        tech2_phone,
        "Shahiil, Velachery, AC repair",
        sender_name="Shahiil",
    )
    assert res_reg2["type"] == "REGISTRATION_COMPLETE"
    w2 = res_reg2["worker"]
    assert w2["name"] == "Shahiil"
    assert w2["current_area"] == "Velachery"
    assert w2["skills"] == ["AC_REPAIR"]

    # 4. Incomplete technician registration -> prompts concisely
    tech3_phone = "+919000000099"
    conv.handle_unified_inbound(tech3_phone, "2")
    res_incomplete = conv.handle_unified_inbound(tech3_phone, "Hello my name is Ravi")
    assert res_incomplete["type"] == "TECH_MISSING_SKILLS"
    assert _count_non_empty_lines(res_incomplete["reply"]) <= 4


def test_customer_edge_cases_problem_first_location_first_and_out_of_scope():
    kipps = KippsClient(mock_mode=True)
    nlp = IndicNLPParser(use_bedrock=False)
    roster = RosterEngine(persist=False)
    conv = ConversationManager(roster, kipps, nlp)

    # Edge Case A: Problem first (missing location) -> asks location -> dispatches
    cust1 = "+917200984597"
    conv.handle_unified_inbound(cust1, "1", sender_name="Abiram")
    res_prob_only = conv.handle_unified_inbound(cust1, "My pulsar bike has a flat tyre puncture", sender_name="Abiram")
    assert res_prob_only["type"] == "NEED_LOCATION"
    assert _count_non_empty_lines(res_prob_only["reply"]) <= 3

    res_loc_followup = conv.handle_unified_inbound(cust1, "Velachery", sender_name="Abiram")
    assert res_loc_followup["type"] == "CUSTOMER_INTAKE_READY"
    assert res_loc_followup["parsed"].service_category == "BIKE_REPAIR"
    assert res_loc_followup["parsed"].location_area == "Velachery"

    # Edge Case B: Location first (missing problem) -> asks problem -> dispatches
    cust2 = "+919361167886"
    conv.handle_unified_inbound(cust2, "1", sender_name="Clinton")
    res_loc_only = conv.handle_unified_inbound(cust2, "Guindy", sender_name="Clinton")
    assert res_loc_only["type"] == "NEED_ISSUE"
    assert _count_non_empty_lines(res_loc_only["reply"]) <= 3

    res_issue_followup = conv.handle_unified_inbound(cust2, "Car battery dead won't start", sender_name="Clinton")
    assert res_issue_followup["type"] == "CUSTOMER_INTAKE_READY"
    assert res_issue_followup["parsed"].service_category == "CAR_REPAIR"
    assert res_issue_followup["parsed"].location_area == "Guindy"

    # Edge Case C: Unsupported out-of-scope service (lawyer / painting)
    cust3 = "+919000000055"
    conv.handle_unified_inbound(cust3, "1", sender_name="Meena")
    res_unsuported = conv.handle_unified_inbound(cust3, "I need a divorce lawyer in T. Nagar", sender_name="Meena")
    assert res_unsuported["type"] == "UNSUPPORTED_SERVICE"
    assert _count_non_empty_lines(res_unsuported["reply"]) <= 4


def test_multilingual_and_voice_transcript_parsing():
    nlp = IndicNLPParser(use_bedrock=False)

    # Real Tamil/Tanglish voice note 1 transcript from Abiram
    p1 = nlp.parse_message("ennoda bike vanthu anga Velachery bridge kita vanthu puncture aairukku.")
    assert p1.service_category == "BIKE_REPAIR"
    assert p1.location_area == "Velachery"
    assert p1.is_serviceable is True

    # Real Tamil script voice note 2 transcript from Abiram
    p2 = nlp.parse_message("நான் வந்து இங்க வேலச்சேரி கிட்ட என்னோட பைக் வந்து ரிப்பேர் ஆயிருக்கு பஞ்சர் ஆயிடுச்சு என்னோட பைக்")
    assert p2.service_category == "BIKE_REPAIR"
    assert p2.location_area == "Velachery"
    assert p2.is_serviceable is True

    # Hindi / Hinglish AC repair
    p3 = nlp.parse_message("Bhai AC cooling nahi kar raha Velachery me urgent bhej do")
    assert p3.service_category == "AC_REPAIR"
    assert p3.location_area == "Velachery"
    assert p3.urgency == "HIGH"


def test_strict_multi_phone_routing_and_3_step_lifecycle():
    kipps = KippsClient(mock_mode=True)
    nlp = IndicNLPParser(use_bedrock=False)
    roster = RosterEngine(persist=False)
    locks = LockManager()
    lifecycle = JobLifecycleManager(kipps, roster, locks)

    # Clear simulated workers' check-in so only our 2 real technicians are ON_DUTY
    for w in roster.roster:
        w.is_checked_in = False
        w.shift_status = "OFF_DUTY"

    # Register Tech 1: Lokeshwaran (Bike & Car repair at Guindy)
    tech_lokesh = roster.register_worker(
        name="Lokeshwaran",
        phone_number="+917548818921",
        skills=["BIKE_REPAIR", "CAR_REPAIR"],
        base_area="Guindy",
    )
    roster.check_in_worker(tech_lokesh.id, area_name="Guindy")

    # Register Tech 2: Shahiil (AC repair at Velachery)
    tech_shahiil = roster.register_worker(
        name="Shahiil",
        phone_number="+919994388773",
        skills=["AC_REPAIR"],
        base_area="Velachery",
    )
    roster.check_in_worker(tech_shahiil.id, area_name="Velachery")

    # --- Case 1: Customer requests Car Repair at Guindy -> Must route ONLY to Lokeshwaran ---
    parsed_car = nlp.parse_message("Car breakdown battery dead in Guindy urgent")
    job_car = lifecycle.intake_and_save("+917200984597", parsed_car, customer_name="Abiram")
    assert job_car.stage == JobStage.TRIAGED

    disp_car = lifecycle.dispatch_next_worker(job_car.job_id)
    assert disp_car["success"] is True
    assert disp_car["candidate"].phone_number == "+917548818921"
    assert disp_car["candidate"].name == "Lokeshwaran"

    # --- Case 2: Customer requests AC Repair at Velachery -> Must route ONLY to Shahiil ---
    parsed_ac = nlp.parse_message("AC not cooling at all in Velachery")
    job_ac = lifecycle.intake_and_save("+919361167886", parsed_ac, customer_name="Clinton")
    disp_ac = lifecycle.dispatch_next_worker(job_ac.job_id)
    assert disp_ac["success"] is True
    assert disp_ac["candidate"].phone_number == "+919994388773"
    assert disp_ac["candidate"].name == "Shahiil"

    # --- Step 2 (ACTION): Atomic Lock & Double-Booking Prevention ---
    acc1 = lifecycle.handle_worker_accept(job_car.job_id, tech_lokesh.id)
    assert acc1["success"] is True
    assert job_car.stage == JobStage.ASSIGNED

    # Competing accept on already-assigned job must fail with 0% double-booking
    acc_race = lifecycle.handle_worker_accept(job_car.job_id, tech_shahiil.id)
    assert acc_race["success"] is False

    # Progress job: EN_ROUTE -> DONE
    lifecycle.mark_en_route(job_car.job_id)
    assert job_car.stage == JobStage.EN_ROUTE

    lifecycle.mark_done(job_car.job_id)
    assert job_car.stage == JobStage.DONE

    # --- Step 3 (FOLLOW-UP): Customer Verification (Resolved vs Reopened) ---
    lifecycle.mark_verified(job_car.job_id, "RESOLVED")
    assert job_car.stage == JobStage.VERIFIED

    # Now test REOPENED flow on AC job
    lifecycle.handle_worker_accept(job_ac.job_id, tech_shahiil.id)
    lifecycle.mark_en_route(job_ac.job_id)
    lifecycle.mark_done(job_ac.job_id)
    lifecycle.reopen_job(job_ac.job_id, "Still leaking water from indoor unit", reason="Incomplete repair")
    assert job_ac.stage == JobStage.REOPENED

    # --- Case 3: Decline Cascade & Human Escalation to Kipps Unified Inbox ---
    parsed_plumb = nlp.parse_message("Bathroom pipe leaking in Adyar")
    job_plumb = lifecycle.intake_and_save("+917200984597", parsed_plumb, customer_name="Abiram")
    disp_plumb = lifecycle.dispatch_next_worker(job_plumb.job_id)
    # Neither Lokeshwaran nor Shahiil does plumbing (and all simulated plumbers are OFF_DUTY) -> Escalated!
    assert disp_plumb.get("candidate") is None
    assert disp_plumb["stage"] == JobStage.ESCALATED.value
    assert job_plumb.stage == JobStage.ESCALATED
