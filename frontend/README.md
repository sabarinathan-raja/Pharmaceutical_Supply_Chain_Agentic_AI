# PharmaFlow Streamlit Frontend

A fresh Streamlit user interface for the existing Pharmaceutical Supply Chain FastAPI backend. This frontend is separate from the React application and does not connect directly to PostgreSQL.

## Included screens

- Dashboard: API health, readiness, retry-worker metrics, DLQ and quarantine counts
- Product Management: product lookup, product registration, batch registration and serial registration (subject to backend role permissions)
- EPCIS Event Ingestion: guided form; the app constructs the EPCIS request internally
- Dead Letter Queue: readable event table and replay for eligible records
- Quarantine & Correction: review quarantined events, submit a corrected event and run authorized correction replay
- Correction Audit Trail: human-readable audit timeline
- Retry Worker Monitoring: worker metrics and an explicitly triggered retry operation
- Inbox & Idempotency: recent ingestion outcomes returned during this frontend session

## Backend contract note

The supplied backend has an internal `get_inbox_event(idempotency_key)` helper used by duplicate-event handling, but no dedicated authenticated GET API route for looking up an inbox record by idempotency key. The frontend does not bypass FastAPI or query PostgreSQL directly. The Inbox page therefore displays ingestion outcomes returned by the API and clearly identifies that limitation.

The backend's product master API exposes product lookup by GTIN and create endpoints, but no product-list endpoint. The UI uses the supported lookup and create operations; it does not invent a list endpoint.

## Windows PowerShell setup

Keep your existing backend and database running. Do not reset or recreate the database.

Open a **new PowerShell terminal** in the project root and run:

```powershell
# Activate the existing virtual environment
.\.venv\Scripts\Activate.ps1

# Install Streamlit UI dependencies
python -m pip install -r .\streamlit_frontend\requirements.txt

# Start the UI
$env:PHARMA_API_BASE_URL = "http://127.0.0.1:8000"
python -m streamlit run .\streamlit_frontend\app.py
```

Then open `http://localhost:8501`.

If you extract this ZIP outside the project root, adjust the path to `requirements.txt` and `app.py` accordingly. The API URL can also be configured in the sign-in screen.

## Authentication

Sign in with the same account used for FastAPI. Login uses `POST /api/v1/auth/login` with email/password JSON, then loads `GET /api/v1/auth/me`. All protected requests use the returned bearer token. Backend role permissions continue to apply.

## Safety and scope

- No backend source files are modified by this frontend package.
- No database schema or records are changed by installation.
- No database credentials are copied into the frontend.
- Raw EPCIS JSON is not shown as the primary UI. Guided forms build requests internally.
- Correction replay is a state-changing action and is only triggered when the user presses the replay button.
