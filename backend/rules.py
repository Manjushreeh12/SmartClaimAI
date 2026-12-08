from datetime import date, datetime
import json
from pathlib import Path
import re


FAST_TRACK_THRESHOLD = 50000
POLICIES_PATH = Path(__file__).parent / "policies.json"

REQUIRED_CHECKLIST = {
    "Vehicle Insurance": [
        ("Incident Date", ("incident_date",)),
        ("Damage Details", ("damage_or_issue",)),
        ("Estimated Cost", ("estimated_cost",)),
        ("Repair Invoice / Bill", ("invoice", "bill", "receipt")),
        ("Accident Photographs", ("photo", "photograph", "picture", "image")),
    ],
    "Health Insurance": [
        ("Admission / Incident Date", ("incident_date",)),
        ("Medical Condition / Procedure", ("damage_or_issue",)),
        ("Estimated Hospital Bill", ("estimated_cost",)),
        ("Discharge Summary", ("discharge summary", "medical report", "doctor")),
        ("Itemized Hospital Bill", ("invoice", "bill", "receipt")),
    ],
}


def load_policy_registry(path: Path = POLICIES_PATH) -> dict[str, dict]:
    """Load the policy master records from policies.json."""
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def lookup_policy(policy_id: str, path: Path = POLICIES_PATH) -> dict | None:
    """Return policy details for a given Policy ID (case-insensitive), or None."""
    registry = load_policy_registry(path)
    target = policy_id.strip().upper()
    for pid, record in registry.items():
        if pid.upper() == target:
            return record
    return None


def parse_numeric_amount(cost_text: str) -> int | None:
    """Extract an integer currency amount from strings like 'Rs. 45,000' or '₹85000'."""
    if not cost_text or cost_text.strip().lower() == "not specified":
        return None
    match = re.search(r"[\d,]+", cost_text)
    if not match:
        return None
    digits = match.group(0).replace(",", "")
    return int(digits) if digits.isdigit() else None


def parse_incident_date(date_text: str) -> date | None:
    """Parse common calendar date formats into a date object, or return None."""
    if not date_text:
        return None
    cleaned = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", date_text.strip(), flags=re.IGNORECASE)
    formats = (
        "%d %B %Y",
        "%d %b %Y",
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d/%m/%y",
    )
    for fmt in formats:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def _is_field_present(analysis_dict: dict, field_name: str) -> bool:
    """Return True when an extracted structured field has a concrete value."""
    val = str(analysis_dict.get(field_name, "")).strip().lower()
    if not val or val in {"not specified", "none", "n/a", "unknown"}:
        return False
    if field_name == "incident_date" and val in {
        "yesterday",
        "today",
        "recently",
        "last night",
        "last week",
    }:
        return False
    return True


def _has_supporting_document(raw_text_lower: str, keywords: tuple[str, ...]) -> bool:
    """Check if raw claim text states the document is already available (not missing)."""
    for kw in keywords:
        if kw in raw_text_lower:
            negative_markers = (
                f"not yet submitted the {kw}",
                f"haven't submitted {kw}",
                f"no {kw}",
                f"without {kw}",
                f"upload the {kw}",
                f"will upload the itemized {kw}",
            )
            if any(neg in raw_text_lower for neg in negative_markers):
                return False
            return True
    return False


def evaluate_claim_rules(
    claim_category: str,
    raw_text: str,
    analysis_dict: dict,
    coverage_limit: int,
    deductible: int = 0,
    policy_record: dict | None = None,
    duplicate_ids: list[str] | None = None,
    has_uploaded_doc: bool = False,
    has_uploaded_photos: bool = False,
) -> dict:
    """Run real-world InsurTech policy, payout, duplicate, and completeness rules."""
    checklist_def = REQUIRED_CHECKLIST.get(
        claim_category, REQUIRED_CHECKLIST["Vehicle Insurance"]
    )
    raw_lower = raw_text.lower()

    checklist_results = []
    passed_count = 0
    for label, matcher in checklist_def:
        if matcher[0] in {"incident_date", "damage_or_issue", "estimated_cost"}:
            present = _is_field_present(analysis_dict, matcher[0])
        elif "photo" in label.lower() and has_uploaded_photos:
            present = True
        elif has_uploaded_doc and any(
            k in label.lower() for k in ("invoice", "bill", "summary", "proof")
        ):
            present = True
        else:
            present = _has_supporting_document(raw_lower, matcher)

        if present:
            passed_count += 1
        checklist_results.append({"item": label, "present": present})

    completeness_score = round((passed_count / len(checklist_def)) * 100)

    parsed_cost = parse_numeric_amount(analysis_dict.get("estimated_cost", ""))
    net_payout_estimate: int | None = None
    rule_flags: list[str] = []

    if parsed_cost is None:
        rule_flags.append("Estimated amount could not be verified numerically.")
    else:
        eligible_amount = min(parsed_cost, coverage_limit)
        net_payout_estimate = max(0, eligible_amount - deductible)
        if parsed_cost > coverage_limit:
            rule_flags.append(
                f"Claimed amount (Rs. {parsed_cost:,}) exceeds policy coverage limit (Rs. {coverage_limit:,})."
            )
        if parsed_cost > FAST_TRACK_THRESHOLD:
            rule_flags.append(
                f"Amount exceeds Rs. {FAST_TRACK_THRESHOLD:,} fast-track threshold; senior adjuster review required."
            )

    policy_expired = False
    outside_policy_window = False
    if policy_record is not None:
        if policy_record.get("status", "").lower() != "active":
            policy_expired = True
            rule_flags.append(
                f"Policy {policy_record['policy_id']} status is '{policy_record['status']}' (coverage inactive)."
            )
        inc_date = parse_incident_date(analysis_dict.get("incident_date", ""))
        if inc_date is not None:
            valid_from = date.fromisoformat(policy_record["valid_from"])
            valid_to = date.fromisoformat(policy_record["valid_to"])
            if not (valid_from <= inc_date <= valid_to):
                outside_policy_window = True
                rule_flags.append(
                    f"Incident date ({inc_date}) falls outside policy term ({valid_from} to {valid_to})."
                )

    if duplicate_ids:
        rule_flags.append(
            f"Potential duplicate claim: matching Policy ID & incident date found in {', '.join(duplicate_ids)}."
        )

    missing_docs = [c["item"] for c in checklist_results if not c["present"]]
    if missing_docs:
        rule_flags.append(f"Missing required items: {', '.join(missing_docs)}.")

    ai_risk = str(analysis_dict.get("risk_status", "")).lower()
    if policy_expired or outside_policy_window:
        recommended_route = "Reject / Escalate – Policy Coverage Inactive"
    elif duplicate_ids:
        recommended_route = "Escalate to SIU – Potential Duplicate Claim"
    elif parsed_cost is not None and parsed_cost > coverage_limit:
        recommended_route = "Escalate to Senior Adjuster (Over Limit)"
    elif completeness_score < 60 or "high" in ai_risk:
        recommended_route = "Hold – Request Missing Information"
    elif completeness_score < 100 or (
        parsed_cost is not None and parsed_cost > FAST_TRACK_THRESHOLD
    ):
        recommended_route = "Standard Adjuster Review"
    else:
        recommended_route = "Fast-Track Eligible"

    return {
        "completeness_score": completeness_score,
        "checklist": checklist_results,
        "parsed_cost_value": parsed_cost,
        "deductible": deductible,
        "net_payout_estimate": net_payout_estimate,
        "missing_docs": missing_docs,
        "rule_flags": rule_flags,
        "recommended_route": recommended_route,
    }


def filter_contradictory_risks(
    risk_indicators: list[str],
    incident_date: str,
    has_uploaded_doc: bool,
    has_uploaded_photos: bool,
) -> list[str]:
    """Remove contradictory LLM risk bullets when valid dates or files are already present."""
    has_valid_date = parse_incident_date(incident_date) is not None
    cleaned: list[str] = []
    for item in risk_indicators:
        low = item.lower()
        if has_valid_date and "date" in low and ("not specified" in low or "missing" in low):
            continue
        if has_uploaded_doc and any(w in low for w in ("invoice", "bill", "estimate")) and ("missing" in low or "not yet" in low):
            continue
        if has_uploaded_photos and any(w in low for w in ("photo", "photograph", "picture")) and ("missing" in low or "not" in low):
            continue
        cleaned.append(item)
    return cleaned


def build_customer_followup(
    claim_code: str,
    policy_id: str,
    holder_name: str,
    rules_result: dict,
) -> str:
    """Generate a ready-to-send customer email/SMS update based on triage results."""
    missing = rules_result.get("missing_docs", [])
    net_est = rules_result.get("net_payout_estimate")
    payout_line = (
        f"Estimated eligible payout (after Rs. {rules_result['deductible']:,} deductible): Rs. {net_est:,}."
        if net_est is not None
        else "Estimated payout will be calculated once a cost estimate is provided."
    )

    if missing:
        bullet_list = "\n".join(f"- {item}" for item in missing)
        body = (
            f"Subject: Action Required – Claim {claim_code} (Policy {policy_id})\n\n"
            f"Dear {holder_name},\n\n"
            f"Thank you for submitting claim {claim_code} under policy {policy_id}.\n"
            f"Current status: {rules_result['recommended_route']}.\n"
            f"{payout_line}\n\n"
            f"To proceed with your claim review, please upload the following item(s):\n"
            f"{bullet_list}\n\n"
            f"Regards,\nSmartClaim AI Claims Desk"
        )
    else:
        body = (
            f"Subject: Claim {claim_code} Received – {rules_result['recommended_route']}\n\n"
            f"Dear {holder_name},\n\n"
            f"Your claim {claim_code} under policy {policy_id} has passed initial completeness checks "
            f"({rules_result['completeness_score']}%).\n"
            f"Routing status: {rules_result['recommended_route']}.\n"
            f"{payout_line}\n\n"
            f"A claims adjuster will complete final verification shortly.\n\n"
            f"Regards,\nSmartClaim AI Claims Desk"
        )
    return body


def _wrap_pdf_line(text: str, width: int = 82) -> list[str]:
    """Wrap long lines cleanly for fixed-width PDF rendering."""
    words = text.split()
    if not words:
        return [""]
    lines, current = [], words[0]
    for w in words[1:]:
        if len(current) + 1 + len(w) <= width:
            current += " " + w
        else:
            lines.append(current)
            current = w
    lines.append(current)
    return lines


def build_settlement_pdf_bytes(claim: dict) -> bytes:
    """Generate a downloadable Official Claim Decision & Settlement Notice PDF."""
    net_est = claim.get("net_payout_estimate")
    approved = claim.get("approved_payout")
    payout_val = approved if approved is not None else net_est
    payout_str = f"Rs. {payout_val:,}" if payout_val is not None else "Pending"

    raw_lines = [
        "SMARTCLAIM AI - OFFICIAL CLAIM DECISION & SETTLEMENT NOTICE",
        "======================================================================",
        f"Claim ID       : {claim['claim_code']}",
        f"Submitted At   : {claim['created_at']}",
        f"Policy Number  : {claim['policy_id']}",
        f"Policyholder   : {claim['holder_name']}",
        f"Category       : {claim['claim_category']}",
        f"Incident Date  : {claim['incident_date']}",
        "----------------------------------------------------------------------",
        f"Claimed Amount : {claim['estimated_cost']}",
        f"Coverage Limit : Rs. {claim['coverage_limit']:,}",
        f"Deductible     : Rs. {claim.get('deductible', 0):,}",
        f"Payable / Est. : {payout_str}",
        "----------------------------------------------------------------------",
        f"Completeness   : {claim['completeness_score']}%",
        f"System Route   : {claim['recommended_route']}",
        f"Final Decision : {claim['reviewer_status']}",
        f"Settled At     : {claim.get('settled_at') or 'In Review'}",
        "",
        "Claim Summary:",
        *_wrap_pdf_line(claim.get("claim_summary", "")),
        "",
        "Adjuster Remarks:",
        *_wrap_pdf_line(claim.get("reviewer_notes") or "No remarks added yet."),
        "",
        "Audit Trail:",
    ]
    for entry in claim.get("audit_logs", [])[:12]:
        raw_lines.extend(
            _wrap_pdf_line(
                f"[{entry['created_at']}] {entry['actor']} - {entry['action']}: {entry['details']}"
            )
        )

    def esc(s: str) -> str:
        safe = s.encode("latin-1", errors="replace").decode("latin-1")
        return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    stream_lines = ["BT", "/F1 10 Tf", "45 755 Td", "14 TL"]
    for idx, line in enumerate(raw_lines[:48]):
        op = "Tj" if idx == 0 else "'"
        stream_lines.append(f"({esc(line)}) {op}")
    stream_lines.append("ET")
    stream = "\n".join(stream_lines).encode("latin-1", errors="replace")

    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("ascii")
        + stream
        + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Courier >> endobj\n",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(pdf)
