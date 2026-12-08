import base64
import csv
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import time

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from pypdf import PdfReader

from ai_engine import (
    DEFAULT_OLLAMA_MODEL,
    DEFAULT_OLLAMA_URL,
    MODE_GEMINI,
    MODE_OFFLINE,
    MODE_OLLAMA,
    list_ollama_models,
    run_claim_analysis,
    run_policy_qa,
)
from db import (
    add_audit_log,
    add_claim_document,
    authenticate_user,
    create_policy_db,
    find_duplicate_claims,
    get_claim_details,
    get_policy_db,
    get_user_by_username,
    init_db,
    list_claims,
    list_policies_db,
    list_users_db,
    register_user_db,
    save_claim,
    update_claim_after_followup,
    update_claim_decision,
    update_policy_db,
    update_user_profile_db,
)
from rules import (
    build_customer_followup,
    build_settlement_pdf_bytes,
    evaluate_claim_rules,
    filter_contradictory_risks,
)


BASE_DIR = Path(__file__).parent
UPLOADS_DIR = BASE_DIR / "uploads"
SAMPLE_BATCH_PATH = BASE_DIR / "sample_claims_batch.csv"
TOKEN_SECRET = os.environ.get("SMARTCLAIM_SECRET", "smartclaim-local-dev-secret").encode("utf-8")

allowed_origins_env = os.environ.get("ALLOWED_ORIGINS", "*").strip()
ALLOWED_ORIGINS = (
    ["*"]
    if allowed_origins_env == "*"
    else [o.strip() for o in allowed_origins_env.split(",") if o.strip()]
)

app = FastAPI(
    title="SmartClaim AI Backend API",
    description="Standalone FastAPI backend for SmartClaim AI (deployable on Render/Railway, consumed by Vercel frontend).",
    version="2.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOADS_DIR.mkdir(parents=True, exist_ok=True)


ADMIN_INVITE_CODE = os.environ.get("SMARTCLAIM_ADMIN_CODE", "ADMIN2026")


class LoginRequest(BaseModel):
    username: str
    password: str
    portal_role: str | None = None


class RegisterRequest(BaseModel):
    username: str
    password: str
    role: str
    full_name: str
    email: str
    phone: str = ""
    address: str = ""
    starter_category: str = "Vehicle Insurance"
    admin_code: str = ""


class ProfileUpdateRequest(BaseModel):
    full_name: str
    email: str
    phone: str = ""
    address: str = ""


class PolicyCreateRequest(BaseModel):
    policy_id: str
    owner_username: str = "aarav"
    holder_name: str
    claim_category: str
    plan_name: str
    status: str = "Active"
    valid_from: str
    valid_to: str
    coverage_limit: int
    deductible: int = 2000


class PolicyUpdateRequest(BaseModel):
    status: str | None = None
    valid_to: str | None = None
    coverage_limit: int | None = None
    deductible: int | None = None


class DecisionRequest(BaseModel):
    decision: str
    approved_payout: int | None = None
    notes: str = ""


class PolicyQARequest(BaseModel):
    policy_clause: str
    question: str
    engine_mode: str = "ollama"


def _create_token(username: str, role: str) -> str:
    payload = json.dumps({"u": username, "r": role, "exp": int(time.time()) + 86400})
    b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    sig = hmac.new(TOKEN_SECRET, b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def _verify_token(token: str) -> dict | None:
    try:
        b64, sig = token.split(".", 1)
        expected = hmac.new(TOKEN_SECRET, b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))
        if data.get("exp", 0) < int(time.time()):
            return None
        return get_user_by_username(data["u"])
    except Exception:
        return None


def get_current_user(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")
    token = authorization.split(" ", 1)[1].strip()
    user = _verify_token(token)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid or expired session token")
    return user


def require_adjuster(user: dict = Depends(get_current_user)) -> dict:
    if user["role"] != "adjuster":
        raise HTTPException(status_code=403, detail="Adjuster privileges required")
    return user


def _build_engine_config(engine_mode: str) -> dict:
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    installed = list_ollama_models(DEFAULT_OLLAMA_URL)
    if engine_mode == "gemini" and gemini_key:
        mode = MODE_GEMINI
    elif engine_mode == "ollama" and installed:
        mode = MODE_OLLAMA
    else:
        mode = MODE_OFFLINE

    model_name = (
        DEFAULT_OLLAMA_MODEL
        if DEFAULT_OLLAMA_MODEL in installed
        else (installed[0] if installed else DEFAULT_OLLAMA_MODEL)
    )
    return {
        "mode": mode,
        "ollama_url": DEFAULT_OLLAMA_URL,
        "ollama_model": model_name,
        "api_key": gemini_key,
        "gemini_model": os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"),
    }


def _extract_doc_bytes(filename: str, raw_bytes: bytes) -> str:
    if filename.lower().endswith(".pdf"):
        reader = PdfReader(io.BytesIO(raw_bytes))
        return "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    return raw_bytes.decode("utf-8", errors="replace").strip()


def _save_upload_file(
    claim_code: str, filename: str, raw_bytes: bytes, file_type: str, uploaded_by: str
) -> None:
    safe_name = Path(filename).name.replace(" ", "_")
    claim_dir = UPLOADS_DIR / claim_code
    claim_dir.mkdir(parents=True, exist_ok=True)
    dest = claim_dir / safe_name
    dest.write_bytes(raw_bytes)
    add_claim_document(
        claim_code=claim_code,
        file_name=safe_name,
        file_type=file_type,
        file_path=f"/api/uploads/{claim_code}/{safe_name}",
        uploaded_by=uploaded_by,
    )


def _create_and_triage_claim(
    policy_id: str,
    claim_text: str,
    submitted_by: str,
    engine_mode: str,
    doc_file: tuple[str, bytes] | None = None,
    photo_files: list[tuple[str, bytes]] | None = None,
) -> dict:
    policy_record = get_policy_db(policy_id)
    if policy_record is None:
        raise HTTPException(status_code=404, detail=f"Policy '{policy_id}' not found")

    doc_text = ""
    if doc_file is not None:
        doc_text = _extract_doc_bytes(doc_file[0], doc_file[1])

    combined_text = "\n\n".join(part for part in (claim_text.strip(), doc_text) if part)
    if not combined_text:
        raise HTTPException(status_code=400, detail="Claim description or document text is required")

    config = _build_engine_config(engine_mode)
    analysis, engine_label = run_claim_analysis(
        config, policy_record["claim_category"], combined_text
    )
    analysis_dict = analysis.model_dump()
    analysis_dict["risk_indicators"] = filter_contradictory_risks(
        analysis_dict.get("risk_indicators", []),
        analysis_dict.get("incident_date", ""),
        doc_file is not None,
        bool(photo_files),
    )
    duplicate_ids = find_duplicate_claims(policy_record["policy_id"], analysis.incident_date)

    rules_result = evaluate_claim_rules(
        claim_category=policy_record["claim_category"],
        raw_text=combined_text,
        analysis_dict=analysis_dict,
        coverage_limit=int(policy_record["coverage_limit"]),
        deductible=int(policy_record["deductible"]),
        policy_record=policy_record,
        duplicate_ids=duplicate_ids,
        has_uploaded_doc=doc_file is not None,
        has_uploaded_photos=bool(photo_files),
    )

    full_payload = {
        "policy_id": policy_record["policy_id"],
        "holder_name": policy_record["holder_name"],
        "coverage_limit": policy_record["coverage_limit"],
        "deductible": policy_record["deductible"],
        "claim_category": policy_record["claim_category"],
        "ai_engine": engine_label,
        "ai_analysis": analysis_dict,
        "policy_rules": rules_result,
    }

    claim_code = save_claim(
        {
            "policy_id": policy_record["policy_id"],
            "submitted_by": submitted_by,
            "holder_name": policy_record["holder_name"],
            "coverage_limit": int(policy_record["coverage_limit"]),
            "deductible": int(policy_record["deductible"]),
            "claim_category": policy_record["claim_category"],
            "raw_text": combined_text,
            "ai_engine": engine_label,
            "claim_summary": analysis.claim_summary,
            "damage_or_issue": analysis.damage_or_issue,
            "estimated_cost": analysis.estimated_cost,
            "parsed_cost_value": rules_result["parsed_cost_value"],
            "net_payout_estimate": rules_result["net_payout_estimate"],
            "incident_date": analysis.incident_date,
            "completeness_score": rules_result["completeness_score"],
            "risk_status": analysis.risk_status,
            "recommended_route": rules_result["recommended_route"],
            "full_payload": full_payload,
        }
    )

    if doc_file is not None:
        _save_upload_file(claim_code, doc_file[0], doc_file[1], "document", submitted_by)
    for pname, pbytes in photo_files or []:
        _save_upload_file(claim_code, pname, pbytes, "photo", submitted_by)

    add_audit_log(
        claim_code,
        submitted_by,
        "Claim Submitted",
        f"Submitted under policy {policy_record['policy_id']} ({policy_record['claim_category']}).",
    )
    add_audit_log(
        claim_code,
        f"SmartClaim AI ({engine_label})",
        "AI & Rules Triage",
        f"Completeness {rules_result['completeness_score']}% · Route: {rules_result['recommended_route']}",
    )

    return _enrich_claim_response(claim_code)


def _enrich_claim_response(claim_code: str) -> dict:
    claim = get_claim_details(claim_code)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found")
    rules_result = claim["full_payload"].get("policy_rules", {})
    claim["followup_draft"] = build_customer_followup(
        claim_code=claim["claim_code"],
        policy_id=claim["policy_id"],
        holder_name=claim["holder_name"],
        rules_result=rules_result,
    )
    return claim


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/")
def root() -> dict:
    return {
        "service": "SmartClaim AI Backend API",
        "docs": "/docs",
        "health": "/api/health",
    }


@app.get("/api/health")
def health_check() -> dict:
    models = list_ollama_models(DEFAULT_OLLAMA_URL)
    gemini_enabled = bool(os.environ.get("GEMINI_API_KEY", "").strip())
    return {
        "status": "ok",
        "ollama_models": models,
        "gemini_enabled": gemini_enabled,
    }


@app.post("/api/auth/login")
def login(req: LoginRequest) -> dict:
    user = authenticate_user(req.username, req.password)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    if req.portal_role and user["role"] != req.portal_role:
        expected = "Adjuster / Admin" if user["role"] == "adjuster" else "Customer"
        raise HTTPException(
            status_code=403,
            detail=f"This account belongs to the {expected} portal. Please switch login tabs.",
        )
    return {"token": _create_token(user["username"], user["role"]), "user": user}


@app.post("/api/auth/register")
def register(req: RegisterRequest) -> dict:
    role = req.role.strip().lower()
    if role not in {"customer", "adjuster"}:
        raise HTTPException(status_code=400, detail="Role must be 'customer' or 'adjuster'")
    if len(req.username.strip()) < 3 or len(req.password) < 4:
        raise HTTPException(
            status_code=400, detail="Username (3+ chars) and password (4+ chars) are required"
        )
    if role == "adjuster" and req.admin_code.strip() != ADMIN_INVITE_CODE:
        raise HTTPException(
            status_code=403,
            detail="Invalid Adjuster Invite Code (use ADMIN2026 for demo).",
        )
    try:
        user, starter_policy = register_user_db(
            username=req.username,
            password=req.password,
            role=role,
            full_name=req.full_name,
            email=req.email,
            phone=req.phone,
            address=req.address,
            starter_category=req.starter_category,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    return {
        "token": _create_token(user["username"], user["role"]),
        "user": user,
        "starter_policy": starter_policy,
    }


@app.get("/api/auth/me")
def me(user: dict = Depends(get_current_user)) -> dict:
    return {"user": user}


@app.put("/api/users/me")
def update_my_profile(
    req: ProfileUpdateRequest, user: dict = Depends(get_current_user)
) -> dict:
    updated = update_user_profile_db(
        username=user["username"],
        full_name=req.full_name,
        email=req.email,
        phone=req.phone,
        address=req.address,
    )
    return {"user": updated}


@app.get("/api/users")
def list_customers(_: dict = Depends(require_adjuster)) -> dict:
    return {"customers": list_users_db(role="customer")}


@app.get("/api/policies")
def get_policies(user: dict = Depends(get_current_user)) -> dict:
    owner = None if user["role"] == "adjuster" else user["username"]
    return {"policies": list_policies_db(owner_username=owner)}


@app.post("/api/policies")
def create_policy(
    req: PolicyCreateRequest, _: dict = Depends(require_adjuster)
) -> dict:
    if get_policy_db(req.policy_id) is not None:
        raise HTTPException(status_code=409, detail="Policy ID already exists")
    policy = create_policy_db(req.model_dump())
    return {"policy": policy}


@app.patch("/api/policies/{policy_id}")
def patch_policy(
    policy_id: str, req: PolicyUpdateRequest, _: dict = Depends(require_adjuster)
) -> dict:
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    updated = update_policy_db(policy_id, updates)
    if updated is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    return {"policy": updated}


@app.post("/api/claims/submit")
async def submit_claim(
    policy_id: str = Form(...),
    claim_text: str = Form(""),
    engine_mode: str = Form("ollama"),
    document: UploadFile | None = File(default=None),
    photos: list[UploadFile] | None = File(default=None),
    user: dict = Depends(get_current_user),
) -> dict:
    policy = get_policy_db(policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    if user["role"] == "customer" and policy["owner_username"] != user["username"]:
        raise HTTPException(status_code=403, detail="You can only file claims on your own policies")

    doc_tuple = None
    if document is not None and document.filename:
        doc_tuple = (document.filename, await document.read())

    photo_tuples: list[tuple[str, bytes]] = []
    for ph in photos or []:
        if ph.filename:
            photo_tuples.append((ph.filename, await ph.read()))

    claim = _create_and_triage_claim(
        policy_id=policy_id,
        claim_text=claim_text,
        submitted_by=policy["owner_username"],
        engine_mode=engine_mode,
        doc_file=doc_tuple,
        photo_files=photo_tuples,
    )
    return {"claim": claim}


@app.get("/api/claims")
def get_claims(user: dict = Depends(get_current_user)) -> dict:
    owner = None if user["role"] == "adjuster" else user["username"]
    claims = list_claims(submitted_by=owner)

    by_category: dict[str, int] = {}
    for c in claims:
        cat = c["claim_category"]
        by_category[cat] = by_category.get(cat, 0) + 1

    metrics = {
        "total": len(claims),
        "pending": sum(1 for c in claims if c["reviewer_status"] == "Pending Review"),
        "docs_requested": sum(1 for c in claims if c["reviewer_status"] == "Request Documents"),
        "approved": sum(1 for c in claims if c["reviewer_status"] == "Approved"),
        "escalated": sum(1 for c in claims if c["reviewer_status"] == "Escalated to SIU"),
        "rejected": sum(1 for c in claims if c["reviewer_status"] == "Rejected"),
        "total_claimed": sum(c["parsed_cost_value"] or 0 for c in claims),
        "total_approved_payout": sum(
            c["approved_payout"] if c.get("approved_payout") is not None else 0
            for c in claims
            if c["reviewer_status"] == "Approved"
        ),
        "by_category": by_category,
    }
    return {"claims": claims, "metrics": metrics}


@app.get("/api/claims/export/csv")
def export_claims_csv(user: dict = Depends(get_current_user)) -> Response:
    owner = None if user["role"] == "adjuster" else user["username"]
    claims = list_claims(submitted_by=owner)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Claim ID",
            "Created",
            "Policy ID",
            "Policyholder",
            "Category",
            "Estimated Cost",
            "Net Est Payout",
            "Approved Payout",
            "Completeness %",
            "Recommended Route",
            "Decision",
        ]
    )
    for c in claims:
        writer.writerow(
            [
                c["claim_code"],
                c["created_at"],
                c["policy_id"],
                c["holder_name"],
                c["claim_category"],
                c["estimated_cost"],
                c.get("net_payout_estimate") or "",
                c.get("approved_payout") or "",
                c["completeness_score"],
                c["recommended_route"],
                c["reviewer_status"],
            ]
        )
    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=smartclaim_queue.csv"},
    )


@app.get("/api/claims/{claim_code}")
def get_single_claim(
    claim_code: str, user: dict = Depends(get_current_user)
) -> dict:
    claim = _enrich_claim_response(claim_code)
    if user["role"] == "customer" and claim["submitted_by"] != user["username"]:
        raise HTTPException(status_code=403, detail="Access denied")
    return {"claim": claim}


@app.post("/api/claims/{claim_code}/followup")
async def upload_followup_evidence(
    claim_code: str,
    note: str = Form(""),
    document: UploadFile | None = File(default=None),
    photos: list[UploadFile] | None = File(default=None),
    user: dict = Depends(get_current_user),
) -> dict:
    claim = get_claim_details(claim_code)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found")
    if user["role"] == "customer" and claim["submitted_by"] != user["username"]:
        raise HTTPException(status_code=403, detail="Access denied")

    extra_parts = [claim["raw_text"]]
    if note.strip():
        extra_parts.append(f"Customer Follow-up Note: {note.strip()}")

    uploaded_names: list[str] = []
    if document is not None and document.filename:
        raw_bytes = await document.read()
        _save_upload_file(claim_code, document.filename, raw_bytes, "document", user["username"])
        uploaded_names.append(document.filename)
        extracted = _extract_doc_bytes(document.filename, raw_bytes)
        if extracted:
            extra_parts.append(extracted)

    for ph in photos or []:
        if ph.filename:
            raw_bytes = await ph.read()
            _save_upload_file(claim_code, ph.filename, raw_bytes, "photo", user["username"])
            uploaded_names.append(ph.filename)

    updated_text = "\n\n".join(extra_parts)
    refreshed = get_claim_details(claim_code)
    has_doc = any(d["file_type"] == "document" for d in refreshed["documents"])
    has_photos = any(d["file_type"] == "photo" for d in refreshed["documents"])

    policy_record = get_policy_db(claim["policy_id"])
    analysis_dict = claim["full_payload"].get("ai_analysis", {})
    duplicate_ids = find_duplicate_claims(
        claim["policy_id"], claim["incident_date"], exclude_claim_code=claim_code
    )

    rules_result = evaluate_claim_rules(
        claim_category=claim["claim_category"],
        raw_text=updated_text,
        analysis_dict=analysis_dict,
        coverage_limit=int(claim["coverage_limit"]),
        deductible=int(claim.get("deductible", 0)),
        policy_record=policy_record,
        duplicate_ids=duplicate_ids,
        has_uploaded_doc=has_doc,
        has_uploaded_photos=has_photos,
    )

    full_payload = claim["full_payload"]
    full_payload["policy_rules"] = rules_result
    update_claim_after_followup(
        claim_code=claim_code,
        raw_text=updated_text,
        completeness_score=rules_result["completeness_score"],
        recommended_route=rules_result["recommended_route"],
        net_payout_estimate=rules_result["net_payout_estimate"],
        full_payload=full_payload,
    )

    summary = ", ".join(uploaded_names) if uploaded_names else "Follow-up note"
    add_audit_log(
        claim_code,
        user["username"],
        "Follow-Up Uploaded",
        f"Uploaded: {summary}. New completeness: {rules_result['completeness_score']}%.",
    )
    return {"claim": _enrich_claim_response(claim_code)}


@app.post("/api/claims/{claim_code}/decision")
def decide_claim(
    claim_code: str,
    req: DecisionRequest,
    user: dict = Depends(require_adjuster),
) -> dict:
    claim = get_claim_details(claim_code)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found")

    allowed = {"Pending Review", "Approved", "Request Documents", "Escalated to SIU", "Rejected"}
    if req.decision not in allowed:
        raise HTTPException(status_code=400, detail="Unsupported decision value")

    payout = req.approved_payout
    if req.decision == "Approved" and payout is None:
        payout = claim.get("net_payout_estimate")

    update_claim_decision(
        claim_code=claim_code,
        reviewer_status=req.decision,
        reviewer_notes=req.notes.strip(),
        approved_payout=payout,
    )
    payout_note = f" (Approved payout: Rs. {payout:,})" if req.decision == "Approved" and payout is not None else ""
    add_audit_log(
        claim_code,
        user["username"],
        f"Decision: {req.decision}",
        f"{req.notes.strip() or 'Updated by adjuster'}{payout_note}",
    )
    return {"claim": _enrich_claim_response(claim_code)}


@app.post("/api/claims/batch")
async def run_batch_claims(
    engine_mode: str = Form("offline"),
    use_sample: bool = Form(False),
    file: UploadFile | None = File(default=None),
    _: dict = Depends(require_adjuster),
) -> dict:
    if use_sample:
        if not SAMPLE_BATCH_PATH.exists():
            raise HTTPException(status_code=404, detail="Sample batch CSV not found")
        csv_text = SAMPLE_BATCH_PATH.read_text(encoding="utf-8-sig")
    elif file is not None:
        csv_text = (await file.read()).decode("utf-8-sig", errors="replace")
    else:
        raise HTTPException(status_code=400, detail="Provide a CSV file or set use_sample=true")

    reader = csv.DictReader(io.StringIO(csv_text))
    created_ids: list[str] = []
    for row in reader:
        pid = (row.get("policy_id") or "").strip()
        text = (row.get("claim_text") or "").strip()
        if not pid or not text:
            continue
        policy = get_policy_db(pid)
        if policy is None:
            continue
        claim = _create_and_triage_claim(
            policy_id=pid,
            claim_text=text,
            submitted_by=policy["owner_username"],
            engine_mode=engine_mode,
        )
        created_ids.append(claim["claim_code"])
    return {"created_ids": created_ids, "count": len(created_ids)}


@app.get("/api/claims/{claim_code}/settlement-pdf")
def download_settlement_pdf(
    claim_code: str,
    token: str | None = None,
    authorization: str | None = Header(default=None),
) -> Response:
    raw_token = token or (authorization.split(" ", 1)[1].strip() if authorization and authorization.startswith("Bearer ") else "")
    user = _verify_token(raw_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")

    claim = get_claim_details(claim_code)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found")
    if user["role"] == "customer" and claim["submitted_by"] != user["username"]:
        raise HTTPException(status_code=403, detail="Access denied")

    pdf_bytes = build_settlement_pdf_bytes(claim)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={claim_code}_settlement_notice.pdf"},
    )


@app.get("/api/uploads/{claim_code}/{filename}")
def serve_uploaded_file(claim_code: str, filename: str) -> FileResponse:
    safe_claim = Path(claim_code).name
    safe_file = Path(filename).name
    target = UPLOADS_DIR / safe_claim / safe_file
    if not target.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path=str(target))


@app.post("/api/policy-qa")
def policy_qa(req: PolicyQARequest, _: dict = Depends(get_current_user)) -> dict:
    if not req.policy_clause.strip() or not req.question.strip():
        raise HTTPException(status_code=400, detail="Policy clause and question are required")
    config = _build_engine_config(req.engine_mode)
    answer = run_policy_qa(config, req.policy_clause.strip(), req.question.strip())
    return {"answer": answer, "engine": config["mode"]}
