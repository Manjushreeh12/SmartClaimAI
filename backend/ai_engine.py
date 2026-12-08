import re

from google import genai
from google.genai import types
from pydantic import BaseModel, Field
import requests


DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_OLLAMA_MODEL = "gemma3:1b"

MODE_OLLAMA = "Ollama Local LLM (No API Key)"
MODE_OFFLINE = "Built-in Offline Mode (No API Key)"
MODE_GEMINI = "Gemini API (Optional Key)"

DAMAGE_KEYWORDS = [
    "front bumper",
    "rear bumper",
    "bumper",
    "headlights",
    "headlight",
    "windshield",
    "door",
    "fender",
    "mirror",
    "engine",
    "dent",
    "scratch",
    "appendicitis",
    "fracture",
    "hospitalization",
    "surgery",
    "injury",
    "accident",
]


class ClaimAnalysis(BaseModel):
    """Structured schema enforced across local LLM, offline, and Gemini engines."""

    claim_summary: str = Field(
        description="A concise 1-2 sentence summary of the insurance claim."
    )
    claim_type: str = Field(
        description="Specific category of the claim, e.g. Vehicle accident, Medical hospitalization."
    )
    damage_or_issue: str = Field(
        description="Key damage, injury, or loss reported, or 'Not specified'."
    )
    estimated_cost: str = Field(
        description="Estimated claim amount with currency if mentioned, or 'Not specified'."
    )
    incident_date: str = Field(
        description="Date or relative time of the incident, or 'Not specified'."
    )
    missing_information: list[str] = Field(
        description="Important details or supporting documents missing from the claim."
    )
    risk_status: str = Field(
        description="Overall initial review status: 'Low risk', 'Needs verification', or 'High attention'."
    )
    risk_indicators: list[str] = Field(
        description="Potential inconsistencies, vague details, or items requiring human verification."
    )
    suggested_next_step: str = Field(
        description="Clear, practical next action for the claim reviewer."
    )


def build_claim_prompt(claim_type: str, claim_text: str) -> str:
    """Create a prompt-engineered instruction for structured claim extraction."""
    return f"""
You are an insurance claim assistance AI helping reviewers with initial claim triage.
You do NOT approve, reject, or make fraud determinations — you only summarise,
extract key details, flag missing information, and note verification points.

Analyse the following {claim_type} claim description:
\"\"\"
{claim_text}
\"\"\"

Rules:
- Rely strictly on the facts stated in the claim description. Do not invent dates, amounts, or documents.
- If a field is not mentioned, set it to "Not specified".
- Set risk_status to exactly one of: "Low risk", "Needs verification", or "High attention".
- Write each item in missing_information and risk_indicators as a clear, concise sentence (e.g., "Repair estimate is not yet supported by an invoice.").
- Flag vague dates (like "yesterday" or "recently"), missing invoices/estimates, or missing photos.
- Keep all statements concise and clear for an insurance reviewer.
"""


def build_policy_prompt(policy_clause: str, question: str) -> str:
    """Create a prompt that grounds policy Q&A strictly in the given clause."""
    return f"""
You are an insurance policy assistant. Answer the user's question based ONLY on the
policy clause below. If the clause does not contain enough information to answer fully,
state that clearly and remind the user to verify full policy terms and exclusions.

Policy Clause:
\"\"\"
{policy_clause}
\"\"\"

Question: {question}
"""


def list_ollama_models(base_url: str = DEFAULT_OLLAMA_URL) -> list[str]:
    """Return locally installed Ollama model names, or an empty list if unreachable."""
    try:
        resp = requests.get(f"{base_url.rstrip('/')}/api/tags", timeout=2)
        resp.raise_for_status()
        models = resp.json().get("models", [])
        return [m["name"] for m in models if "name" in m]
    except Exception:
        return []


def analyse_claim_ollama(
    model_name: str,
    claim_type: str,
    claim_text: str,
    base_url: str = DEFAULT_OLLAMA_URL,
) -> ClaimAnalysis:
    """Call the local Ollama chat endpoint with JSON schema enforcement."""
    payload = {
        "model": model_name,
        "messages": [{"role": "user", "content": build_claim_prompt(claim_type, claim_text)}],
        "format": ClaimAnalysis.model_json_schema(),
        "stream": False,
        "options": {"temperature": 0.2},
    }
    resp = requests.post(
        f"{base_url.rstrip('/')}/api/chat",
        json=payload,
        timeout=120,
    )
    resp.raise_for_status()
    content = resp.json()["message"]["content"]
    return ClaimAnalysis.model_validate_json(content)


def answer_policy_ollama(
    model_name: str,
    policy_clause: str,
    question: str,
    base_url: str = DEFAULT_OLLAMA_URL,
) -> str:
    """Answer a policy question using the local Ollama chat endpoint."""
    payload = {
        "model": model_name,
        "messages": [{"role": "user", "content": build_policy_prompt(policy_clause, question)}],
        "stream": False,
        "options": {"temperature": 0.2},
    }
    resp = requests.post(
        f"{base_url.rstrip('/')}/api/chat",
        json=payload,
        timeout=120,
    )
    resp.raise_for_status()
    return resp.json()["message"]["content"] or "No response generated."


def analyse_claim_offline(claim_type: str, claim_text: str) -> ClaimAnalysis:
    """Rule-based offline claim extractor requiring no LLM or network connection."""
    text_lower = claim_text.lower()

    cost_match = re.search(
        r"(?:₹|rs\.?|inr|\$)\s?[\d,]+(?:\.\d{1,2})?", claim_text, flags=re.IGNORECASE
    )
    estimated_cost = cost_match.group(0).strip() if cost_match else "Not specified"

    date_match = re.search(
        r"\b(?:\d{1,2}\s+(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{4}"
        r"|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
        r"|yesterday|today|last night|last week|recently)\b",
        claim_text,
        flags=re.IGNORECASE,
    )
    incident_date = date_match.group(0).strip() if date_match else "Not specified"

    matched_damages = []
    for kw in DAMAGE_KEYWORDS:
        if kw in text_lower and not any(kw in existing for existing in matched_damages):
            matched_damages.append(kw)
    damage_or_issue = (
        ", ".join(item.capitalize() for item in matched_damages)
        if matched_damages
        else "Not specified"
    )

    missing_info: list[str] = []
    risk_indicators: list[str] = []

    if incident_date == "Not specified":
        missing_info.append("Exact incident date")
        risk_indicators.append("Incident date is missing from the claim description.")
    elif incident_date.lower() in {"yesterday", "today", "last night", "last week", "recently"}:
        missing_info.append("Exact calendar date of the incident")
        risk_indicators.append(
            f"Relative date ('{incident_date}') needs confirmation against official records."
        )

    if estimated_cost == "Not specified":
        missing_info.append("Estimated repair/claim cost")
        risk_indicators.append("No estimated claim amount was provided.")

    if any(
        phrase in text_lower
        for phrase in (
            "not yet submitted",
            "haven't submitted",
            "no invoice",
            "without invoice",
            "upload the itemized",
        )
    ):
        missing_info.append("Repair invoice / official bill")
        risk_indicators.append("Estimated cost is not yet supported by an official invoice.")
    elif not any(word in text_lower for word in ("invoice", "bill", "receipt")):
        missing_info.append("Repair invoice or supporting bill")
        risk_indicators.append("Supporting invoice or bill has not been mentioned.")

    if "health" not in claim_type.lower() and not any(
        word in text_lower for word in ("photo", "photograph", "picture", "image")
    ):
        missing_info.append("Supporting photographs or evidence")

    if not risk_indicators:
        risk_status = "Low risk"
        risk_indicators.append(
            "No immediate inconsistencies detected in text; verify attached documents."
        )
    elif len(risk_indicators) >= 3:
        risk_status = "High attention"
    else:
        risk_status = "Needs verification"

    short_category = claim_type.replace(" Insurance", "")
    if damage_or_issue != "Not specified":
        summary = f"{short_category} claim reporting {damage_or_issue.lower()}."
    else:
        summary = f"{short_category} claim submitted with limited detail requiring reviewer follow-up."

    next_step = (
        f"Request {', '.join(missing_info[:3]).lower()} before further claim processing."
        if missing_info
        else "Proceed to standard document verification with a human claims adjuster."
    )

    return ClaimAnalysis(
        claim_summary=summary,
        claim_type=short_category,
        damage_or_issue=damage_or_issue,
        estimated_cost=estimated_cost,
        incident_date=incident_date,
        missing_information=missing_info,
        risk_status=risk_status,
        risk_indicators=risk_indicators,
        suggested_next_step=next_step,
    )


def answer_policy_offline(policy_clause: str, question: str) -> str:
    """Clause-matching offline Q&A fallback requiring no LLM or network connection."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", policy_clause.strip()) if s.strip()]
    stop_words = {"what", "when", "does", "this", "that", "with", "from", "covered", "about"}
    q_words = {
        w for w in re.findall(r"[a-zA-Z]{3,}", question.lower()) if w not in stop_words
    }

    relevant = [s for s in sentences if any(w in s.lower() for w in q_words)]
    if not relevant:
        relevant = sentences[:2]

    response_lines = ["**Based on the provided policy clause:**"]
    for sentence in relevant:
        response_lines.append(f"- {sentence}")

    if any(word in policy_clause.lower() for word in ("exclusion", "subject to", "within")):
        response_lines.append(
            "\n**Important reminder:** Coverage depends on the stated conditions and policy exclusions. Please verify the full policy schedule."
        )
    return "\n".join(response_lines)


def analyse_claim_gemini(
    api_key: str, model_name: str, claim_type: str, claim_text: str
) -> ClaimAnalysis:
    """Call Google Gemini API with structured JSON schema output."""
    client = genai.Client(api_key=api_key.strip())
    response = client.models.generate_content(
        model=model_name,
        contents=build_claim_prompt(claim_type, claim_text),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ClaimAnalysis,
            temperature=0.2,
        ),
    )
    if response.parsed is not None:
        return response.parsed
    return ClaimAnalysis.model_validate_json(response.text)


def answer_policy_gemini(
    api_key: str, model_name: str, policy_clause: str, question: str
) -> str:
    """Answer a policy question using the Google Gemini API."""
    client = genai.Client(api_key=api_key.strip())
    response = client.models.generate_content(
        model=model_name,
        contents=build_policy_prompt(policy_clause, question),
        config=types.GenerateContentConfig(temperature=0.2),
    )
    return response.text or "No response generated."


def run_claim_analysis(config: dict, claim_type: str, claim_text: str) -> tuple[ClaimAnalysis, str]:
    """Dispatch claim analysis to the active engine and return (analysis, engine_label)."""
    if config["mode"] == MODE_OLLAMA:
        analysis = analyse_claim_ollama(
            config["ollama_model"], claim_type, claim_text, config["ollama_url"]
        )
        return analysis, f"Ollama ({config['ollama_model']})"
    if config["mode"] == MODE_OFFLINE:
        return analyse_claim_offline(claim_type, claim_text), "Built-in Offline NLP"

    analysis = analyse_claim_gemini(
        config["api_key"], config["gemini_model"], claim_type, claim_text
    )
    return analysis, f"Gemini ({config['gemini_model']})"


def run_policy_qa(config: dict, policy_clause: str, question: str) -> str:
    """Dispatch Policy Q&A to the active engine."""
    if config["mode"] == MODE_OLLAMA:
        return answer_policy_ollama(
            config["ollama_model"], policy_clause, question, config["ollama_url"]
        )
    if config["mode"] == MODE_OFFLINE:
        return answer_policy_offline(policy_clause, question)
    return answer_policy_gemini(
        config["api_key"], config["gemini_model"], policy_clause, question
    )
