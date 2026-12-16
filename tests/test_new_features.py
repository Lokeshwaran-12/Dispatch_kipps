"""
Test Suite for New DispatchBot Features:
1. Daily Shift Check-In (ON_DUTY / OFF_DUTY / GPS Pin)
2. Proximity Geo-Distance Matching (Haversine formula in KM)
3. Doorstep Bike & Two-Wheeler Repair
4. Meta WhatsApp Cloud API & Kipps Dual-Channel Webhook
"""

import pytest
from src.kipps_client import KippsClient
from src.nlp_parser import IndicNLPParser
from src.roster_engine import RosterEngine
from src.lock_manager import LockManager
from src.lifecycle_manager import JobLifecycleManager, JobStage


def test_bike_repair_nlp_parsing():
    parser = IndicNLPParser(use_bedrock=False)
    
    # Tanglish Bike Puncture
    res1 = parser.parse_message("Enoda pulsar bike puncture aaiduchu, Velachery checkpost kitta urgent")
    assert res1.service_category == "BIKE_REPAIR"
    assert res1.location_area == "Velachery"
    assert res1.urgency == "HIGH"
    assert res1.is_serviceable is True

    # English Bike Breakdown
    res2 = parser.parse_message("My activa scooter won't start near Guindy bus stand, battery dead")
    assert res2.service_category == "BIKE_REPAIR"
    assert res2.location_area == "Guindy"
    assert res2.is_serviceable is True


def test_technician_shift_checkin_and_checkout():
    kipps = KippsClient(mock_mode=True)
    roster = RosterEngine(persist=False)
    locks = LockManager()
    mgr = JobLifecycleManager(kipps, roster, locks)

    # Register technician first
    roster.register_worker(
        name="Lokeshwaran",
        phone_number="+917548818921",
        skills=["BIKE_REPAIR", "CAR_REPAIR"],
        base_area="Guindy",
    )

    # 1. Tech checks in at Velachery
    res1 = mgr.handle_technician_shift_message("+917548818921", "Start shift at Velachery")
    assert res1["success"] is True
    assert res1["shift_status"] == "ON_DUTY"
    assert res1["current_area"] == "Velachery"

    worker = roster.get_worker_by_phone("+917548818921")
    assert worker.is_checked_in is True
    assert worker.shift_status == "ON_DUTY"

    # 2. Tech goes off duty
    res2 = mgr.handle_technician_shift_message("+917548818921", "End shift, going offline")
    assert res2["success"] is True
    assert res2["shift_status"] == "OFF_DUTY"
    assert worker.is_checked_in is False


def test_proximity_geo_distance_dispatch():
    roster = RosterEngine(persist=False)
    
    # Customer at Velachery (12.9759, 80.2212)
    # tech_006 (Karthik) is at Velachery -> 0.0 km
    # tech_001 (Murugan) is at Guindy -> ~3.98 km
    ranked = roster.rank_workers("BIKE_REPAIR", location_area="Velachery", urgency="HIGH")
    assert len(ranked) >= 2
    assert ranked[0]["worker"].id == "tech_006"
    assert ranked[0]["distance_km"] == 0.0
    assert ranked[1]["worker"].id == "tech_001"
    assert ranked[1]["distance_km"] < 5.0

    # If tech_006 checks out, tech_001 becomes #1
    roster.check_out_worker("tech_006")
    ranked2 = roster.rank_workers("BIKE_REPAIR", location_area="Velachery", urgency="HIGH")
    assert ranked2[0]["worker"].id == "tech_001"
