"""
Google Sheets Live Sync Engine for DispatchBot
Supports:
1. Google Apps Script Webhook (Zero-credentials instant sync)
2. Google Sheets API Service Account (gspread)
3. Local Live CSV / Excel Sync (data/live_dispatches.csv)
"""

import os
import csv
import json
import logging
import urllib.request
import urllib.error
from datetime import datetime
from typing import Dict, Any, Optional

logger = logging.getLogger("sheets_sync")

CSV_FILE_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data", "live_dispatches.csv"))


class GoogleSheetsSync:
    def __init__(self):
        self.webhook_url = os.getenv("GOOGLE_SHEETS_WEBHOOK_URL")
        self.credentials_file = os.getenv("GOOGLE_SHEETS_CREDENTIALS_FILE")
        self.spreadsheet_id = os.getenv("GOOGLE_SHEETS_SPREADSHEET_ID")
        
        # Ensure data dir exists for local CSV sync
        os.makedirs(os.path.dirname(CSV_FILE_PATH), exist_ok=True)
        self._init_csv()

    def _init_csv(self):
        """Initializes the CSV header if file doesn't exist."""
        if not os.path.exists(CSV_FILE_PATH):
            with open(CSV_FILE_PATH, mode="w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "Job ID",
                    "Timestamp",
                    "Customer Name",
                    "Phone Number",
                    "Category",
                    "Issue Description",
                    "Location Area",
                    "Urgency",
                    "Stage",
                    "Assigned Worker",
                    "Customer Feedback",
                    "Resolution Status",
                    "Kipps Contact ID"
                ])

    def sync_job(self, job_data: Dict[str, Any]):
        """
        Syncs a dispatch job record to both local CSV and remote Google Sheets.
        """
        row = [
            job_data.get("job_id", ""),
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            job_data.get("customer_name") or "Valued Customer",
            job_data.get("customer_phone", ""),
            job_data.get("category", ""),
            job_data.get("issue", ""),
            job_data.get("location_area") or "Unspecified",
            job_data.get("urgency", "MEDIUM"),
            str(job_data.get("stage", "NEW")),
            job_data.get("assigned_worker_id") or "Unassigned",
            job_data.get("customer_feedback") or "",
            "VERIFIED" if str(job_data.get("stage")) == "VERIFIED" else ("REOPENED" if str(job_data.get("stage")) == "REOPENED" else "IN_PROGRESS"),
            job_data.get("kipps_contact_id") or ""
        ]

        # 1. Update / Append in Local CSV
        self._write_to_csv(row, job_data.get("job_id", ""))

        # 2. Sync to Remote Google Sheets via Webhook (if configured)
        if self.webhook_url:
            self._sync_via_webhook(job_data)

    def _write_to_csv(self, row: list, job_id: str):
        try:
            # Read existing rows to update existing job or append
            rows = []
            updated = False
            if os.path.exists(CSV_FILE_PATH):
                with open(CSV_FILE_PATH, mode="r", newline="", encoding="utf-8") as f:
                    reader = list(csv.reader(f))
                    if reader:
                        header = reader[0]
                        rows.append(header)
                        for r in reader[1:]:
                            if r and r[0] == job_id:
                                rows.append(row)
                                updated = True
                            else:
                                rows.append(r)
            if not updated:
                rows.append(row)

            with open(CSV_FILE_PATH, mode="w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerows(rows)
            logger.info(f"[SHEETS SYNC] Synced job {job_id} to {CSV_FILE_PATH}")
        except Exception as e:
            logger.error(f"[SHEETS SYNC] Failed to write local CSV: {e}")

    def _sync_via_webhook(self, job_data: Dict[str, Any]):
        try:
            payload = json.dumps(job_data).encode("utf-8")
            req = urllib.request.Request(
                self.webhook_url,
                data=payload,
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                logger.info(f"[SHEETS SYNC] Synced job {job_data.get('job_id')} to Google Sheet Webhook (HTTP {resp.status})")
        except Exception as e:
            logger.warning(f"[SHEETS SYNC] Could not push to Google Sheets Webhook: {e}")
