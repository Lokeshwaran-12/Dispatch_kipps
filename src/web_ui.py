"""
Interactive WhatsApp Web Simulator UI for DispatchBot
Provides an authentic 3-party testbed:
1. Customer WhatsApp (Self-Registration, Electrical & Vehicle Problems, Text & Audio Notes, GPS Location Pin)
2. Technician WhatsApp (Partner Registration, Shift Check-In, Live Location Tracking, Duty Complete, Audio & Text)
3. Owner CRM & Live Google Sheet / Kipps Contacts Sync Table
"""

HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>DispatchBot · WhatsApp Live Simulator</title>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Inter', -apple-system, sans-serif; }
    body { background-color: #0b141a; color: #e9edef; min-height: 100vh; display: flex; flex-direction: column; }
    
    header { background: #202c33; padding: 12px 24px; display: flex; align-items: center; justify-content: space-between; border-bottom: 1px solid #2a3942; }
    .logo-area { display: flex; align-items: center; gap: 12px; }
    .badge { background: #00a884; color: #111b21; font-weight: 700; font-size: 11px; padding: 3px 8px; border-radius: 12px; }
    .stats-bar { display: flex; gap: 16px; font-size: 13px; color: #8696a0; }
    .stats-bar span b { color: #00a884; }

    .main-grid { display: grid; grid-template-columns: 410px 410px 1fr; gap: 14px; padding: 14px; flex: 1; }
    
    .phone-card { background: #111b21; border-radius: 12px; border: 1px solid #222e35; display: flex; flex-direction: column; height: calc(100vh - 100px); overflow: hidden; box-shadow: 0 4px 20px rgba(0,0,0,0.5); }
    .phone-header { background: #202c33; padding: 10px 14px; display: flex; align-items: center; justify-content: space-between; border-bottom: 1px solid #2a3942; }
    .contact-info { display: flex; align-items: center; gap: 10px; }
    .avatar { width: 36px; height: 36px; border-radius: 50%; background: #00a884; display: flex; align-items: center; justify-content: center; font-weight: 700; color: #111b21; font-size: 14px; }
    .contact-name { font-size: 13px; font-weight: 600; color: #e9edef; }
    .contact-status { font-size: 11px; color: #8696a0; }

    .chat-body { flex: 1; padding: 14px; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; background: #0b141a; background-image: radial-gradient(#202c33 1px, transparent 1px); background-size: 16px 16px; }
    
    .msg { max-width: 88%; padding: 8px 12px; border-radius: 8px; font-size: 12.5px; line-height: 1.45; position: relative; word-wrap: break-word; white-space: pre-wrap; }
    .msg.inbound { background: #202c33; color: #e9edef; align-self: flex-start; border-top-left-radius: 0; }
    .msg.outbound { background: #005c4b; color: #e9edef; align-self: flex-end; border-top-right-radius: 0; }
    .msg .time { font-size: 10px; color: #8696a0; text-align: right; margin-top: 4px; display: block; }
    
    /* Voice note player style */
    .voice-bubble { display: flex; align-items: center; gap: 10px; padding: 4px 0; }
    .voice-play-btn { width: 28px; height: 28px; border-radius: 50%; background: #00a884; color: #111b21; display: flex; align-items: center; justify-content: center; font-size: 12px; cursor: pointer; flex-shrink: 0; }
    .voice-wave { display: flex; align-items: center; gap: 2px; height: 16px; flex: 1; }
    .voice-bar { width: 3px; background: #8696a0; border-radius: 2px; animation: pulseWave 1s infinite alternate; }
    .voice-duration { font-size: 11px; color: #8696a0; margin-left: 6px; }
    @keyframes pulseWave { 0% { height: 4px; } 100% { height: 16px; } }

    /* Live location card style */
    .loc-card { background: #1a2730; border: 1px solid #3b82f6; border-radius: 8px; padding: 8px 12px; display: flex; align-items: center; gap: 10px; font-size: 12px; margin-top: 4px; }
    .loc-radar { width: 12px; height: 12px; border-radius: 50%; background: #3b82f6; box-shadow: 0 0 0 4px rgba(59, 130, 246, 0.4); animation: radarRing 1.5s infinite; }
    @keyframes radarRing { 0% { box-shadow: 0 0 0 0 rgba(59, 130, 246, 0.7); } 100% { box-shadow: 0 0 0 8px rgba(59, 130, 246, 0); } }

    .card-offer { background: #1f2c34; border: 1px solid #00a884; border-radius: 8px; padding: 10px; margin-top: 6px; }
    .card-title { font-weight: 600; color: #00a884; margin-bottom: 4px; font-size: 12px; }
    .card-detail { font-size: 11px; color: #d1d7db; margin-bottom: 8px; line-height: 1.4; }
    .dist-tag { display: inline-block; background: #00a884; color: #111b21; font-weight: 700; padding: 2px 6px; border-radius: 4px; font-size: 10px; margin-bottom: 4px; }
    
    .btn-row { display: flex; gap: 6px; }
    .btn { border: none; padding: 6px 12px; border-radius: 4px; font-size: 12px; font-weight: 600; cursor: pointer; transition: 0.15s; flex: 1; text-align: center; }
    .btn-accept { background: #00a884; color: #111b21; }
    .btn-accept:hover { background: #06cf9c; }
    .btn-decline { background: #ea4335; color: white; }
    .btn-decline:hover { background: #ff5c4d; }
    .btn-status { background: #3b82f6; color: white; margin-top: 6px; width: 100%; }

    .chat-input-area { background: #202c33; padding: 10px; display: flex; flex-direction: column; gap: 8px; border-top: 1px solid #2a3942; }
    .quick-chips { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 4px; }
    .chip { background: #111b21; border: 1px solid #374248; color: #00a884; font-size: 11px; padding: 4px 8px; border-radius: 12px; white-space: nowrap; cursor: pointer; }
    .chip:hover { background: #222e35; }
    
    .input-row { display: flex; gap: 6px; align-items: center; }
    .icon-btn { background: #2a3942; border: none; color: #8696a0; width: 34px; height: 34px; border-radius: 50%; display: flex; align-items: center; justify-content: center; cursor: pointer; font-size: 15px; }
    .icon-btn:hover { color: #00a884; background: #374248; }
    .icon-btn.recording { background: #ef4444; color: white; animation: pulseRecord 1s infinite; }
    @keyframes pulseRecord { 0% { opacity: 1; } 50% { opacity: 0.5; } 100% { opacity: 1; } }

    input[type="text"] { flex: 1; background: #2a3942; border: none; padding: 8px 12px; border-radius: 6px; color: #e9edef; font-size: 12.5px; outline: none; }
    input[type="text"]:focus { box-shadow: 0 0 0 1px #00a884; }
    .send-btn { background: #00a884; border: none; color: #111b21; padding: 0 14px; height: 34px; border-radius: 6px; font-weight: 700; cursor: pointer; font-size: 12px; }

    /* Right Panel: CRM & Google Sheet */
    .dashboard-panel { background: #111b21; border-radius: 12px; border: 1px solid #222e35; display: flex; flex-direction: column; overflow: hidden; height: calc(100vh - 100px); }
    .dash-header { background: #202c33; padding: 12px 16px; border-bottom: 1px solid #2a3942; display: flex; justify-content: space-between; align-items: center; }
    .dash-title { font-size: 13px; font-weight: 600; color: #e9edef; display: flex; align-items: center; gap: 8px; }
    .dash-content { padding: 14px; flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 14px; }
    
    table { width: 100%; border-collapse: collapse; font-size: 11.5px; text-align: left; }
    th { background: #1f2c34; color: #8696a0; padding: 8px 10px; border-bottom: 1px solid #2a3942; }
    td { padding: 8px 10px; border-bottom: 1px solid #1f2c34; color: #d1d7db; }
    tr:hover { background: #182229; }
    
    .stage-pill { display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 10px; font-weight: 600; }
    .stage-TRIAGED { background: #fef08a; color: #854d0e; }
    .stage-OFFERED { background: #fed7aa; color: #9a3412; }
    .stage-ASSIGNED { background: #bbf7d0; color: #166534; }
    .stage-EN_ROUTE { background: #bfdbfe; color: #1e40af; }
    .stage-DONE { background: #e9d5ff; color: #6b21a8; }
    .stage-VERIFIED { background: #86efac; color: #14532d; }
    .stage-REOPENED { background: #fecaca; color: #991b1b; }
    
    .sync-banner { background: #1a2730; border-left: 4px solid #00a884; padding: 8px 12px; border-radius: 4px; font-size: 11.5px; color: #8696a0; display: flex; justify-content: space-between; align-items: center; }
    
    .roster-card { background: #1a2730; border-radius: 8px; padding: 12px; border: 1px solid #222e35; font-size: 11.5px; }
    .roster-item { display: flex; justify-content: space-between; align-items: center; padding: 6px 0; border-bottom: 1px solid #202c33; }
    .roster-item:last-child { border-bottom: none; }

    /* Modal Styles */
    .modal-overlay { display: none; position: fixed; top: 0; left: 0; width: 100vw; height: 100vh; background: rgba(0,0,0,0.85); z-index: 9999; justify-content: center; align-items: center; padding: 20px; }
    .modal-card { background: #111b21; border: 1px solid #2a3942; border-radius: 12px; width: 100%; max-width: 900px; max-height: 90vh; overflow-y: auto; display: flex; flex-direction: column; box-shadow: 0 10px 40px rgba(0,0,0,0.8); }
    .modal-header { background: #202c33; padding: 16px 20px; display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #2a3942; }
    .modal-body { padding: 24px; display: flex; flex-direction: column; gap: 20px; }
    
    .pipeline-grid { display: flex; flex-direction: column; gap: 14px; position: relative; }
    .pipeline-step { background: #1f2c34; border: 1px solid #374248; border-radius: 8px; padding: 14px 18px; display: flex; align-items: center; justify-content: space-between; }
    .pipeline-step.step-save { border-left: 5px solid #00a884; }
    .pipeline-step.step-action { border-left: 5px solid #3b82f6; }
    .pipeline-step.step-followup { border-left: 5px solid #f59e0b; }
    .pipeline-arrow { text-align: center; color: #8696a0; font-size: 16px; margin: -6px 0; }
  </style>
</head>
<body>

  <header>
    <div class="logo-area">
      <h2>⚡ DispatchBot Dual-Channel Hub</h2>
      <span class="badge">Kipps.AI Hackathon</span>
      <button onclick="openN8nModal()" style="background: #ff6d5a; color: white; border: none; padding: 5px 12px; border-radius: 6px; font-size: 12px; font-weight: 600; cursor: pointer; display: flex; align-items: center; gap: 6px; box-shadow: 0 2px 6px rgba(255,109,90,0.4);">
        🧩 View n8n Visual Workflow
      </button>
      <span style="background: #1f2c34; border: 1px solid #00a884; color: #00a884; font-size: 11px; padding: 4px 10px; border-radius: 6px; font-weight: 600;">
        🪙 Kipps.AI: 1,000 Credits Synced
      </span>
    </div>
    <div class="stats-bar">
      <span>Channels: <b>WhatsApp Agent + Kipps CMS</b></span>
      <span>Services: <b>Electrical · Bike & Car Repair 🏍️🚗 · Appliances</b></span>
      <span>Modes: <b>Text & Voice Notes 🎙️ + Live GPS 📍</b></span>
    </div>
  </header>

  <div class="main-grid">
    
    <!-- 1. Customer WhatsApp -->
    <div class="phone-card">
      <div class="phone-header">
        <div class="contact-info">
          <div class="avatar">C</div>
          <div>
            <div class="contact-name" id="custHeaderName">Customer (+91 99943 88773)</div>
            <div class="contact-status">online</div>
          </div>
        </div>
      </div>
      <div class="chat-body" id="customerChat">
        <div class="msg inbound">
👋 <b>Welcome to Express Doorstep Service!</b>
You can register and report issues with <b>Electrical Items</b> or <b>Vehicles (Bike & Car Breakdown)</b> via text or voice audio note 🎙️
<span class="time">Just now</span>
        </div>
      </div>
      <div class="chat-input-area">
        <div style="font-size: 11px; color: #8696a0;">Customer Quick Presets (Click to Fill & Send):</div>
        <div class="quick-chips">
          <div class="chip" onclick="fillCustomer('Name: Rajesh, Phone: +919994388773, Address: T. Nagar, Issue: Main switchboard spark, fan not working')">⚡ Reg & Book: Electrical Issue</div>
          <div class="chip" onclick="fillCustomer('Name: Karthik, Phone: +919994388773, Address: Velachery checkpost, Issue: Pulsar bike puncture aaiduchu urgent')">🛵 Reg & Book: Bike Puncture</div>
          <div class="chip" onclick="fillCustomer('Name: Priya, Phone: +919994388773, Address: Guindy, Issue: Car battery dead, engine not starting')">🚗 Reg & Book: Car Breakdown</div>
          <div class="chip" onclick="sendCustomerAudio('Anna, en veetula main hall light and switchboard spark aagudhu, Velachery kitta')">🎙️ Voice Note: Electrical (Tanglish)</div>
          <div class="chip" onclick="sendCustomerLocation(12.9759, 80.2212, 'Velachery Checkpost')">📍 Share Location Pin</div>
        </div>
        <div class="input-row">
          <button class="icon-btn" title="Send Location Pin" onclick="sendCustomerLocation(13.0418, 80.2341, 'T. Nagar')">📍</button>
          <button class="icon-btn" id="custMicBtn" title="Record Voice Note" onclick="toggleCustomerRecord()">🎙️</button>
          <input type="text" id="custInput" placeholder="Type text or click preset above..." onkeydown="if(event.key==='Enter') sendCustomerMsg()">
          <button class="send-btn" onclick="sendCustomerMsg()">Send</button>
        </div>
      </div>
    </div>

    <!-- 2. Technician WhatsApp -->
    <div class="phone-card">
      <div class="phone-header">
        <div class="contact-info">
          <div class="avatar" style="background: #3b82f6; color: white;">W</div>
          <div>
            <div class="contact-name" id="workerNameHeader">Technician (+91 72009 84597)</div>
            <div class="contact-status" id="workerSubHeader">Murugan (Lead Tech) · 🟢 ON DUTY at Guindy</div>
          </div>
        </div>
      </div>
      <div class="chat-body" id="workerChat">
        <div class="msg inbound" id="workerStatusMsg">
🔧 <b>DispatchBot Partner Network:</b>
You are registered for <b>Electrical, Bike & Car Repair</b>.
Send <i>'Start shift'</i> or share <b>Live Location</b> to receive nearby jobs!
<span class="time">Active</span>
        </div>
      </div>
      <div class="chat-input-area">
        <div style="font-size: 11px; color: #8696a0;">Technician Lifecycle Actions (Click to Test):</div>
        <div class="quick-chips">
          <div class="chip" style="color: #60a5fa;" onclick="fillWorker('Name: Ramesh Kumar, Phone: +919840123456, Area: Velachery, Skills: Electrical, Bike & Car Repair')">📝 Register as New Tech</div>
          <div class="chip" style="color: #60a5fa;" onclick="fillWorker('I am available for today work, starting shift at Velachery')">🟢 Shift Check-in (Text)</div>
          <div class="chip" style="color: #60a5fa;" onclick="sendWorkerAudio('Vanakkam, I am available for today work, starting shift at Velachery')">🎙️ Voice Note: Shift Check-in</div>
          <div class="chip" style="color: #3b82f6;" onclick="sendWorkerLiveLocation(12.9759, 80.2212, 'Velachery')">📍 Share Live Location</div>
          <div class="chip" style="color: #ef4444;" onclick="fillWorker('Duty complete, logging out for today')">🛑 Shift Logout / Done</div>
        </div>
        <div class="input-row">
          <button class="icon-btn" title="Share Live Location" onclick="sendWorkerLiveLocation(13.0067, 80.2025, 'Guindy')">📍</button>
          <button class="icon-btn" id="workerMicBtn" title="Record Voice Note" onclick="toggleWorkerRecord()">🎙️</button>
          <input type="text" id="workerInput" placeholder="Type message, reply '1', '2', 'EN ROUTE', 'DONE'..." onkeydown="if(event.key==='Enter') sendWorkerMsg()">
          <button class="send-btn" onclick="sendWorkerMsg()">Send</button>
        </div>
      </div>
    </div>

    <!-- 3. Owner Dashboard & Google Sheet Live View -->
    <div class="dashboard-panel">
      <div class="dash-header">
        <div class="dash-title">
          <span>📊 Live Dispatch CRM & Google Sheets Sync</span>
        </div>
        <a href="/api/export/csv" class="btn btn-accept" style="text-decoration: none; padding: 4px 10px; font-size: 11px;" download>📥 Download CSV</a>
      </div>
      <div class="dash-content">
        <div class="sync-banner">
          <div>
            🟢 <b>Real-Time 3-Way Sync:</b> Kipps Contacts CMS (Live API) + SQLite + <code>data/live_dispatches.csv</code>
          </div>
        </div>

        <!-- Roster Shift Overview -->
        <div class="roster-card">
          <div style="font-weight: 600; color: #00a884; margin-bottom: 6px;">👥 Field Technician Shift Roster (Live GPS)</div>
          <div id="rosterList">Loading roster...</div>
        </div>

        <div style="font-weight: 600; font-size: 13px; color: #e9edef;">Recent Dispatches</div>
        <table>
          <thead>
            <tr>
              <th>Job ID</th>
              <th>Customer</th>
              <th>Area</th>
              <th>Category</th>
              <th>Distance</th>
              <th>Stage</th>
              <th>Technician</th>
              <th>Feedback</th>
            </tr>
          </thead>
          <tbody id="jobsTableBody">
            <tr><td colspan="8" style="text-align: center; color: #8696a0;">No dispatches yet. Send a customer message on the left to start!</td></tr>
          </tbody>
        </table>
      </div>
    </div>

  </div>

  <!-- n8n Visual Workflow Modal -->
  <div id="n8nModal" class="modal-overlay" onclick="if(event.target===this) closeN8nModal()">
    <div class="modal-card">
      <div class="modal-header">
        <div>
          <h3 style="font-size: 16px; color: #e9edef; display: flex; align-items: center; gap: 8px;">
            <span style="background: #ff6d5a; color: white; padding: 2px 6px; border-radius: 4px; font-size: 11px;">n8n</span>
            Autonomous Multi-Party Dispatch Flow
          </h3>
          <p style="font-size: 12px; color: #8696a0; margin-top: 2px;">
            Dual-Channel Orchestration: Kipps CMS + WhatsApp Agent (SAVE · ACTION · FOLLOW-UP)
          </p>
        </div>
        <button onclick="closeN8nModal()" style="background: none; border: none; color: #8696a0; font-size: 22px; cursor: pointer;">&times;</button>
      </div>
      <div class="modal-body">
        
        <div style="background: #1a2730; padding: 12px; border-radius: 8px; font-size: 12px; color: #d1d7db; border-left: 4px solid #3b82f6;">
          <b>💡 How the Dual-Channel Architecture Runs:</b><br>
          1. <b>Customer & Technician WhatsApp Messages</b> are ingested via Webhook.<br>
          2. The workflow executes the mandatory <b>3 Stages</b> (SAVE, ACTION, FOLLOW-UP).<br>
          3. Real-time customer profiles sync with <b>Kipps.AI Contacts CMS API</b> utilizing your 1,000 active credits.
        </div>

        <div class="pipeline-grid">
          <!-- Webhook Intake -->
          <div class="pipeline-step">
            <div>
              <span style="font-size: 11px; background: #2a3942; color: #e9edef; padding: 2px 6px; border-radius: 4px;">Node 1 · Webhook</span>
              <div style="font-weight: 600; color: #e9edef; margin-top: 4px;">Kipps WhatsApp Intake Webhook</div>
              <div style="font-size: 12px; color: #8696a0;">Receives incoming WhatsApp payload (Text, Tanglish Audio, or GPS Pin)</div>
            </div>
            <code style="background: #111b21; padding: 4px 8px; border-radius: 4px; font-size: 11px; color: #00a884;">POST /webhook/kipps/customer-intake</code>
          </div>

          <div class="pipeline-arrow">⬇️</div>

          <!-- Step 1 & 2: SAVE & ACTION -->
          <div class="pipeline-step step-save">
            <div>
              <span style="font-size: 11px; background: #00a884; color: #111b21; font-weight: 700; padding: 2px 6px; border-radius: 4px;">STEP 1: SAVE</span>
              <div style="font-weight: 600; color: #e9edef; margin-top: 4px;">Save Contact & Job Record to Kipps CMS</div>
              <div style="font-size: 12px; color: #8696a0;">Persists customer profile to Kipps API (<code>backend.kipps.ai</code>) + SQLite DB</div>
            </div>
            <span style="color: #00a884; font-size: 12px; font-weight: 600;">Kipps CMS Synced ✅</span>
          </div>

          <div class="pipeline-arrow">⬇️</div>

          <!-- Step 2: ACTION -->
          <div class="pipeline-step step-action">
            <div>
              <span style="font-size: 11px; background: #3b82f6; color: white; font-weight: 700; padding: 2px 6px; border-radius: 4px;">STEP 2: ACTION</span>
              <div style="font-weight: 600; color: #e9edef; margin-top: 4px;">Rank Technicians by GPS Haversine Proximity & Skills</div>
              <div style="font-size: 12px; color: #8696a0;">Matches required skill (Electrical, Bike/Car Repair) with closest on-duty technician</div>
            </div>
            <span style="color: #60a5fa; font-size: 12px; font-weight: 600;">Proximity Engine ✅</span>
          </div>

          <div class="pipeline-arrow">⬇️</div>

          <!-- Dispatch WhatsApp Offer -->
          <div class="pipeline-step">
            <div>
              <span style="font-size: 11px; background: #2a3942; color: #e9edef; padding: 2px 6px; border-radius: 4px;">Node 4 · Dispatch</span>
              <div style="font-weight: 600; color: #e9edef; margin-top: 4px;">Send WhatsApp Interactive Offer Card to Technician</div>
              <div style="font-size: 12px; color: #8696a0;">Sends job details, distance in km, customer address, and Accept/Decline buttons</div>
            </div>
            <code style="background: #111b21; padding: 4px 8px; border-radius: 4px; font-size: 11px; color: #60a5fa;">WhatsApp Dispatch Card</code>
          </div>

          <div class="pipeline-arrow">⬇️</div>

          <!-- Step 3: FOLLOW-UP -->
          <div class="pipeline-step step-followup">
            <div>
              <span style="font-size: 11px; background: #f59e0b; color: #111b21; font-weight: 700; padding: 2px 6px; border-radius: 4px;">STEP 3: FOLLOW-UP</span>
              <div style="font-weight: 600; color: #e9edef; margin-top: 4px;">10-Minute Response Timer & Auto-Escalation</div>
              <div style="font-size: 12px; color: #8696a0;">If technician doesn't accept within 10 min: fallback to next tech OR trigger OmniVoice Call</div>
            </div>
            <span style="color: #f59e0b; font-size: 12px; font-weight: 600;">Autonomous Follow-up ⏱️</span>
          </div>

          <div class="pipeline-arrow">⬇️</div>

          <!-- OmniVoice IVR & Escalation -->
          <div class="pipeline-step">
            <div>
              <span style="font-size: 11px; background: #ef4444; color: white; padding: 2px 6px; border-radius: 4px;">Node 6 & 7 · Fallback</span>
              <div style="font-weight: 600; color: #e9edef; margin-top: 4px;">Kipps OmniVoice IVR Call & Unified Inbox Escalation</div>
              <div style="font-size: 12px; color: #8696a0;">If unanswered, places outbound automated phone call & alerts human supervisor</div>
            </div>
            <code style="background: #111b21; padding: 4px 8px; border-radius: 4px; font-size: 11px; color: #ef4444;">OmniVoice IVR</code>
          </div>
        </div>

        <div style="display: flex; gap: 10px; margin-top: 10px;">
          <a href="/api/n8n/workflow" download="dispatchbot_n8n.json" style="flex: 1; text-align: center; background: #ff6d5a; color: white; padding: 10px; border-radius: 6px; font-weight: 600; text-decoration: none; font-size: 13px;">
            📥 Download dispatchbot_n8n.json Workflow
          </a>
          <button onclick="copyN8nJson()" id="copyBtn" style="background: #2a3942; color: #e9edef; border: none; padding: 10px 16px; border-radius: 6px; font-weight: 600; cursor: pointer; font-size: 13px;">
            📋 Copy JSON to Clipboard
          </button>
        </div>

      </div>
    </div>
  </div>

  <script>
    function openN8nModal() {
      document.getElementById('n8nModal').style.display = 'flex';
    }
    function closeN8nModal() {
      document.getElementById('n8nModal').style.display = 'none';
    }
    async function copyN8nJson() {
      const resp = await fetch('/api/n8n/workflow');
      const json = await resp.text();
      await navigator.clipboard.writeText(json);
      const btn = document.getElementById('copyBtn');
      btn.innerText = '✅ Copied!';
      setTimeout(() => btn.innerText = '📋 Copy JSON to Clipboard', 2500);
    }
  </script>

  <script>
    let activeJobId = null;
    let activeWorkerId = '+917200984597';
    let customerPhone = '+919994388773';

    function fillCustomer(text) {
      document.getElementById('custInput').value = text;
    }

    function fillWorker(text) {
      document.getElementById('workerInput').value = text;
    }

    // --- Customer Functions ---

    async function sendCustomerMsg() {
      const input = document.getElementById('custInput');
      const text = input.value.trim();
      if (!text) return;

      appendMsg('customerChat', text, 'outbound');
      input.value = '';

      try {
        const resp = await fetch('/api/customer/message', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            phone_number: customerPhone,
            message: text
          })
        });
        const data = await resp.json();
        
        if (data.reply) {
          appendMsg('customerChat', data.reply, 'inbound');
        }

        if (data.job_id) {
          activeJobId = data.job_id;
          refreshDashboard();
        }
      } catch (err) {
        appendMsg('customerChat', '❌ Error contacting dispatch server: ' + err, 'inbound');
      }
    }

    function sendCustomerAudio(transcript) {
      const voiceHtml = `
        <div class="voice-bubble">
          <div class="voice-play-btn">▶</div>
          <div class="voice-wave">
            <div class="voice-bar" style="height: 6px;"></div>
            <div class="voice-bar" style="height: 14px;"></div>
            <div class="voice-bar" style="height: 10px;"></div>
            <div class="voice-bar" style="height: 16px;"></div>
            <div class="voice-bar" style="height: 8px;"></div>
            <div class="voice-bar" style="height: 12px;"></div>
          </div>
          <span class="voice-duration">0:08</span>
        </div>
        <div style="font-size: 11px; color: #8696a0; margin-top: 4px;">🎙️ <i>"${transcript}"</i></div>
      `;
      appendMsg('customerChat', voiceHtml, 'outbound', true);

      fetch('/api/customer/message', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          phone_number: customerPhone,
          message: transcript,
          is_audio: true
        })
      }).then(r => r.json()).then(data => {
        if (data.reply) {
          appendMsg('customerChat', data.reply, 'inbound');
        }
        if (data.job_id) {
          activeJobId = data.job_id;
          refreshDashboard();
        }
      });
    }

    function sendCustomerLocation(lat, lng, areaName) {
      const locHtml = `
        <div class="loc-card">
          <div class="loc-radar"></div>
          <div>
            <b>📍 WhatsApp Location Pin Shared</b><br>
            <span style="color: #8696a0;">Area: ${areaName} (${lat}, ${lng})</span>
          </div>
        </div>
      `;
      appendMsg('customerChat', locHtml, 'outbound', true);

      fetch('/api/customer/message', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          phone_number: customerPhone,
          message: `Location pin at ${areaName}`,
          lat: lat,
          lng: lng
        })
      }).then(r => r.json()).then(data => {
        if (data.reply) {
          appendMsg('customerChat', data.reply, 'inbound');
        }
        refreshDashboard();
      });
    }

    function toggleCustomerRecord() {
      const btn = document.getElementById('custMicBtn');
      btn.classList.add('recording');
      setTimeout(() => {
        btn.classList.remove('recording');
        sendCustomerAudio('Anna, enoda car battery dead aaiduchu Guindy kitta, urgent ah technician anupunga');
      }, 1200);
    }

    // --- Technician Functions ---

    async function sendWorkerMsg() {
      const input = document.getElementById('workerInput');
      const text = input.value.trim();
      if (!text) return;

      appendMsg('workerChat', text, 'outbound');
      input.value = '';

      try {
        const resp = await fetch('/api/technician/message', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            phone_number: activeWorkerId,
            message: text
          })
        });
        const data = await resp.json();
        
        if (data.reply) {
          appendMsg('workerChat', data.reply, 'inbound');
        }

        if (data.worker) {
          document.getElementById('workerNameHeader').innerText = `${data.worker.name} (${data.worker.phone_number})`;
          document.getElementById('workerSubHeader').innerText = `${data.worker.name} · ${data.worker.shift_status === 'ON_DUTY' ? '🟢 ON DUTY' : '🔴 OFF DUTY'} at ${data.worker.current_area}`;
        }
        refreshDashboard();
      } catch (err) {
        appendMsg('workerChat', '❌ Error: ' + err, 'inbound');
      }
    }

    function sendWorkerAudio(transcript) {
      const voiceHtml = `
        <div class="voice-bubble">
          <div class="voice-play-btn">▶</div>
          <div class="voice-wave">
            <div class="voice-bar" style="height: 6px;"></div>
            <div class="voice-bar" style="height: 14px;"></div>
            <div class="voice-bar" style="height: 10px;"></div>
            <div class="voice-bar" style="height: 16px;"></div>
          </div>
          <span class="voice-duration">0:06</span>
        </div>
        <div style="font-size: 11px; color: #8696a0; margin-top: 4px;">🎙️ <i>"${transcript}"</i></div>
      `;
      appendMsg('workerChat', voiceHtml, 'outbound', true);

      fetch('/api/technician/message', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          phone_number: activeWorkerId,
          message: transcript,
          is_audio: true
        })
      }).then(r => r.json()).then(data => {
        if (data.reply) {
          appendMsg('workerChat', data.reply, 'inbound');
        }
        if (data.worker) {
          document.getElementById('workerNameHeader').innerText = `${data.worker.name} (${data.worker.phone_number})`;
          document.getElementById('workerSubHeader').innerText = `${data.worker.name} · 🟢 ON DUTY at ${data.worker.current_area}`;
        }
        refreshDashboard();
      });
    }

    function sendWorkerLiveLocation(lat, lng, areaName) {
      const locHtml = `
        <div class="loc-card" style="border-color: #00a884;">
          <div class="loc-radar" style="background: #00a884;"></div>
          <div>
            <b>📍 WhatsApp Live Location Shared (Active)</b><br>
            <span style="color: #8696a0;">Tracking at: ${areaName} (${lat}, ${lng})</span>
          </div>
        </div>
      `;
      appendMsg('workerChat', locHtml, 'outbound', true);

      fetch('/api/technician/message', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          phone_number: activeWorkerId,
          message: `Live Location at ${areaName}`,
          lat: lat,
          lng: lng,
          is_live_location: true
        })
      }).then(r => r.json()).then(data => {
        if (data.reply) {
          appendMsg('workerChat', data.reply, 'inbound');
        }
        if (data.worker) {
          document.getElementById('workerSubHeader').innerText = `${data.worker.name} · 🟢 ON DUTY at ${data.worker.current_area}`;
        }
        refreshDashboard();
      });
    }

    function toggleWorkerRecord() {
      const btn = document.getElementById('workerMicBtn');
      btn.classList.add('recording');
      setTimeout(() => {
        btn.classList.remove('recording');
        sendWorkerAudio('I am available for today work, starting shift at Velachery');
      }, 1200);
    }

    async function respondJob(jobId, workerId, action) {
      const card = document.getElementById(`offerCard_${jobId}`);
      if (card) {
        card.innerHTML = `<div style="color: #8696a0; font-size: 11px;">Offer ${action === 'ACCEPT' ? '✅ ACCEPTED' : '❌ DECLINED'}</div>`;
      }
      appendMsg('workerChat', action === 'ACCEPT' ? '1' : '2', 'outbound');

      try {
        const resp = await fetch('/webhook/kipps/worker-response', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            job_id: jobId,
            worker_id: workerId,
            action: action
          })
        });
        const res = await resp.json();
        
        if (action === 'ACCEPT') {
          appendMsg('workerChat', `🎉 Job ${jobId} Assigned! Customer waiting. Reply 'EN ROUTE' or click below when you start traveling.`, 'inbound');
          appendMsg('workerChat', `
            <button class="btn btn-status" onclick="updateJobStatus('${jobId}', 'EN_ROUTE')">🚗 I AM EN ROUTE</button>
            <button class="btn btn-status" style="background: #10b981; margin-top: 4px;" onclick="updateJobStatus('${jobId}', 'DONE')">✅ REPAIR COMPLETED (DONE)</button>
          `, 'inbound', true);
          
          appendMsg('customerChat', `🛵 Good news! Technician has accepted your repair request and is preparing to head to your doorstep.`, 'inbound');
        } else {
          appendMsg('workerChat', `Job declined. Dispatched to next available technician.`, 'inbound');
        }
        refreshDashboard();
      } catch (e) {
        appendMsg('workerChat', '❌ Error: ' + e, 'inbound');
      }
    }

    async function updateJobStatus(jobId, status) {
      appendMsg('workerChat', status, 'outbound');
      try {
        const resp = await fetch('/webhook/kipps/job-status-update', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            job_id: jobId,
            status: status
          })
        });
        const res = await resp.json();
        if (status === 'EN_ROUTE') {
          appendMsg('workerChat', `🚗 Status updated to EN ROUTE. Customer has been alerted!`, 'inbound');
          appendMsg('customerChat', `📍 Your technician is currently EN ROUTE to your location. Estimated arrival: 10-15 mins.`, 'inbound');
        } else if (status === 'DONE') {
          appendMsg('workerChat', `✅ Job marked DONE. Thank you for your service! Automated verification sent to customer.`, 'inbound');
          appendMsg('customerChat', `
            🔧 <b>The technician has marked your repair complete!</b><br>
            Is the problem completely resolved? Please reply with your feedback.
            <div style="display: flex; gap: 6px; margin-top: 8px;">
              <button class="btn btn-accept" onclick="submitVerification('Everything is working perfectly, thanks!')">👍 Working Great</button>
              <button class="btn btn-decline" onclick="submitVerification('No, the issue is still not fixed!')">👎 Still Having Issue</button>
            </div>
          `, 'inbound', true);
        }
        refreshDashboard();
      } catch (e) {
        appendMsg('workerChat', '❌ Error: ' + e, 'inbound');
      }
    }

    async function submitVerification(feedbackText) {
      appendMsg('customerChat', feedbackText, 'outbound');
      try {
        const resp = await fetch('/webhook/kipps/verification-feedback', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            job_id: activeJobId,
            customer_reply: feedbackText
          })
        });
        const res = await resp.json();
        if (res.status === 'VERIFIED_AND_CLOSED') {
          appendMsg('customerChat', `🙏 Thank you! Your feedback has been verified and ticket closed. Have a wonderful day!`, 'inbound');
        } else {
          appendMsg('customerChat', `⚠️ We are sorry! Your ticket has been reopened and escalated directly to our Lead Supervisor on Kipps Unified Inbox. We will call you immediately.`, 'inbound');
        }
        refreshDashboard();
      } catch (e) {
        appendMsg('customerChat', '❌ Error: ' + e, 'inbound');
      }
    }

    async function refreshDashboard() {
      try {
        // Fetch jobs
        const jResp = await fetch('/api/jobs');
        const jobs = await jResp.json();
        
        const tbody = document.getElementById('jobsTableBody');
        if (jobs.length === 0) {
          tbody.innerHTML = '<tr><td colspan="8" style="text-align: center; color: #8696a0;">No dispatches yet. Send a customer message on the left to start!</td></tr>';
        } else {
          tbody.innerHTML = jobs.map(j => `
            <tr>
              <td><b>${j.job_id}</b></td>
              <td>${j.customer_phone}<br><small style="color: #8696a0;">${j.customer_name || ''}</small></td>
              <td>${j.location_area || '—'}</td>
              <td>${j.category}</td>
              <td><span style="color: #00a884; font-weight: 600;">${j.assigned_worker_distance_km !== null && j.assigned_worker_distance_km !== undefined ? j.assigned_worker_distance_km + ' km' : '—'}</span></td>
              <td><span class="stage-pill stage-${j.stage}">${j.stage}</span></td>
              <td>${j.assigned_worker_id || '—'}</td>
              <td><small>${j.customer_feedback || '—'}</small></td>
            </tr>
          `).reverse().join('');
        }

        // Fetch roster
        const rResp = await fetch('/api/roster');
        const roster = await rResp.json();
        const rDiv = document.getElementById('rosterList');
        rDiv.innerHTML = roster.slice(0, 5).map(w => `
          <div class="roster-item">
            <div>
              <b>${w.name}</b> <small style="color: #8696a0;">(${w.skills.join(', ')})</small><br>
              <span style="color: #00a884;">📍 ${w.current_area || 'Unassigned'}</span>
            </div>
            <span class="stage-pill ${w.shift_status === 'ON_DUTY' ? 'stage-ASSIGNED' : 'stage-REOPENED'}">${w.shift_status}</span>
          </div>
        `).join('');

        // If active job is offered to Murugan/current worker, render offer card in worker chat
        jobs.forEach(j => {
          if (j.stage === 'OFFERED' && !document.getElementById(`offerCard_${j.job_id}`)) {
            renderWorkerOfferCard(j);
          }
        });

      } catch (e) {
        console.error(e);
      }
    }

    function renderWorkerOfferCard(job) {
      const cardHtml = `
        <div class="card-offer" id="offerCard_${job.job_id}">
          <div class="dist-tag">📍 Nearest Qualified Match</div>
          <div class="card-title">🚨 NEW JOB OFFER · ${job.category}</div>
          <div class="card-detail">
            <b>Customer:</b> ${job.customer_name || 'Valued Customer'}<br>
            <b>Location:</b> ${job.location_area}<br>
            <b>Issue:</b> ${job.issue}<br>
            <b>Urgency:</b> ${job.urgency}<br>
            <b>Auto-Timeout:</b> 10 mins (Voice nudge fallback)
          </div>
          <div class="btn-row">
            <button class="btn btn-accept" onclick="respondJob('${job.job_id}', 'tech_001', 'ACCEPT')">✅ Accept (Reply 1)</button>
            <button class="btn btn-decline" onclick="respondJob('${job.job_id}', 'tech_001', 'DECLINE')">❌ Decline (Reply 2)</button>
          </div>
        </div>
      `;
      appendMsg('workerChat', cardHtml, 'inbound', true);
    }

    function appendMsg(containerId, content, type, isHtml = false) {
      const container = document.getElementById(containerId);
      const div = document.createElement('div');
      div.className = `msg ${type}`;
      if (isHtml) {
        div.innerHTML = content;
      } else {
        div.innerText = content;
      }
      div.innerHTML += `<span class="time">${new Date().toLocaleTimeString([], {hour: '2-digit', minute:'2-digit'})}</span>`;
      container.appendChild(div);
      container.scrollTop = container.scrollHeight;
    }

    // Auto-refresh dashboard every 4 seconds
    setInterval(refreshDashboard, 4000);
    refreshDashboard();
  </script>
</body>
</html>
"""
