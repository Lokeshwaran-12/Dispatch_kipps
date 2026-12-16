# 📊 Connecting Live Google Sheets to DispatchBot

DispatchBot supports **real-time Google Sheets synchronization** so business owners can view every dispatch, customer phone, technician assignment, and feedback on their phone in Google Sheets.

---

## ⚡ Option 1: Instant Google Apps Script Webhook (Zero Setup / 60 Seconds)

You don't need any complex Google Cloud credentials for this!

### Step 1: Open Google Sheets
1. Create a blank Google Sheet: [sheets.new](https://sheets.new).
2. Name the sheet **DispatchBot CRM**.

### Step 2: Paste the Apps Script
1. In your sheet, click **Extensions** > **Apps Script**.
2. Replace all existing code with this:

```javascript
function doPost(e) {
  try {
    var sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
    var data = JSON.parse(e.postData.contents);
    
    // Auto-create header if first row is empty
    if (sheet.getLastRow() === 0) {
      sheet.appendRow([
        "Timestamp", "Job ID", "Customer Name", "Phone",
        "Category", "Location", "Stage", "Assigned Worker",
        "Feedback", "Kipps Contact ID"
      ]);
      sheet.getRange(1, 1, 1, 10).setFontWeight("bold").setBackground("#e6f4ea");
    }
    
    // Find if Job ID already exists to update row, or append new row
    var jobId = data.job_id;
    var rows = sheet.getDataRange().getValues();
    var rowIndex = -1;
    for (var i = 1; i < rows.length; i++) {
      if (rows[i][1] === jobId) {
        rowIndex = i + 1;
        break;
      }
    }
    
    var rowData = [
      new Date().toLocaleString(),
      data.job_id || "",
      data.customer_name || "Customer",
      data.customer_phone || "",
      data.category || "",
      data.location_area || "",
      data.stage || "NEW",
      data.assigned_worker_id || "Unassigned",
      data.customer_feedback || "",
      data.kipps_contact_id || ""
    ];
    
    if (rowIndex > 0) {
      sheet.getRange(rowIndex, 1, 1, 10).setValues([rowData]);
    } else {
      sheet.appendRow(rowData);
    }
    
    return ContentService.createTextOutput(JSON.stringify({status: "SUCCESS"})).setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(JSON.stringify({status: "ERROR", message: err.toString()})).setMimeType(ContentService.MimeType.JSON);
  }
}
```

### Step 3: Deploy as Web App
1. Click **Deploy** > **New deployment**.
2. Select type: **Web app**.
3. Description: `DispatchBot Webhook`.
4. Execute as: **Me**.
5. Who has access: **Anyone** *(Crucial so DispatchBot can push updates)*.
6. Click **Deploy** and copy the **Web app URL** (`https://script.google.com/macros/s/.../exec`).

### Step 4: Add to `.env`
In your `.env` file, set:
```env
GOOGLE_SHEETS_WEBHOOK_URL=https://script.google.com/macros/s/YOUR_SCRIPT_ID/exec
```
That's it! Every time a customer messages or a worker accepts, your Google Sheet updates in real-time.

---

## 📥 Option 2: Live CSV File Auto-Export
Even without Google Sheets connected, DispatchBot writes all live data to:
`data/live_dispatches.csv`

You can:
- Open it directly in Excel or Numbers.
- Download it anytime via: `GET http://localhost:8000/api/export/csv`.
- Drag-and-drop into Google Drive.
