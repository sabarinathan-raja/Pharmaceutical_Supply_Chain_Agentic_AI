from __future__ import annotations

import os
import re
import uuid
from datetime import date, datetime, timezone

import pandas as pd
import streamlit as st

from api_client import APIError, PharmaAPI


st.set_page_config(
    page_title="Pharma Intelligence | Supply Chain Operations",
    page_icon="💊",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@500;600;700;800&display=swap');
:root { --ink:#172b4d; --muted:#64748b; --brand:#176b5b; --brand2:#0f5146; --line:#e6edf0; }
html, body, [class*="css"] { font-family:'DM Sans',sans-serif; }
.stApp { background: #f5f8f8; }
[data-testid="stHeader"] { background:rgba(245,248,248,.92); }
.block-container { padding-top:1.5rem; padding-bottom:2.5rem; max-width:1500px; }
h1,h2,h3 { font-family:'Manrope',sans-serif; color:var(--ink); letter-spacing:-.025em; }
[data-testid="stSidebar"] { background:#102f32; }
[data-testid="stSidebar"] * { color:#eef7f5 !important; }
[data-testid="stSidebar"] [data-testid="stRadio"] label { padding: .35rem .25rem; }
[data-testid="stSidebar"] [data-testid="stRadio"] label:hover { color:#b7eadc !important; }
div[data-testid="stMetric"] { background:#fff; border:1px solid var(--line); border-radius:14px; padding:16px 18px; box-shadow:0 2px 10px rgba(16,47,50,.035); }
div[data-testid="stMetricLabel"] { color:#64748b; }
div[data-testid="stMetricValue"] { color:#172b4d; font-family:'Manrope',sans-serif; }
.stButton>button, .stFormSubmitButton>button { border-radius:9px; border:1px solid #176b5b; background:#176b5b; color:#fff; font-weight:600; min-height:2.55rem; }
.stButton>button:hover, .stFormSubmitButton>button:hover { background:#0f5146; border-color:#0f5146; color:#fff; }
.stTextInput input, .stTextArea textarea, .stDateInput input, .stSelectbox div[data-baseweb="select"] { border-radius:9px; }
/* High-contrast controls: keep entered and selected values readable. */
.stTextInput input, .stTextArea textarea, .stDateInput input { background:#ffffff !important; color:#142b45 !important; border:1px solid #cbd5e1 !important; caret-color:#0f766e !important; }
.stTextInput input::placeholder, .stTextArea textarea::placeholder { color:#64748b !important; opacity:1 !important; }
[data-baseweb="select"] > div { background:#ffffff !important; color:#142b45 !important; border-color:#cbd5e1 !important; }
[data-baseweb="select"] *, [data-baseweb="popover"] * { color:#142b45 !important; }
.stTextInput input:focus, .stTextArea textarea:focus, .stDateInput input:focus { border-color:#0f766e !important; box-shadow:0 0 0 1px #0f766e !important; }
.login-hero { padding:2.1rem 1.2rem 2rem .25rem; }
.login-kicker { color:#0f766e; font-size:.72rem; font-weight:800; letter-spacing:.16em; text-transform:uppercase; margin-bottom:.9rem; }
.login-hero h1 { color:#102a43; font-family:'Manrope',sans-serif; font-size:2.55rem; line-height:1.12; letter-spacing:-.045em; margin:0 0 1rem 0; }
.login-lead { color:#526579; font-size:1.02rem; line-height:1.75; max-width:34rem; }
.login-feature { color:#29445c; font-size:.9rem; padding:.42rem 0; }
.login-feature span { color:#0f766e; font-weight:800; margin-right:.55rem; }
.login-card-title { color:#102a43; font-family:'Manrope',sans-serif; font-size:1.35rem; font-weight:800; margin-bottom:.2rem; }
.login-card-copy { color:#64748b; font-size:.9rem; margin-bottom:1rem; }
.login-footnote { color:#64748b; font-size:.78rem; text-align:center; margin-top:.8rem; }
@media (max-width: 900px) { .login-hero { padding:0 0 1rem 0; } .login-hero h1 { font-size:2rem; } }
div[data-testid="stExpander"] { background:#fff; border:1px solid var(--line); border-radius:12px; }
div[data-testid="stDataFrame"] { border:1px solid var(--line); border-radius:12px; overflow:hidden; }
.pharma-eyebrow { color:#176b5b; font-size:.75rem; font-weight:700; letter-spacing:.13em; text-transform:uppercase; }
.pharma-subtitle { color:#64748b; margin-top:-.45rem; }
.pharma-card { background:#fff; border:1px solid #e6edf0; border-radius:14px; padding:18px 20px; }
.pharma-pill { display:inline-block; padding:4px 9px; border-radius:99px; background:#e8f4ef; color:#176b5b; font-size:12px; font-weight:700; }
hr { border-color:#e6edf0; }
</style>
""", unsafe_allow_html=True)


def init_state():
    defaults = {
        "api_base": os.getenv("PHARMA_API_BASE_URL", "http://127.0.0.1:8000"),
        "access_token": None,
        "user": None,
        "recent_ingestions": [],
        "last_correction_id": None,
        "last_dlq_id": None,
        "inbox_lookup_result": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


init_state()


def api() -> PharmaAPI:
    return PharmaAPI(st.session_state.api_base, st.session_state.access_token)


def show_error(exc: Exception):
    if isinstance(exc, APIError):
        if exc.status_code == 401:
            st.error("Your session has expired or the credentials are not authorized. Please sign in again.")
        elif exc.status_code == 403:
            st.error("Your account role does not have permission for this action.")
        else:
            st.error(f"Request failed{f' ({exc.status_code})' if exc.status_code else ''}: {exc}")
    else:
        st.error(f"Something went wrong: {exc}")


def page_header(eyebrow: str, title: str, subtitle: str):
    st.markdown(f'<div class="pharma-eyebrow">{eyebrow}</div>', unsafe_allow_html=True)
    st.title(title)
    st.markdown(f'<div class="pharma-subtitle">{subtitle}</div>', unsafe_allow_html=True)
    st.write("")


def status_badge(value):
    value = str(value or "UNKNOWN").upper()
    if any(x in value for x in ["HEALTHY", "SUCCESS", "COMPLETED", "ACCEPTED", "CORRECTED_REPLAYED", "VALID", "READY"]):
        st.success(value.replace("_", " "))
    elif any(x in value for x in ["FAILED", "ERROR", "QUARANTINED", "DEGRADED", "UNAVAILABLE"]):
        st.error(value.replace("_", " "))
    elif any(x in value for x in ["PENDING", "RETRY", "PROCESSING", "RECEIVED"]):
        st.warning(value.replace("_", " "))
    else:
        st.info(value.replace("_", " "))


def human_table(records, columns=None):
    if not records:
        st.info("No records found.")
        return
    frame = pd.DataFrame(records)
    if columns:
        keep = [c for c in columns if c in frame.columns]
        frame = frame[keep]
    # Hide raw/internal fields from the business-facing table.
    frame = frame.drop(columns=[c for c in frame.columns if c in {"raw_payload", "source_metadata", "payload_hash"}], errors="ignore")
    st.dataframe(frame, use_container_width=True, hide_index=True)


def login_view():
    # Minimal authentication screen: sign in first, create account below.
    st.markdown(
        """
        <style>
        [data-testid="stSidebar"] {display:none;}
        [data-testid="stHeader"] {background:transparent;}
        .block-container {max-width:560px;padding-top:8vh;}
        </style>
        """,
        unsafe_allow_html=True,
    )
    if "show_create_account" not in st.session_state:
        st.session_state.show_create_account = False

    with st.container(border=True):
        if not st.session_state.show_create_account:
            st.subheader("Sign in")
            with st.form("login_form"):
                email = st.text_input("Email", placeholder="Enter your email")
                password = st.text_input("Password", type="password", placeholder="Enter your password")
                submitted = st.form_submit_button("Sign in", use_container_width=True)
            if submitted:
                if not email or not password:
                    st.warning("Enter your email and password.")
                else:
                    try:
                        result = PharmaAPI(st.session_state.api_base).login(email.strip(), password)
                        st.session_state.access_token = result["access_token"]
                        st.session_state.user = api().me()
                        st.rerun()
                    except Exception as exc:
                        st.session_state.access_token = None
                        st.session_state.user = None
                        show_error(exc)

            st.markdown("<div style='text-align:center;margin-top:12px'>Don't have an account?</div>", unsafe_allow_html=True)
            if st.button("Create account", use_container_width=True):
                st.session_state.show_create_account = True
                st.rerun()
        else:
            st.subheader("Create account")
            with st.form("create_account_form"):
                full_name = st.text_input("Full name", placeholder="Enter your full name")
                email = st.text_input("Email", placeholder="Enter your work email")
                password = st.text_input("Password", type="password", placeholder="Create a password")
                confirm_password = st.text_input("Confirm password", type="password", placeholder="Re-enter your password")
                create_submitted = st.form_submit_button("Create account", use_container_width=True)
            if create_submitted:
                if not all([full_name.strip(), email.strip(), password, confirm_password]):
                    st.warning("Complete all fields.")
                elif password != confirm_password:
                    st.warning("Passwords do not match.")
                elif (
                    len(password) < 12
                    or not re.search(r"[A-Z]", password)
                    or not re.search(r"[a-z]", password)
                    or not re.search(r"\\d", password)
                    or not re.search(r"[^A-Za-z0-9]", password)
                ):
                    st.warning("Use at least 12 characters with uppercase, lowercase, a number, and a special character.")
                else:
                    try:
                        PharmaAPI(st.session_state.api_base).register(
                            full_name.strip(), email.strip(), password
                        )
                        st.success("Account created. You can now sign in.")
                        st.session_state.show_create_account = False
                        st.rerun()
                    except Exception as exc:
                        show_error(exc)
            if st.button("Back to sign in", use_container_width=True):
                st.session_state.show_create_account = False
                st.rerun()


def dashboard_page():
    user = st.session_state.get("user") or {}
    raw_role = user.get("role", "")
    role = str(getattr(raw_role, "value", raw_role)).strip().upper()
    if role.endswith(".OPERATOR"):
        role = "OPERATOR"
    if role == "OPERATOR":
        page_header("Overview", "Dashboard", "Basic platform availability.")
        try:
            health = api().health()
            st.metric("API status", "Healthy" if health else "Unavailable")
            if health:
                st.success("API connection is available.")
            else:
                st.warning("API is currently unavailable.")
        except Exception:
            st.metric("API status", "Unavailable")
            st.warning("The backend health endpoint is not reachable.")
        if st.button("Refresh dashboard", type="primary"):
            st.rerun()
        return

    page_header("Operations overview", "Supply Chain Control Center", "A live operational view of API availability, EPCIS reliability and exception handling.")
    try:
        health = api().health()
    except Exception:
        health = None
        st.warning("FastAPI health endpoint is not reachable. Confirm that the backend is running.")
    try:
        readiness = api().readiness()
    except Exception:
        readiness = None
    try:
        worker = api().retry_health()
    except Exception as exc:
        worker = None
        if isinstance(exc, APIError) and exc.status_code == 403:
            st.info("Retry-worker metrics are restricted for this user role.")
    try:
        dlq_result = api().dlq()
        dlq_events = dlq_result.get("events", [])
    except Exception:
        dlq_events = []
    try:
        quarantine_result = api().quarantine()
        quarantined = quarantine_result.get("events", [])
    except Exception:
        quarantined = []

    worker_metrics = (worker or {}).get("metrics", {})
    total_events = worker_metrics.get("total_events", "—")
    completed = worker_metrics.get("completed", "—")
    retry_pending = worker_metrics.get("retry_pending", "—")

    cols = st.columns(4)
    cols[0].metric("API status", "Healthy" if health else "Unavailable")
    cols[1].metric("Events processed", completed)
    cols[2].metric("DLQ records", len(dlq_events))
    cols[3].metric("Quarantined", len(quarantined))

    st.write("")
    left, right = st.columns([1.25, 1])
    with left:
        st.subheader("Platform services")
        with st.container(border=True):
            a, b = st.columns(2)
            with a:
                st.markdown("**FastAPI service**")
                status_badge("HEALTHY" if health else "UNAVAILABLE")
                if health:
                    st.caption(f"{health.get('service', 'Pharmaceutical Supply Chain API')}")
            with b:
                st.markdown("**Application readiness**")
                status_badge((readiness or {}).get("status", "UNKNOWN"))
                if readiness and isinstance(readiness.get("redis"), dict):
                    st.caption(f"Redis: {readiness['redis'].get('status', 'unknown')}")
        with st.container(border=True):
            st.markdown("**EPCIS retry worker**")
            status_badge((worker or {}).get("status", "NOT AVAILABLE"))
            w = (worker or {}).get("worker", {})
            st.caption(f"Background worker: {w.get('background_status', 'unknown')} · Interval: {w.get('interval_seconds', '—')} sec · Batch size: {w.get('batch_size', '—')}")
    with right:
        st.subheader("Event processing snapshot")
        with st.container(border=True):
            st.metric("Total tracked events", total_events)
            st.metric("Waiting for retry", retry_pending)
            st.metric("Dead-letter events", len(dlq_events))
            st.metric("Quarantined for review", len(quarantined))
    st.write("")
    st.subheader("Latest DLQ activity")
    human_table(dlq_events[:8], ["event_id", "partner_id", "failure_reason", "retry_count", "status", "created_at", "replayed_at"])
    st.caption("Dashboard values are loaded from the authenticated FastAPI endpoints. Use Refresh to fetch the latest values.")
    if st.button("Refresh dashboard", type="primary"):
        st.rerun()


def epcis_page():
    page_header("Event operations", "EPCIS Event Ingestion", "Submit a single EPCIS event using guided fields. The application builds the API request internally.")
    with st.form("epcis_ingest_form"):
        c1, c2, c3 = st.columns(3)
        partner = c1.text_input("Partner ID", value="TEST-PARTNER-001")
        version = c2.selectbox("EPCIS version", ["2.0", "1.2"], index=0)
        correlation = c3.text_input("Correlation reference", value=f"ui-{uuid.uuid4().hex[:10]}")
        c1, c2 = st.columns(2)
        event_id = c1.text_input("Event ID", value=f"urn:uuid:{uuid.uuid4()}")
        event_time = c2.text_input("Event time (UTC)", value=datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"))
        c1, c2, c3 = st.columns(3)
        event_type = c1.selectbox("Event type", ["ObjectEvent", "AggregationEvent", "TransactionEvent", "TransformationEvent"])
        action = c2.selectbox("Action", ["OBSERVE", "ADD", "DELETE"])
        timezone_offset = c3.text_input("Timezone offset", value="+00:00")
        c1, c2 = st.columns(2)
        biz_step = c1.text_input("Business step", value="shipping", help="For example: shipping, receiving, commissioning")
        disposition = c2.text_input("Disposition", value="in_transit")
        epcs = st.text_area("EPC identifiers", value="urn:epc:id:sgtin:0614141.107346.2026001", help="Enter one EPC per line or separate with commas.")
        submitted = st.form_submit_button("Submit EPCIS event", use_container_width=True)
    if submitted:
        epc_list = [x.strip() for x in epcs.replace(",", "\n").splitlines() if x.strip()]
        if not all([partner.strip(), event_id.strip(), event_time.strip(), biz_step.strip(), disposition.strip(), epc_list]):
            st.warning("Complete all required event fields.")
        else:
            payload = {
                "eventID": event_id.strip(),
                "type": event_type,
                "eventTime": event_time.strip(),
                "eventTimeZoneOffset": timezone_offset.strip(),
                "action": action,
                "bizStep": biz_step.strip(),
                "disposition": disposition.strip(),
                "epcList": epc_list,
            }
            try:
                result = api().ingest_epcis(payload, partner.strip(), version, correlation.strip())
                processing = result.get("processing", {})
                ingestion = result.get("ingestion", {})
                status_value = processing.get("status") or result.get("status")
                st.success(f"Event submitted. Processing outcome: {str(status_value).replace('_', ' ')}")
                st.write("**Event reference:**", event_id)
                st.write("**Idempotency reference:**", ingestion.get("idempotency_key", "Not returned"))
                st.write("**Retry count:**", processing.get("retry_count", 0))
                st.session_state.recent_ingestions.insert(0, {
                    "event_id": event_id,
                    "partner_id": partner,
                    "status": status_value,
                    "idempotency_key": ingestion.get("idempotency_key") or processing.get("idempotency_key"),
                    "submitted_at": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S"),
                })
                st.session_state.recent_ingestions = st.session_state.recent_ingestions[:20]
            except Exception as exc:
                show_error(exc)


def dlq_page():
    page_header("Exception management", "Dead Letter Queue", "Review failed event deliveries and replay eligible events. Quarantined records must use the correction workflow.")
    try:
        result = api().dlq()
        events = result.get("events", [])
    except Exception as exc:
        show_error(exc)
        return
    st.metric("Total DLQ records", len(events))
    human_table(events, ["event_id", "partner_id", "event_version", "failure_reason", "retry_count", "status", "created_at", "replayed_at"])
    if events:
        st.divider()
        st.subheader("Replay an eligible event")
        replayable = [e for e in events if e.get("status") in {"PENDING_REPLAY", "RETRY_PENDING"}]
        if not replayable:
            st.info("There are no currently replayable DLQ records. Quarantined events must be corrected and replayed from Quarantine & Correction.")
        else:
            labels = {f"{e.get('event_id')} · {e.get('status')} · {e.get('dlq_id', '')[:10]}": e.get("dlq_id") for e in replayable}
            choice = st.selectbox("Choose event", list(labels))
            if st.button("Replay selected event", type="primary"):
                try:
                    outcome = api().replay_dlq(labels[choice])
                    st.success(f"Replay outcome: {outcome.get('status', 'submitted')}")
                    st.rerun()
                except Exception as exc:
                    show_error(exc)


def quarantine_page():
    page_header("Quality review", "Quarantine & Correction", "Inspect quarantined EPCIS records, submit a corrected event and run the authorized correction replay.")
    try:
        result = api().quarantine()
        events = result.get("events", [])
    except Exception as exc:
        show_error(exc)
        return
    st.metric("Events requiring review", len(events))
    human_table(events, ["event_id", "partner_id", "event_version", "failure_reason", "retry_count", "status", "created_at"])
    if not events:
        return
    st.divider()
    options = {f"{e.get('event_id')} · {e.get('partner_id')} · {e.get('dlq_id', '')[:10]}": e.get("dlq_id") for e in events}
    selected = st.selectbox("Select quarantined event", list(options))
    dlq_id = options[selected]
    try:
        detail_result = api().quarantine_detail(dlq_id)
        detail = detail_result.get("event", {})
    except Exception as exc:
        show_error(exc)
        return
    with st.expander("Event review details", expanded=True):
        a, b, c = st.columns(3)
        a.write("**Partner**")
        a.write(detail.get("partner_id", "—"))
        b.write("**Event version**")
        b.write(detail.get("event_version", "—"))
        c.write("**Current status**")
        status_badge(detail.get("status", "QUARANTINED"))
        st.write("**Failure reason**")
        st.write(detail.get("failure_reason", "Not provided"))
        st.write("**Source reference**")
        st.caption((detail.get("source_metadata") or {}).get("correlation_id", "No correlation reference"))
    st.subheader("Submit corrected event")
    st.caption("The original raw event remains preserved by the backend. Enter the corrected business fields below; no raw JSON editing is required.")
    with st.form("correction_form"):
        event_id = st.text_input("Event ID", value=detail.get("event_id", ""), disabled=True)
        c1, c2 = st.columns(2)
        event_time = c1.text_input("Event time (UTC)", placeholder="Enter the verified event timestamp")
        timezone_offset = c2.text_input("Timezone offset", value="+00:00")
        c1, c2, c3 = st.columns(3)
        event_type = c1.selectbox("Event type", ["ObjectEvent", "AggregationEvent", "TransactionEvent", "TransformationEvent"])
        action = c2.selectbox("Action", ["OBSERVE", "ADD", "DELETE"])
        biz_step = c3.text_input("Corrected business step", placeholder="Enter the verified business step")
        disposition = st.text_input("Disposition", placeholder="Enter the verified disposition")
        epc_text = st.text_area("EPC identifiers", placeholder="Enter the verified EPC identifier(s), one per line.", help="One EPC per line or comma-separated.")
        reason = st.text_area("Correction reason", placeholder="Explain what was corrected and why (minimum 5 characters).")
        submitted = st.form_submit_button("Save correction", type="primary", use_container_width=True)
    if submitted:
        epc_list = [x.strip() for x in epc_text.replace(",", "\n").splitlines() if x.strip()]
        if not all([event_time.strip(), biz_step.strip(), disposition.strip(), reason.strip(), epc_list]):
            st.warning("Complete all correction fields.")
        else:
            corrected = {
                "eventID": event_id,
                "type": event_type,
                "eventTime": event_time.strip(),
                "eventTimeZoneOffset": timezone_offset.strip(),
                "action": action,
                "bizStep": biz_step.strip(),
                "disposition": disposition.strip(),
                "epcList": epc_list,
            }
            try:
                submitted_result = api().submit_correction(dlq_id, corrected, reason.strip())
                correction_id = submitted_result.get("correction_id")
                st.session_state.last_correction_id = correction_id
                st.session_state.last_dlq_id = dlq_id
                st.success("Correction saved. Processing has not started yet.")
                st.write("**Correction reference:**", correction_id)
            except Exception as exc:
                show_error(exc)
    correction_id = st.session_state.last_correction_id
    if correction_id and st.session_state.last_dlq_id == dlq_id:
        st.divider()
        st.subheader("Correction replay")
        st.caption(f"Saved correction: {correction_id}")
        if st.button("Run authorized correction replay", type="primary"):
            try:
                replay_result = api().replay_correction(correction_id)
                st.success(f"Correction replay: {replay_result.get('status', 'completed')}")
                st.write("**Event reference:**", replay_result.get("event_id", detail.get("event_id")))
                processing = replay_result.get("processing_result", {})
                result_block = processing.get("result", {})
                st.write("**Corrected events:**", result_block.get("corrected_count", 0))
                st.rerun()
            except Exception as exc:
                show_error(exc)


def audit_page():
    page_header("Governance & traceability", "Correction Audit Trail", "Review the recorded submission, replay attempts and final correction outcome.")
    default_id = st.session_state.last_correction_id or ""
    correction_id = st.text_input("Correction reference", value=default_id, placeholder="Paste correction ID")
    if st.button("Load audit trail", type="primary"):
        if not correction_id.strip():
            st.warning("Enter a correction reference.")
        else:
            try:
                result = api().correction_audit(correction_id.strip())
                records = result.get("audit_trail", [])
                st.metric("Audit records", result.get("count", len(records)))
                if not records:
                    st.info("No audit records were returned.")
                for item in records:
                    action = str(item.get("action", "Audit event")).replace("_", " ").title()
                    when = item.get("created_at", "Time unavailable")
                    with st.container(border=True):
                        st.markdown(f"**{action}**")
                        st.caption(f"{when} · Actor: {item.get('actor', 'Unknown')}")
                        if item.get("reason"):
                            st.write(item["reason"])
                        details = item.get("details") or {}
                        if details.get("event_id"):
                            st.caption(f"Event: {details['event_id']}")
                        if details.get("processing_result"):
                            st.caption(f"Processing result: {details['processing_result']}")
            except Exception as exc:
                show_error(exc)


def retry_page():
    page_header("Reliability operations", "Retry Worker Monitoring", "Monitor background recovery activity and manually trigger pending retries when authorized.")
    try:
        result = api().retry_health()
    except Exception as exc:
        show_error(exc)
        return
    status_badge(result.get("status", "UNKNOWN"))
    worker = result.get("worker", {})
    metrics = result.get("metrics", {})
    cols = st.columns(4)
    for col, (label, key) in zip(cols, [("Total events", "total_events"), ("Completed", "completed"), ("Retry pending", "retry_pending"), ("Expired leases", "expired_leases")]):
        col.metric(label, metrics.get(key, "—"))
    with st.container(border=True):
        a, b, c = st.columns(3)
        a.write("**Background status**")
        a.write(worker.get("background_status", "—"))
        b.write("**Worker task active**")
        b.write("Yes" if worker.get("task_running") else "No")
        c.write("**Last run**")
        c.write(str(worker.get("last_run", "—")))
    st.write("")
    with st.expander("Retry execution", expanded=False):
        limit = st.number_input("Maximum events to claim", min_value=1, max_value=100, value=20, step=1)
        st.warning("This action processes due retry events. Use it only when operationally required.")
        if st.button("Process pending retries", type="primary"):
            try:
                outcome = api().retry_pending(int(limit))
                st.success(f"Retry cycle finished. Claimed: {outcome.get('claimed_count', '—')}")
                st.rerun()
            except Exception as exc:
                show_error(exc)


def products_page():
    page_header("Master data", "Product Management", "Look up product master records and perform role-authorized product, batch and serial registration.")
    tabs = st.tabs(["Product lookup", "Register product", "Register batch", "Register serials"])
    with tabs[0]:
        with st.form("product_lookup"):
            gtin = st.text_input("GTIN", max_chars=14, placeholder="14-digit GTIN")
            lookup = st.form_submit_button("Find product")
        if lookup:
            try:
                result = api().product(gtin.strip())
                product = result.get("data", {})
                st.success("Product record found")
                fields = [("Product name", product.get("product_name")), ("GTIN", product.get("gtin")), ("Market", product.get("market")), ("Status", product.get("status"))]
                for label, value in fields:
                    st.write(f"**{label}:** {value if value is not None else '—'}")
                if product.get("batches"):
                    st.subheader("Batches")
                    human_table(product["batches"])
            except Exception as exc:
                show_error(exc)
    with tabs[1]:
        with st.form("create_product"):
            gtin = st.text_input("GTIN (14 digits)", max_chars=14)
            name = st.text_input("Product name")
            market = st.text_input("Market", placeholder="e.g. India")
            profile = st.text_input("Cold-chain profile ID (optional)")
            submit = st.form_submit_button("Register product")
        if submit:
            try:
                result = api().create_product({"gtin": gtin.strip(), "product_name": name.strip(), "market": market.strip() or None, "profile_id": profile.strip() or None})
                st.success(result.get("message", "Product registered"))
            except Exception as exc:
                show_error(exc)
    with tabs[2]:
        with st.form("create_batch"):
            gtin = st.text_input("Product GTIN", max_chars=14)
            batch_no = st.text_input("Batch number")
            expiry = st.date_input("Expiry date", min_value=date.today())
            source = st.text_input("Source (optional)")
            effective = st.date_input("Effective from", value=date.today())
            submit = st.form_submit_button("Register batch")
        if submit:
            try:
                result = api().create_batch({"gtin": gtin.strip(), "batch_no": batch_no.strip(), "expiry_date": expiry.isoformat(), "source": source.strip() or None, "effective_from": effective.isoformat()})
                st.success(result.get("message", "Batch registered"))
            except Exception as exc:
                show_error(exc)
    with tabs[3]:
        with st.form("create_serials"):
            gtin = st.text_input("Product GTIN", max_chars=14)
            batch_no = st.text_input("Batch number")
            serials = st.text_area("Serial numbers", help="One serial number per line.")
            submit = st.form_submit_button("Register serial numbers")
        if submit:
            values = [x.strip() for x in serials.splitlines() if x.strip()]
            try:
                result = api().create_serials({"gtin": gtin.strip(), "batch_no": batch_no.strip(), "serial_numbers": values})
                st.success(f"Registered {result.get('registered_count', len(values))} serial numbers.")
            except Exception as exc:
                show_error(exc)


def inbox_page():
    page_header(
        "Event reliability",
        "Inbox & Idempotency",
        "Look up the authoritative processing state of an EPCIS event using its idempotency reference.",
    )

    st.markdown("#### Search inbox record")
    with st.form("inbox_lookup_form"):
        key = st.text_input(
            "Idempotency key",
            placeholder="Paste the 64-character idempotency key",
            help="Use the idempotency key returned by EPCIS ingestion or duplicate detection.",
        ).strip().lower()
        submitted = st.form_submit_button("Search inbox", type="primary")

    if submitted:
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            st.warning("Enter a valid 64-character hexadecimal idempotency key.")
        else:
            try:
                result = api().inbox_event(key)
                st.session_state["inbox_lookup_result"] = result.get("event", {})
            except Exception as exc:
                st.session_state.pop("inbox_lookup_result", None)
                show_error(exc)

    record = st.session_state.get("inbox_lookup_result")
    if record:
        st.divider()
        st.markdown("#### Processing record")
        status_value = str(record.get("status") or "UNKNOWN").upper()
        top = st.columns(4)
        top[0].metric("Processing status", status_value.replace("_", " "))
        top[1].metric("Retry count", record.get("retry_count", 0))
        top[2].metric("Fencing token", record.get("fencing_token", 0))
        top[3].metric("EPCIS version", record.get("event_version", "—"))
        status_badge(status_value)

        left, right = st.columns(2)
        with left:
            with st.container(border=True):
                st.markdown("**Event identity**")
                st.write("**Event ID**")
                st.code(record.get("event_id") or "—", language=None)
                st.write(f"**Partner:** {record.get('partner_id') or '—'}")
                st.write(f"**Inbox reference:** {record.get('id') or '—'}")
        with right:
            with st.container(border=True):
                st.markdown("**Processing timestamps**")
                st.write(f"**Received:** {record.get('received_at') or '—'}")
                st.write(f"**Last updated:** {record.get('updated_at') or '—'}")
                st.write(f"**Next retry:** {record.get('next_retry_at') or 'Not scheduled'}")
                st.write(f"**Lease expires:** {record.get('lease_expires_at') or '—'}")

        if record.get("last_error"):
            st.error(f"Last processing error: {record['last_error']}")
        else:
            st.success("No recorded processing error.")
        st.caption("Live read-only lookup from FastAPI. Raw EPCIS payload and source metadata are never displayed.")
    elif not submitted:
        recent = st.session_state.get("recent_ingestions", [])
        if recent:
            st.info("Recent frontend submissions are shown below. Search by key for the latest database-backed status.")
            human_table(recent, ["event_id", "partner_id", "status", "idempotency_key", "submitted_at"])
        else:
            st.info("Enter an idempotency key to retrieve its current inbox status.")


# Sidebar is shown only after successful authentication.
if st.session_state.access_token and st.session_state.user:
    with st.sidebar:
        user = st.session_state.user
        st.markdown(
            """
            <div style="display:flex;align-items:center;gap:10px;margin:4px 0 18px 0;">
                <span style="font-size:1.45rem;">💊</span>
                <span style="font-size:1.08rem;font-weight:800;letter-spacing:-.02em;color:#eef7f5;">
                    Pharma Intelligence
                </span>
            </div>
            <div style="font-size:.68rem;font-weight:700;letter-spacing:.12em;color:#a9c8bf;margin-top:-12px;margin-bottom:16px;">
                SUPPLY CHAIN OPERATIONS
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.markdown(f"**{user.get('full_name', 'User')}**")
        st.caption(f"{user.get('role', 'Role')} · {user.get('email', '')}")
        st.divider()
        role = str(user.get("role", "")).upper()
        all_pages = [
            "Dashboard",
            "Product Management",
            "EPCIS Event Ingestion",
            "Dead Letter Queue",
            "Quarantine & Correction",
            "Correction Audit Trail",
            "Retry Worker Monitoring",
            "Inbox & Idempotency",
        ]
        # OPERATOR can use the other modules; only these three are restricted.
        restricted_operator_pages = {
            "Dead Letter Queue",
            "Quarantine & Correction",
            "Retry Worker Monitoring",
        }
        if role == "OPERATOR":
            pages = [page for page in all_pages if page not in restricted_operator_pages]
        else:
            pages = all_pages
        selected_page = st.radio("NAVIGATION", pages, label_visibility="visible")
        st.divider()
        if st.button("Sign out", use_container_width=True):
            try:
                api().logout()
            except Exception:
                pass
            st.session_state.access_token = None
            st.session_state.user = None
            st.session_state.show_create_account = False
            st.rerun()
else:
    selected_page = None

if not st.session_state.access_token:
    login_view()
else:
    # Revalidate session profile if app state was restored without a user object.
    if not st.session_state.user:
        try:
            st.session_state.user = api().me()
        except Exception:
            st.session_state.access_token = None
            st.rerun()
    role = str((st.session_state.user or {}).get("role", "")).upper()
    restricted_operator_pages = {
        "Dead Letter Queue",
        "Quarantine & Correction",
        "Retry Worker Monitoring",
    }
    if role == "OPERATOR" and selected_page in restricted_operator_pages:
        st.warning("This page is not available for the Operator role.")
        st.stop()

    if selected_page == "Dashboard":
        dashboard_page()
    elif selected_page == "Product Management":
        products_page()
    elif selected_page == "EPCIS Event Ingestion":
        epcis_page()
    elif selected_page == "Dead Letter Queue":
        dlq_page()
    elif selected_page == "Quarantine & Correction":
        quarantine_page()
    elif selected_page == "Correction Audit Trail":
        audit_page()
    elif selected_page == "Retry Worker Monitoring":
        retry_page()
    elif selected_page == "Inbox & Idempotency":
        inbox_page()
