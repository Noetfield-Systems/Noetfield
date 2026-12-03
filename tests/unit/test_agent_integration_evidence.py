from fastapi import FastAPI
from fastapi.testclient import TestClient

from noetfield_governance.agent_integration_evidence import FEATURES, router

app = FastAPI()
app.include_router(router)
client = TestClient(app)
URL = "/api/agent-integration-evidence-check"


def test_real_pinned_machine_and_paid_upgrade():
    observed = [
        {"id": FEATURES[0], "passed": True, "evidence_ref": "test:01"},
        {"id": FEATURES[1], "passed": True},
        {"id": FEATURES[2], "passed": False, "evidence_ref": "test:03"},
    ]
    res = client.post(URL, json={"observed": observed})
    assert res.status_code == 200
    data = res.json()
    assert data["operation"] == "reference_feature_coverage"
    assert data["execution"] == "COMPLETED"
    assert data["source_commit"] == "aefca75022aa044e9ca169f84cac3a08b3c556e6"
    assert data["independent_verification"] is False
    assert data["result"]["coverage"] == 1 / 7
    assert data["result"]["missing"] == list(FEATURES[1:])
    assert len(data["input_sha256"]) == 64
    assert data["offer_id"] == "agent-ready-api"
    assert "offer=agent-ready-api" in data["offer_url"]
    assert res.headers["cache-control"] == "no-store"
    assert client.post(URL, json={"observed": observed}).json()["input_sha256"] == data["input_sha256"]


def test_missing_evidence_and_full_coverage():
    assert client.post(URL, json={"observed": []}).json()["result"]["coverage"] == 0
    observed = [{"id": item, "passed": True, "evidence_ref": "test:1"} for item in FEATURES]
    assert client.post(URL, json={"observed": observed}).json()["result"]["coverage"] == 1


def test_reject_unknown_operation_duplicate_invalid_and_oversize():
    row = {"id": FEATURES[0], "passed": True}
    for body in [
        {"observed": [row, row]},
        {"observed": [{"id": "arbitrary", "passed": True}]},
        {"observed": [{"id": FEATURES[0], "passed": "true"}]},
        {"observed": [{"id": FEATURES[0], "passed": True, "evidence_ref": "https://private.example"}]},
        {"observed": [], "operation": "arbitrary"},
    ]:
        assert client.post(URL, json=body).status_code == 422
    assert client.post(URL, content="x" * 4097, headers={"Content-Type": "application/json"}).status_code == 413
    assert client.post(URL, content="not json").status_code == 415
