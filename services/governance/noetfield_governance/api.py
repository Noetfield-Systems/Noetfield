"""FastAPI entrypoint for the Noetfield backend runtime core."""

import asyncio
import hmac
from noetfield_governance.operator_google_auth import google_operator_configured, verify_google_operator
import logging
import os
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from noetfield_config import CANONICAL_INTAKE_EMAIL, COMPLIANCE_REMEDIATION_TIP

from fastapi import BackgroundTasks, Body, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from noetfield_governance.chatbot_knowledge import knowledge_context_stats
from noetfield_governance.chat_errors import ChatAPIError, ChatConfigurationError
from noetfield_governance.public_chat_intelligence import (
    analyze_public_chat_intent,
    build_decision_path,
    evaluate_intent_alignment,
)
from noetfield_governance.public_chat import answer_public_question, resolve_chat_provider
from noetfield_governance.public_chat_copy import public_chat_greeting_payload
from noetfield_governance.public_chat_telemetry import (
    PublicChatTelemetrySettings,
    build_public_chat_event,
    conversation_state_for_session,
    hash_identifier,
    monotonic_ms,
    record_public_chat_event,
    telemetry_stats,
)
from noetfield_governance import intake_repository, redis_runtime
from noetfield_governance.connect_desk_auth import (
    COOKIE_NAME as CONNECT_DESK_COOKIE,
    LONG_SESSION_SECONDS as CONNECT_DESK_LONG_TTL,
    check_origin as check_connect_desk_origin,
    csrf_token as connect_desk_csrf,
    issue_session as issue_connect_desk_session,
    require_session as require_connect_desk_session,
    validate_session as validate_connect_desk_session,
)

from noetfield_governance.opportunity_desk import triage_connect_record
from noetfield_governance.connect_due_worker import (
    start_scheduler as start_connect_due_scheduler,
    stop_scheduler as stop_connect_due_scheduler,
    get_worker as get_connect_due_worker,
)
from noetfield_governance.connect_bridge_reconciler import (
    start_scheduler as start_connect_bridge_reconciler,
    stop_scheduler as stop_connect_bridge_reconciler,
    get_worker as get_connect_bridge_reconciler,
)
from noetfield_governance.corporate_revenue_loop import (
    start_scheduler as start_corporate_revenue_scheduler,
    stop_scheduler as stop_corporate_revenue_scheduler,
    get_worker as get_corporate_revenue_worker,
)
from noetfield_governance.corporate_discovery_scheduler import (
    start_scheduler as start_corporate_discovery_scheduler,
    stop_scheduler as stop_corporate_discovery_scheduler,
    latest as corporate_discovery_status,
    run_once as run_corporate_discovery_once,
)
from noetfield_governance.company_os_connect_readback import readback as readback_connect_company_os
from noetfield_governance.connect_relationship import project_relationship
from noetfield_governance.intake_notify import (
    intake_email_configured,
    notify_ops_inbox,
    notify_ops_webhook,
    notify_submitter_ack,
    send_connect_invitation,
)
from noetfield_governance.analytics_store import (
    InMemoryAnalyticsStore,
    PostgresAnalyticsStore,
    build_analytics_event,
)
from noetfield_governance.gmail_sweep_worker import (
    get_gmail_sweep_worker,
    init_gmail_sweep_worker,
    settings_from_platform as gmail_sweep_settings_from_platform,
    start_gmail_sweep_scheduler,
    stop_gmail_sweep_scheduler,
)
from noetfield_governance.signal_triage_worker import (
    get_signal_triage_worker,
    init_signal_triage_worker,
    settings_from_platform as signal_triage_settings_from_platform,
    start_signal_triage_scheduler,
    stop_signal_triage_scheduler,
)
from noetfield_governance.workforce_connect_bridge import (
    deliver as deliver_connect_to_workforce,
    probe as probe_connect_workforce,
    eligible as eligible_connect_for_workforce,
    readback_case as readback_connect_workforce,
    handoff_case as handoff_connect_workforce,
)
from noetfield_governance.intake_test import is_test_intake
from noetfield_governance.public_intake import emit_enterprise_intake_motor_receipt, submit_intake
from noetfield_governance.sandbox_service import (
    build_board_export_pdf,
    provision_sandbox,
    sandbox_evaluate,
    sandbox_factory_demo,
    sandbox_health,
    get_sandbox_session,
    update_sandbox_session,
)
from noetfield_governance.telegram_client import (
    TelegramAPIError,
    TelegramConfigurationError,
    get_me,
    get_webhook_info,
    set_my_commands,
    set_webhook,
    summarize_webhook_info,
)
from noetfield_governance.telegram_commands import BOT_COMMANDS
from noetfield_governance.telegram_webhook import handle_telegram_update

from noetfield_events import EventType, build_event
from noetfield_types import Actor, ActorType

from noetfield_config import get_settings
from noetfield_copilot_governance import (
    CopilotGovernanceCommand,
    CopilotGovernanceDemoRuntime,
    InMemoryCopilotGovernanceRunStore,
    PostgresCopilotGovernanceRunStore,
)
from noetfield_events import (
    AsyncEventBus,
    EventReplayCursor,
    PostgresDeadLetterStore,
    PostgresEventStore,
    event_catalog,
)
from noetfield_factories import (
    AmlFactoryRunRequest,
    CopilotFactoryRunRequest,
    FactoryStatus,
    FactoryValidationError,
    LegalFactoryRunRequest,
    TrustBriefFactoryRunRequest,
    catalog_factory_entries,
    get_factory_runner,
    is_factory_live,
    list_factory_ids,
    load_factory_catalog,
    load_platform_catalog,
    load_tier_catalog,
)
from noetfield_aml_trace import AmlGovernanceTraceCommand, AmlGovernanceTraceRuntime
from noetfield_legal_review import LegalReviewCommand, LegalReviewRuntime
from noetfield_trust_brief import TrustBriefDiligenceCommand, TrustBriefDiligenceRuntime
from noetfield_governance.golden_edge_v3 import (
    GoldenEdgeEvaluateRequest,
    GoldenEdgeV3Engine,
)
from noetfield_governance.governance_rid import generate_rid, normalize_rid
from noetfield_governance.governance_v1 import GovernanceV1Deps, router as governance_v1_router
from noetfield_governance.onchain_community import router as onchain_community_router, close_community_pool
from noetfield_governance.pilot_key_store import InMemoryPilotKeyStore, PostgresPilotKeyStore
from noetfield_governance.pilot_keys_admin import router as pilot_keys_admin_router
from noetfield_governance.trust_ledger import (
    InMemoryTrustLedgerStore,
    PostgresTrustLedgerStore,
    TrustLedgerDeps,
    router as trust_ledger_router,
)
from noetfield_governance.governance_webhooks import GovernanceWebhookDispatcher
from noetfield_governance.public_openapi import install_public_openapi
from noetfield_governance.runtime import (
    ApprovalDecision,
    GovernanceActionCommand,
    GovernanceRuntime,
    HumanApprovalQueue,
    PostgresApprovalQueueStore,
)
from noetfield_graph import (
    GraphMutationCommand,
    InMemoryGraphReflectionStore,
    InMemoryGraphStore,
    LiveGraphMutationEngine,
    PostgresGraphReflectionStore,
    PostgresGraphStore,
    TemporalGraphReflectionCycle,
)
from noetfield_inspectors import (
    InMemoryInspectorRunStore,
    InspectorCollaborationCommand,
    InspectorCollaborationRuntime,
    InspectorExecutionLoop,
    LeadScoutInspector,
    OpportunityHunterInspector,
    PostgresInspectorRunStore,
    ThreatMonitorInspector,
)
from noetfield_ledger import AuditLedgerRuntime, InMemoryAuditLedgerStore, PostgresAuditLedgerStore
from noetfield_signals import (
    InMemorySignalStore,
    IngestSignalCommand,
    PostgresSignalStore,
    SignalIngestionPipeline,
)
from noetfield_workflow import (
    InMemoryWorkflowStore,
    PostgresWorkflowStore,
    WorkflowInstance,
    WorkflowStateMachine,
    WorkflowTransitionCommand,
)

settings = get_settings()
logger = logging.getLogger("noetfield.governance.api")

chat_telemetry_settings = PublicChatTelemetrySettings(
    enabled=settings.public_chat_telemetry_enabled,
    path=settings.public_chat_telemetry_path,
    max_chars=settings.public_chat_telemetry_max_chars,
)


def deploy_git_sha() -> str | None:
    for key in ("GIT_SHA", "RAILWAY_GIT_COMMIT_SHA", "VERCEL_GIT_COMMIT_SHA"):
        value = (os.environ.get(key) or "").strip()
        if value:
            return value
    stamp = Path(__file__).resolve().parents[3] / ".deploy_git_sha"
    if stamp.is_file():
        value = stamp.read_text(encoding="utf-8").strip()
        if value:
            return value
    return None


app = FastAPI(
    title="Noetfield Platform API",
    version="0.4.0",
    description="Backend runtime core for governed ambient intelligence.",
)

install_public_openapi(app)
app.include_router(governance_v1_router)
app.include_router(onchain_community_router)
app.include_router(trust_ledger_router)
app.include_router(pilot_keys_admin_router)
# Separate internal business email transport; no public email-sending route.
from noetfield_governance.company_os_email_relay import router as company_os_email_relay_router
app.include_router(company_os_email_relay_router)
from noetfield_governance.agent_integration_evidence import router as agent_integration_evidence_router
app.include_router(agent_integration_evidence_router)
from noetfield_governance.private_migration import router as private_migration_router
app.include_router(private_migration_router)

_cors_origins = [
    o.strip()
    for o in settings.public_chat_cors_origins.split(",")
    if o.strip()
]
_cors_origins = sorted(set(_cors_origins) | {"https://www.noetfield.com", "https://noetfield.com"})
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-Admin-Secret", "X-API-Key"],
    )

_REPO_ROOT = Path(__file__).resolve().parents[3]
_ASSETS_DIR = _REPO_ROOT / "assets"
if _ASSETS_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=_ASSETS_DIR), name="noetfield-assets")

postgres_mode = settings.runtime_event_store == "postgres"

event_store = PostgresEventStore(settings.database_url) if postgres_mode else None
dead_letter_store = PostgresDeadLetterStore(settings.database_url) if postgres_mode else None
event_bus = AsyncEventBus(event_store=event_store, dead_letter_store=dead_letter_store)

signal_store = PostgresSignalStore(settings.database_url) if postgres_mode else InMemorySignalStore()
graph_store = PostgresGraphStore(settings.database_url) if postgres_mode else InMemoryGraphStore()
audit_store = (
    PostgresAuditLedgerStore(settings.database_url) if postgres_mode else InMemoryAuditLedgerStore()
)
workflow_store = PostgresWorkflowStore(settings.database_url) if postgres_mode else InMemoryWorkflowStore()
inspector_store = (
    PostgresInspectorRunStore(settings.database_url) if postgres_mode else InMemoryInspectorRunStore()
)
approval_queue = PostgresApprovalQueueStore(settings.database_url) if postgres_mode else HumanApprovalQueue()
reflection_store = (
    PostgresGraphReflectionStore(settings.database_url) if postgres_mode else InMemoryGraphReflectionStore()
)
copilot_run_store = (
    PostgresCopilotGovernanceRunStore(settings.database_url)
    if postgres_mode
    else InMemoryCopilotGovernanceRunStore()
)
analytics_store = (
    PostgresAnalyticsStore(settings.database_url) if postgres_mode else InMemoryAnalyticsStore()
)

_pilot_key_pepper = (
    settings.event_integrity_secret.get_secret_value()
    if settings.event_integrity_secret
    else "replace-with-kms-managed-secret"
)
pilot_key_store = (
    PostgresPilotKeyStore(settings.database_url, pepper=_pilot_key_pepper)
    if postgres_mode
    else InMemoryPilotKeyStore(pepper=_pilot_key_pepper)
)
app.state.pilot_key_store = pilot_key_store

audit_runtime = AuditLedgerRuntime(store=audit_store)
signal_pipeline = SignalIngestionPipeline(event_bus=event_bus, store=signal_store)
graph_mutations = LiveGraphMutationEngine(event_bus=event_bus, store=graph_store)
graph_reflections = TemporalGraphReflectionCycle(
    event_bus=event_bus, store=graph_store, reflection_store=reflection_store
)
governance_runtime = GovernanceRuntime(event_bus=event_bus, approvals=approval_queue)
workflow_state_machine = WorkflowStateMachine(store=workflow_store, event_bus=event_bus)

inspector_runtime = InspectorCollaborationRuntime(event_bus=event_bus)
inspector_runtime.register(OpportunityHunterInspector())
inspector_runtime.register(ThreatMonitorInspector())
inspector_runtime.register(LeadScoutInspector())
inspector_execution_loop = InspectorExecutionLoop(runtime=inspector_runtime, store=inspector_store)

golden_edge_v3 = GoldenEdgeV3Engine(governance_runtime=governance_runtime)

copilot_demo_runtime = CopilotGovernanceDemoRuntime(
    signal_pipeline=signal_pipeline,
    graph_mutations=graph_mutations,
    graph_reflections=graph_reflections,
    workflow_state_machine=workflow_state_machine,
    governance_runtime=governance_runtime,
    golden_edge=golden_edge_v3,
    inspector_execution_loop=inspector_execution_loop,
    run_store=copilot_run_store,
)

trust_brief_runtime = TrustBriefDiligenceRuntime(
    signal_pipeline=signal_pipeline,
    graph_mutations=graph_mutations,
    graph_reflections=graph_reflections,
    workflow_state_machine=workflow_state_machine,
    governance_runtime=governance_runtime,
    golden_edge=golden_edge_v3,
    inspector_execution_loop=inspector_execution_loop,
)

legal_review_runtime = LegalReviewRuntime(
    signal_pipeline=signal_pipeline,
    graph_mutations=graph_mutations,
    graph_reflections=graph_reflections,
    workflow_state_machine=workflow_state_machine,
    governance_runtime=governance_runtime,
    golden_edge=golden_edge_v3,
    inspector_execution_loop=inspector_execution_loop,
)

aml_trace_runtime = AmlGovernanceTraceRuntime(
    signal_pipeline=signal_pipeline,
    graph_mutations=graph_mutations,
    graph_reflections=graph_reflections,
    workflow_state_machine=workflow_state_machine,
    governance_runtime=governance_runtime,
    golden_edge=golden_edge_v3,
    inspector_execution_loop=inspector_execution_loop,
)


def _factory_runner_for(factory_id: str):
    return get_factory_runner(
        factory_id,
        demo_runtime=copilot_demo_runtime,
        trust_brief_runtime=trust_brief_runtime,
        legal_review_runtime=legal_review_runtime,
        aml_trace_runtime=aml_trace_runtime,
        event_bus=event_bus,
        audit_store=audit_store,
        graph_store=graph_store,
        governance_runtime=governance_runtime,
    )

governance_webhooks = GovernanceWebhookDispatcher.from_settings(
    settings.governance_webhook_urls,
    settings.governance_webhook_secret,
)
trust_ledger_store: InMemoryTrustLedgerStore | PostgresTrustLedgerStore = (
    PostgresTrustLedgerStore(settings.database_url)
    if postgres_mode
    else InMemoryTrustLedgerStore()
)
app.state.governance_v1_deps = GovernanceV1Deps(
    engine=golden_edge_v3,
    event_bus=event_bus,
    audit_store=audit_store,
    webhooks=governance_webhooks,
    signal_pipeline=signal_pipeline,
)
app.state.trust_ledger_deps = TrustLedgerDeps(store=trust_ledger_store)


class ApprovalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    organization_id: UUID
    decision: ApprovalDecision


class ReflectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    organization_id: UUID


class WebhookIngestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    organization_id: UUID
    payload: dict[str, object]
    actor_id: str = "webhook-ingestion"


class ManualIngestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    organization_id: UUID
    signal_type: str = "manual_signal"
    payload: dict[str, object]
    submitted_by: str


async def _bootstrap_corporate_crm() -> None:
    """Initialize and independently read back real corporate CRM tables on Railway.

    CRM initialization must not take unrelated Platform API routes offline if its
    database migration fails; the failure is visible in private readiness and
    production logs instead of pretending that leads or accounts exist.
    """
    app.state.corporate_crm_ready = False
    if os.getenv("NOETFIELD_CORPORATE_CRM_BOOTSTRAP_ENABLED", "") != "1":
        return
    import asyncpg
    from noetfield_governance.commercial_pipeline import _database_url
    from noetfield_governance.corporate_crm import schema

    db = None
    try:
        db = await asyncpg.connect(_database_url(settings), timeout=15)
        await schema(db)
        summary = await db.fetchrow(
            """SELECT
              (SELECT count(*)::int FROM noetfield.corp_crm_accounts) AS accounts,
              (SELECT count(*)::int FROM noetfield.corp_crm_deals) AS deals,
              (SELECT count(*)::int FROM noetfield.corp_crm_activities) AS activities"""
        )
        app.state.corporate_crm_ready = True
        logging.getLogger("uvicorn.error").info(
            "noetfield_corporate_crm_schema=READY accounts=%s deals=%s activities=%s",
            summary["accounts"], summary["deals"], summary["activities"],
        )
    except Exception:
        logging.getLogger("uvicorn.error").exception("noetfield_corporate_crm_schema=FAILED")
    finally:
        if db is not None:
            await db.close()


@app.on_event("startup")
async def startup_platform() -> None:
    await intake_repository.init_intake_repository(settings)
    await _bootstrap_corporate_crm()
    capture_batch=os.getenv("NF_CORPORATE_CAPTURE_IMPORT_JSON","").strip()
    if capture_batch and app.state.corporate_crm_ready:
        # A bounded operator import, not an autonomous recurring job.
        from noetfield_governance.corporate_engineering_proposals import import_configured_capture_batch
        try:
            receipt=await asyncio.wait_for(import_configured_capture_batch(settings,capture_batch),timeout=45)
            logging.getLogger("uvicorn.error").warning("CORPORATE_CAPTURE_IMPORT_RECEIPT %s",receipt)
        except Exception as exc:
            logging.getLogger("uvicorn.error").error("CORPORATE_CAPTURE_IMPORT_FAILED %s",type(exc).__name__)
    await redis_runtime.connect(
        settings.redis_url,
        enabled=settings.redis_sessions_enabled,
    )
    await event_bus.subscribe(name="audit-ledger-runtime", event_types={"*"}, handler=audit_runtime.record_event)
    await init_gmail_sweep_worker(
        settings=settings,
        signal_pipeline=signal_pipeline,
        database_url=settings.database_url,
    )
    await start_gmail_sweep_scheduler(settings)
    if len(os.getenv("NOETFIELD_MAILBOX_BRIDGE_TOKEN", "")) >= 32:
        asyncio.create_task(_mailbox_bridge_boot_probe())
    if len(os.getenv("WORKFORCE_CONNECT_BRIDGE_KEY", "")) >= 32:
        asyncio.create_task(_workforce_connect_bridge_boot_probe())
    await init_signal_triage_worker(
        settings=settings,
        database_url=settings.database_url,
    )
    await start_signal_triage_scheduler(settings)
    await start_connect_due_scheduler(settings)
    await start_connect_bridge_reconciler(settings)
    await start_corporate_revenue_scheduler(settings)
    await start_corporate_discovery_scheduler(settings)
    # Always wire a store (Postgres in prod; in-memory for staging/tests).
    app.state.pilot_key_store = pilot_key_store
    connect = getattr(pilot_key_store, "connect", None)
    if connect is not None:
        await connect()


@app.on_event("shutdown")
async def shutdown_runtime() -> None:
    await stop_gmail_sweep_scheduler()
    await stop_signal_triage_scheduler()
    await stop_connect_due_scheduler()
    await stop_connect_bridge_reconciler()
    await stop_corporate_revenue_scheduler()
    await stop_corporate_discovery_scheduler()
    await intake_repository.close_intake_repository()
    await close_community_pool()
    await redis_runtime.close()
    stores = [
        event_store,
        dead_letter_store,
        signal_store,
        graph_store,
        audit_store,
        workflow_store,
        inspector_store,
        approval_queue,
        reflection_store,
        copilot_run_store,
        pilot_key_store,
    ]
    for store in stores:
        close = getattr(store, "close", None)
        if close is not None:
            await close()


@app.get("/health", tags=["system"], include_in_schema=True)
async def health() -> dict[str, object]:
    return {
        "status": "ok",
        "service": "noetfield-platform",
        "git_sha": deploy_git_sha(),
        "runtime": "phase-3.1-backend-core",
        "golden_edge": "v3",
        "control_plane": "v1",
        "governance_api": "/api/v1/governance",
        "policy_packs": ["copilot-governance-v1", "bank-pilot-v1"],
        "system_of_record": "postgresql" if postgres_mode else "memory-test-mode",
        "supabase_authority": "optional-tooling-only",
        "intake_storage": intake_repository.storage_label(),
        "redis_sessions": redis_runtime.is_enabled(),
    }


@app.get("/api/status", tags=["system"], include_in_schema=True)
async def api_status() -> dict[str, object]:
    """Institutional status summary for www status page and monitors."""
    eco = await ecosystem_health()
    return {
        "service": "noetfield-platform",
        "status": "operational" if eco.get("ok") else "degraded",
        "status_page": settings.public_status_page_url,
        "legal": "https://www.noetfield.com/legal/",
        "ecosystem": eco,
        "governance_pilot_auth_required": settings.governance_pilot_auth_required,
        "openapi": "/openapi.json",
        "public_docs": "https://www.noetfield.com/docs/api/",
    }


@app.post("/v3/evaluate", tags=["golden-edge-v3"], include_in_schema=False)
async def golden_edge_evaluate(request: GoldenEdgeEvaluateRequest) -> dict[str, object]:
    result = await golden_edge_v3.evaluate(request)
    actor = Actor(
        actor_type=request.actor_type,
        actor_id=request.actor_id,
        display_name=request.actor_id,
    )
    await event_bus.publish(
        build_event(
            event_type=EventType.POLICY_EVALUATED,
            tenant_id=request.tenant_id,
            organization_id=request.organization_id,
            actor=actor,
            source_service="golden-edge-v3",
            entity_type=request.resource_type,
            entity_id=request.resource_id,
            payload={
                "decision": result.decision.value,
                "allowed": result.allowed,
                "reason": result.reason,
                "reason_code": result.reason_code,
                "policy_refs": result.policy_refs,
                "console": "governance-console-v1",
            },
        )
    )
    if result.decision.value == "REJECT":
        logger.warning(
            "governance_evaluation_anomaly decision=REJECT tenant_id=%s action=%s resource=%s/%s reason_code=%s %s intake=%s",
            request.tenant_id,
            request.action,
            request.resource_type,
            request.resource_id,
            result.reason_code,
            COMPLIANCE_REMEDIATION_TIP,
            CANONICAL_INTAKE_EMAIL,
        )
        await event_bus.publish(
            build_event(
                event_type=EventType.GOVERNANCE_VETOED,
                tenant_id=request.tenant_id,
                organization_id=request.organization_id,
                actor=actor,
                source_service="golden-edge-v3",
                entity_type=request.resource_type,
                entity_id=request.resource_id,
                payload={
                    "reason": result.reason,
                    "reason_code": result.reason_code,
                    "compliance_remediation_email": CANONICAL_INTAKE_EMAIL,
                    "compliance_remediation_tip": COMPLIANCE_REMEDIATION_TIP,
                },
            )
        )
    elif result.decision.value == "REQUIRE_HUMAN_REVIEW":
        logger.info(
            "governance_evaluation_review_required tenant_id=%s action=%s intake=%s",
            request.tenant_id,
            request.action,
            CANONICAL_INTAKE_EMAIL,
        )
    return result.model_dump(mode="json")


@app.get("/v3/ledger", tags=["golden-edge-v3"], include_in_schema=False)
async def golden_edge_ledger(tenant_id: UUID | None = None, limit: int = 100) -> dict[str, object]:
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 500")
    records = await audit_store.list_entries(tenant_id=tenant_id, limit=limit)
    return {
        "source": "audit_log",
        "immutable": True,
        "count": len(records),
        "entries": [record.model_dump(mode="json") for record in records],
    }


_CONSOLE_HTML = Path(__file__).resolve().parent / "static" / "governance-console-v1.html"


@app.get("/console", tags=["governance-console-v1"], include_in_schema=False)
@app.get("/", tags=["governance-console-v1"], include_in_schema=False)
async def governance_console_v1() -> FileResponse:
    if not _CONSOLE_HTML.is_file():
        raise HTTPException(status_code=503, detail="Governance Evaluation Interface assets missing")
    return FileResponse(_CONSOLE_HTML, media_type="text/html")


@app.post("/v3/agent-loop", tags=["golden-edge-v3"], include_in_schema=False)
async def golden_edge_agent_loop(request: GoldenEdgeEvaluateRequest) -> dict[str, object]:
    result = await golden_edge_v3.agent_loop(request)
    return result.model_dump(mode="json")


@app.get("/events/catalog", tags=["events"], include_in_schema=False)
async def events_catalog() -> dict[str, dict[str, str]]:
    return event_catalog()


@app.get("/events/replay", tags=["events"], include_in_schema=False)
async def replay_events(after_sequence: int = 0, event_type: str = "*") -> list[dict[str, object]]:
    events = await event_bus.replay(
        EventReplayCursor(after_sequence=after_sequence, event_types=frozenset({event_type}))
    )
    return [event.model_dump(mode="json") for event in events]


@app.post("/ingestion/manual", tags=["ingestion"], include_in_schema=False)
async def ingest_manual(request: ManualIngestionRequest) -> dict[str, object]:
    signal, trace = await signal_pipeline.ingest(
        IngestSignalCommand(
            tenant_id=request.tenant_id,
            organization_id=request.organization_id,
            signal_type=request.signal_type,
            payload=request.payload,
            provenance={"ingestion": "manual"},
            actor_id=request.submitted_by,
        )
    )
    return {"signal": signal.model_dump(mode="json"), "trace": trace}


@app.post("/ingestion/webhook/{source_name}", tags=["ingestion"], include_in_schema=False)
async def ingest_webhook(source_name: str, request: WebhookIngestionRequest) -> dict[str, object]:
    signal, trace = await signal_pipeline.ingest(
        IngestSignalCommand(
            tenant_id=request.tenant_id,
            organization_id=request.organization_id,
            signal_type="webhook_signal",
            payload=request.payload,
            provenance={"ingestion": "webhook", "source_name": source_name},
            actor_id=request.actor_id,
        )
    )
    return {"signal": signal.model_dump(mode="json"), "trace": trace}


@app.post("/signals/ingest", tags=["signals"], include_in_schema=False)
async def ingest_signal(command: IngestSignalCommand) -> dict[str, object]:
    signal, trace = await signal_pipeline.ingest(command)
    return {"signal": signal.model_dump(mode="json"), "trace": trace}


@app.post("/graph/relationships/mutate", tags=["graph"], include_in_schema=False)
async def mutate_relationship(command: GraphMutationCommand) -> dict[str, object]:
    result = await graph_mutations.mutate_relationship(command)
    return result.model_dump(mode="json")


@app.post("/graph/reflections/run", tags=["graph"], include_in_schema=False)
async def run_graph_reflection(request: ReflectionRequest) -> dict[str, object]:
    result = await graph_reflections.run(request.tenant_id, request.organization_id)
    return result.model_dump(mode="json")


@app.post("/workflows/start", tags=["workflow"], include_in_schema=False)
async def start_workflow(workflow: WorkflowInstance) -> dict[str, object]:
    result = await workflow_state_machine.start(workflow)
    return result.model_dump(mode="json")


@app.post("/workflows/transition", tags=["workflow"], include_in_schema=False)
async def transition_workflow(command: WorkflowTransitionCommand) -> dict[str, object]:
    result = await workflow_state_machine.transition(command)
    return result.model_dump(mode="json")


@app.post("/governance/execute", tags=["governance"], include_in_schema=False)
async def execute_governance(command: GovernanceActionCommand) -> dict[str, object]:
    result = await governance_runtime.execute(command)
    return result.model_dump(mode="json")


@app.get("/approvals", tags=["governance"], include_in_schema=False)
async def list_approvals(tenant_id: UUID | None = None) -> list[dict[str, object]]:
    approvals = await approval_queue.list_pending(tenant_id)
    return [approval.model_dump(mode="json") for approval in approvals]


@app.post("/approvals/decide", tags=["governance"], include_in_schema=False)
async def decide_approval(request: ApprovalDecisionRequest) -> dict[str, object]:
    trace = await governance_runtime.decide_approval(
        tenant_id=request.tenant_id,
        organization_id=request.organization_id,
        decision=request.decision,
    )
    return {"trace": trace}


@app.post("/inspectors/collaborate", tags=["inspectors"], include_in_schema=False)
async def collaborate_inspectors(command: InspectorCollaborationCommand) -> dict[str, object]:
    result = await inspector_runtime.run(command)
    return result.model_dump(mode="json")


@app.post("/inspectors/execute", tags=["inspectors"], include_in_schema=False)
async def execute_inspectors(command: InspectorCollaborationCommand) -> dict[str, object]:
    result = await inspector_execution_loop.run_once(command)
    return result.model_dump(mode="json")


@app.post("/use-cases/copilot-governance/demo", tags=["copilot-governance"], include_in_schema=False)
async def run_copilot_governance_demo(command: CopilotGovernanceCommand) -> dict[str, object]:
    result = await copilot_demo_runtime.run(command)
    return result.model_dump(mode="json")


@app.get("/factories", tags=["factories"])
async def list_factories() -> dict[str, object]:
    catalog = load_factory_catalog()
    factories = []
    for entry in catalog_factory_entries():
        factories.append(
            {
                "id": entry["id"],
                "name": entry.get("name"),
                "tier": entry.get("tier"),
                "capability": entry.get("capability"),
                "sku": entry.get("sku"),
                "status": entry.get("status"),
                "route": entry.get("route"),
                "visibility": entry.get("visibility"),
                "callable": entry.get("status") == "live",
            }
        )
    return {
        "catalog_version": catalog.get("catalog_version"),
        "platform_layers": catalog.get("platform_layers"),
        "live_factories": list_factory_ids(),
        "factories": factories,
    }


@app.get("/catalog/platform", tags=["catalog"])
async def catalog_platform() -> dict[str, object]:
    return load_platform_catalog()


@app.get("/catalog/tiers", tags=["catalog"])
async def catalog_tiers() -> dict[str, object]:
    tier_catalog = load_tier_catalog()
    factory_catalog = load_factory_catalog()
    return {
        "catalog_version": tier_catalog.get("catalog_version"),
        "allowed_gtm_skus": tier_catalog.get("allowed_gtm_skus"),
        "tiers": tier_catalog.get("tiers"),
        "factory_catalog_entries": tier_catalog.get("factory_catalog_entries"),
        "platform_layers": factory_catalog.get("platform_layers"),
        "platform_layer_anchors": factory_catalog.get("platform_layer_anchors"),
    }


@app.post("/factories/{factory_id}/run", tags=["factories"])
async def run_factory(
    factory_id: str,
    response: Response,
    body: dict[str, Any] = Body(...),
    x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
) -> dict[str, object]:
    if not is_factory_live(factory_id):
        raise HTTPException(status_code=404, detail=f"Factory not live or unknown: {factory_id}")

    runner = _factory_runner_for(factory_id)
    try:
        if factory_id == "copilot_governance_readiness_v1":
            command = CopilotGovernanceCommand.model_validate(body)
            result = await runner.run(
                CopilotFactoryRunRequest(command=command, source_request_id=x_request_id)
            )
        elif factory_id == "trust_brief_diligence_v1":
            command = TrustBriefDiligenceCommand.model_validate(body)
            result = await runner.run(
                TrustBriefFactoryRunRequest(command=command, source_request_id=x_request_id)
            )
        elif factory_id == "legal_review_v1":
            command = LegalReviewCommand.model_validate(body)
            result = await runner.run(
                LegalFactoryRunRequest(command=command, source_request_id=x_request_id)
            )
        elif factory_id == "aml_governance_trace_v1":
            command = AmlGovernanceTraceCommand.model_validate(body)
            result = await runner.run(
                AmlFactoryRunRequest(command=command, source_request_id=x_request_id)
            )
        else:
            raise HTTPException(status_code=404, detail=f"Factory runner not wired: {factory_id}")
    except FactoryValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload = result.model_dump(mode="json")
    if result.factory_status == FactoryStatus.VETOED:
        raise HTTPException(status_code=403, detail=payload)
    if result.factory_status == FactoryStatus.PENDING_APPROVAL:
        response.status_code = 202
    return payload


class PublicChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=2000)
    session_id: str | None = Field(default=None, max_length=64)


class PublicChatResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reply: str
    provider: str
    citations: list[str] = Field(default_factory=list)
    intake_email: str = CANONICAL_INTAKE_EMAIL


class PublicIntakeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization: str = Field(..., min_length=1, max_length=200)
    contact_email: str = Field(..., min_length=3, max_length=254)
    message: str = Field(..., min_length=1, max_length=8000)
    contact_name: str | None = Field(default=None, max_length=120)
    request_id: str | None = Field(default=None, max_length=64)
    sku: Literal["trust_brief", "copilot", "bank_pilot", "general"] = "trust_brief"
    vector: str = Field(default="web-intake", max_length=120)
    source: Literal["web", "telegram", "api"] = "web"
    metadata: dict[str, object] = Field(default_factory=dict)


class PublicIntakeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool = True
    intake_id: str
    request_id: str | None
    intake_email: str = CANONICAL_INTAKE_EMAIL
    message: str = "Intake recorded. Operations notified asynchronously — follow-up via email within one business day."
    deduped: bool = False
    intake_kind: Literal["lead", "test"] = "lead"
    telegram_skipped_probe: bool | None = None
    intake_persisted: bool | None = None
    dedupe_checked: bool | None = None
    telegram_mode: Literal["lead", "receipt_only"] | None = None


class PublicAnalyticsEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_name: str = Field(..., min_length=2, max_length=80, pattern=r"^[a-z0-9_.:-]+$")
    request_id: str | None = Field(default=None, max_length=64)
    session_id: str | None = Field(default=None, max_length=96)
    page_path: str | None = Field(default=None, max_length=512)
    page_url: str | None = Field(default=None, max_length=1000)
    referrer: str | None = Field(default=None, max_length=1000)
    utm_source: str | None = Field(default=None, max_length=120)
    utm_medium: str | None = Field(default=None, max_length=120)
    utm_campaign: str | None = Field(default=None, max_length=180)
    component: str | None = Field(default=None, max_length=160)
    metadata: dict[str, object] = Field(default_factory=dict)


class PublicAnalyticsEventResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool = True
    event_id: str


class SandboxProvisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(..., min_length=3, max_length=254)
    org: str | None = Field(default=None, max_length=200)


class SandboxSessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_token: str
    tenant_id: str
    email: str
    org: str
    api_key_preview: str
    mode: Literal["observe"]
    evaluates_used: int
    evaluates_limit: int
    created_at: str
    expires_at: str
    trial_step: int
    m365_connected: bool
    last_rid: str | None = None
    factory_demos_run: list[str] = Field(default_factory=list)
    upgrade_url: str


class SandboxPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trial_step: int | None = Field(default=None, ge=0, le=4)
    m365_connected: bool | None = None


class SandboxFactoryDemoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    factory_id: str = Field(..., min_length=3, max_length=80)


def _secret(value: SecretStr | None) -> str:
    return value.get_secret_value().strip() if value else ""


def _admin_dashboard_secret() -> str:
    return _secret(settings.admin_dashboard_secret) or _secret(settings.telegram_webhook_secret)


@app.get("/api/public/chat/greeting", tags=["public-chat"])
async def public_chat_greeting() -> dict[str, object]:
    payload = public_chat_greeting_payload()
    return {
        "greeting": payload["greeting"],
        "citations": payload["citations"],
        "content_hash": payload["content_hash"],
        "source": "platform-disk-ssot",
    }


@app.get("/api/public/chat/health", tags=["public-chat"])
async def public_chat_health() -> dict[str, object]:
    gemini_key = _secret(settings.gemini_api_key)
    openrouter_key = _secret(settings.openrouter_api_key)
    try:
        active, _ = resolve_chat_provider(
            preference=settings.public_chat_provider,
            gemini_api_key=gemini_key or None,
            openrouter_api_key=openrouter_key or None,
        )
        configured = True
    except ChatConfigurationError:
        active = None
        configured = False
    return {
        "enabled": settings.public_chat_enabled,
        "configured": configured,
        "git_sha": deploy_git_sha(),
        "greeting_ssot": {
            "content_hash": public_chat_greeting_payload()["content_hash"],
            "schema": public_chat_greeting_payload()["schema"],
        },
        "provider_preference": settings.public_chat_provider,
        "active_provider": active,
        "gemini": {"configured": bool(gemini_key), "model": settings.gemini_model},
        "openrouter": {"configured": bool(openrouter_key), "model": settings.openrouter_model},
        "knowledge": knowledge_context_stats(),
        "telemetry": telemetry_stats(chat_telemetry_settings),
    }


@app.post("/api/public/chat", tags=["public-chat"], response_model=PublicChatResponse)
async def public_chat(body: PublicChatRequest, request: Request) -> PublicChatResponse:
    if not settings.public_chat_enabled:
        raise HTTPException(status_code=503, detail="Public chat is disabled")
    started_ms = monotonic_ms()
    client_host = request.client.host if request.client else "unknown"
    client_key = f"{client_host}:{body.session_id or 'anon'}"
    user_agent = request.headers.get("user-agent")
    intent = analyze_public_chat_intent(body.message)
    session_hash = hash_identifier(body.session_id)
    conversation_state = conversation_state_for_session(
        chat_telemetry_settings,
        session_hash=session_hash,
    )
    try:
        reply, provider, citations = await answer_public_question(
            message=body.message,
            provider=settings.public_chat_provider,
            gemini_api_key=_secret(settings.gemini_api_key) or None,
            gemini_model=settings.gemini_model,
            openrouter_api_key=_secret(settings.openrouter_api_key) or None,
            openrouter_model=settings.openrouter_model,
            client_key=client_key,
            conversation_state=conversation_state,
        )
    except ValueError as exc:
        decision_path = build_decision_path(
            intent=intent,
            provider=None,
            citations=[],
            error_type=type(exc).__name__,
        )
        record_public_chat_event(
            settings=chat_telemetry_settings,
            event=build_public_chat_event(
                status="bad_request",
                message=body.message,
                reply=None,
                provider=None,
                citations=[],
                client_key=client_key,
                session_id=body.session_id,
                user_agent=user_agent,
                duration_ms=monotonic_ms() - started_ms,
                settings=chat_telemetry_settings,
                conversation_state=conversation_state,
                intent=intent.to_dict(),
                decision_path=decision_path,
                alignment={"aligned": False, "error": "bad_request"},
                error_type=type(exc).__name__,
                error_detail=str(exc),
            ),
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        decision_path = build_decision_path(
            intent=intent,
            provider=None,
            citations=[],
            error_type=type(exc).__name__,
        )
        record_public_chat_event(
            settings=chat_telemetry_settings,
            event=build_public_chat_event(
                status="rate_limited",
                message=body.message,
                reply=None,
                provider=None,
                citations=[],
                client_key=client_key,
                session_id=body.session_id,
                user_agent=user_agent,
                duration_ms=monotonic_ms() - started_ms,
                settings=chat_telemetry_settings,
                conversation_state=conversation_state,
                intent=intent.to_dict(),
                decision_path=decision_path,
                alignment={"aligned": False, "error": "rate_limited"},
                error_type=type(exc).__name__,
                error_detail=str(exc),
            ),
        )
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except ChatConfigurationError as exc:
        decision_path = build_decision_path(
            intent=intent,
            provider=None,
            citations=[],
            error_type=type(exc).__name__,
        )
        record_public_chat_event(
            settings=chat_telemetry_settings,
            event=build_public_chat_event(
                status="configuration_error",
                message=body.message,
                reply=None,
                provider=None,
                citations=[],
                client_key=client_key,
                session_id=body.session_id,
                user_agent=user_agent,
                duration_ms=monotonic_ms() - started_ms,
                settings=chat_telemetry_settings,
                conversation_state=conversation_state,
                intent=intent.to_dict(),
                decision_path=decision_path,
                alignment={"aligned": False, "error": "configuration_error"},
                error_type=type(exc).__name__,
                error_detail=str(exc),
            ),
        )
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ChatAPIError as exc:
        logger.warning("public_chat_llm_error %s", exc)
        decision_path = build_decision_path(
            intent=intent,
            provider=None,
            citations=[],
            error_type=type(exc).__name__,
        )
        record_public_chat_event(
            settings=chat_telemetry_settings,
            event=build_public_chat_event(
                status="llm_error",
                message=body.message,
                reply=None,
                provider=None,
                citations=[],
                client_key=client_key,
                session_id=body.session_id,
                user_agent=user_agent,
                duration_ms=monotonic_ms() - started_ms,
                settings=chat_telemetry_settings,
                conversation_state=conversation_state,
                intent=intent.to_dict(),
                decision_path=decision_path,
                alignment={"aligned": False, "error": "llm_error"},
                error_type=type(exc).__name__,
                error_detail=str(exc),
            ),
        )
        raise HTTPException(status_code=502, detail="Assistant temporarily unavailable") from exc
    alignment = evaluate_intent_alignment(intent=intent, reply=reply, citations=citations)
    decision_path = build_decision_path(
        intent=intent,
        provider=provider,
        citations=citations,
        knowledge_chars=knowledge_context_stats().get("chars"),
    )
    record_public_chat_event(
        settings=chat_telemetry_settings,
        event=build_public_chat_event(
            status="ok",
            message=body.message,
            reply=reply,
            provider=provider,
            citations=citations,
            client_key=client_key,
            session_id=body.session_id,
            user_agent=user_agent,
            duration_ms=monotonic_ms() - started_ms,
            settings=chat_telemetry_settings,
            conversation_state=conversation_state,
            intent=intent.to_dict(),
            decision_path=decision_path,
            alignment=alignment,
        ),
    )
    return PublicChatResponse(reply=reply, provider=provider, citations=citations)




@app.get("/api/internal/business-os/intake-feed", tags=["internal"], include_in_schema=False)
async def business_os_intake_feed(
    request: Request,
    created_after: str | None = None,
    intake_after: str = "",
    limit: int = 50,
) -> dict[str, object]:
    """Least-privilege, PII-free projection for the existing Business OS worker."""
    expected = _secret(settings.business_os_intake_sync_token)
    if not expected:
        raise HTTPException(status_code=503, detail="Business OS intake feed is not configured")
    presented = request.headers.get("X-Business-OS-Token", "")
    if not presented or not hmac.compare_digest(presented, expected):
        raise HTTPException(status_code=401, detail="Business OS service authentication required")
    if created_after:
        try:
            datetime.fromisoformat(created_after.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="created_after must be ISO-8601") from exc
    cap = max(1, min(int(limit), 100))
    records = await intake_repository.list_after(
        created_after=created_after,
        intake_after=intake_after,
        limit=cap,
    )
    allowed_vectors = {
        "ai-value-governance-os", "enterprise", "copilot-governance",
        "copilot", "bank-pilot", "partner-msb", "work-with-us", "web-intake",
        "general", "trust-brief", "work-with-us-contributor", "external-opportunities",
    }
    # Public user metadata is self-declared; only small closed enums reach Company OS.
    connect_categories = {"partnership", "growth", "capital", "people", "events", "business", "other"}
    connect_initiatives = {"portfolio", "noetfield", "workforce", "buildrelay", "sourcea", "trustfield", "other", "buildworkflow", "outboundos", "signalforge", "earnloop", "misenorth", "interiormatch"}
    connect_next_steps = {"async", "meeting", "intro", "collaborate"}
    connect_sources = {"linkedin", "email", "referral", "website", "event", "direct", "other"}
    contributor_kinds = {"human", "agent", "organization"}
    contributor_roles = {
        "engineering", "qa", "design", "growth", "research",
        "operations", "community", "partner",
    }
    contributor_projects = {
        "noetfield", "venture-formation-lab", "buildworkflow", "misenorth",
        "outboundos", "earnloop", "signalforge", "buildrelay", "localgift", "other",
    }
    allowed_skus = {"trust_brief", "copilot", "bank_pilot", "general"}
    allowed_tiers = {"A", "B", "C", "defer"}
    allowed_urgencies = {"immediate", "standard", "low"}
    allowed_next_steps = {
        "schedule_briefing", "founder_review", "async_nurture",
        "clarify_scope", "polite_decline",
    }
    allowed_blockers = {
        "payment_rails", "certification_claim", "mailbox_surveillance",
        "generic_chatbot", "consumer_email_domain", "missing_organization",
    }
    items: list[dict[str, object]] = []
    for record in records:
        metadata = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
        if is_test_intake(
            metadata=metadata,
            request_id=record.get("request_id"),
            contact_email=str(record.get("contact_email") or ""),
        ):
            continue
        raw_sku = str(record.get("sku") or "general")
        raw_vector = str(record.get("vector") or "web-intake").strip().lower()
        sku = raw_sku if raw_sku in allowed_skus else "general"
        vector = raw_vector if raw_vector in allowed_vectors else "general"
        # The public application fields are self-declared, not worker authority.
        # Project, role and kind are allowlisted enums only: no PII or free text.
        contributor: dict[str, str] | None = None
        if vector == "work-with-us-contributor":
            kind = metadata.get("application_kind")
            project = metadata.get("project_id")
            role = metadata.get("role")
            if (
                isinstance(kind, str) and kind in contributor_kinds
                and isinstance(project, str) and project in contributor_projects
                and isinstance(role, str) and role in contributor_roles
            ):
                contributor = {
                    "application_kind": kind,
                    "project_id": project,
                    "role": role,
                }
            else:
                # Preserve the intake as a general enquiry; do not poison the
                # synced consumer cursor with malformed contributor metadata.
                vector = "general"
        # Distinct from an enterprise sales intake: no implied buyer intent or assignment.
        opportunity: dict[str, str] | None = None
        if vector == "external-opportunities":
            category = metadata.get("category")
            initiative = metadata.get("initiative")
            raw_next_step = metadata.get("next_step")
            raw_source = metadata.get("lead_source")
            if (
                isinstance(category, str) and category in connect_categories
                and isinstance(initiative, str) and initiative in connect_initiatives
            ):
                opportunity = {
                    "category": category,
                    "initiative": initiative,
                    "requested_next_step": (
                        raw_next_step if isinstance(raw_next_step, str)
                        and raw_next_step in connect_next_steps else "async"
                    ),
                    "source_channel": (
                        raw_source if isinstance(raw_source, str)
                        and raw_source in connect_sources else "other"
                    ),
                }
            else:
                # Keep the canonical record, but do not create an agent-routing
                # instruction based on unrecognized untrusted metadata.
                vector = "general"
        qualification = record.get("qualification_json")
        safe_qualification: dict[str, object] | None = None
        if isinstance(qualification, dict):
            tier = qualification.get("tier")
            urgency = qualification.get("urgency")
            next_step = qualification.get("next_step")
            fit_score = qualification.get("fit_score")
            sla = qualification.get("owner_sla_hours")
            if tier in allowed_tiers and urgency in allowed_urgencies and next_step in allowed_next_steps:
                safe_qualification = {
                    "tier": tier,
                    "fit_score": max(0, min(100, int(fit_score))) if isinstance(fit_score, (int, float)) else None,
                    "urgency": urgency,
                    "next_step": next_step,
                    "owner_sla_hours": max(1, min(720, int(sla))) if isinstance(sla, (int, float)) else None,
                    "blockers": [
                        blocker for blocker in (qualification.get("blockers") or [])
                        if isinstance(blocker, str) and blocker in allowed_blockers
                    ][:8],
                    "qualifier_version": "enterprise-intake-qualifier-v1",
                }
        request_id = record.get("request_id")
        if request_id and not re.fullmatch(r"RID-[A-Z0-9-]{6,64}", str(request_id), flags=re.IGNORECASE):
            request_id = None
        created = record.get("created_at")
        if hasattr(created, "isoformat"):
            created = created.isoformat()
        items.append({
            "intake_id": str(record.get("intake_id") or ""),
            "request_id": request_id,
            "created_at": str(created or ""),
            "sku": sku,
            "vector": vector,
            "qualification": safe_qualification,
            **({"contributor": contributor} if contributor is not None else {}),
            **({"opportunity": opportunity} if opportunity is not None else {}),
        })
    last_record = records[-1] if records else None
    next_cursor = {
        "created_at": (
            last_record["created_at"].isoformat()
            if hasattr(last_record.get("created_at"), "isoformat")
            else str(last_record.get("created_at") or "")
        ),
        "intake_id": str(last_record.get("intake_id") or ""),
    } if last_record else {"created_at": created_after, "intake_id": intake_after}
    return {
        "schema": "noetfield.business-os-intake-feed.v1",
        "items": items,
        "next_cursor": next_cursor,
        "has_more": len(records) == cap,
        "page_size": len(records),
        "data_scope": "intake_id/request_id, timestamp, product vector and bounded non-PII routing enums only; no names, contact details, organization names, message text or free-form metadata",
    }

@app.get("/api/intake/health", tags=["intake"])
async def intake_health() -> dict[str, object]:
    webhook_secret = _secret(settings.resend_webhook_secret)
    return {
        "enabled": settings.public_intake_enabled,
        "intake_email": CANONICAL_INTAKE_EMAIL,
        "storage": intake_repository.storage_label(),
        "ops_webhook_configured": bool((settings.intake_ops_webhook_url or "").strip()),
        "ops_email_configured": intake_email_configured(settings),
        "resend_webhook_configured": bool(webhook_secret),
        "email_delivery_tracking": bool(webhook_secret),
        "auto_ack_enabled": settings.intake_auto_ack_enabled,
        "redis_rate_limit": redis_runtime.is_enabled(),
    }


class ConnectParticipantStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(min_length=20,max_length=64,pattern=r"^RID-CNX-[A-Za-z0-9_-]{12,}$")
    email: str = Field(min_length=5,max_length=254)


class ConnectParticipantFeedbackRequest(ConnectParticipantStatusRequest):
    rating: int = Field(ge=1,le=5)
    message: str = Field(min_length=5,max_length=1200)
    feedback_id: str = Field(min_length=16,max_length=64,pattern=r"^[A-Za-z0-9_-]{16,64}$")


def _validate_connect_participant_email(email: str) -> str:
    candidate = email.strip().lower()
    if not re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}",candidate):
        raise HTTPException(status_code=422,detail="INVALID_EMAIL")
    return candidate


async def _connect_participant_limit(request: Request, action: str) -> None:
    if redis_runtime.is_enabled():
        host = request.client.host if request.client else "unknown"
        try:
            await redis_runtime.check_rate_limit(
                "connect-participant:" + action + ":" + host,
                max_calls=25 if action == "status" else 10,window_sec=3600,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=429,detail="RATE_LIMITED") from exc


@app.post("/api/connect/participant/status", tags=["opportunities"],include_in_schema=False)
async def connect_participant_status(
    body: ConnectParticipantStatusRequest,request: Request,
) -> dict[str, object]:
    await _connect_participant_limit(request,"status")
    row = await intake_repository.public_connect_participant_status(
        request_id=body.request_id,email=_validate_connect_participant_email(body.email)
    )
    if row is None:
        raise HTTPException(status_code=404,detail="CASE_NOT_FOUND")
    return row


@app.post("/api/connect/participant/feedback", tags=["opportunities"],include_in_schema=False)
async def connect_participant_feedback(
    body: ConnectParticipantFeedbackRequest,request: Request,
) -> dict[str, object]:
    await _connect_participant_limit(request,"feedback")
    try:
        row = await intake_repository.append_public_connect_feedback(
            request_id=body.request_id,email=_validate_connect_participant_email(body.email),
            rating=body.rating,message=body.message,feedback_id=body.feedback_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409,detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404,detail="CASE_NOT_FOUND")
    return row


@app.get("/api/intake/status", tags=["intake"])
async def intake_status(request_id: str) -> dict[str, object]:
    if not settings.public_intake_enabled:
        raise HTTPException(status_code=503, detail="Public intake API is disabled")
    rid = (request_id or "").strip().upper()
    if not rid:
        raise HTTPException(status_code=400, detail="request_id is required")
    record = await intake_repository.get_by_request_id(rid)
    if record is None:
        raise HTTPException(status_code=404, detail="Intake not found for request_id")
    payload = intake_repository.intake_status_payload(record)
    payload["found"] = True
    return payload


async def _workforce_connect_bridge_boot_probe() -> None:
    # Connected means authenticated network + Postgres readback, not an
    # applicant import, agent execution or independently verified outcome.
    try:
        result = await asyncio.to_thread(probe_connect_workforce)
        logger.info("WORKFORCE_CONNECT_BRIDGE_BOOT state=%s mode=%s reason=%s",
                    "CONNECTED" if result.get("connected") else "UNAVAILABLE",
                    result.get("mode", "none"), result.get("reason", "none"))
    except Exception:
        logger.exception("WORKFORCE_CONNECT_BRIDGE_BOOT state=UNAVAILABLE")


async def _notify_intake_background(record: object) -> None:
    from noetfield_governance.intake_store import IntakeRecord

    if not isinstance(record, IntakeRecord):
        return
    if is_test_intake(
        metadata=record.metadata,
        request_id=record.request_id,
        contact_email=record.contact_email,
    ):
        logger.info("intake_ops_notify_skipped test intake intake_id=%s", record.intake_id)
        return
    # Corporate prospects enter Noetfield's own CRM automatically only when the
    # source form explicitly targets Noetfield business or RWA. Web3 Fieldwork,
    # other ventures and test probes are excluded. The ingestion is replay-safe
    # by canonical intake ID and never sends outbound messages.
    try:
        from noetfield_governance.corporate_crm import auto_import_inbound
        crm_result = await auto_import_inbound(settings, record)
        if crm_result.get("imported"):
            logger.info("noetfield_corporate_crm_ingested intake_id=%s deal_id=%s",
                        record.intake_id,crm_result.get("deal_id"))
    except Exception:
        logger.exception("noetfield_corporate_crm_import_pending intake_id=%s",record.intake_id)
    # The canonical Platform record is already persisted. Mirror consented
    # people/contributors into the *existing* WorkforceOS case ledger.
    # Failure is logged and recoverable via the authenticated retry endpoint;
    # it never changes source persistence or manufactures an assignment.
    try:
        bridge = await asyncio.to_thread(deliver_connect_to_workforce, record)
        if bridge.get("eligible") and not bridge.get("delivered"):
            logger.warning("workforce_connect_source_pending source_id=%s reason=%s",
                           record.intake_id, bridge.get("error", "not_delivered"))
    except Exception:
        logger.exception("workforce_connect_source_sync_failed source_id=%s", record.intake_id)
    url = (settings.intake_ops_webhook_url or "").strip()
    if url:
        await asyncio.to_thread(notify_ops_webhook, url, record)
    await asyncio.to_thread(notify_ops_inbox, settings, record)
    await asyncio.to_thread(notify_submitter_ack, settings, record)
    if record.qualification_json:
        receipt = await asyncio.to_thread(
            emit_enterprise_intake_motor_receipt,
            record,
            motor_gateway_url=settings.motor_gateway_url,
        )
        if receipt:
            logger.info(
                "enterprise_intake_motor_receipt intake_id=%s mode=%s delivered=%s",
                record.intake_id,
                receipt.get("mode"),
                receipt.get("delivered"),
            )


@app.post("/api/intake/resend/webhook", tags=["intake"], include_in_schema=False)
async def intake_resend_webhook(request: Request) -> dict[str, object]:
    from noetfield_governance.resend_webhook import handle_resend_webhook

    payload = await request.body()
    headers = {k.lower(): v for k, v in request.headers.items()}
    result = await handle_resend_webhook(settings, payload, headers)
    if not result.get("ok"):
        err = str(result.get("error") or "webhook_error")
        if err == "invalid_signature":
            raise HTTPException(status_code=400, detail=err)
        if err == "resend_webhook_not_configured":
            raise HTTPException(status_code=503, detail=err)
        raise HTTPException(status_code=400, detail=err)
    return result


def _require_admin_secret(request: Request) -> None:
    admin_secret = _admin_dashboard_secret()
    if not admin_secret:
        raise HTTPException(status_code=503, detail="Administrative authentication is not configured")
    auth = request.headers.get("X-Admin-Secret", "")
    if auth != admin_secret:
        raise HTTPException(status_code=403, detail="Invalid admin secret")


@app.get("/api/operations/gmail/sweep/health", tags=["operations"], include_in_schema=False)
async def gmail_sweep_health() -> dict[str, object]:
    configured = gmail_sweep_settings_from_platform(settings) is not None
    worker = get_gmail_sweep_worker()
    payload: dict[str, object] = {
        "enabled": bool(settings.gmail_sweep_enabled),
        "configured": configured,
        "mailbox": settings.gmail_mailbox,
        "interval_sec": settings.gmail_sweep_interval_sec,
    }
    if worker is not None:
        payload["worker"] = await worker.health()
    return payload


@app.post("/api/operations/gmail/sweep", tags=["operations"], include_in_schema=False)
async def gmail_sweep_run(request: Request) -> dict[str, object]:
    _require_admin_secret(request)
    worker = get_gmail_sweep_worker()
    if worker is None:
        raise HTTPException(status_code=503, detail="gmail_sweep_not_configured")
    result = await worker.run_once()
    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=str(result.get("error") or "gmail_sweep_failed"))
    return result


@app.get("/api/operations/signal-triage/health", tags=["operations"], include_in_schema=False)
async def signal_triage_health() -> dict[str, object]:
    configured = signal_triage_settings_from_platform(settings) is not None
    worker = get_signal_triage_worker()
    payload: dict[str, object] = {
        "enabled": bool(settings.signal_triage_enabled),
        "configured": configured,
        "interval_sec": settings.signal_triage_interval_sec,
    }
    if worker is not None:
        payload["worker"] = await worker.health()
    return payload


@app.post("/api/operations/signal-triage/run", tags=["operations"], include_in_schema=False)
async def signal_triage_run(request: Request) -> dict[str, object]:
    _require_admin_secret(request)
    worker = get_signal_triage_worker()
    if worker is None:
        raise HTTPException(status_code=503, detail="signal_triage_not_configured")
    result = await worker.run_once()
    if not result.get("ok"):
        raise HTTPException(status_code=502, detail=str(result.get("error") or "signal_triage_failed"))
    return result


@app.post("/api/intake", tags=["intake"], response_model=PublicIntakeResponse)
async def public_intake(
    body: PublicIntakeRequest,
    request: Request,
    background_tasks: BackgroundTasks,
) -> PublicIntakeResponse:
    if not settings.public_intake_enabled:
        raise HTTPException(status_code=503, detail="Public intake API is disabled")
    client_host = request.client.host if request.client else "unknown"
    client_key = f"{client_host}:{body.contact_email}"
    deduped = False
    if body.request_id:
        existing = await intake_repository.get_by_request_id(body.request_id)
        deduped = existing is not None
    try:
        rec = await submit_intake(
            organization=body.organization,
            contact_email=body.contact_email,
            message=body.message,
            request_id=body.request_id,
            contact_name=body.contact_name,
            sku=body.sku,
            vector=body.vector,
            source=body.source,
            client_key=client_key,
            metadata=body.metadata,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    intake_kind: Literal["lead", "test"] = (
        "test"
        if is_test_intake(
            metadata=rec.metadata,
            request_id=rec.request_id,
            contact_email=rec.contact_email,
        )
        else "lead"
    )
    logger.info(
        "public_intake_recorded intake_id=%s rid=%s org=%s kind=%s deduped=%s",
        rec.intake_id,
        rec.request_id or "",
        rec.organization[:80],
        intake_kind,
        deduped,
    )
    if not deduped:
        background_tasks.add_task(_notify_intake_background, rec)
    probe_fields: dict[str, object] = {}
    if intake_kind == "test":
        probe_fields = {
            "telegram_skipped_probe": True,
            "intake_persisted": True,
            "dedupe_checked": deduped,
            "telegram_mode": "receipt_only",
        }
    return PublicIntakeResponse(
        intake_id=rec.intake_id,
        request_id=rec.request_id,
        deduped=deduped,
        intake_kind=intake_kind,
        message=(
            "Test intake recorded — health receipt only."
            if intake_kind == "test"
            else PublicIntakeResponse.model_fields["message"].default
        ),
        **probe_fields,
    )


def _require_connect_desk_operator(request: Request) -> None:
    """Authorize existing key-based operators OR scoped, CSRF-protected browser sessions."""
    secret = _admin_dashboard_secret()
    if not secret:
        raise HTTPException(status_code=503, detail="Administrative authentication is not configured")
    presented = request.headers.get("X-Admin-Secret", "")
    if presented and hmac.compare_digest(presented, secret):
        return
    if not require_connect_desk_session(request, secret):
        raise HTTPException(status_code=403, detail="Connect Desk operator session required")


class ConnectDeskLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    secret: str = Field(min_length=1, max_length=2048)
    remember: bool = False


@app.get("/api/opportunities/desk/session", tags=["operations"], include_in_schema=False)
async def get_connect_desk_session(request: Request, response: Response) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    secret = _admin_dashboard_secret()
    token = request.cookies.get(CONNECT_DESK_COOKIE)
    if not validate_connect_desk_session(secret, token):
        return {"authenticated": False, "remember_available": True}
    return {
        "authenticated": True,
        "csrf": connect_desk_csrf(secret, token),
        "remember_available": True,
    }


@app.get("/api/opportunities/desk/google-config", tags=["operations"], include_in_schema=False)
async def google_connect_desk_config(response: Response) -> dict[str, object]:
    """Browser-readable capability flag; never returns an identity or any credential."""
    response.headers["Cache-Control"] = "no-store"
    return {"google_enabled": google_operator_configured(),
            "bridge_url": "https://www.noetfield.com/auth/operator-bridge/"}


class GoogleOperatorLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    access_token: str = Field(min_length=8, max_length=8192)
    remember: bool = False


@app.post("/api/opportunities/desk/session/google", tags=["operations"], include_in_schema=False)
async def login_google_connect_desk_session(
    request: Request, response: Response, body: GoogleOperatorLoginRequest,
) -> dict[str, object]:
    check_connect_desk_origin(request)
    secret = _admin_dashboard_secret()
    if not secret:
        raise HTTPException(503, detail="Administrative authentication is not configured")
    if not google_operator_configured():
        raise HTTPException(503, detail="Google operator sign-in is not configured")
    if redis_runtime.is_enabled():
        try:
            await redis_runtime.check_rate_limit(
                "connect-desk-google:" + (request.client.host if request.client else "unknown"),
                max_calls=8, window_sec=900,
            )
        except PermissionError as exc:
            raise HTTPException(429, detail="LOGIN_RATE_LIMITED") from exc
    await verify_google_operator(body.access_token)
    token, csrf, expires_at = issue_connect_desk_session(secret, remember=body.remember)
    response.set_cookie(
        key=CONNECT_DESK_COOKIE, value=token,
        secure=True, httponly=True, samesite="strict", path="/",
        max_age=CONNECT_DESK_LONG_TTL if body.remember else None,
    )
    response.headers["Cache-Control"] = "no-store"
    return {"authenticated": True, "csrf": csrf, "remembered": body.remember,
            "expires_at": expires_at}


@app.post("/api/opportunities/desk/session", tags=["operations"], include_in_schema=False)
async def login_connect_desk_session(
    request: Request, response: Response, body: ConnectDeskLoginRequest,
) -> dict[str, object]:
    check_connect_desk_origin(request)
    secret = _admin_dashboard_secret()
    if not secret:
        raise HTTPException(status_code=503, detail="Administrative authentication is not configured")
    # Reuse the existing Redis rate limit when configured; no new server or DB.
    if redis_runtime.is_enabled():
        try:
            await redis_runtime.check_rate_limit(
                "connect-desk-login:" + (request.client.host if request.client else "unknown"),
                max_calls=8, window_sec=900,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=429, detail="LOGIN_RATE_LIMITED") from exc
    if not hmac.compare_digest(body.secret, secret):
        raise HTTPException(status_code=403, detail="Invalid operator access key")
    token, csrf, expires_at = issue_connect_desk_session(secret, remember=body.remember)
    response.set_cookie(
        key=CONNECT_DESK_COOKIE, value=token,
        secure=True, httponly=True, samesite="strict", path="/",
        max_age=CONNECT_DESK_LONG_TTL if body.remember else None,
    )
    response.headers["Cache-Control"] = "no-store"
    return {"authenticated": True, "csrf": csrf, "remembered": body.remember,
            "expires_at": expires_at}


@app.delete("/api/opportunities/desk/session", tags=["operations"], include_in_schema=False)
async def logout_connect_desk_session(request: Request, response: Response) -> dict[str, bool]:
    _require_connect_desk_operator(request)
    response.delete_cookie(key=CONNECT_DESK_COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    response.headers["Cache-Control"] = "no-store"
    return {"signed_out": True}


@app.get("/api/opportunities/desk", tags=["operations"], include_in_schema=False)
async def connect_opportunity_desk(request: Request, limit: int = 100) -> dict[str, object]:
    """Authenticated advisory triage of existing Connect intake; no duplicate CRM or dispatch."""
    _require_connect_desk_operator(request)
    if not settings.public_intake_enabled:
        raise HTTPException(status_code=503, detail="Public intake API is disabled")
    records = await intake_repository.list_recent(limit=max(1, min(limit, 100)))
    opportunities = [project for record in records
                     if (project := triage_connect_record(record)) is not None]
    opportunities.sort(key=lambda row: (-row["priority_score"], str(row["received_at"] or "")))
    return {
        "source": "canonical_intake",
        "mode": "HUMAN_TRACKING_NO_AUTO_EXECUTION",
        "count": len(opportunities),
        "opportunities": opportunities,
        "pagination": "recent_intake_window_only",
    }


class OpportunityUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0, le=1000000)
    stage: Literal["NEW", "QUALIFYING", "ROUTED", "ENGAGED", "NEGOTIATING", "PILOT", "WON", "LOST", "ARCHIVED"]
    owner: str = Field(default="", max_length=100)
    next_action: str = Field(default="", max_length=500)
    due_date: date | None = None
    note: str = Field(default="", max_length=800)


class WorkforceConnectRetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(min_length=12, max_length=80)


@app.post("/api/opportunities/desk/workforce/retry",
          tags=["operations"], include_in_schema=False)
async def retry_connect_workforce_sync(request: Request, body: WorkforceConnectRetryRequest) -> dict[str, object]:
    """Operator-requested replay of the original persisted RID, never a new lead."""
    _require_connect_desk_operator(request)
    check_connect_desk_origin(request)
    if not re.fullmatch(r"RID-[A-Za-z0-9-]{6,76}", body.request_id):
        raise HTTPException(422, "INVALID_SOURCE_REQUEST_ID")
    record = await intake_repository.get_by_request_id(body.request_id)
    if record is None:
        raise HTTPException(404, "SOURCE_INTAKE_NOT_FOUND")
    if is_test_intake(metadata=record.metadata,
                      request_id=record.request_id,
                      contact_email=record.contact_email):
        raise HTTPException(422, "TEST_INTAKE_NOT_ELIGIBLE")
    result = await asyncio.to_thread(deliver_connect_to_workforce, record)
    if not result.get("eligible"):
        raise HTTPException(422, "INTAKE_NOT_ELIGIBLE_FOR_WORKFORCE")
    if not result.get("delivered"):
        raise HTTPException(502, str(result.get("error") or "WORKFORCE_SYNC_PENDING"))
    return {"source": "canonical_noetfield_intake", **result,
            "assigned": False, "independently_verified": False}




class WorkforceConnectHandoffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(min_length=16, max_length=100, pattern=r"^[A-Za-z0-9_-]{16,100}$")
    owner: str = Field(min_length=2, max_length=100)
    next_action: str = Field(min_length=5, max_length=500)
    due_date: date | None = None
    match_quality: Literal["not_assessed", "low", "medium", "high"] = "not_assessed"
    assignment_reference: str = Field(default="", max_length=1500)


async def _require_workforce_source(intake_id: str):
    if not re.fullmatch(r"INT-[A-Za-z0-9-]{6,80}", intake_id):
        raise HTTPException(422, "INVALID_INTAKE_ID")
    rows = await intake_repository.list_connect_by_intake(intake_id=intake_id, limit=100)
    source = next((row for row in rows if row.get("intake_id") == intake_id), None)
    if not source:
        raise HTTPException(404, "SOURCE_INTAKE_NOT_FOUND")
    request_id = source.get("request_id")
    record = await intake_repository.get_by_request_id(request_id) if request_id else None
    if (record is None or record.intake_id != intake_id
            or not eligible_connect_for_workforce(record)
            or is_test_intake(metadata=record.metadata,
                              request_id=record.request_id,
                              contact_email=record.contact_email)):
        raise HTTPException(422, "INELIGIBLE_OR_UNCONSENTED_WORKFORCE_SOURCE")
    return record


@app.get("/api/opportunities/desk/{intake_id}/company-os/status",
         tags=["operations"],include_in_schema=False)
async def connect_company_os_source_status(intake_id: str, request: Request) -> dict[str, object]:
    """Founder-scoped Company OS readback; no dispatch, payment or outcome claim."""
    _require_connect_desk_operator(request)
    if not re.fullmatch(r"INT-[A-Z0-9]{12}", intake_id):
        raise HTTPException(422, "INVALID_SOURCE_INTAKE_ID")
    rows = await intake_repository.list_connect_by_intake(intake_id=intake_id, limit=100)
    if not any(r.get("intake_id") == intake_id for r in rows):
        raise HTTPException(404, "CANONICAL_SOURCE_NOT_FOUND")
    result = await asyncio.to_thread(readback_connect_company_os, intake_id)
    if not result.get("connected"):
        raise HTTPException(502, str(result.get("error") or "COMPANY_OS_READBACK_FAILED"))
    return {"source": "existing_company_os_core", **result,
            "independently_verified_by_platform": False,
            "automatic_assignment_claimed": False}


@app.get("/api/opportunities/desk/{intake_id}/workforce/status",
         tags=["operations"], include_in_schema=False)
async def connect_workforce_status(intake_id: str, request: Request) -> dict[str, object]:
    _require_connect_desk_operator(request)
    await _require_workforce_source(intake_id)
    result = await asyncio.to_thread(readback_connect_workforce, intake_id)
    if not result.get("connected"):
        raise HTTPException(502, result.get("error") or "WORKFORCE_READBACK_UNAVAILABLE")
    return {"source": "existing_workforce_os", **result,
            "agent_executed": False, "independently_verified_by_platform": False}


@app.post("/api/opportunities/desk/{intake_id}/workforce/handoff",
          tags=["operations"], include_in_schema=False)
async def connect_workforce_operator_handoff(
    intake_id: str, body: WorkforceConnectHandoffRequest, request: Request,
) -> dict[str, object]:
    """Copy an operator-approved source decision into WorkforceOS, exactly once."""
    _require_connect_desk_operator(request)
    check_connect_desk_origin(request)
    record = await _require_workforce_source(intake_id)
    rows = await intake_repository.list_connect_by_intake(intake_id=intake_id, limit=100)
    source = next(row for row in rows if row.get("intake_id") == intake_id)
    qual = source.get("qualification_json") or {}
    ops = qual.get("connect_ops") or {} if isinstance(qual, dict) else {}
    if not isinstance(ops, dict):
        ops = {}
    owner = body.owner.strip()
    next_action = body.next_action.strip()
    if (not owner or owner.lower() in {"unassigned", "intake_queue"}
            or ops.get("owner") != owner or ops.get("next_action") != next_action):
        raise HTTPException(409, "SAVE_CANONICAL_CASE_OWNER_AND_NEXT_ACTION_FIRST")
    due = str(body.due_date) if body.due_date else None
    if due != (ops.get("due_date") or None):
        raise HTTPException(409, "SOURCE_DUE_DATE_MISMATCH")
    if body.assignment_reference:
        from urllib.parse import urlsplit
        parsed = urlsplit(body.assignment_reference)
        if (parsed.scheme != "https" or not parsed.hostname
                or parsed.username or parsed.password
                or any(ch.isspace() for ch in body.assignment_reference)):
            raise HTTPException(422, "HTTPS_ASSIGNMENT_REFERENCE_REQUIRED")
    state = await asyncio.to_thread(readback_connect_workforce, intake_id)
    if not state.get("connected") and state.get("http_status") == 404:
        # An imported applicant is a genuine target, never a fabricated workpacket.
        imported = await asyncio.to_thread(deliver_connect_to_workforce, record)
        if not imported.get("delivered"):
            raise HTTPException(502, imported.get("error") or "WORKFORCE_SOURCE_IMPORT_FAILED")
    elif not state.get("connected"):
        raise HTTPException(502, state.get("error") or "WORKFORCE_UNAVAILABLE")
    result = await asyncio.to_thread(
        handoff_connect_workforce,
        source_intake_id=intake_id,
        request_id=body.request_id,
        owner=owner, next_action=next_action, due_date=due,
        match_quality=body.match_quality,
        assignment_reference=body.assignment_reference,
    )
    if not result.get("connected") or not result.get("accepted"):
        raise HTTPException(502, result.get("error") or "WORKFORCE_HANDOFF_NOT_CONFIRMED")
    return {"source": "existing_workforce_os", **result,
            "operator_owner_recorded": True,
            "agent_executed": False, "independently_verified_by_platform": False}



@app.get("/api/opportunities/desk/workforce/delivery-health",
         tags=["operations"],include_in_schema=False)
async def workforce_delivery_health(request: Request) -> dict[str, object]:
    """Operator-only durable delivery status, without applicant PII."""
    _require_connect_desk_operator(request)
    worker = get_connect_bridge_reconciler()
    if worker is None:
        return {"configured": False, "state": "NOT_CONFIGURED",
                "acknowledged": 0, "retrying": 0}
    return await worker.status()


@app.get("/api/opportunities/desk/followup/health",
         tags=["operations"], include_in_schema=False)
async def connect_followup_status(request: Request) -> dict[str, object]:
    _require_connect_desk_operator(request)
    worker = get_connect_due_worker()
    if worker is None:
        return {"configured": False, "state": "NOT_CONFIGURED", "sent": False}
    return await worker.status()


@app.get("/api/opportunities/desk/app", tags=["operations"], include_in_schema=False)
async def connect_opportunity_app() -> Response:
    """Public UI shell only; all private records require server-side operator authentication."""
    return FileResponse(_ASSETS_DIR / "opportunity-desk.html", media_type="text/html",
                        headers={"Cache-Control": "no-store"})


@app.patch("/api/opportunities/desk/{intake_id}", tags=["operations"], include_in_schema=False)
async def update_connect_opportunity(
    intake_id: str, body: OpportunityUpdateRequest, request: Request,
) -> dict[str, object]:
    _require_connect_desk_operator(request)
    if not re.fullmatch(r"INT-[A-Za-z0-9-]{6,80}", intake_id):
        raise HTTPException(status_code=400, detail="INVALID_INTAKE_ID")
    if not settings.public_intake_enabled:
        raise HTTPException(status_code=503, detail="Public intake API is disabled")
    if body.stage in ("WON", "LOST") and not body.note.strip():
        raise HTTPException(status_code=422, detail="OUTCOME_NOTE_REQUIRED")
    try:
        updated = await intake_repository.update_connect_opportunity(
            intake_id=intake_id,
            expected_revision=body.expected_revision, stage=body.stage,
            owner=body.owner.strip(), next_action=body.next_action.strip(),
            due_date=str(body.due_date) if body.due_date else None,
            note=body.note.strip(),
        )
    except ValueError as exc:
        if str(exc) == "OPPORTUNITY_VERSION_CONFLICT":
            raise HTTPException(status_code=409, detail="OPPORTUNITY_VERSION_CONFLICT") from exc
        raise
    except RuntimeError as exc:
        if str(exc) == "OPPORTUNITY_PERSISTENCE_UNAVAILABLE":
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        raise
    if updated is None:
        raise HTTPException(status_code=404, detail="OPPORTUNITY_NOT_FOUND")
    return {"intake_id": intake_id, "persisted": True, "state": updated,
            "independent_verification": False, "external_action_executed": False}



# Connect extension uses canonical public_intakes, not a new relationship database.
# Operator authorization is the existing Platform administrator guard.

@app.get("/api/opportunities/desk/page", tags=["operations"], include_in_schema=False)
async def connect_opportunity_page(
    request: Request, limit: int = 50, offset: int = 0,
) -> dict[str, object]:
    _require_connect_desk_operator(request)
    if not settings.public_intake_enabled:
        raise HTTPException(status_code=503, detail="Public intake API is disabled")
    if not 0 <= offset <= 10000 or not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="INVALID_PAGE")
    try:
        page = await intake_repository.list_connect_page(limit=limit, offset=offset)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    items = [item for record in page["records"]
             if (item := triage_connect_record(record)) is not None]
    return {
        "source": "canonical_platform_public_intakes",
        "items": items, "total": page["total"],
        "offset": page["offset"], "limit": page["limit"],
        "independently_verified_cash": None,
        "execution_dispatch_from_desk": False,
    }


@app.get("/api/opportunities/desk/{intake_id}/relationship",
         tags=["operations"], include_in_schema=False)
async def connect_relationship_graph(intake_id: str, request: Request) -> dict[str, object]:
    _require_connect_desk_operator(request)
    if not re.fullmatch(r"INT-[A-Za-z0-9-]{6,80}", intake_id):
        raise HTTPException(status_code=422, detail="INVALID_INTAKE_ID")
    try:
        records = await intake_repository.list_connect_by_intake(
            intake_id=intake_id, limit=100,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    result = project_relationship(records, intake_id)
    if not result:
        raise HTTPException(status_code=404, detail="RELATIONSHIP_SOURCE_NOT_FOUND")
    return result


class ConnectActivityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0, le=1000000)
    action: Literal[
        "qualification", "research_note", "interaction_observed",
        "draft_prepared", "followup_planned", "intro_proposed",
        "matching_proposed", "human_feedback",
        "external_source_reference", "workpacket_proposed",
    ]
    body: str = Field(min_length=3, max_length=2200)
    evidence_url: str = Field(default="", max_length=700)


def _connect_change_error(exc: ValueError) -> HTTPException:
    detail = str(exc)
    return HTTPException(
        status_code=409 if detail in {
            "OPPORTUNITY_VERSION_CONFLICT", "INVITATION_DECISION_CONFLICT"
        } else 422,
        detail=detail,
    )


@app.post("/api/opportunities/desk/{intake_id}/activity",
          tags=["operations"], include_in_schema=False)
async def connect_record_activity(
    intake_id: str, body: ConnectActivityRequest, request: Request,
) -> dict[str, object]:
    _require_connect_desk_operator(request)
    if not re.fullmatch(r"INT-[A-Za-z0-9-]{6,80}", intake_id):
        raise HTTPException(status_code=422, detail="INVALID_INTAKE_ID")
    try:
        result = await intake_repository.append_connect_activity(
            intake_id=intake_id, expected_revision=body.expected_revision,
            action=body.action, body=body.body, evidence_url=body.evidence_url,
        )
    except ValueError as exc:
        raise _connect_change_error(exc) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="OPPORTUNITY_NOT_FOUND")
    return {
        "persisted": True, "source_intake_id": intake_id,
        "state": result, "actual_external_action": False,
        "independently_verified": False,
    }


class ConnectOutcomeReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0, le=1000000)
    request_id: str = Field(min_length=16, max_length=100,
                            pattern=r"^[A-Za-z0-9_-]{16,100}$")
    outcome_type: Literal["meeting", "introduction", "trial", "pilot",
                          "contract", "work_delivered", "declined", "other"]
    evidence_url: str = Field(min_length=12, max_length=700)
    note: str = Field(min_length=10, max_length=1200)


@app.post("/api/opportunities/desk/{intake_id}/outcomes",
          tags=["operations"], include_in_schema=False)
async def connect_report_outcome(
    intake_id: str, body: ConnectOutcomeReport, request: Request,
) -> dict[str, object]:
    """A recorded observation with source evidence, never a verified receipt."""
    _require_connect_desk_operator(request)
    check_connect_desk_origin(request)
    if not re.fullmatch(r"INT-[A-Za-z0-9-]{6,80}", intake_id):
        raise HTTPException(422, "INVALID_INTAKE_ID")
    try:
        result = await intake_repository.record_connect_outcome(
            intake_id=intake_id, expected_revision=body.expected_revision,
            request_id=body.request_id, outcome_type=body.outcome_type,
            evidence_url=body.evidence_url, note=body.note,
        )
    except ValueError as exc:
        raise _connect_change_error(exc) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    if result is None:
        raise HTTPException(404, "OPPORTUNITY_NOT_FOUND")
    return {"persisted": True, "source_intake_id": intake_id, **result,
            "independently_verified": False,
            "collected_cash_verified": False,
            "company_os_execution_verified": False}


class ConnectInvitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0, le=1000000)
    scope: Literal["introduction", "collaboration", "trial",
                   "specialist_review", "partner"]
    message: str = Field(min_length=15, max_length=1500)
    request_id: str = Field(min_length=16, max_length=100)


@app.post("/api/opportunities/desk/{intake_id}/invitations",
          tags=["operations"], include_in_schema=False)
async def connect_create_invitation(
    intake_id: str, body: ConnectInvitationRequest, request: Request,
) -> dict[str, object]:
    """Prepare a one-time opt-in URL for a specific applicant; not sent."""
    _require_connect_desk_operator(request)
    if not re.fullmatch(r"INT-[A-Za-z0-9-]{6,80}", intake_id):
        raise HTTPException(status_code=422, detail="INVALID_INTAKE_ID")
    try:
        result = await intake_repository.create_connect_invitation(
            intake_id=intake_id, expected_revision=body.expected_revision,
            scope=body.scope, message=body.message,
            request_id=body.request_id,
        )
    except ValueError as exc:
        raise _connect_change_error(exc) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="OPPORTUNITY_NOT_FOUND")
    return {
        "persisted": True, "source_intake_id": intake_id,
        **result,
        "sent": False, "accepted": False, "scoped_assignment": False,
    }


@app.post("/api/opportunities/desk/{intake_id}/invitations/send",
          tags=["operations"], include_in_schema=False)
async def connect_send_invitation(
    intake_id: str, body: ConnectInvitationRequest, request: Request,
) -> dict[str, object]:
    """Operator-authorized email to the original consented case contact only.

    A Resend ID proves provider acceptance, not recipient delivery, identity,
    acceptance of work, a booked meeting, or a commercial conversion.
    """
    from urllib.parse import quote
    _require_connect_desk_operator(request)
    check_connect_desk_origin(request)
    if not re.fullmatch(r"INT-[A-Za-z0-9-]{6,80}", intake_id):
        raise HTTPException(422, "INVALID_INTAKE_ID")
    source = await intake_repository.get_connect_delivery_source(intake_id=intake_id)
    if source is None:
        raise HTTPException(404, "OPPORTUNITY_NOT_FOUND")
    if source.get("contact_consent") is not True:
        raise HTTPException(422, "CONTACT_CONSENT_REQUIRED")
    recipient = _validate_connect_participant_email(str(source.get("contact_email") or ""))
    key = settings.resend_api_key
    if not settings.intake_email_notify_enabled or not key or not key.get_secret_value():
        raise HTTPException(503, "INVITATION_EMAIL_PROVIDER_NOT_CONFIGURED")
    # Existing source record provides the recipient; the client cannot choose it.
    try:
        prepared = await intake_repository.create_connect_invitation(
            intake_id=intake_id, expected_revision=body.expected_revision,
            scope=body.scope, message=body.message, request_id=body.request_id,
        )
        if prepared is None:
            raise HTTPException(404, "OPPORTUNITY_NOT_FOUND")
        if not prepared.get("created") or not prepared.get("share_token"):
            # A replay never sends a second message, even after a timeout.
            raise HTTPException(409, "INVITATION_REQUEST_ALREADY_EXISTS_CHECK_CASE_STATUS")
        invitation_id = str(prepared["invitation_id"])
        token = str(prepared["share_token"])
        claimed = await intake_repository.claim_connect_invitation_send(
            intake_id=intake_id, invitation_id=invitation_id, token=token)
        if not claimed or not claimed.get("claimed"):
            raise HTTPException(409, "INVITATION_SEND_NOT_CLAIMED")
    except ValueError as exc:
        raise _connect_change_error(exc) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc

    response_url = (
        "https://www.noetfield.com/connect/respond/#case=" + quote(intake_id, safe="")
        + "&inv=" + quote(invitation_id, safe="")
        + "&token=" + quote(token, safe="")
    )
    provider = await asyncio.to_thread(
        send_connect_invitation, settings,
        recipient=recipient,
        contact_name=str(source.get("contact_name") or ""),
        message=body.message, scope=body.scope,
        response_url=response_url, invitation_id=invitation_id)
    accepted = provider.get("provider_accepted") is True
    provider_id = str(provider.get("provider_message_id") or "")
    try:
        receipt = await intake_repository.finish_connect_invitation_send(
            intake_id=intake_id, invitation_id=invitation_id,
            provider_accepted=accepted, provider_message_id=provider_id,
            detail=str(provider.get("error") or ""),
        )
    except (RuntimeError, ValueError) as exc:
        # Never retry the email blindly: the provider may already have accepted.
        logger.exception("connect_invitation_delivery_ledger_unconfirmed source_id=%s", intake_id)
        raise HTTPException(502, "PROVIDER_ACTION_LEDGER_UNCONFIRMED_NO_BLIND_RETRY") from exc
    if not receipt:
        raise HTTPException(502, "DELIVERY_SOURCE_UPDATE_UNCONFIRMED_NO_BLIND_RETRY")
    if not accepted:
        raise HTTPException(502, "INVITATION_DELIVERY_UNCONFIRMED_CHECK_CASE_STATUS")
    return {
        "persisted": True, "source_intake_id": intake_id,
        **receipt, "sent": True, "recipient_delivery_verified": False,
        "accepted_by_recipient": False, "mailbox_identity_verified": False,
        "work_assigned": False, "independently_verified": False,
    }


class ConnectInvitationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intake_id: str = Field(min_length=10, max_length=90)
    invitation_id: str = Field(min_length=10, max_length=70)
    token: str = Field(min_length=32, max_length=200)
    email: str = Field(min_length=5, max_length=254)
    decision: Literal["accept", "decline"]


@app.post("/api/opportunities/invitations/respond",
          tags=["opportunities"], include_in_schema=False)
async def connect_respond_invitation(
    body: ConnectInvitationResponse, request: Request,
) -> dict[str, object]:
    """Explicit token-holder response; never treats bearer proof as identity verification."""
    if not re.fullmatch(r"INT-[A-Za-z0-9-]{6,80}", body.intake_id):
        raise HTTPException(status_code=422, detail="INVALID_INTAKE_ID")
    if not re.fullmatch(r"inv_[0-9a-f]{16}", body.invitation_id):
        raise HTTPException(status_code=422, detail="INVALID_INVITATION_ID")
    try:
        result = await intake_repository.respond_connect_invitation(
            intake_id=body.intake_id, invitation_id=body.invitation_id,
            token=body.token, email=body.email, decision=body.decision,
        )
    except ValueError as exc:
        # Do not expose the recipient address or token-match reason publicly.
        if str(exc) == "INVITATION_DECISION_CONFLICT":
            raise HTTPException(status_code=409, detail="RESPONSE_ALREADY_RECORDED") from exc
        if str(exc) == "INVITATION_EXPIRED":
            raise HTTPException(status_code=410, detail="INVITATION_EXPIRED") from exc
        raise HTTPException(status_code=403, detail="INVITATION_INVALID") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="RESPONSE_STORAGE_UNAVAILABLE") from exc
    if result is None:
        raise HTTPException(status_code=404, detail="INVITATION_NOT_FOUND")
    return {
        "received": True, **result,
        "receipt_type": "SOURCE_STORED_TOKEN_HOLDER_RESPONSE",
        "mailbox_ownership_verified": False,
    }


@app.get("/api/intake/recent", tags=["intake"], include_in_schema=False)
async def intake_recent(request: Request, limit: int = 20) -> dict[str, object]:
    """Private customer-intake operations view — always requires the admin secret."""
    _require_admin_secret(request)
    if not settings.public_intake_enabled:
        raise HTTPException(status_code=503, detail="Public intake API is disabled")

    return {
        "intake_email": CANONICAL_INTAKE_EMAIL,
        "storage": intake_repository.storage_label(),
        "records": await intake_repository.list_recent(limit=limit),
    }


def _safe_analytics_metadata(value: dict[str, object]) -> dict[str, object]:
    """Bound anonymous public analytics metadata before storing."""
    safe: dict[str, object] = {}
    for key, raw in list(value.items())[:30]:
        k = str(key).strip()[:80]
        if not k:
            continue
        if isinstance(raw, (str, int, float, bool)) or raw is None:
            safe[k] = str(raw)[:500] if isinstance(raw, str) else raw
        elif isinstance(raw, list):
            safe[k] = [str(item)[:160] for item in raw[:20]]
        elif isinstance(raw, dict):
            safe[k] = {str(child_key)[:80]: str(child_val)[:160] for child_key, child_val in list(raw.items())[:20]}
        else:
            safe[k] = str(raw)[:160]
    return safe


@app.post("/api/analytics/event", tags=["analytics"], response_model=PublicAnalyticsEventResponse)
async def public_analytics_event(
    body: PublicAnalyticsEventRequest,
    request: Request,
) -> PublicAnalyticsEventResponse:
    client_host = request.client.host if request.client else "unknown"
    event = build_analytics_event(
        event_name=body.event_name,
        request_id=body.request_id,
        session_id=body.session_id,
        page_path=body.page_path,
        page_url=body.page_url,
        referrer=body.referrer,
        utm_source=body.utm_source,
        utm_medium=body.utm_medium,
        utm_campaign=body.utm_campaign,
        component=body.component,
        metadata={
            **_safe_analytics_metadata(body.metadata),
            "client_host": client_host,
            "user_agent": (request.headers.get("user-agent") or "")[:300],
        },
    )
    try:
        stored = await analytics_store.record(event)
    except Exception as exc:
        logger.warning("public_analytics_event_failed event=%s err=%s", body.event_name, exc)
        raise HTTPException(status_code=503, detail="Analytics temporarily unavailable") from exc
    return PublicAnalyticsEventResponse(event_id=stored.event_id)


@app.get("/api/analytics/recent", tags=["analytics"], include_in_schema=False)
async def analytics_recent(request: Request, limit: int = 50) -> dict[str, object]:
    """Operations view — requires admin secret as X-Admin-Secret when configured."""
    admin_secret = _admin_dashboard_secret()
    if admin_secret:
        auth = request.headers.get("X-Admin-Secret", "")
        if auth != admin_secret:
            raise HTTPException(status_code=403, detail="Invalid admin secret")
    return {"records": await analytics_store.recent(limit=limit)}


@app.get("/api/analytics/traction", tags=["analytics"], include_in_schema=False)
async def analytics_traction(request: Request, days: int = 30) -> dict[str, object]:
    """Internal traction dashboard — requires ADMIN_DASHBOARD_SECRET as X-Admin-Secret."""
    admin_secret = _admin_dashboard_secret()
    if not admin_secret:
        raise HTTPException(status_code=503, detail="Admin dashboard secret is not configured")
    auth = request.headers.get("X-Admin-Secret", "")
    if auth != admin_secret:
        raise HTTPException(status_code=403, detail="Invalid admin secret")
    window_days = max(1, min(days, 365))
    return {
        "window_days": window_days,
        "generated_at": datetime.now(UTC).isoformat(),
        **await analytics_store.summary(days=window_days),
    }


def _sandbox_token_header(request: Request) -> str:
    token = (request.headers.get("X-Sandbox-Token") or "").strip()
    if not token:
        raise HTTPException(status_code=401, detail="X-Sandbox-Token header required")
    return token


def _sandbox_session_response(session: object) -> SandboxSessionResponse:
    from noetfield_governance.sandbox_service import SandboxSession

    if not isinstance(session, SandboxSession):
        raise TypeError("expected SandboxSession")
    payload = session.to_dict()
    payload["upgrade_url"] = settings.sandbox_copilot_pack_intake_url
    return SandboxSessionResponse.model_validate(payload)


@app.get("/api/sandbox/health", tags=["sandbox"])
async def sandbox_api_health() -> dict[str, object]:
    return sandbox_health()


@app.post("/api/sandbox/provision", tags=["sandbox"], response_model=SandboxSessionResponse)
async def sandbox_provision(
    body: SandboxProvisionRequest,
    request: Request,
) -> SandboxSessionResponse:
    if not settings.sandbox_enabled:
        raise HTTPException(status_code=503, detail="Sandbox API is disabled")
    client_host = request.client.host if request.client else "unknown"
    client_key = f"{client_host}:{body.email.strip().lower()}"
    try:
        session = await provision_sandbox(
            email=body.email,
            org=body.org,
            client_key=client_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    logger.info("sandbox_provisioned tenant_id=%s email_domain=%s", session.tenant_id, session.email.rsplit("@", 1)[-1])
    return _sandbox_session_response(session)


@app.get("/api/sandbox/session", tags=["sandbox"], response_model=SandboxSessionResponse)
async def sandbox_session_get(request: Request) -> SandboxSessionResponse:
    if not settings.sandbox_enabled:
        raise HTTPException(status_code=503, detail="Sandbox API is disabled")
    token = _sandbox_token_header(request)
    session = await get_sandbox_session(token)
    return _sandbox_session_response(session)


@app.patch("/api/sandbox/session", tags=["sandbox"], response_model=SandboxSessionResponse)
async def sandbox_session_patch(
    body: SandboxPatchRequest,
    request: Request,
) -> SandboxSessionResponse:
    if not settings.sandbox_enabled:
        raise HTTPException(status_code=503, detail="Sandbox API is disabled")
    token = _sandbox_token_header(request)
    session = await update_sandbox_session(
        token,
        trial_step=body.trial_step,
        m365_connected=body.m365_connected,
    )
    return _sandbox_session_response(session)


@app.post("/api/sandbox/evaluate", tags=["sandbox"])
async def sandbox_api_evaluate(request: Request) -> dict[str, object]:
    if not settings.sandbox_enabled:
        raise HTTPException(status_code=503, detail="Sandbox API is disabled")
    token = _sandbox_token_header(request)
    return await sandbox_evaluate(token)


@app.post("/api/sandbox/factory-demo", tags=["sandbox"])
async def sandbox_api_factory_demo(
    body: SandboxFactoryDemoRequest,
    request: Request,
) -> dict[str, object]:
    if not settings.sandbox_enabled:
        raise HTTPException(status_code=503, detail="Sandbox API is disabled")
    token = _sandbox_token_header(request)
    return await sandbox_factory_demo(token, body.factory_id)


@app.get("/api/sandbox/export/board.pdf", tags=["sandbox"])
async def sandbox_export_board_pdf(request: Request) -> Response:
    if not settings.sandbox_enabled:
        raise HTTPException(status_code=503, detail="Sandbox API is disabled")
    token = _sandbox_token_header(request)
    session = await get_sandbox_session(token)
    pdf = build_board_export_pdf(session)
    filename = f"noetfield-board-sandbox-{session.tenant_id}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# Private corporate buyer / originator / partner CRM.
# The Web3 Fieldwork contact database is never read or written by these routes.
class CorporateAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2,max_length=200)
    kind: Literal["buyer","asset_originator","referral_partner","delivery_partner",
                  "capital_partner","advisor","other"] = "buyer"
    sector: Literal["private_credit","real_estate","business_acquisition",
                    "financial_services","professional_services","technology",
                    "industry","other"] = "other"
    owner: str = Field(min_length=1,max_length=100)
    website: str = Field(default="",max_length=1000)
    country: str = Field(default="",max_length=80)
    notes: str = Field(default="",max_length=2000)


class CorporatePersonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str
    full_name: str = Field(min_length=2,max_length=140)
    email: str = Field(default="",max_length=254)
    role: str = Field(default="",max_length=140)
    source_ref: str = Field(default="",max_length=1000)
    consent_marketing: bool = False


class CorporateDealRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str
    offer: Literal["rwa_technical_sprint","ai_sales_os_pilot","asset_administration",
                   "business_automation","strategic_partnership","engineering_services",
                   "revenue_growth_consultation","revenue_system_diagnostic","revenue_engine_build",
                   "growth_operating_partnership","other"]
    owner: str = Field(min_length=1,max_length=120)
    next_action: str = Field(min_length=1,max_length=400)
    currency: Literal["usd","cad"] = "cad"
    estimated_minor: int = Field(default=0,ge=0,le=1000000000000)
    next_date: str = ""
    person_id: str = ""
    source_intake_id: str = ""
    source_channel: str = Field(default="manual",max_length=80)
    referrer_account_id: str = ""
    summary: str = Field(default="",max_length=2200)


class CorporateImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intake_id: str
    offer: Literal["rwa_technical_sprint","ai_sales_os_pilot","asset_administration",
                   "business_automation","strategic_partnership","engineering_services",
                   "revenue_growth_consultation","revenue_system_diagnostic","revenue_engine_build",
                   "growth_operating_partnership","other"]
    owner: str = Field(min_length=1,max_length=120)
    next_action: str = Field(min_length=1,max_length=400)
    currency: Literal["usd","cad"] = "cad"
    estimated_minor: int = Field(default=0,ge=0,le=1000000000000)
    next_date: str = ""


class CorporateDealUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    stage: Literal["NEW","QUALIFYING","DISCOVERY","SCOPE_SENT",
                   "NEGOTIATING","SIGNED","IN_DELIVERY","DELIVERED","RETAINED","LOST"]
    owner: str = Field(min_length=1,max_length=120)
    next_action: str = Field(min_length=1,max_length=400)
    next_date: str = ""
    estimated_minor: int = Field(default=0,ge=0,le=1000000000000)
    summary: str = Field(default="",max_length=2200)
    accepted_scope_url: str = Field(default="",max_length=1000)


class CorporateActivityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["RELATIONSHIP_DECISION","NOTE","CALL_ATTEMPT","EMAIL_SENT_REPORTED","REPLY_REPORTED",
                  "MEETING_PROPOSED","MEETING_CLARIFICATION_REQUIRED","MEETING_INVITE_SENT",
                  "MEETING_BOOKED_REPORTED","MEETING_BOOKED_CONFIRMED","MEETING_HELD",
                  "MEETING_CANCELLED","MEETING_NO_SHOW","MEETING_OUTCOME_CAPTURED",
                  "SCOPE_SENT","SCOPE_SIGNED",
                  "REFERRAL_PROPOSED","REFERRAL_ACCEPTED","DELIVERY_ACCEPTED","FOLLOWUP_COMPLETED"]
    actor: str = Field(min_length=1,max_length=120)
    note: str = Field(min_length=1,max_length=2000)
    evidence_url: str = Field(default="",max_length=1000)
    decision: dict[str, Any] | None = None
    meeting_event: dict[str, Any] | None = None
    meeting_outcome: dict[str, Any] | None = None


@app.get("/api/corporate-crm/health", tags=["operations"], include_in_schema=False)
async def corporate_crm_private_health(request: Request) -> dict[str, object]:
    _require_connect_desk_operator(request)
    return {
        "workspace": "NOETFIELD_CORPORATE_ONLY",
        "database_ready": bool(getattr(app.state, "corporate_crm_ready", False)),
        "fieldwork_data_shared": False,
        "source": "postgres_table_bootstrap_readback",
    }


@app.get("/api/corporate-crm/app", tags=["operations"], include_in_schema=False)
async def corporate_crm_workspace() -> Response:
    """The public shell contains no records; private API requires scoped cookie."""
    return FileResponse(
        _REPO_ROOT / "services/governance/noetfield_governance/private_corporate_crm.html",
        media_type="text/html",
        headers={"Cache-Control":"private, no-store","X-Robots-Tag":"noindex, nofollow"},
    )


@app.get("/api/corporate-crm/scenario-lab", tags=["operations"], include_in_schema=False)
async def corporate_commercial_scenario_lab(request: Request) -> Response:
    """Operator-only synthetic walkthrough; no production CRM, worker or payment mutations."""
    _require_connect_desk_operator(request)
    return FileResponse(
        _REPO_ROOT / "services/governance/noetfield_governance/private_commercial_scenario_lab.html",
        media_type="text/html",
        headers={"Cache-Control":"private, no-store",
                 "X-Robots-Tag":"noindex, nofollow",
                 "Content-Security-Policy":"frame-ancestors 'none'"},
    )


@app.get("/api/corporate-crm/board", tags=["operations"], include_in_schema=False)
async def corporate_crm_board(
    request: Request, search: str = "", stage: str = "", offer: str = "", limit: int = 100,
) -> dict[str, object]:
    from noetfield_governance.corporate_crm import CorporateCRMError, dashboard
    _require_connect_desk_operator(request)
    try:
        return await dashboard(settings,search=search,stage=stage,offer=offer,limit=limit)
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


class CorporateRecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    execute: bool = False
    limit: int = Field(default=80, ge=1, le=100)


@app.get("/api/corporate-crm/operations/plan",
         tags=["operations"], include_in_schema=False)
async def corporate_revenue_plan(request: Request) -> dict[str, object]:
    """P1/P2: explainable work queue, not proof that an agent contacted buyers."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_revenue_ops import revenue_plan
    return await revenue_plan(settings)


@app.post("/api/corporate-crm/operations/recover-intakes",
          tags=["operations"], include_in_schema=False)
async def corporate_recover_intakes(
    body: CorporateRecoveryRequest, request: Request,
) -> dict[str, object]:
    """P0: scoped, idempotent historical Noetfield source projection."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_revenue_ops import recover_intakes
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        return await recover_intakes(settings, execute=body.execute, limit=body.limit)
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/corporate-crm/operations/cycle-status",
         tags=["operations"], include_in_schema=False)
async def corporate_revenue_cycle_status(request: Request) -> dict[str, object]:
    _require_connect_desk_operator(request)
    worker = get_corporate_revenue_worker()
    if worker is None:
        return {"configured": False, "latest": None}
    return await worker.status()


@app.post("/api/corporate-crm/operations/run-cycle",
          tags=["operations"], include_in_schema=False)
async def corporate_revenue_run_cycle(request: Request) -> dict[str, object]:
    _require_connect_desk_operator(request)
    worker = get_corporate_revenue_worker()
    if worker is None:
        raise HTTPException(status_code=503, detail="CORPORATE_REVENUE_LOOP_DISABLED")
    return await worker.run_once()


class CorporateCustomerAccessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deal_id: str
    email: str = Field(min_length=3, max_length=254)
    actor: str = Field(min_length=2, max_length=120)
    evidence_url: str = Field(default="", max_length=1200)
    revoke: bool = False


class CorporateOperatorNextActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    next_action: str = Field(min_length=1,max_length=400)


async def _corporate_operator_identity(request:Request):
    from noetfield_governance import corporate_agent_readback as ops
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        run=await ops.authorize_operator(request.headers.get("authorization",""))
    except CorporateCRMError as exc:
        raise HTTPException(status_code=401,detail=str(exc)) from exc
    return {"client_id":"github-founder-coding-relay","company_id":"noetfield-systems-inc",
            "workspace":"corporate-crm","scope":ops.OPERATOR_SOURCE,
            "permissions":["crm:read","crm:next_action"],"workflow_run":run}


@app.get("/api/corporate-crm/operator/deals",tags=["operations"],include_in_schema=False)
async def corporate_operator_list(request:Request):
    from noetfield_governance import corporate_agent_readback as ops
    identity=await _corporate_operator_identity(request)
    return {"operator":identity,"result":await ops.operator_list(settings)}


@app.get("/api/corporate-crm/operator/deals/{deal_id}",tags=["operations"],include_in_schema=False)
async def corporate_operator_detail(deal_id:str,request:Request):
    from noetfield_governance import corporate_agent_readback as ops
    from noetfield_governance.corporate_crm import CorporateCRMError
    identity=await _corporate_operator_identity(request)
    try:
        return {"operator":identity,"result":await ops.operator_detail(settings,deal_id)}
    except CorporateCRMError as exc:
        raise HTTPException(status_code=404,detail="OPERATOR_DEAL_NOT_FOUND") from exc


@app.patch("/api/corporate-crm/operator/deals/{deal_id}",tags=["operations"],include_in_schema=False)
async def corporate_operator_update(deal_id:str,body:CorporateOperatorNextActionRequest,request:Request):
    from noetfield_governance import corporate_agent_readback as ops
    from noetfield_governance.corporate_crm import CorporateCRMError
    identity=await _corporate_operator_identity(request)
    try:
        result=await ops.operator_next_action(settings,deal_id=deal_id,**body.model_dump())
        return {"operator":identity,"result":result}
    except CorporateCRMError as exc:
        if str(exc) in {"OPERATOR_DEAL_SCOPE_DENIED","DEAL_NOT_FOUND","INVALID_DEAL_ID"}:
            raise HTTPException(status_code=404,detail="OPERATOR_DEAL_NOT_FOUND") from exc
        raise HTTPException(status_code=409,detail=str(exc)) from exc


class CorporateAgentReadbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observation_ids: list[str] = Field(default_factory=list,max_length=20)


class CorporateEligibilityInquiryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message_id: str = Field(min_length=12,max_length=64)
    organization: str = Field(min_length=2,max_length=200)
    website: str = Field(min_length=10,max_length=1000)
    country: str = Field(min_length=2,max_length=80)
    contact_name: str = Field(min_length=2,max_length=140)
    contact_email: str = Field(min_length=5,max_length=254)
    contact_role: str = Field(min_length=2,max_length=140)
    source_url: str = Field(min_length=10,max_length=1000)


@app.post("/api/corporate-crm/agent/readback",tags=["operations"],include_in_schema=False)
async def corporate_agent_readback(body:CorporateAgentReadbackRequest,request:Request)->dict[str,object]:
    from noetfield_governance import corporate_agent_readback as ops
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        run=await ops.authorize(request.headers.get("authorization",""))
    except CorporateCRMError as exc:
        raise HTTPException(status_code=401,detail=str(exc)) from exc
    try:
        return {**await ops.readback(settings,body.observation_ids),"workflow_run":run}
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.post("/api/corporate-crm/agent/eligibility-inquiry",tags=["operations"],include_in_schema=False)
async def corporate_agent_eligibility_inquiry(body:CorporateEligibilityInquiryRequest,request:Request)->dict[str,object]:
    from noetfield_governance import corporate_agent_readback as ops
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        run=await ops.authorize(request.headers.get("authorization",""))
    except CorporateCRMError as exc:
        raise HTTPException(status_code=401,detail=str(exc)) from exc
    try:
        return {**await ops.record_eligibility_inquiry(settings,body.model_dump()),"workflow_run":run}
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.get("/api/corporate-crm/agent/relationship-context/{deal_id}",tags=["operations"],include_in_schema=False)
async def corporate_agent_relationship_context(deal_id:str,request:Request,mission:str="AEGIS/#607"):
    from noetfield_governance import corporate_agent_readback as ops
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        run=await ops.authorize(request.headers.get("authorization",""))
    except CorporateCRMError as exc:
        raise HTTPException(status_code=401,detail=str(exc)) from exc
    try:
        if mission not in ops.MAIL_MISSIONS:
            raise CorporateCRMError("INVALID_MAILBOX_MISSION")
        return {**await ops.relationship_context(settings,deal_id=deal_id,mission=mission),"workflow_run":run}
    except CorporateCRMError as exc:
        raise HTTPException(status_code=404,detail="RELATIONSHIP_CONTEXT_NOT_FOUND") from exc


@app.get("/api/corporate-crm/relationships/{deal_id}/communication-context",tags=["operations"],include_in_schema=False)
async def corporate_operator_relationship_context(deal_id:str,request:Request):
    _require_connect_desk_operator(request)
    from noetfield_governance import corporate_agent_readback as ops
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        return await ops.relationship_context(settings,deal_id=deal_id)
    except CorporateCRMError as exc:
        raise HTTPException(status_code=404,detail="RELATIONSHIP_CONTEXT_NOT_FOUND") from exc


class CorporateMailboxReconcileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[dict] = Field(min_length=1,max_length=20)


@app.post("/api/corporate-crm/agent/mailbox-reconcile",tags=["operations"],include_in_schema=False)
async def corporate_agent_mailbox_reconcile(body:CorporateMailboxReconcileRequest,request:Request):
    from noetfield_governance import corporate_agent_readback as ops
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        run=await ops.authorize(request.headers.get("authorization",""))
    except CorporateCRMError as exc:
        raise HTTPException(status_code=401,detail=str(exc)) from exc
    try:
        return {**await ops.reconcile_mailbox_batch(settings,body.items),"workflow_run":run}
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


class CorporateResearchPromoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_key: str = Field(min_length=5,max_length=200)
    contact_name: str = Field(min_length=2,max_length=140)
    contact_email: str = Field(min_length=5,max_length=254)
    contact_basis: Literal["OPTED_IN","EXISTING_RELATIONSHIP",
       "PUBLIC_BUSINESS_PARTNERSHIP_CHANNEL","INTRODUCED_BY_MUTUAL_CONTACT",
       "OTHER_DOCUMENTED_BASIS"]
    contact_evidence: str = Field(min_length=10,max_length=1000)
    role_relevance: str = Field(default="",max_length=500)
    publication_no_solicitation: bool = False
    owner: str = Field(min_length=2,max_length=120)
    next_action: str = Field(min_length=4,max_length=400)


@app.get("/api/corporate-crm/research/status",tags=["operations"],include_in_schema=False)
async def corporate_research_status(request: Request) -> dict[str,object]:
    _require_connect_desk_operator(request)
    return corporate_discovery_status()


@app.get("/api/corporate-crm/research",tags=["operations"],include_in_schema=False)
async def corporate_research_list(request: Request,limit:int=100)->dict[str,object]:
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_discovery import research_board
    return await research_board(settings,limit=limit)


@app.post("/api/corporate-crm/research/sync",tags=["operations"],include_in_schema=False)
async def corporate_research_sync(request: Request)->dict[str,object]:
    _require_connect_desk_operator(request)
    return await run_corporate_discovery_once(settings)


class EngineeringProposalBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[dict] = Field(min_length=1,max_length=100)


@app.post("/api/corporate-crm/research/engineering-proposals",tags=["operations"],include_in_schema=False)
async def corporate_engineering_proposals(body:EngineeringProposalBatchRequest,request:Request)->dict[str,object]:
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_engineering_proposals import import_engineering_proposals
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        return await import_engineering_proposals(settings,body.items)
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


class ProblemObservationBatchRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    items: list[dict] = Field(min_length=1,max_length=20)


@app.post("/api/corporate-crm/research/problem-observations",tags=["operations"],include_in_schema=False)
async def corporate_problem_observation_ingest(body:ProblemObservationBatchRequest,request:Request)->dict[str,object]:
    from noetfield_governance import corporate_problem_observations as problems
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        run=await problems.authenticate(request.headers.get("authorization",""))
    except CorporateCRMError as exc:
        raise HTTPException(status_code=401,detail=str(exc)) from exc
    try:
        return await problems.ingest(settings,body.items,run)
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.post("/api/corporate-crm/research/promote",tags=["operations"],include_in_schema=False)
async def corporate_research_promote(
    body: CorporateResearchPromoteRequest,request: Request,
)->dict[str,object]:
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_discovery import promote_corporate_source
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        return await promote_corporate_source(settings,**body.model_dump())
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


class CorporateOutboundSendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deal_id: str
    subject: str = Field(min_length=4,max_length=160)
    body: str = Field(min_length=20,max_length=5000)
    actor: str = Field(min_length=2,max_length=120)


class CorporateOutreachSuppressRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deal_id: str
    actor: str = Field(min_length=2,max_length=120)


@app.post("/api/corporate-crm/outreach/suppress",tags=["operations"],include_in_schema=False)
async def corporate_outreach_suppress(
    body:CorporateOutreachSuppressRequest,request:Request,
)->dict[str,object]:
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_outbound import suppress_sourced_recipient
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        return await suppress_sourced_recipient(settings,**body.model_dump())
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.post("/api/corporate-crm/outreach/send",tags=["operations"],include_in_schema=False)
async def corporate_outreach_send(
    body:CorporateOutboundSendRequest,request:Request,
)->dict[str,object]:
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_outbound import send_sourced_outreach
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        return await send_sourced_outreach(settings,**body.model_dump())
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


class NativeCommunicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deal_id: UUID
    purpose: Literal["commercial"]
    expected_relationship_decision_id: str | None = Field(default=None,max_length=36)
    action_id: str | None = Field(default=None,min_length=12,max_length=120)
    subject: str = Field(min_length=4,max_length=160)
    body: str = Field(min_length=20,max_length=5000)


@app.get("/api/communication/context/{deal_id}",tags=["operations"],include_in_schema=False)
async def native_communication_context(deal_id:UUID,request:Request)->dict[str,object]:
    # Same existing server-to-server identity and deal scope as execute.
    # Never accept agent-supplied recipient or CRM records as authority.
    secret=os.environ.get("NOETFIELD_NATIVE_COMMUNICATION_KEY","")
    presented=request.headers.get("Authorization","")
    if not secret or len(secret)<32 or not hmac.compare_digest(presented,"Bearer "+secret):
        raise HTTPException(status_code=403,detail="Native corporate communication identity required")
    from noetfield_governance.corporate_agent_readback import relationship_context
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        return await relationship_context(settings,deal_id=str(deal_id))
    except CorporateCRMError as exc:
        raise HTTPException(status_code=404,detail="RELATIONSHIP_CONTEXT_NOT_FOUND") from exc


@app.post("/api/communication/execute",tags=["operations"],include_in_schema=False)
async def native_communication_execute(body:NativeCommunicationRequest,request:Request)->dict[str,object]:
    # Dedicated server credential, restricted to this native corporate route.
    # Never accept sender, recipient, authority, CRM or verification flags.
    secret=os.environ.get("NOETFIELD_NATIVE_COMMUNICATION_KEY","")
    presented=request.headers.get("Authorization","")
    if not secret or len(secret)<32 or not hmac.compare_digest(presented,"Bearer "+secret):
        raise HTTPException(status_code=403,detail="Native corporate communication identity required")
    from noetfield_governance.corporate_outbound import send_sourced_outreach
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        return await send_sourced_outreach(settings,deal_id=str(body.deal_id),
            subject=body.subject,body=body.body,actor="Native corporate communication adapter",action_id=body.action_id,
            expected_relationship_decision_id=body.expected_relationship_decision_id)
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.post("/api/corporate-crm/outreach/reconcile",tags=["operations"],include_in_schema=False)
async def corporate_outreach_reconcile(request:Request)->dict[str,object]:
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_outbound import reconcile_real_replies
    return await reconcile_real_replies(settings)


@app.get("/api/corporate-crm/growth/funnel",tags=["operations"],include_in_schema=False)
async def corporate_growth_funnel(request:Request,limit:int=12)->dict[str,object]:
    """Private read-only evidence chain: original research → real revenue."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_growth_funnel import growth_funnel_snapshot
    return await growth_funnel_snapshot(settings,limit=limit)


class FounderScoutRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=5, ge=1, le=5)
    source_key: str = Field(default="", max_length=200)


@app.get("/api/corporate-crm/founder/scout",tags=["operations"],include_in_schema=False)
async def corporate_founder_scout(request: Request,limit: int = 12) -> dict[str,object]:
    """Founder-ready source evidence, never a manually populated fake buyer list."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_founder_scout import founder_scout_board
    return await founder_scout_board(settings,limit=limit)


@app.post("/api/corporate-crm/founder/scout/run",tags=["operations"],include_in_schema=False)
async def corporate_founder_scout_run(
    body: FounderScoutRunRequest, request: Request,
) -> dict[str,object]:
    """One bounded public site research cycle; no outreach or CRM promotion."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_founder_scout import run_scout_batch
    return await run_scout_batch(settings,limit=body.limit,source_key=body.source_key)


class FounderAIRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=2, ge=1, le=2)
    source_key: str = Field(default="", max_length=200)


@app.get("/api/corporate-crm/founder/ai",tags=["operations"],include_in_schema=False)
async def corporate_founder_ai(request:Request,limit:int=25)->dict[str,object]:
    """Source-grounded LLM suggestions + real provider receipts; private only."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_founder_ai import founder_ai_board
    return await founder_ai_board(settings,limit=limit)


@app.post("/api/corporate-crm/founder/ai/run",tags=["operations"],include_in_schema=False)
async def corporate_founder_ai_run(body:FounderAIRunRequest,request:Request)->dict[str,object]:
    """Limited real model reasoning; never perform outreach or customer billing."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_founder_ai import run_ai_batch
    return await run_ai_batch(settings,limit=body.limit,source_key=body.source_key)


@app.get("/api/corporate-crm/founder/missions",tags=["operations"],include_in_schema=False)
async def corporate_founder_missions(request:Request,limit:int=12)->dict[str,object]:
    """Read live account research, agent tasks and paid delivery next actions."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_founder_missions import founder_mission_board
    return await founder_mission_board(settings,limit=limit)


@app.post("/api/corporate-crm/founder/missions/refresh",
          tags=["operations"],include_in_schema=False)
async def corporate_founder_missions_refresh(request:Request)->dict[str,object]:
    """Refresh source-backed mission ledger only; does not send or charge."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_founder_missions import materialize_missions
    return await materialize_missions(settings,limit=150)


@app.get("/api/corporate-crm/outreach/metrics",tags=["operations"],include_in_schema=False)
async def corporate_outreach_metrics(request:Request)->dict[str,object]:
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_outbound import provider_outreach_metrics
    return await provider_outreach_metrics(settings)


@app.post("/api/corporate-crm/customers/access", tags=["operations"], include_in_schema=False)
async def corporate_customer_membership(
    body: CorporateCustomerAccessRequest, request: Request,
) -> dict[str, object]:
    """Explicit per-customer authorization; no contact/email is sent."""
    _require_connect_desk_operator(request)
    from noetfield_governance.customer_portal import grant_customer_access
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        return await grant_customer_access(settings, **body.model_dump())
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.get("/api/corporate-crm/customer/app", tags=["operations"], include_in_schema=False)
async def corporate_customer_portal() -> Response:
    return FileResponse(
        _REPO_ROOT / "services/governance/noetfield_governance/private_customer_portal.html",
        media_type="text/html",
        headers={"Cache-Control":"private, no-store",
                 "X-Robots-Tag":"noindex, nofollow",
                 "Referrer-Policy":"no-referrer"},
    )


@app.get("/api/corporate-crm/customer/me", tags=["operations"], include_in_schema=False)
async def corporate_customer_cases(request: Request) -> Response:
    from noetfield_governance.customer_portal import authenticate_customer, customer_cases
    auth = request.headers.get("authorization") or ""
    token = auth[7:] if auth.startswith("Bearer ") else ""
    identity = await authenticate_customer(token)
    result = await customer_cases(settings, identity=identity)
    return JSONResponse(content=result,headers={"Cache-Control":"private, no-store",
                "Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff"})


class CorporateWorkPacketRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deal_id: str


class CorporateCustomerAcceptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    deal_id: str


@app.post("/api/corporate-crm/customer/accept",tags=["operations"],include_in_schema=False)
async def corporate_customer_accept(
    body:CorporateCustomerAcceptRequest,request:Request,
)->dict[str,object]:
    """Only a provider-verified scoped customer may accept their verified delivery."""
    from noetfield_governance.customer_portal import authenticate_customer
    from noetfield_governance.corporate_workpacket import customer_accept_workpacket,WorkPacketError
    bearer=request.headers.get("authorization") or ""
    token=bearer[7:] if bearer.startswith("Bearer ") else ""
    identity=await authenticate_customer(token)
    try:
        return await customer_accept_workpacket(settings,deal_id=body.deal_id,identity=identity)
    except WorkPacketError as exc:
        raise HTTPException(status_code=409,detail=str(exc)) from exc


@app.get("/api/corporate-crm/customer/acceptance/{receipt_id}",
         tags=["operations"],include_in_schema=False)
async def corporate_customer_acceptance_receipt(receipt_id:str,request:Request)->dict[str,object]:
    """Admin-only receipt used as immutable delivery acceptance evidence."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_workpacket import acceptance_receipt
    return await acceptance_receipt(settings,receipt_id=receipt_id)


class PaidRwaClinicCaseRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    deal_id: str
    clinic_case: dict[str,Any]


@app.post("/api/corporate-crm/customer/rwa/submit-case",
          tags=["operations"],include_in_schema=False)
async def corporate_customer_rwa_case_submit(
    body:PaidRwaClinicCaseRequest,request:Request,
)->dict[str,object]:
    """Verified original paid buyer supplies real case context, not Founder."""
    from noetfield_governance.customer_portal import (
        authenticate_customer,customer_submit_paid_native_rwa_case
    )
    from noetfield_governance.corporate_workpacket import WorkPacketError
    from noetfield_governance.corporate_crm import CorporateCRMError
    auth=request.headers.get("authorization") or ""
    bearer=auth[7:] if auth.startswith("Bearer ") else ""
    identity=await authenticate_customer(bearer)
    try:
        return await customer_submit_paid_native_rwa_case(
            settings,deal_id=body.deal_id,
            clinic_case=body.clinic_case,identity=identity)
    except CorporateCRMError as exc:
        raise HTTPException(status_code=403,detail=str(exc)) from exc
    except WorkPacketError as exc:
        raise HTTPException(status_code=409,detail=str(exc)) from exc


@app.post("/api/corporate-crm/workpackets/rwa/submit-case",
          tags=["operations"],include_in_schema=False)
async def corporate_rwa_clinic_submit(
    body:PaidRwaClinicCaseRequest,request:Request,
)->dict[str,object]:
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_rwa_execution import submit_paid_native_clinic_case
    from noetfield_governance.corporate_workpacket import WorkPacketError
    try:
        return await submit_paid_native_clinic_case(
            settings,deal_id=body.deal_id,clinic_case=body.clinic_case)
    except WorkPacketError as exc:
        raise HTTPException(status_code=409,detail=str(exc)) from exc


@app.get("/api/corporate-crm/workpackets/rwa/{deal_id}",
         tags=["operations"],include_in_schema=False)
async def corporate_rwa_clinic_case_readback(
    deal_id:str,request:Request,
)->dict[str,object]:
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_rwa_execution import native_clinic_case_readback
    from noetfield_governance.corporate_workpacket import WorkPacketError
    try:
        return await native_clinic_case_readback(settings,deal_id=deal_id)
    except WorkPacketError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.post("/api/corporate-crm/workpackets/admit",tags=["operations"],include_in_schema=False)
async def corporate_workpacket_admit(body:CorporateWorkPacketRequest,request:Request)->dict[str,object]:
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_workpacket import admit_paid_workpacket,WorkPacketError
    try:
        return await admit_paid_workpacket(settings,deal_id=body.deal_id)
    except WorkPacketError as exc:
        raise HTTPException(status_code=409,detail=str(exc)) from exc


@app.post("/api/corporate-crm/workpackets/dispatch",tags=["operations"],include_in_schema=False)
async def corporate_workpacket_dispatch(body:CorporateWorkPacketRequest,request:Request)->dict[str,object]:
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_workpacket import dispatch_paid_workpacket,WorkPacketError
    try:
        return await dispatch_paid_workpacket(settings,deal_id=body.deal_id)
    except WorkPacketError as exc:
        raise HTTPException(status_code=409,detail=str(exc)) from exc


@app.post("/api/corporate-crm/workpackets/verify-draft",tags=["operations"],include_in_schema=False)
async def corporate_workpacket_verify_draft(
    body:CorporateWorkPacketRequest,request:Request,
)->dict[str,object]:
    """Operator requests an independent original-artifact check, NOT customer delivery."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_workpacket import verify_company_os_draft,WorkPacketError
    try:
        return await verify_company_os_draft(settings,deal_id=body.deal_id)
    except WorkPacketError as exc:
        raise HTTPException(status_code=409,detail=str(exc)) from exc


@app.post("/api/corporate-crm/workpackets/verifier-result",tags=["operations"],include_in_schema=False)
async def corporate_workpacket_verifier_result(request:Request)->dict[str,object]:
    """Signed independent verifier only; operator cookies have no authority here."""
    from noetfield_governance.corporate_workpacket import (
        verify_signed_result,record_signed_result,WorkPacketError,
    )
    try:
        raw=await request.body()
        event=verify_signed_result(raw,request.headers.get("x-noetfield-verifier-signature",""))
        return await record_signed_result(settings,event)
    except WorkPacketError as exc:
        raise HTTPException(status_code=401,detail=str(exc)) from exc


@app.get("/api/corporate-crm/workpackets/{deal_id}",tags=["operations"],include_in_schema=False)
async def corporate_workpacket_status(deal_id:str,request:Request)->dict[str,object]:
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_workpacket import workpacket_for_deal,WorkPacketError
    try:
        return await workpacket_for_deal(settings,deal_id=deal_id)
    except WorkPacketError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.get("/api/corporate-crm/integrations/demand-to-deal/summary", tags=["operations"], include_in_schema=False)
async def corporate_demand_to_deal_summary(request: Request, days: int = 90) -> dict[str, object]:
    """Private, PII-free executive funnel summary from canonical CRM records."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_crm import CorporateCRMError, demand_to_deal_summary
    try:
        return await demand_to_deal_summary(settings, days=days)
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/corporate-crm/integrations/demand-to-deal/webhook", tags=["integrations"], include_in_schema=False)
async def corporate_demand_to_deal_webhook(request: Request) -> dict[str, object]:
    """Narrow HMAC-authenticated ingestion for DEMAND TO DEAL; no operator auth bypass."""
    raw = await request.body()
    from noetfield_governance.demand_to_deal_integration import (
        ingest_event, DemandToDealIntegrationError,
    )
    try:
        return await ingest_event(settings, raw, request.headers)
    except DemandToDealIntegrationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.post("/api/corporate-crm/integrations/meeting-events/webhook", tags=["integrations"], include_in_schema=False)
async def corporate_meeting_event_webhook(request: Request) -> dict[str, object]:
    """Per-source HMAC meeting event ingress into the original CRM activity ledger."""
    from noetfield_governance.meeting_event_integration import (
        ingest_event, read_limited_body, MeetingEventIntegrationError,
    )
    try:
        raw = await read_limited_body(request)
        return await ingest_event(settings, raw, request.headers)
    except MeetingEventIntegrationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.post("/api/corporate-crm/accounts", tags=["operations"], include_in_schema=False)
async def corporate_crm_account(body: CorporateAccountRequest,request: Request) -> dict[str, object]:
    from noetfield_governance.corporate_crm import CorporateCRMError, account_create
    _require_connect_desk_operator(request)
    try:
        return await account_create(settings,**body.model_dump())
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.post("/api/corporate-crm/people", tags=["operations"], include_in_schema=False)
async def corporate_crm_person(body: CorporatePersonRequest,request: Request) -> dict[str, object]:
    from noetfield_governance.corporate_crm import CorporateCRMError, person_create
    _require_connect_desk_operator(request)
    try:
        return await person_create(settings,**body.model_dump())
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.post("/api/corporate-crm/deals", tags=["operations"], include_in_schema=False)
async def corporate_crm_deal(body: CorporateDealRequest,request: Request) -> dict[str, object]:
    from noetfield_governance.corporate_crm import CorporateCRMError, deal_create
    _require_connect_desk_operator(request)
    try:
        return await deal_create(settings,**body.model_dump())
    except CorporateCRMError as exc:
        raise HTTPException(status_code=409,detail=str(exc)) from exc


@app.post("/api/corporate-crm/import-intake", tags=["operations"], include_in_schema=False)
async def corporate_crm_import(body: CorporateImportRequest,request: Request) -> dict[str, object]:
    from noetfield_governance.corporate_crm import CorporateCRMError, import_intake
    _require_connect_desk_operator(request)
    try:
        return await import_intake(settings,**body.model_dump())
    except CorporateCRMError as exc:
        raise HTTPException(status_code=409,detail=str(exc)) from exc


@app.patch("/api/corporate-crm/deals/{deal_id}", tags=["operations"], include_in_schema=False)
async def corporate_crm_update_deal(
    deal_id: str,body: CorporateDealUpdateRequest,request: Request,
) -> dict[str, object]:
    from noetfield_governance.corporate_crm import CorporateCRMError, deal_update
    _require_connect_desk_operator(request)
    try:
        return await deal_update(settings,deal_id=deal_id,**body.model_dump())
    except CorporateCRMError as exc:
        raise HTTPException(status_code=409,detail=str(exc)) from exc


@app.get("/api/corporate-crm/bijan/brief/{deal_id}", tags=["operations"], include_in_schema=False)
async def corporate_crm_bijan_brief(deal_id: str, request: Request) -> dict[str, object]:
    """Read-only, original-CRM-specific advisor preparation; no customer outreach."""
    _require_connect_desk_operator(request)
    from noetfield_governance.corporate_bijan import native_corporate_bijan_brief
    from noetfield_governance.corporate_crm import CorporateCRMError
    try:
        return await native_corporate_bijan_brief(settings,deal_id=deal_id)
    except (CorporateCRMError, ValueError) as exc:
        raise HTTPException(status_code=404,detail=str(exc)) from exc


@app.get("/api/corporate-crm/deals/{deal_id}", tags=["operations"], include_in_schema=False)
async def corporate_crm_deal_detail(deal_id: str,request: Request) -> dict[str, object]:
    from noetfield_governance.corporate_crm import CorporateCRMError, detail
    _require_connect_desk_operator(request)
    try:
        return await detail(settings,deal_id=deal_id)
    except CorporateCRMError as exc:
        raise HTTPException(status_code=404,detail=str(exc)) from exc


@app.post("/api/corporate-crm/deals/{deal_id}/activities", tags=["operations"],
          include_in_schema=False)
async def corporate_crm_add_activity(
    deal_id: str,body: CorporateActivityRequest,request: Request,
) -> dict[str, object]:
    from noetfield_governance.corporate_crm import CorporateCRMError, activity_create
    _require_connect_desk_operator(request)
    try:
        return await activity_create(settings,deal_id=deal_id,**body.model_dump(exclude_none=True))
    except CorporateCRMError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


# Connect a Corporate CRM opportunity to the existing live Stripe / accepted
# scope lifecycle, not a new billing engine. Same scoped desk session and CSRF.
class CorporateCommercialStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["open","scope","reconcile_payment","start_delivery","deliver","close"]
    expected_revision: int | None = Field(default=None,ge=0)
    scope_ref: str = Field(default="",max_length=101)
    acceptance_evidence: str = Field(default="",max_length=1200)
    session_id: str = Field(default="",max_length=140)
    payer_authorization_url: str = Field(default="",max_length=1200)
    delivery_evidence: str = Field(default="",max_length=1200)
    acceptance_url: str = Field(default="",max_length=1200)
    next_action: str = Field(default="",max_length=350)


@app.post("/api/corporate-crm/deals/{deal_id}/commercial",
          tags=["operations"], include_in_schema=False)
async def corporate_crm_commercial_step(
    deal_id: str, body: CorporateCommercialStep, request: Request,
) -> dict[str, object]:
    from noetfield_governance.corporate_crm import (
        CorporateCRMError, commercial_step,
    )
    _require_connect_desk_operator(request)
    try:
        return await commercial_step(settings, deal_id=deal_id, **body.model_dump())
    except CorporateCRMError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# Internal commercial revenue operations: source-linked state, not a second
# CRM, checkout implementation, or auto-fulfillment process.
class CommercialCaseCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intake_id: str = Field(pattern=r"^INT-[A-Z0-9]{12}$")
    action: Literal["open", "scope", "reconcile_payment", "start_delivery", "deliver", "close"]
    expected_revision: int | None = Field(default=None, ge=0)
    offer: str = Field(default="", max_length=64)
    owner: str = Field(default="", max_length=120)
    next_action: str = Field(default="", max_length=350)
    due_date: str = Field(default="", max_length=10)
    scope_ref: str = Field(default="", max_length=101)
    acceptance_evidence: str = Field(default="", max_length=1200)
    payment_link_id: str = Field(default="", max_length=140)
    session_id: str = Field(default="", max_length=140)
    payer_authorization_url: str = Field(default="", max_length=1200)
    delivery_evidence: str = Field(default="", max_length=1200)
    acceptance_url: str = Field(default="", max_length=1200)


@app.post("/api/operations/commercial/cases", tags=["operations"], include_in_schema=False)
async def commercial_case_command(body: CommercialCaseCommand, request: Request) -> dict[str, object]:
    """Existing operator secret + canonical intake -> offer -> money -> delivery."""
    from noetfield_governance.commercial_pipeline import CommercialError, operate

    _require_connect_desk_operator(request)
    try:
        return await operate(settings, intake_id=body.intake_id, action=body.action,
            expected_revision=body.expected_revision, offer=body.offer,
            owner=body.owner, next_action=body.next_action, due_date=body.due_date,
            scope_ref=body.scope_ref, acceptance_evidence=body.acceptance_evidence,
            payment_link_id=body.payment_link_id, session_id=body.session_id,
            payer_authorization_url=body.payer_authorization_url,
            delivery_evidence=body.delivery_evidence, acceptance_url=body.acceptance_url)
    except CommercialError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/operations/commercial/funnel", tags=["operations"], include_in_schema=False)
async def commercial_case_funnel(request: Request, limit: int = 50) -> dict[str, object]:
    """PII-free owner, next action, paid evidence and delivery readback."""
    from noetfield_governance.commercial_pipeline import CommercialError, readback

    _require_connect_desk_operator(request)
    try:
        return await readback(settings, limit=limit)
    except CommercialError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/stripe/webhook", tags=["stripe"], include_in_schema=False)
async def stripe_commercial_webhook(request: Request) -> dict[str, object]:
    """Stripe checkout.session.completed — notify operations@ (commercial licensing only)."""
    from noetfield_governance.stripe_webhook import handle_stripe_webhook

    sig = (request.headers.get("stripe-signature") or "").strip()
    payload = await request.body()
    result = await handle_stripe_webhook(settings, payload, sig)
    if not result.get("ok"):
        err = str(result.get("error") or "webhook_error")
        if err == "invalid_signature":
            raise HTTPException(status_code=400, detail=err)
        if err in {"stripe_webhook_not_configured", "store_unavailable", "notification_failed"}:
            raise HTTPException(status_code=503, detail=err)
        raise HTTPException(status_code=400, detail=err)
    return result


@app.get("/api/ecosystem/public", tags=["ecosystem"])
async def ecosystem_public() -> dict[str, object]:
    """Non-secret config for www (also in assets/noetfield-ecosystem.json)."""
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "assets" / "noetfield-ecosystem.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    base = (settings.telegram_webhook_base_url or "https://platform.noetfield.com").strip().rstrip("/")
    return {
        "intake_email": CANONICAL_INTAKE_EMAIL,
        "intake_url": "https://www.noetfield.com/trust-brief/intake/",
        "chat_api_base": base,
    }


class TelegramWebhookBody(BaseModel):
    model_config = ConfigDict(extra="allow")


@app.get("/api/telegram/health", tags=["telegram"])
async def telegram_health() -> dict[str, object]:
    token = _secret(settings.telegram_bot_token)
    base = (settings.telegram_webhook_base_url or "").strip().rstrip("/")
    expected_webhook_url = f"{base}/api/telegram/webhook" if base else None
    payload: dict[str, object] = {
        "enabled": settings.telegram_bot_enabled,
        "configured": bool(token),
        "webhook_base_url_set": bool(base),
        "expected_webhook_url": expected_webhook_url,
        "webhook_secret_configured": bool(_secret(settings.telegram_webhook_secret)),
        "llm_configured": bool(_secret(settings.openrouter_api_key) or _secret(settings.gemini_api_key)),
    }
    if not token:
        payload["ready"] = False
        payload["hint"] = "Set TELEGRAM_BOT_TOKEN on the platform API host (not www)."
        return payload

    bot: dict[str, object] | None = None
    webhook: dict[str, object] | None = None
    try:
        me = await asyncio.to_thread(get_me, token=token)
        if isinstance(me.get("result"), dict):
            result = me["result"]
            bot = {
                "id": result.get("id"),
                "username": result.get("username"),
                "can_read_all_group_messages": result.get("can_read_all_group_messages"),
            }
        info = await asyncio.to_thread(get_webhook_info, token=token)
        webhook = summarize_webhook_info(info)
    except TelegramAPIError as exc:
        payload["telegram_api_error"] = str(exc)
        payload["ready"] = False
        return payload

    payload["bot"] = bot
    payload["webhook"] = webhook
    registered_url = str((webhook or {}).get("url") or "")
    url_ok = bool(expected_webhook_url and registered_url == expected_webhook_url)
    pending = int((webhook or {}).get("pending_update_count") or 0)
    last_err = (webhook or {}).get("last_error_message")
    payload["webhook_url_matches"] = url_ok
    payload["ready"] = (
        settings.telegram_bot_enabled
        and bool(bot)
        and bool(registered_url)
        and url_ok
        and not last_err
    )
    if not settings.telegram_bot_enabled:
        payload["hint"] = "TELEGRAM_BOT_ENABLED is false."
    elif not base:
        payload["hint"] = "Set TELEGRAM_WEBHOOK_BASE_URL and POST /api/telegram/register-webhook."
    elif not registered_url:
        payload["hint"] = "Webhook not registered — call POST /api/telegram/register-webhook."
    elif not url_ok:
        payload["hint"] = "Registered webhook URL does not match TELEGRAM_WEBHOOK_BASE_URL — re-register."
    elif last_err:
        payload["hint"] = f"Telegram reports webhook error: {last_err}"
    elif pending > 0:
        payload["hint"] = f"{pending} pending update(s) — delivery may be delayed; check API logs."
    elif not payload["llm_configured"]:
        payload["hint"] = "Commands work; free-text needs OPENROUTER_API_KEY or GEMINI_API_KEY."
    else:
        payload["hint"] = "Bot should respond. Send /start in Telegram to verify."
    return payload


@app.get("/api/ecosystem/health", tags=["ecosystem"])
async def ecosystem_health() -> dict[str, object]:
    """Combined status for website chat + Telegram + LLM providers."""
    chat = await public_chat_health()
    telegram = await telegram_health()
    intake = await intake_health()
    chat_ok = bool(chat.get("configured")) and settings.public_chat_enabled
    intake_ok = bool(intake.get("enabled"))
    telegram_ready = telegram.get("ready")
    if telegram_ready is not None:
        telegram_ok = bool(telegram_ready)
    else:
        telegram_ok = bool(telegram.get("configured")) and settings.telegram_bot_enabled
    return {
        "intake_email": CANONICAL_INTAKE_EMAIL,
        "website_chat": chat,
        "telegram": telegram,
        "intake_api": intake,
        "ok": chat_ok or telegram_ok or intake_ok,
    }


async def _process_telegram_update(update: dict[str, object]) -> None:
    """Background worker — Telegram requires a fast HTTP 200 from the webhook."""
    token = _secret(settings.telegram_bot_token)
    if not token:
        return
    try:
        handled = await handle_telegram_update(
            update,
            bot_token=token,
            chat_provider=settings.public_chat_provider,
            gemini_api_key=_secret(settings.gemini_api_key) or None,
            gemini_model=settings.gemini_model,
            openrouter_api_key=_secret(settings.openrouter_api_key) or None,
            openrouter_model=settings.openrouter_model,
        )
        if not handled:
            logger.warning("telegram_update_not_handled keys=%s", sorted(update.keys()))
    except Exception:
        logger.exception("telegram_update_worker_failed")


@app.post("/api/telegram/webhook", tags=["telegram"])
async def telegram_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, object]:
    if not settings.telegram_bot_enabled:
        raise HTTPException(status_code=503, detail="Telegram bot is disabled")
    token = _secret(settings.telegram_bot_token)
    if not token:
        raise HTTPException(status_code=503, detail="Telegram bot token not configured")

    expected_secret = _secret(settings.telegram_webhook_secret)
    if expected_secret:
        header_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if header_secret != expected_secret:
            logger.warning("telegram_webhook_secret_mismatch")
            raise HTTPException(status_code=403, detail="Invalid webhook secret")

    try:
        update = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON") from exc
    if not isinstance(update, dict):
        raise HTTPException(status_code=400, detail="Invalid update payload")

    background_tasks.add_task(_process_telegram_update, update)
    return {"ok": True}


@app.post("/api/telegram/register-webhook", tags=["telegram"])
async def telegram_register_webhook(request: Request) -> dict[str, object]:
    """Register Telegram webhook (requires TELEGRAM_WEBHOOK_SECRET header if configured)."""
    if not settings.telegram_bot_enabled:
        raise HTTPException(status_code=503, detail="Telegram bot is disabled")
    token = _secret(settings.telegram_bot_token)
    if not token:
        raise HTTPException(status_code=503, detail="Telegram bot token not configured")
    base = (settings.telegram_webhook_base_url or "").strip().rstrip("/")
    if not base:
        raise HTTPException(status_code=400, detail="TELEGRAM_WEBHOOK_BASE_URL is not set")

    admin_secret = _secret(settings.telegram_webhook_secret)
    if admin_secret:
        auth = request.headers.get("X-Admin-Secret", "")
        if auth != admin_secret:
            raise HTTPException(status_code=403, detail="Invalid admin secret")

    webhook_url = f"{base}/api/telegram/webhook"
    secret_token = admin_secret or None
    try:
        result = await asyncio.to_thread(
            set_webhook,
            token=token,
            webhook_url=webhook_url,
            secret_token=secret_token,
        )
        commands = await asyncio.to_thread(
            set_my_commands,
            token=token,
            commands=BOT_COMMANDS,
        )
        info = await asyncio.to_thread(get_webhook_info, token=token)
    except TelegramConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except TelegramAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"setWebhook": result, "setMyCommands": commands, "webhookInfo": info, "url": webhook_url}


@app.get("/runtime/console", tags=["runtime"], include_in_schema=False)
async def runtime_console() -> dict[str, object]:
    event_snapshot = await event_bus.snapshot(limit=20)
    pending_approvals = await approval_queue.list_pending()
    relationships = await graph_store.relationships_for_tenant(pending_approvals[0].tenant_id) if pending_approvals else []
    return {
        "runtime": {
            "phase": "3.1-backend-core",
            "system_of_record": "postgresql" if postgres_mode else "memory-test-mode",
            "ui_status": "deferred",
        },
        "events": {
            "metrics": event_snapshot.metrics,
            "recent": [event.model_dump(mode="json") for event in event_snapshot.recent_events],
            "dead_letters": [
                {
                    "dead_letter_id": str(record.dead_letter_id),
                    "event_id": str(record.event.event_id),
                    "event_type": record.event.event_type,
                    "subscriber_name": record.subscriber_name,
                    "error_type": record.error_type,
                    "error_message": record.error_message,
                    "failed_at": record.failed_at.isoformat(),
                }
                for record in event_snapshot.dead_letters
            ],
        },
        "governance": {
            "pending_approvals": [approval.model_dump(mode="json") for approval in pending_approvals],
        },
        "graph": {
            "relationship_count_for_first_pending_tenant": len(relationships),
        },
        "inspectors": {
            "registered": sorted(inspector_runtime.inspectors.keys()),
        },
    }


# Internal, credential-isolated recipient proof for the existing Runway mailbox
# verifier. No mailbox password is copied into the Runway Railway project.
from noetfield_governance.mailbox_receipt import observe_mailbox_token, probe_mailbox_read_access


class MailboxObserveRequest(BaseModel):
    expected_verification_token: str = Field(
        min_length=8, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$"
    )
    expected_recipient: str = Field(min_length=5, max_length=254)
    max_age_minutes: int = Field(default=30, ge=1, le=120)


@app.post("/api/internal/mailbox-verifier/observe", tags=["internal"], include_in_schema=False)
async def independent_mailbox_observe(
    payload: MailboxObserveRequest, request: Request
) -> dict[str, object]:
    bridge_secret = os.getenv("NOETFIELD_MAILBOX_BRIDGE_TOKEN", "").strip()
    if len(bridge_secret) < 32:
        raise HTTPException(status_code=503, detail="MAILBOX_BRIDGE_NOT_CONFIGURED")
    if not hmac.compare_digest(
        request.headers.get("authorization", ""),
        "Bearer " + bridge_secret,
    ):
        raise HTTPException(status_code=401, detail="AUTH_REQUIRED")
    mailbox = str(settings.gmail_mailbox or "").strip()
    password = _secret(settings.gmail_app_password)
    if not mailbox or not password:
        raise HTTPException(status_code=503, detail="MAILBOX_CREDENTIALS_NOT_CONFIGURED")
    try:
        evidence = await asyncio.to_thread(
            observe_mailbox_token,
            mailbox=mailbox,
            password=password,
            token=payload.expected_verification_token,
            expected_recipient=payload.expected_recipient,
            max_age_minutes=payload.max_age_minutes,
        )
    except Exception:
        logger.warning("mailbox_verifier_bridge_credential_or_transport_error")
        raise HTTPException(status_code=503, detail="MAILBOX_OBSERVER_UNAVAILABLE")
    if evidence is None:
        raise HTTPException(status_code=404, detail="EXTERNAL_EFFECT_NOT_OBSERVED")
    return evidence


async def _mailbox_bridge_boot_probe() -> None:
    """One asynchronous IMAP login validation using existing platform credentials."""
    try:
        mailbox = str(settings.gmail_mailbox or "").strip()
        password = _secret(settings.gmail_app_password)
        bound = await asyncio.to_thread(
            probe_mailbox_read_access, mailbox=mailbox, password=password
        )
        logging.getLogger("uvicorn.error").info("mailbox_bridge_imap_probe=%s", "CONNECTED" if bound else "NOT_CONNECTED")
    except Exception:
        logger.warning("mailbox_bridge_imap_probe=ERROR")
