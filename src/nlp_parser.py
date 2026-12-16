"""
Indic Multilingual NLP & Entity Extraction Engine
Supports Tamil, Hindi, Tanglish, Hinglish, and English.
Extracts: issue, category, location, urgency, preferred time, and language.
Connects to AWS Bedrock (Claude 3.5 Sonnet / Llama 3) with intelligent offline heuristic fallback.
"""

import os
import json
import re
import urllib.request
import urllib.error
import logging
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

logger = logging.getLogger("nlp_parser")
logging.basicConfig(level=logging.INFO)


class DispatchIntakeResult(BaseModel):
    service_category: str = Field(
        ...,
        description="One of: AC_REPAIR, PLUMBING, ELECTRICAL, APPLIANCE, BIKE_REPAIR, CAR_REPAIR, VEHICLE_REPAIR, UNSUPPORTED, UNKNOWN"
    )
    issue_description: str = Field(..., description="Normalized English summary of the issue")
    location_area: Optional[str] = Field(None, description="Neighborhood/zone e.g. T. Nagar, Koramangala")
    urgency: str = Field(..., description="HIGH, MEDIUM, or LOW")
    preferred_time: str = Field(..., description="TODAY_ASAP, TODAY_EVENING, TOMORROW, or FLEXIBLE")
    detected_language: str = Field(..., description="ta, hi, en, tanglish, or hinglish")
    missing_fields: List[str] = Field(default_factory=list, description="Fields required but missing")
    is_serviceable: bool = Field(True, description="False if out of business scope or spam")
    raw_message: str


SYSTEM_PROMPT = """You are DispatchBot NLP, an expert dispatcher AI for local home, roadside & doorstep vehicle services in India.
You understand English, Hindi, Tamil, Hinglish, and Tanglish (mixed Latin-script Tamil).

Analyze the inbound customer message and output strictly valid JSON matching this schema:
{
  "service_category": "AC_REPAIR" | "PLUMBING" | "ELECTRICAL" | "APPLIANCE" | "BIKE_REPAIR" | "CAR_REPAIR" | "UNSUPPORTED" | "UNKNOWN",
  "issue_description": "concise English summary of the technical problem",
  "location_area": "neighborhood name, or null if missing",
  "urgency": "HIGH" | "MEDIUM" | "LOW",
  "preferred_time": "TODAY_ASAP" | "TODAY_EVENING" | "TOMORROW" | "FLEXIBLE",
  "detected_language": "ta" | "hi" | "en" | "tanglish" | "hinglish",
  "missing_fields": ["location_area" / "issue_description" if not present],
  "is_serviceable": true or false
}

Rules:
1. Supported categories for our business are: AC_REPAIR, PLUMBING, ELECTRICAL, APPLIANCE, BIKE_REPAIR, and CAR_REPAIR / VEHICLE_REPAIR.
   - BIKE_REPAIR includes doorstep two-wheeler breakdowns such as puncture, flat tyre, starting trouble, chain slip, petrol leak, dead battery, or clutch wire break.
   - CAR_REPAIR includes roadside car breakdown, battery jumpstart, puncture, mechanic assistance, overheating, or dead engine.
   - ELECTRICAL includes house wiring, light, fan, switch, motor, fuse, inverter, power trip.
   Everything else (e.g. painting, legal advice, pest control) is "UNSUPPORTED" with is_serviceable=false.
2. If location/area is not mentioned in the message, include "location_area" in missing_fields.
3. If words like 'urgent', 'now', 'udane', 'jaldi', 'turant', 'emergency', 'puncture', 'roadside', 'leak heavy' appear, set urgency to HIGH.
Output pure JSON only, without markdown wrappers.
"""


class IndicNLPParser:
    def __init__(self, use_llm: bool = True, use_bedrock: Optional[bool] = None):
        if use_bedrock is not None:
            self.use_llm = use_bedrock
        else:
            self.use_llm = use_llm
        self.gemini_api_key = os.getenv("GEMINI_API_KEY")
        self.gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self.aws_region = os.getenv("AWS_REGION", "us-east-1")
        self.bedrock_model_id = os.getenv("BEDROCK_MODEL_ID", "amazon.nova-pro-v1:0")
        self._bedrock_client = None

        if self.gemini_api_key:
            logger.info(f"Initialized Google Gemini engine with model: {self.gemini_model}")

        if os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY"):
            try:
                import boto3
                self._bedrock_client = boto3.client(
                    "bedrock-runtime",
                    region_name=self.aws_region,
                    aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
                    aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
                )
                logger.info("Initialized AWS Bedrock client as secondary fallback.")
            except Exception as e:
                logger.warning(f"Could not initialize Bedrock client: {e}")

    def parse_message(self, message: str) -> DispatchIntakeResult:
        """
        Parses text or voice note transcript into structured dispatch entities.
        Cascades: Gemini Flash -> AWS Bedrock -> Indic Heuristic Rules.
        """
        if self.use_llm:
            # 1. Primary: Google Gemini
            if self.gemini_api_key:
                try:
                    return self._parse_with_gemini(message)
                except Exception as e:
                    logger.warning(f"Gemini call failed ({e}). Falling back to AWS Bedrock...")

            # 2. Secondary: AWS Bedrock
            if self._bedrock_client:
                try:
                    return self._parse_with_bedrock(message)
                except Exception as e:
                    logger.warning(f"Bedrock call failed ({e}). Falling back to heuristics...")

        # 3. Tertiary: Indic heuristic parser (used in benchmark & offline mode)
        return self._parse_with_heuristics(message)

    def _parse_with_gemini(self, message: str) -> DispatchIntakeResult:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_model}:generateContent?key={self.gemini_api_key}"
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": f"{SYSTEM_PROMPT}\n\nCustomer Inbound Message:\n\"{message}\""}]
                }
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.0,
                "maxOutputTokens": 600,
                "thinkingConfig": {
                    "thinkingBudget": 0
                }
            }
        }
        import httpx
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            raw_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            if raw_text.startswith("```"):
                raw_text = raw_text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            parsed = json.loads(raw_text)
            parsed["raw_message"] = message

            # Normalize missing fields and categories
            if "missing_fields" not in parsed or not isinstance(parsed["missing_fields"], list):
                parsed["missing_fields"] = []
            if not parsed.get("location_area") and "location_area" not in parsed["missing_fields"]:
                parsed["missing_fields"].append("location_area")

            return DispatchIntakeResult(**parsed)

    def _parse_with_bedrock(self, message: str) -> DispatchIntakeResult:
        messages = [
            {"role": "user", "content": [{"text": f"Customer Message: {message}"}]}
        ]
        system_prompts = [{"text": SYSTEM_PROMPT}]

        response = self._bedrock_client.converse(
            modelId=self.bedrock_model_id,
            messages=messages,
            system=system_prompts,
            inferenceConfig={"temperature": 0.0, "maxTokens": 512}
        )
        raw_text = response["output"]["message"]["content"][0]["text"].strip()
        if raw_text.startswith("```"):
            raw_text = raw_text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        data = json.loads(raw_text)
        data["raw_message"] = message
        return DispatchIntakeResult(**data)

    def _parse_with_heuristics(self, message: str) -> DispatchIntakeResult:
        """
        Rule-based NLP engine supporting English, Tamil, Hindi, Tanglish, and Hinglish.
        Guarantees fast, deterministic behavior for offline testing and benchmarking.
        """
        lower = message.lower().strip()

        # 1. Detect Language
        detected_lang = "en"
        has_indic_tamil_script = bool(re.search(r"[\u0B80-\u0BFF]", message))
        has_indic_hindi_script = bool(re.search(r"[\u0900-\u097F]", message))

        tanglish_words = ["aagala", "varala", "anna", "pananum", "irukku", "innikku", "ippove", "mudiyuma", "romba", "veetula", "aaiduchu", "kitta", "enoda"]
        hinglish_words = ["karwana", "karwa", "raha", "rahi", "bhai", "aaj", "jaldi", "turant", "kharab", "karo", "nahi"]

        if has_indic_tamil_script:
            detected_lang = "ta"
        elif has_indic_hindi_script:
            detected_lang = "hi"
        elif any(w in lower for w in tanglish_words):
            detected_lang = "tanglish"
        elif any(w in lower for w in hinglish_words):
            detected_lang = "hinglish"

        # 2. Unsupported Categories / Scope Check
        unsupported_keywords = ["painting", "lawyer", "driver", "cab ", "taxi", "pest control", "carpenter"]
        if any(w in lower for w in unsupported_keywords):
            return DispatchIntakeResult(
                service_category="UNSUPPORTED",
                issue_description=f"Out of service scope: {message[:60]}",
                location_area=self._extract_location(lower),
                urgency="LOW",
                preferred_time="FLEXIBLE",
                detected_language=detected_lang,
                is_serviceable=False,
                raw_message=message,
            )

        # 3. Detect Service Category & Issue
        category = "UNKNOWN"
        issue = "General inquiry or unknown issue"

        if re.search(r'\bac\b', lower) or any(w in lower for w in ["cooling", "air conditioner", "compressor", "gas refill", "gas leakage", "ஏசி", "கூலிங்", "एसी", "ठंडा", "कूलिंग"]):
            category = "AC_REPAIR"
            if any(w in lower for w in ["cool", "thanda", "varala", "கூலிங்", "ठंडा"]):
                issue = "AC not cooling / low cooling"
            elif "gas" in lower or "गैस" in lower:
                issue = "AC gas leak / refill needed"
            elif "sound" in lower or "noise" in lower or "awaaz" in lower:
                issue = "AC abnormal compressor noise"
            else:
                issue = "AC maintenance / breakdown"

        elif any(w in lower for w in ["fridge", "refrigerator", "washing machine", "microwave", "oven", "geyser", "water heater", "appliance", "tv ", "வாஷிங் மெஷின்", "டிவி", "பிரிட்ஜ்", "गीज़र", "वाशिंग मशीन", "फ्रिज"]):
            category = "APPLIANCE"
            issue = "Home appliance repair"

        elif any(w in lower for w in ["pipe", "plumber", "tap", "leak", "water", "drain", "sink", "flush", "paani", "tapak", "குழாய்", "தண்ணீர்", "नल", "पानी", "पाइप"]):
            category = "PLUMBING"
            issue = "Water leak or plumbing pipe issue"

        elif any(w in lower for w in ["light", "power", "short circuit", "fan", "fuse", "electrician", "switch", "wiring", "mcb", "socket", "மின்சாரம்", "ட்ரிப்", "லைட்", "बिजली", "लाइट", "स्विच"]):
            category = "ELECTRICAL"
            issue = "Electrical fault / power trip"

        elif re.search(r'\bcar\b', lower) or any(w in lower for w in ["car's", "automobile", "four wheeler", "4 wheeler", "maruti", "hyundai", "honda", "swift", "jumpstart", "car battery", "engine overheat", "கார்", "कार", "गाड़ी"]):
            category = "CAR_REPAIR"
            if "battery" in lower or "jump" in lower or "start" in lower:
                issue = "Car battery jumpstart / dead battery"
            elif "puncture" in lower or "tyre" in lower or "பஞ்சர்" in lower or "पंचर" in lower:
                issue = "Car puncture / spare tyre change"
            elif "overheat" in lower or "coolant" in lower:
                issue = "Car engine overheating"
            else:
                issue = "Roadside car breakdown / mechanic repair"

        elif re.search(r'\bbike\b', lower) or any(w in lower for w in ["scooter", "pulsar", "activa", "splendor", "bullet", "two wheeler", "two-wheeler", "puncture", "flat tyre", "chain slip", "petrol leak", "kick start", "clutch wire", "பைக்", "பஞ்சர்", "டூவீலர்", "ஸ்கூட்டர்", "வண்டி", "बाइक", "पंचर", "स्कूटर"]):
            category = "BIKE_REPAIR"
            if "puncture" in lower or "tyre" in lower or "பஞ்சர்" in lower or "पंचर" in lower:
                issue = "Bike puncture / flat tyre breakdown"
            elif "start" in lower or "battery" in lower or "kick" in lower:
                issue = "Bike starting trouble / battery dead"
            elif "chain" in lower:
                issue = "Bike chain slip or broken drive chain"
            elif "petrol" in lower or "oil" in lower or "fuel" in lower:
                issue = "Bike petrol / fuel leak"
            else:
                issue = "Doorstep two-wheeler breakdown service"

        # 4. Extract Location / Area
        location = self._extract_location(lower)

        # 5. Extract Urgency
        high_urgency_words = ["urgent", "emergency", "immediately", "asap", "udane", "ippove", "jaldi", "turant", "heavy leak", "spark"]
        if any(w in lower for w in high_urgency_words):
            urgency = "HIGH"
        elif any(w in lower for w in ["today", "innikku", "aaj"]):
            urgency = "MEDIUM"
        else:
            urgency = "LOW"

        # 6. Preferred Time
        if any(w in lower for w in ["asap", "udane", "ippove", "jaldi", "turant", "now", "immediately"]):
            pref_time = "TODAY_ASAP"
        elif any(w in lower for w in ["evening", "night", "saayanthram", "shaam"]):
            pref_time = "TODAY_EVENING"
        elif any(w in lower for w in ["tomorrow", "naalaikku", "kal"]):
            pref_time = "TOMORROW"
        else:
            pref_time = "TODAY_ASAP" if urgency == "HIGH" else "FLEXIBLE"

        # 7. Missing Fields Check
        missing = []
        if not location:
            missing.append("location_area")
        if category == "UNKNOWN":
            missing.append("service_category")

        return DispatchIntakeResult(
            service_category=category,
            issue_description=issue,
            location_area=location,
            urgency=urgency,
            preferred_time=pref_time,
            detected_language=detected_lang,
            missing_fields=missing,
            is_serviceable=category != "UNKNOWN",
            raw_message=message,
        )

    def _extract_location(self, text: str) -> Optional[str]:
        """Recognizes common neighborhoods in South and West Indian metros (English, Tamil & Hindi scripts)."""
        indic_area_map = {
            "வேலச்சேரி": "Velachery",
            "வேளச்சேரி": "Velachery",
            "டி நகர்": "T. Nagar",
            "அண்ணா நகர்": "Anna Nagar",
            "அடையார்": "Adyar",
            "அடையாறு": "Adyar",
            "மயிலாப்பூர்": "Mylapore",
            "கிண்டி": "Guindy",
            "தாம்பரம்": "Tambaram",
            "போரூர்": "Porur",
            "கோயம்புத்தூர்": "Coimbatore",
            "காருண்யா நகர்": "Karunya Nagar",
            "अंधेरी वेस्ट": "Andheri West",
            "अंधेरी ईस्ट": "Andheri East",
            "कोरामंगला": "Koramangala",
            "अन्ना नगर": "Anna Nagar",
        }
        for indic_key, canonical_name in indic_area_map.items():
            if indic_key in text:
                return canonical_name

        areas = [
            # Chennai
            "t. nagar", "t nagar", "anna nagar", "velachery", "adyar", "mylapore", "omr",
            "porur", "tambaram", "guindy", "nungambakkam", "perambur",
            # Bengaluru
            "koramangala", "indiranagar", "whitefield", "hsr layout", "jayanagar", "electronic city",
            # Coimbatore
            "karunya nagar", "coimbatore", "gandhipuram", "rs puram", "peelamedu",
            # Mumbai / Delhi
            "andheri west", "andheri east", "bandra", "borivali", "powai", "dwarka", "rohini"
        ]
        for a in areas:
            if a in text:
                return "T. Nagar" if a in ["t. nagar", "t nagar"] else a.title()
        return None
