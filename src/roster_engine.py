"""
Worker Roster & Dynamic Ranking Engine
Manages field technician profiles, skills, service areas, real-time workloads, and GPS proximity.
Supports daily shift check-in/checkout and Haversine distance-based dispatch.
"""

import os
import json
import time
import math
from typing import List, Dict, Any, Optional, Tuple
from pydantic import BaseModel

ROSTER_STATE_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "roster_state.json")


# Reference GPS coordinates for major Chennai & metro neighborhoods
AREA_COORDINATES: Dict[str, Tuple[float, float]] = {
    "guindy": (13.0067, 80.2025),
    "velachery": (12.9759, 80.2212),
    "velachery checkpost": (12.9810, 80.2200),
    "t. nagar": (13.0418, 80.2341),
    "t nagar": (13.0418, 80.2341),
    "adyar": (13.0012, 80.2565),
    "mylapore": (13.0368, 80.2676),
    "anna nagar": (13.0850, 80.2101),
    "tambaram": (12.9249, 80.1000),
    "nungambakkam": (13.0569, 80.2425),
    "omr": (12.9352, 80.2312),
    "porur": (13.0382, 80.1565),
    "perambur": (13.1090, 80.2425),
    "chromepet": (12.9516, 80.1462),
    "alwarpet": (13.0336, 80.2519),
    "saidapet": (13.0213, 80.2231),
    # Bengaluru metros
    "koramangala": (12.9352, 77.6245),
    "indiranagar": (12.9784, 77.6408),
    "whitefield": (12.9698, 77.7499),
    # Coimbatore metros
    "karunya nagar": (10.9362, 76.7441),
    "coimbatore": (11.0168, 76.9558),
    "gandhipuram": (11.0183, 76.9685),
    "rs puram": (11.0085, 76.9516),
    "peelamedu": (11.0283, 77.0023),
}


def calculate_haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Computes great-circle distance between two GPS coordinates in kilometers."""
    R = 6371.0  # Earth's mean radius in km
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(R * c, 2)


class WorkerProfile(BaseModel):
    id: str
    name: str
    phone_number: str
    skills: List[str]  # e.g. ["AC_REPAIR", "BIKE_REPAIR", "ELECTRICAL", "PLUMBING"]
    service_areas: List[str]  # e.g. ["T. Nagar", "Anna Nagar", "Mylapore"]
    current_load: int = 0
    max_concurrent_jobs: int = 3
    rating: float = 4.8
    is_active: bool = True
    is_checked_in: bool = True
    shift_status: str = "ON_DUTY"  # ON_DUTY, OFF_DUTY, ON_BREAK
    current_area: Optional[str] = "Guindy"
    current_lat: Optional[float] = 13.0067
    current_lng: Optional[float] = 80.2025
    last_checkin_time: Optional[float] = None
    language_fluency: List[str] = ["en", "ta"]
    is_real_whatsapp_user: bool = False


# Default technician roster for local service teams (demo fallback pool)
DEFAULT_TECHNICIAN_ROSTER: List[WorkerProfile] = [
    WorkerProfile(
        id="tech_001",
        name="Murugan (Lead Technician)",
        phone_number="+919840000111",
        skills=["AC_REPAIR", "BIKE_REPAIR", "CAR_REPAIR", "APPLIANCE", "PLUMBING", "ELECTRICAL"],
        service_areas=["T. Nagar", "Mylapore", "Adyar", "Guindy", "Anna Nagar", "Velachery"],
        current_load=0,
        rating=4.9,
        is_checked_in=True,
        shift_status="ON_DUTY",
        current_area="Guindy",
        current_lat=13.0067,
        current_lng=80.2025,
        language_fluency=["ta", "en", "hi"],
        is_real_whatsapp_user=False,
    ),
    WorkerProfile(
        id="tech_002",
        name="Suresh Selvam",
        phone_number="+919840333444",
        skills=["AC_REPAIR"],
        service_areas=["T. Nagar", "Anna Nagar", "Nungambakkam"],
        current_load=1,
        rating=4.7,
        is_checked_in=True,
        shift_status="ON_DUTY",
        current_area="T. Nagar",
        current_lat=13.0418,
        current_lng=80.2341,
        language_fluency=["ta", "en"],
    ),
    WorkerProfile(
        id="tech_003",
        name="Mohammed Farooq",
        phone_number="+919840555666",
        skills=["PLUMBING"],
        service_areas=["T. Nagar", "Anna Nagar", "Velachery", "Koramangala"],
        current_load=0,
        rating=4.8,
        is_checked_in=True,
        shift_status="ON_DUTY",
        current_area="Velachery",
        current_lat=12.9759,
        current_lng=80.2212,
        language_fluency=["ta", "hi", "en"],
    ),
    WorkerProfile(
        id="tech_004",
        name="Amit Verma",
        phone_number="+919840777888",
        skills=["ELECTRICAL", "APPLIANCE"],
        service_areas=["Anna Nagar", "Koramangala"],
        current_load=0,
        rating=4.6,
        is_checked_in=True,
        shift_status="ON_DUTY",
        current_area="Anna Nagar",
        current_lat=13.0850,
        current_lng=80.2101,
        language_fluency=["hi", "en"],
    ),
    WorkerProfile(
        id="tech_005",
        name="K. Vijay",
        phone_number="+919840999000",
        skills=["AC_REPAIR", "PLUMBING"],
        service_areas=["Velachery", "Adyar", "OMR", "Tambaram"],
        current_load=2,
        rating=4.5,
        is_checked_in=True,
        shift_status="ON_DUTY",
        current_area="Tambaram",
        current_lat=12.9249,
        current_lng=80.1000,
        language_fluency=["ta"],
    ),
    WorkerProfile(
        id="tech_006",
        name="Karthik (Doorstep Bike Mechanic)",
        phone_number="+919840111222",
        skills=["BIKE_REPAIR"],
        service_areas=["Velachery", "Guindy", "Adyar", "OMR", "T. Nagar"],
        current_load=0,
        rating=4.8,
        is_checked_in=True,
        shift_status="ON_DUTY",
        current_area="Velachery",
        current_lat=12.9759,
        current_lng=80.2212,
        language_fluency=["ta", "en"],
    ),
]


class RosterEngine:
    def __init__(self, roster: Optional[List[WorkerProfile]] = None, persist: bool = True):
        self.persist = persist and (roster is None)
        self.roster = roster or [w.model_copy() for w in DEFAULT_TECHNICIAN_ROSTER]
        if self.persist:
            self._load_persisted_workers()

    def _load_persisted_workers(self) -> None:
        if not os.path.exists(ROSTER_STATE_FILE):
            return
        try:
            with open(ROSTER_STATE_FILE, "r", encoding="utf-8") as f:
                items = json.load(f)
            for item in items:
                w = WorkerProfile(**item)
                existing = self.get_worker_by_phone(w.phone_number)
                if existing:
                    self.roster.remove(existing)
                self.roster.append(w)
        except Exception:
            pass

    def _save_persisted_workers(self) -> None:
        if not self.persist:
            return
        try:
            os.makedirs(os.path.dirname(ROSTER_STATE_FILE), exist_ok=True)
            real_workers = [w.model_dump() for w in self.roster if w.is_real_whatsapp_user]
            with open(ROSTER_STATE_FILE, "w", encoding="utf-8") as f:
                json.dump(real_workers, f, indent=2)
        except Exception:
            pass

    def register_worker(
        self,
        name: str,
        phone_number: str,
        skills: List[str],
        base_area: str,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
    ) -> WorkerProfile:
        """Dynamically registers or updates a field technician profile via WhatsApp."""
        coords = (lat, lng) if (lat and lng) else self.resolve_coordinates(base_area)
        worker = self.get_worker_by_phone(phone_number)
        if worker:
            worker.name = name
            worker.skills = list(skills)
            worker.current_area = base_area
            worker.service_areas = [base_area]
            worker.is_real_whatsapp_user = True
            if coords:
                worker.current_lat, worker.current_lng = coords
            self._save_persisted_workers()
            return worker

        new_id = f"tech_{len(self.roster) + 1:03d}"
        w = WorkerProfile(
            id=new_id,
            name=name,
            phone_number=phone_number,
            skills=list(skills),
            service_areas=[base_area],
            current_area=base_area,
            current_lat=coords[0] if coords else 13.0067,
            current_lng=coords[1] if coords else 80.2025,
            shift_status="ON_DUTY",
            is_checked_in=True,
            is_real_whatsapp_user=True,
        )
        self.roster.append(w)
        self._save_persisted_workers()
        return w

    def get_worker_by_id(self, worker_id: str) -> Optional[WorkerProfile]:
        for w in self.roster:
            if w.id == worker_id:
                return w
        return None

    def get_worker_by_phone(self, phone: str) -> Optional[WorkerProfile]:
        clean_target = phone.replace("+", "").replace(" ", "").replace("-", "")
        for w in self.roster:
            clean_w = w.phone_number.replace("+", "").replace(" ", "").replace("-", "")
            if clean_w == clean_target:
                return w
        return None

    def resolve_coordinates(self, area_or_text: Optional[str]) -> Optional[Tuple[float, float]]:
        if not area_or_text:
            return None
        lower = area_or_text.lower().strip()
        for key, coords in AREA_COORDINATES.items():
            if key in lower or lower in key:
                return coords
        return None

    def check_in_worker(
        self,
        worker_id: str,
        area_name: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None
    ) -> Dict[str, Any]:
        """Marks a field technician ON_DUTY and updates their live GPS location."""
        worker = self.get_worker_by_id(worker_id)
        if not worker:
            return {"success": False, "message": "Worker not found"}

        worker.is_checked_in = True
        worker.shift_status = "ON_DUTY"
        worker.last_checkin_time = time.time()

        if lat is not None and lng is not None:
            worker.current_lat = lat
            worker.current_lng = lng
            worker.current_area = area_name or f"Pin ({round(lat, 4)}, {round(lng, 4)})"
        elif area_name:
            worker.current_area = area_name
            coords = self.resolve_coordinates(area_name)
            if coords:
                worker.current_lat, worker.current_lng = coords

        self._save_persisted_workers()
        return {
            "success": True,
            "worker_id": worker.id,
            "worker_name": worker.name,
            "shift_status": worker.shift_status,
            "current_area": worker.current_area,
            "current_coords": (worker.current_lat, worker.current_lng),
        }

    def check_out_worker(self, worker_id: str) -> Dict[str, Any]:
        """Marks a field technician OFF_DUTY so they are excluded from automatic dispatches."""
        worker = self.get_worker_by_id(worker_id)
        if not worker:
            return {"success": False, "message": "Worker not found"}

        worker.is_checked_in = False
        worker.shift_status = "OFF_DUTY"
        self._save_persisted_workers()
        return {
            "success": True,
            "worker_id": worker.id,
            "worker_name": worker.name,
            "shift_status": "OFF_DUTY"
        }

    def rank_workers(
        self,
        service_category: str,
        location_area: Optional[str] = None,
        urgency: str = "MEDIUM",
        excluded_worker_ids: Optional[List[str]] = None,
        customer_lat: Optional[float] = None,
        customer_lng: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """
        Ranks workers dynamically based on:
        1. Skill qualification (Hard Filter)
        2. Shift status ON_DUTY (Hard Filter)
        3. Workload capacity (Hard Filter)
        4. GPS Proximity / Haversine distance in km
        5. Workload balancing & Customer rating
        """
        excluded = set(excluded_worker_ids or [])
        candidates = []

        norm_area = (location_area or "").strip().lower()

        # If customer coordinates not directly supplied, resolve from area name
        if (customer_lat is None or customer_lng is None) and norm_area:
            coords = self.resolve_coordinates(norm_area)
            if coords:
                customer_lat, customer_lng = coords

        for worker in self.roster:
            if not worker.is_active or worker.id in excluded:
                continue

            # Hard filter: Worker MUST have the required skill
            has_skill = False
            exact_skill = False
            if service_category in worker.skills:
                has_skill = True
                exact_skill = True
            elif service_category in ["CAR_REPAIR", "BIKE_REPAIR", "VEHICLE_REPAIR"] and any(s in worker.skills for s in ["VEHICLE_REPAIR", "CAR_REPAIR", "BIKE_REPAIR"]):
                has_skill = True
            elif service_category == "APPLIANCE" and "AC_REPAIR" in worker.skills:
                has_skill = True

            if not has_skill:
                continue

            # Hard filter: Worker must be checked in and ON_DUTY
            if not worker.is_checked_in or worker.shift_status != "ON_DUTY":
                continue

            # Hard filter: Worker must not exceed max concurrent capacity
            if worker.current_load >= worker.max_concurrent_jobs:
                continue

            # Base skill match score (+30 bonus for exact skill match e.g. CAR_REPAIR vs BIKE_REPAIR)
            score = 60.0 if exact_skill else 30.0

            # Real WhatsApp-registered technician gets top priority over demo seed roster
            if worker.is_real_whatsapp_user:
                score += 500.0

            # Proximity Scoring: Haversine GPS Distance in KM
            distance_km: Optional[float] = None
            if customer_lat is not None and customer_lng is not None and worker.current_lat is not None and worker.current_lng is not None:
                distance_km = calculate_haversine_distance_km(
                    customer_lat, customer_lng,
                    worker.current_lat, worker.current_lng
                )
                # Up to 40 points for proximity: 40 points at 0km, decreasing by 3 pts per km
                proximity_score = max(5.0, 40.0 - (distance_km * 3.0))
                score += proximity_score
            else:
                # Fallback: Zone/Area name matching
                covered_areas_lower = [a.lower() for a in worker.service_areas]
                if norm_area and norm_area in covered_areas_lower:
                    score += 30.0
                elif not norm_area:
                    score += 15.0
                else:
                    score += 5.0

            # Workload Penalty: subtract 10 points per active job
            score -= (worker.current_load * 10.0)

            # Rating Bonus: up to 15 points
            score += (worker.rating / 5.0) * 15.0

            # Urgency factor: bonus for zero-load tech on emergency calls
            if urgency == "HIGH" and worker.current_load == 0:
                score += 10.0

            candidates.append({
                "worker": worker,
                "score": round(score, 2),
                "distance_km": distance_km,
                "current_area": worker.current_area,
            })

        # Sort descending by score
        candidates.sort(key=lambda x: x["score"], reverse=True)
        return candidates

    def increment_worker_load(self, worker_id: str) -> None:
        w = self.get_worker_by_id(worker_id)
        if w:
            w.current_load += 1

    def decrement_worker_load(self, worker_id: str) -> None:
        w = self.get_worker_by_id(worker_id)
        if w and w.current_load > 0:
            w.current_load -= 1
