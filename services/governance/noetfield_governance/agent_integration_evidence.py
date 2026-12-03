"""Public, bounded adapter to the pinned specialist. No model, network or database calls."""
import hashlib
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .machine_reference import SOURCE_COMMIT
from .machine_reference.reference_engineering import feature_coverage

router = APIRouter()
FEATURES = (
    "tool_schema_discovery", "happy_path", "invalid_input_case",
    "unauthorized_request_case", "error_handling", "deployment_instructions",
    "client_setup_instructions",
)
Feature = Literal[
    "tool_schema_discovery", "happy_path", "invalid_input_case",
    "unauthorized_request_case", "error_handling", "deployment_instructions",
    "client_setup_instructions",
]
OFFER_URL = "https://www.noetfield.com/engineering/?practice=agent-enablement&offer=agent-ready-api#project-enquiry"

class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Feature
    passed: StrictBool
    evidence_ref: str | None = Field(default=None, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")

class EvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observed: list[Observation] = Field(max_length=7)

def assess(value: EvidenceInput) -> dict:
    observed = [row.model_dump(exclude_none=True) for row in value.observed]
    required = [{"id": name} for name in FEATURES]
    payload = {"required": required, "observed": observed}
    result = feature_coverage(**payload)
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {
        "operation": "reference_feature_coverage",
        "execution": "COMPLETED",
        "source_commit": SOURCE_COMMIT,
        "input_sha256": digest,
        "independent_verification": False,
        "result": result,
        "offer_id": "agent-ready-api",
        "offer_url": OFFER_URL,
        "pricing_source": "https://www.noetfield.com/engineering/catalog.json",
    }

@router.post("/api/agent-integration-evidence-check", tags=["engineering"])
async def evidence_check(request: Request, response: Response) -> dict:
    # Enforce the actual body size, not just a client-supplied length.
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "JSON required")
    chunks = bytearray()
    async for chunk in request.stream():
        if len(chunks) + len(chunk) > 4096:
            raise HTTPException(413, "Request too large")
        chunks.extend(chunk)
    try:
        value = EvidenceInput.model_validate_json(bytes(chunks))
        result = assess(value)
    except (ValueError, TypeError):
        raise HTTPException(422, "Invalid or duplicate observations") from None
    response.headers["Cache-Control"] = "no-store"
    return result
