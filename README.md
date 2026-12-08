# 🛡️ SmartClaim AI – Separated Full-Stack Architecture

SmartClaim AI is cleanly separated into an independent **`backend/` (FastAPI + SQLite + AI)** and **`frontend/` (Static HTML/CSS/JS ready for Vercel)**.

> **Note:** Illustrative AI + rule-engine triage assistant, not an automated claim payout system.

## Folder Structure

```text
SmartClaimAI/
├── backend/                  # FastAPI REST API + SQLite + AI + Rules (Deploy to Render/Railway)
│   ├── server.py
│   ├── db.py
│   ├── rules.py
│   ├── ai_engine.py
│   ├── policies.json
│   ├── sample_claims_batch.csv
│   └── requirements.txt
├── frontend/                 # Static Web App (Deploy directly to Vercel)
│   ├── index.html
│   ├── styles.css
│   ├── app.js
│   ├── config.js
│   └── vercel.json
├── sample_files/             # Ready-to-upload sample PDFs, TXT, and damage JPG photos
├── run.py                    # Starts both backend (:8000) & frontend (:3000) + opens browser
└── README.md
```

---

## Run Locally (1 Command)

```powershell
cd C:\Users\Admin\.gemini\antigravity\scratch\SmartClaimAI
.\.venv\Scripts\python.exe run.py
```

This starts:
- **Frontend:** http://127.0.0.1:3000 (opens automatically)
- **Backend API:** http://127.0.0.1:8010
- **Swagger Docs:** http://127.0.0.1:8010/docs

### Or Run in Two Separate Terminals
- **Terminal 1 (Backend):**
  ```powershell
  cd C:\Users\Admin\.gemini\antigravity\scratch\SmartClaimAI\backend
  ..\.venv\Scripts\python.exe -m uvicorn server:app --reload --port 8010
  ```
- **Terminal 2 (Frontend):**
  ```powershell
  cd C:\Users\Admin\.gemini\antigravity\scratch\SmartClaimAI\frontend
  python -m http.server 3000
  ```

---

## Deploy to Vercel + Render / Railway

1. **Deploy `backend/`** (e.g., on Render or Railway):
   - Root Directory: `backend`
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `uvicorn server:app --host 0.0.0.0 --port $PORT`
   - Optional Env Var: `GEMINI_API_KEY` (if omitted, Built-in Offline NLP runs automatically in the cloud).
2. **Deploy `frontend/` on Vercel**:
   - Root Directory: `frontend` (Framework Preset: `Other`)
   - Update `API_BASE` in `frontend/config.js` to your deployed backend URL (or paste it into **Backend API URL** on the login screen).

### Demo Logins
- **Customer:** `aarav` / `demo123` (or `rohan` / `demo123`, `priya` / `demo123`)
- **Adjuster / Admin:** `adjuster` / `admin123`
