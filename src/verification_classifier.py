"""
Post-Job Verification & Sentiment Nuance Classifier
Classifies customer replies after technician marks job complete.
Catches ambiguous/doubtful satisfaction (e.g. "cooling is ok but noisy")
to prevent false closures and trigger immediate ticket reopening.
"""

import os
import re
import json
import httpx
import logging
from typing import Dict, Any, Optional
from pydantic import BaseModel, Field

logger = logging.getLogger("verification_classifier")


class VerificationResult(BaseModel):
    is_resolved: bool = Field(..., description="True if issue is unambiguously resolved")
    sentiment: str = Field(..., description="POSITIVE, DOUBTFUL, or NEGATIVE")
    confidence: float = Field(default=0.95)
    reasoning: str
    recommended_action: str = Field(..., description="CLOSE or REOPEN_AND_ESCALATE")


class VerificationClassifier:
    def __init__(self, use_llm: bool = True):
        self.use_llm = use_llm
        self.gemini_api_key = os.getenv("GEMINI_API_KEY")
        self.gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

        # Explicit unambiguous positive phrases in English, Tamil, Hindi, Tanglish, Hinglish
        self.positive_phrases = [
            "yes", "ya", "yep", "perfect", "resolved", "fixed", "all good",
            "working", "works", "great", "smooth", "done", "fine", "thanks",
            "gone", "band ho gaya", "theek hai", "theek ho gaya", "haan",
            "sahi chal raha", "shukriya", "aama", "nalla irukku", "seri aayiduchu",
            "problem solve aachu", "super", "நன்றி", "நல்லா வேலை", "சரி ஆயிடுச்சு",
            "ठीक हो गया", "धन्यवाद", "बढ़िया", "गर्म पानी आ रहा है", "हाँ ठीक है", "शुक्रिया"
        ]

        # Incomplete / doubtful / negative indicators
        self.doubtful_or_negative_markers = [
            "but", "par ", "aana", "aanalum", "sound", "noise", "awaaz", "drip",
            "slow", "not", "no,", "no ", "illa", "illai", "nahi", "kharab", "same problem",
            "again", "smoke", "poor", "little", "thoda", "without fixing",
            "இன்னும் சரியாகல", "அப்படியே இருக்கு"
        ]

    def classify_feedback(self, customer_reply: str) -> VerificationResult:
        """
        Classifies post-service customer feedback text.
        Uses Gemini LLM for nuanced analysis, with deterministic heuristic fallback.
        """
        if self.use_llm and self.gemini_api_key:
            try:
                return self._classify_with_gemini(customer_reply)
            except Exception as e:
                logger.warning(f"Gemini verification failed ({e}), using heuristics.")

        return self._classify_with_heuristics(customer_reply)

    def _classify_with_gemini(self, customer_reply: str) -> VerificationResult:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_model}:generateContent?key={self.gemini_api_key}"
        prompt = f"""You are DispatchBot Quality Auditor.
Analyze this post-service customer feedback in English, Tamil, Hindi, Tanglish, or Hinglish:
"{customer_reply}"

Determine:
1. is_resolved: true ONLY if customer is completely satisfied and the issue is fully fixed. If there is hesitation, ongoing noise, leak, or complaint, false.
2. sentiment: "POSITIVE", "DOUBTFUL", or "NEGATIVE"
3. reasoning: short explanation
4. recommended_action: "CLOSE" if 100% resolved, else "REOPEN_AND_ESCALATE"

Return strictly JSON with keys: is_resolved, sentiment, confidence (0.0-1.0), reasoning, recommended_action.
"""
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.0,
                "maxOutputTokens": 300,
                "thinkingConfig": {
                    "thinkingBudget": 0
                }
            }
        }
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(url, json=payload, headers={"Content-Type": "application/json"})
            resp.raise_for_status()
            data = resp.json()
            raw = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            if raw.startswith("```"):
                raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            parsed = json.loads(raw)
            return VerificationResult(**parsed)

    def _classify_with_heuristics(self, customer_reply: str) -> VerificationResult:
        text = customer_reply.strip().lower()

        # Check for doubtful nuances first!
        # If the customer said "yes, but..." or "good but water dripping" -> MUST NOT BE CLOSED
        has_negative_marker = any(marker in text for marker in self.doubtful_or_negative_markers)
        has_positive_marker = any(phrase in text for phrase in self.positive_phrases)

        if has_negative_marker:
            if has_positive_marker:
                # Ambiguous: e.g. "cooling is fine but still making a weird sound"
                return VerificationResult(
                    is_resolved=False,
                    sentiment="DOUBTFUL",
                    confidence=0.92,
                    reasoning=f"Customer reported partial success but highlighted secondary defect: '{customer_reply}'",
                    recommended_action="REOPEN_AND_ESCALATE",
                )
            else:
                # Explicit Negative: e.g. "No, still not cooling" or "nahi theek hua"
                return VerificationResult(
                    is_resolved=False,
                    sentiment="NEGATIVE",
                    confidence=0.98,
                    reasoning=f"Customer explicitly reported problem persists: '{customer_reply}'",
                    recommended_action="REOPEN_AND_ESCALATE",
                )

        if has_positive_marker:
            return VerificationResult(
                is_resolved=True,
                sentiment="POSITIVE",
                confidence=0.96,
                reasoning=f"Customer confirmed problem is fixed: '{customer_reply}'",
                recommended_action="CLOSE",
            )

        # Fallback for vague responses (e.g. "ok", "k", "hmm")
        # Treat as requiring confirmation to avoid false closures
        return VerificationResult(
            is_resolved=True if text in ["ok", "okay", "fine"] else False,
            sentiment="NEUTRAL" if text in ["ok", "okay"] else "DOUBTFUL",
            confidence=0.75,
            reasoning=f"Short or ambiguous response: '{customer_reply}'",
            recommended_action="CLOSE" if text in ["ok", "okay", "fine"] else "REOPEN_AND_ESCALATE",
        )
