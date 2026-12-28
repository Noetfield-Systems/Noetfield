"""Noetfield Corporate CRM: its own accounts, people and enterprise opportunities.

Company-specific PostgreSQL records, built on the existing Platform API, not the
Web3 Fieldwork contact database. Public Connect intakes remain the canonical
inbound source. Live cash is read from the signed Stripe commercial ledger only.
"""
from __future__ import annotations

import json
import re
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlsplit

import asyncpg

from noetfield_governance.commercial_pipeline import _database_url, _prepare as prepare_payment_evidence
from noetfield_governance.intake_test import is_test_intake

KIND = frozenset({"buyer", "asset_originator", "referral_partner", "delivery_partner",
                  "capital_partner", "advisor", "other"})
SECTOR = frozenset({"private_credit", "real_estate", "business_acquisition",
                    "financial_services", "professional_services", "technology",
                    "industry", "other"})
OFFER = frozenset({"rwa_technical_sprint", "token_launch_engineering", "ai_sales_os_pilot", "asset_administration",
                   "business_automation", "strategic_partnership", "clinic_technology_assessment", "engineering_services",
                   "revenue_growth_consultation", "revenue_system_diagnostic", "revenue_engine_build",
                   "growth_operating_partnership", "other"})
STAGE = frozenset({"NEW", "QUALIFYING", "DISCOVERY", "SCOPE_SENT", "NEGOTIATING",
                   "SIGNED", "IN_DELIVERY", "DELIVERED", "RETAINED", "LOST"})
ACTIVITY = frozenset({"RELATIONSHIP_DECISION","NOTE", "CALL_ATTEMPT", "EMAIL_SENT_REPORTED", "REPLY_REPORTED",
                      "MEETING_BOOKED_REPORTED", "MEETING_HELD", "SCOPE_SENT",
                      "SCOPE_SIGNED", "REFERRAL_PROPOSED", "REFERRAL_ACCEPTED",
                      "DELIVERY_ACCEPTED", "FOLLOWUP_COMPLETED"})
EVIDENCE_ACTIVITY = frozenset({"RELATIONSHIP_DECISION","EMAIL_SENT_REPORTED", "REPLY_REPORTED",
    "MEETING_BOOKED_REPORTED", "MEETING_HELD", "SCOPE_SIGNED",
    "REFERRAL_ACCEPTED", "DELIVERY_ACCEPTED"})
SOURCE_VECTORS = frozenset({"onchain-project", "external-opportunities", "contact",
                             "web-intake", "enterprise", "ai-value-governance-os", "general"})
INTAKE_RE = re.compile(r"^INT-[A-Z0-9]{12}$")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class CorporateCRMError(ValueError):
    pass


def required(value: str, max_length: int, label: str) -> str:
    if not isinstance(value, str):
        raise CorporateCRMError("INVALID_" + label)
    result = value.strip()
    if not result or len(result) > max_length:
        raise CorporateCRMError("INVALID_" + label)
    return result


def bounded(value: str | None, limit: int) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise CorporateCRMError("INVALID_TEXT_LENGTH")
    return value.strip()


def source_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlsplit(url)
    if (len(url) > 1000 or parsed.scheme != "https" or not parsed.hostname
            or parsed.username or parsed.password or any(x.isspace() for x in url)
            or parsed.hostname.lower() in {"localhost","127.0.0.1","example.com"}):
        raise CorporateCRMError("HTTPS_SOURCE_REQUIRED")
    return url


def choices(value: str, allowed: frozenset[str], label: str) -> str:
    if value not in allowed:
        raise CorporateCRMError("INVALID_" + label)
    return value


def date_only(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise CorporateCRMError("INVALID_NEXT_DATE") from exc


def uuid_text(value: str, label: str) -> str:
    if not UUID_RE.fullmatch(value):
        raise CorporateCRMError("INVALID_" + label)
    return value


def normalize_account(value: str) -> str:
    return re.sub(r"\s+", " ", required(value, 200, "ACCOUNT_NAME")).casefold()


def json_obj(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        value = json.loads(value)
    return dict(value) if isinstance(value, dict) else {}


def decision_projection(row: Any) -> dict[str, Any] | None:
    if not row:
        return None
    value=json_obj(row["decision_data"])
    return {**value,"id":str(row["id"]),"evidence_url":row["evidence_url"],"actor":row["actor"],"created_at":row["created_at"].isoformat()}


def as_row(row: Any) -> dict[str, Any]:
    data = dict(row)
    for key, value in tuple(data.items()):
        if isinstance(value, uuid.UUID):
            data[key] = str(value)
        elif isinstance(value, (datetime, date)):
            data[key] = value.isoformat()
    return data


async def _relation_exists(db, name: str) -> bool:
    return bool(await db.fetchval("SELECT to_regclass($1) IS NOT NULL", "noetfield." + name))


async def _column_exists(db, table: str, column: str) -> bool:
    return bool(await db.fetchval(
        "SELECT EXISTS(SELECT 1 FROM information_schema.columns"
        " WHERE table_schema='noetfield' AND table_name=$1 AND column_name=$2)",
        table, column))


async def _index_exists(db, name: str) -> bool:
    return bool(await db.fetchval(
        "SELECT EXISTS(SELECT 1 FROM pg_indexes WHERE schemaname='noetfield' AND indexname=$1)",
        name))


async def _ensure_table(db, name: str, ddl: str) -> None:
    # Existence first: CREATE TABLE IF NOT EXISTS still requires CREATE
    # privilege on the schema even when the table already exists, so running
    # DDL on every request breaks ingest for a DML-only application role on a
    # pre-provisioned database (observed as opaque HTTP 500, issue #401).
    if not await _relation_exists(db, name):
        await db.execute(ddl)


async def _ensure_index(db, name: str, ddl: str) -> None:
    if not await _index_exists(db, name):
        await db.execute(ddl)


async def _ensure_column(db, table: str, column: str, ddl: str) -> None:
    if not await _column_exists(db, table, column):
        await db.execute(ddl)


async def ensure_dtd_events(db) -> None:
    """DEMAND TO DEAL integration table, created only on DTD paths.

    It must not live in the shared CRM schema(): an unrelated integration
    table whose creation fails (privilege, quota, FK state) must never break
    problem-observation ingest or other native CRM routes.
    """
    await _ensure_table(db, "corp_crm_dtd_events", """CREATE TABLE IF NOT EXISTS noetfield.corp_crm_dtd_events (
        event_id text PRIMARY KEY,
        source_system text NOT NULL,
        lead_id text NOT NULL UNIQUE,
        payload_sha256 text NOT NULL,
        account_id uuid NOT NULL REFERENCES noetfield.corp_crm_accounts(id),
        person_id uuid REFERENCES noetfield.corp_crm_people(id),
        deal_id uuid NOT NULL REFERENCES noetfield.corp_crm_deals(id),
        callback_url text NOT NULL,
        current_dtd_stage text NOT NULL DEFAULT 'new_inquiry',
        notification_status text NOT NULL DEFAULT 'not_configured',
        notification_message_id text NOT NULL DEFAULT '',
        notification_error text NOT NULL DEFAULT '',
        callback_status text NOT NULL DEFAULT 'not_attempted',
        callback_http_status integer,
        callback_attempted_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now()
    )""")
    await _ensure_index(db, "corp_crm_dtd_deal_idx", """CREATE INDEX IF NOT EXISTS corp_crm_dtd_deal_idx
        ON noetfield.corp_crm_dtd_events(deal_id)""")


async def schema(db: asyncpg.Connection) -> None:
    """Isolated corporate identities with canonical intake and cash crossrefs.

    DDL runs only for objects that are actually missing, so a pre-provisioned
    database works with a DML-only application role and no request pays for
    (or fails on) redundant CREATE/ALTER statements.
    """
    await _ensure_table(db, "corp_crm_accounts", """CREATE TABLE IF NOT EXISTS noetfield.corp_crm_accounts (
        id uuid PRIMARY KEY, normalized_name text NOT NULL UNIQUE,
        name text NOT NULL, website text NOT NULL DEFAULT '',
        kind text NOT NULL, sector text NOT NULL, country text NOT NULL DEFAULT '',
        owner text NOT NULL, notes text NOT NULL DEFAULT '',
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now()
    )""")
    await _ensure_table(db, "corp_crm_people", """CREATE TABLE IF NOT EXISTS noetfield.corp_crm_people (
        id uuid PRIMARY KEY, account_id uuid NOT NULL
          REFERENCES noetfield.corp_crm_accounts(id),
        full_name text NOT NULL, email text NOT NULL DEFAULT '',
        role text NOT NULL DEFAULT '', consent_marketing boolean NOT NULL DEFAULT false,
        source_ref text NOT NULL DEFAULT '',
        created_at timestamptz NOT NULL DEFAULT now()
    )""")
    await _ensure_index(db, "corp_crm_people_email_unique", """CREATE UNIQUE INDEX IF NOT EXISTS corp_crm_people_email_unique
        ON noetfield.corp_crm_people (account_id, lower(email)) WHERE email <> ''""")
    await _ensure_table(db, "corp_crm_deals", """CREATE TABLE IF NOT EXISTS noetfield.corp_crm_deals (
        id uuid PRIMARY KEY, account_id uuid NOT NULL REFERENCES noetfield.corp_crm_accounts(id),
        person_id uuid REFERENCES noetfield.corp_crm_people(id),
        source_intake_id text, referrer_account_id uuid REFERENCES noetfield.corp_crm_accounts(id),
        offer text NOT NULL, stage text NOT NULL DEFAULT 'NEW',
        estimated_minor bigint NOT NULL DEFAULT 0, currency text NOT NULL,
        owner text NOT NULL, next_action text NOT NULL, next_date date,
        source_channel text NOT NULL DEFAULT 'manual',
        summary text NOT NULL DEFAULT '',
        accepted_scope_url text NOT NULL DEFAULT '',
        revision integer NOT NULL DEFAULT 0,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now()
    )""")
    for column in ("engineering_stream", "engineering_practice", "engineering_offer"):
        await _ensure_column(db, "corp_crm_deals", column,
            f"ALTER TABLE noetfield.corp_crm_deals ADD COLUMN IF NOT EXISTS {column} text NOT NULL DEFAULT ''")
    await _ensure_index(db, "corp_crm_intake_offer_unique", """CREATE UNIQUE INDEX IF NOT EXISTS corp_crm_intake_offer_unique
        ON noetfield.corp_crm_deals(source_intake_id,offer)
        WHERE source_intake_id IS NOT NULL""")
    await _ensure_index(db, "corp_crm_due_idx", """CREATE INDEX IF NOT EXISTS corp_crm_due_idx
        ON noetfield.corp_crm_deals(stage,next_date,owner)""")
    await _ensure_table(db, "corp_crm_activities", """CREATE TABLE IF NOT EXISTS noetfield.corp_crm_activities (
        id uuid PRIMARY KEY, deal_id uuid NOT NULL REFERENCES noetfield.corp_crm_deals(id),
        kind text NOT NULL, actor text NOT NULL,
        note text NOT NULL, evidence_url text NOT NULL DEFAULT '',
        source_status text NOT NULL DEFAULT 'OPERATOR_REPORTED',
        created_at timestamptz NOT NULL DEFAULT now()
    )""")
    await _ensure_column(db, "corp_crm_activities", "decision_data",
        "ALTER TABLE noetfield.corp_crm_activities ADD COLUMN IF NOT EXISTS decision_data jsonb")
    await _ensure_index(db, "corp_crm_activity_timeline", """CREATE INDEX IF NOT EXISTS corp_crm_activity_timeline
        ON noetfield.corp_crm_activities(deal_id,created_at DESC)""")
    from noetfield_governance.crm_terminal_disposition import ensure_terminal_disposition
    await ensure_terminal_disposition(db)


@asynccontextmanager
async def _crm_write_connection(settings, existing=None):
    """Reuse an already schema-initialized native connection inside a transaction."""
    if existing is not None:
        yield existing
        return
    db = await asyncpg.connect(_database_url(settings))
    try:
        await schema(db)
        yield db
    finally:
        await db.close()


async def account_create(settings: object, *, name: str, kind: str, sector: str,
                         owner: str, website: str = "", country: str = "",
                         notes: str = "", _db=None) -> dict[str, Any]:
    clean_name = required(name, 200, "ACCOUNT_NAME")
    clean_owner = required(owner, 100, "OWNER")
    domain = source_url(website)
    record_id = uuid.uuid4()
    async with _crm_write_connection(settings, _db) as db:
        row = await db.fetchrow("""INSERT INTO noetfield.corp_crm_accounts
          (id,normalized_name,name,website,kind,sector,country,owner,notes)
          VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9)
          ON CONFLICT(normalized_name) DO UPDATE
          SET updated_at = noetfield.corp_crm_accounts.updated_at
          RETURNING *""",
          record_id, normalize_account(clean_name), clean_name, domain,
          choices(kind,KIND,"ACCOUNT_KIND"),choices(sector,SECTOR,"SECTOR"),
          bounded(country,80), clean_owner, bounded(notes,2000))
        return as_row(row)


async def person_create(settings: object, *, account_id: str, full_name: str,
                        email: str = "", role: str = "", source_ref: str = "",
                        consent_marketing: bool = False, _db=None) -> dict[str, Any]:
    account = uuid.UUID(uuid_text(account_id, "ACCOUNT_ID"))
    person = required(full_name,140,"PERSON_NAME")
    clean_email = bounded(email,254).lower()
    if clean_email and not EMAIL_RE.fullmatch(clean_email):
        raise CorporateCRMError("INVALID_CONTACT_EMAIL")
    async with _crm_write_connection(settings, _db) as db:
        if not await db.fetchval("SELECT 1 FROM noetfield.corp_crm_accounts WHERE id=$1",account):
            raise CorporateCRMError("ACCOUNT_NOT_FOUND")
        row = await db.fetchrow("""INSERT INTO noetfield.corp_crm_people
          (id,account_id,full_name,email,role,consent_marketing,source_ref)
          VALUES($1,$2,$3,$4,$5,$6,$7)
          ON CONFLICT (account_id, lower(email)) WHERE email <> ''
          DO UPDATE SET full_name=EXCLUDED.full_name,role=EXCLUDED.role,
                        source_ref=EXCLUDED.source_ref
          RETURNING *""", uuid.uuid4(),account,person,clean_email,
          bounded(role,140),bool(consent_marketing),source_url(source_ref))
        return as_row(row)


async def deal_create(settings: object, *, account_id: str, offer: str,
                      owner: str, next_action: str, currency: str,
                      estimated_minor: int = 0, next_date: str = "",
                      person_id: str = "", source_intake_id: str = "",
                      source_channel: str = "manual",
                      referrer_account_id: str = "", summary: str = "", _db=None) -> dict[str, Any]:
    account = uuid.UUID(uuid_text(account_id,"ACCOUNT_ID"))
    person = uuid.UUID(uuid_text(person_id,"PERSON_ID")) if person_id else None
    referral = uuid.UUID(uuid_text(referrer_account_id,"REFERRER_ACCOUNT_ID")) if referrer_account_id else None
    source_id = source_intake_id.strip().upper() or None
    if source_id and not INTAKE_RE.fullmatch(source_id):
        raise CorporateCRMError("INVALID_SOURCE_INTAKE_ID")
    if type(estimated_minor) is not int or not 0 <= estimated_minor <= 10**12:
        raise CorporateCRMError("INVALID_ESTIMATED_AMOUNT")
    if currency not in {"cad","usd"}:
        raise CorporateCRMError("INVALID_CURRENCY")
    async with _crm_write_connection(settings, _db) as db:
        existing_account = await db.fetchrow(
            "SELECT id,normalized_name FROM noetfield.corp_crm_accounts WHERE id=$1", account
        )
        if not existing_account:
            raise CorporateCRMError("ACCOUNT_NOT_FOUND")
        if person and not await db.fetchval("""SELECT 1 FROM noetfield.corp_crm_people
                WHERE id=$1 AND account_id=$2""",person,account):
            raise CorporateCRMError("PERSON_ACCOUNT_MISMATCH")
        attribution = ("", "", "")
        if source_id:
            original = await db.fetchrow("""SELECT request_id,contact_email,organization,metadata,vector
                FROM noetfield.public_intakes WHERE intake_id=$1""",source_id)
            validate_intake(original)
            attribution = engineering_attribution(str(original["vector"] or ""), json_obj(original["metadata"]))
            if normalize_account(original["organization"]) != existing_account["normalized_name"]:
                raise CorporateCRMError("SOURCE_ACCOUNT_MISMATCH")
            if person:
                source_email = str(original["contact_email"] or "").strip().lower()
                linked_email = await db.fetchval(
                    "SELECT lower(email) FROM noetfield.corp_crm_people WHERE id=$1", person
                )
                if source_email and linked_email != source_email:
                    raise CorporateCRMError("SOURCE_CONTACT_MISMATCH")
        row=await db.fetchrow("""INSERT INTO noetfield.corp_crm_deals(
            id,account_id,person_id,source_intake_id,referrer_account_id,
            offer,stage,estimated_minor,currency,owner,next_action,next_date,
            source_channel,summary,engineering_stream,engineering_practice,engineering_offer)
            VALUES($1,$2,$3,$4,$5,$6,'NEW',$7,$8,$9,$10,$11,$12,$13,$14,$15,$16)
            ON CONFLICT (source_intake_id,offer) WHERE source_intake_id IS NOT NULL
            DO UPDATE SET updated_at=noetfield.corp_crm_deals.updated_at,
              engineering_stream=COALESCE(NULLIF(noetfield.corp_crm_deals.engineering_stream,''),EXCLUDED.engineering_stream),
              engineering_practice=COALESCE(NULLIF(noetfield.corp_crm_deals.engineering_practice,''),EXCLUDED.engineering_practice),
              engineering_offer=COALESCE(NULLIF(noetfield.corp_crm_deals.engineering_offer,''),EXCLUDED.engineering_offer)
            RETURNING *""",uuid.uuid4(),account,person,source_id,referral,
            choices(offer,OFFER,"OFFER"),estimated_minor,currency,
            required(owner,120,"OWNER"),required(next_action,400,"NEXT_ACTION"),
            date_only(next_date),bounded(source_channel,80),bounded(summary,2200),*attribution)
        return as_row(row)


def validate_intake(row: Any) -> None:
    if row is None:
        raise CorporateCRMError("SOURCE_INTAKE_NOT_FOUND")
    meta = json_obj(row["metadata"])
    if is_test_intake(metadata=meta,request_id=row["request_id"],
                      contact_email=str(row["contact_email"] or "")):
        raise CorporateCRMError("SYNTHETIC_INTAKE_NOT_A_CUSTOMER")
    if str(row["vector"] or "") not in SOURCE_VECTORS:
        raise CorporateCRMError("NON_CORPORATE_SOURCE_VECTOR")
    initiative=str(meta.get("initiative") or "").lower()
    if initiative not in ("","noetfield"):
        raise CorporateCRMError("CROSS_VENTURE_IMPORT_NOT_AUTHORIZED")


async def import_intake(settings: object, *, intake_id: str, offer: str, owner: str,
                        next_action: str, currency: str, estimated_minor: int = 0,
                        next_date: str = "") -> dict[str, Any]:
    """Import once by canonical source ID, never by merging Fieldwork identities."""
    source_id=required(intake_id,32,"SOURCE_INTAKE_ID").upper()
    if not INTAKE_RE.fullmatch(source_id):
        raise CorporateCRMError("INVALID_SOURCE_INTAKE_ID")
    db=await asyncpg.connect(_database_url(settings))
    try:
        await schema(db)
        row=await db.fetchrow("""SELECT intake_id,request_id,organization,contact_name,
                contact_email,metadata,vector FROM noetfield.public_intakes
                WHERE intake_id=$1""",source_id)
        validate_intake(row)
        org=required(row["organization"],200,"SOURCE_ORGANIZATION")
        # Existing source is never copied into Fieldwork or a venture contact route.
        account=await account_create(settings,name=org,owner=owner,
                kind="asset_originator" if offer=="rwa_technical_sprint" else "buyer",
                sector="private_credit" if offer=="rwa_technical_sprint" else "professional_services")
        person=None
        if row["contact_name"] and row["contact_email"]:
            person=await person_create(settings,account_id=account["id"],
                    full_name=row["contact_name"],email=row["contact_email"],
                    consent_marketing=False)
        deal=await deal_create(settings,account_id=account["id"],
                person_id=person["id"] if person else "",source_intake_id=source_id,
                offer=offer,owner=owner,next_action=next_action,currency=currency,
                estimated_minor=estimated_minor,next_date=next_date,
                source_channel="noetfield_connect",summary=(
                    "Noetfield Clinic: " + str(json_obj(row["metadata"]).get("topic") or "technology inquiry")[:120]
                    if offer=="clinic_technology_assessment" else "Imported canonical Noetfield customer enquiry"))
        return {"account":account,"person":person,"deal":deal,"imported_from":source_id,
                "outreach_sent":False,"payment_verified":False}
    finally:
        await db.close()


_ENGINEERING_OFFERS = frozenset({"custom", "white-label-sprint", "agent-ready-api",
    "agent-reliability", "locale-ready", "language-benchmark", "locops-connect",
    "global-ai-pilot", "applied-ai-build", "agent-workflow", "inference-tune"})
_AGENT_OFFERS = frozenset({"agent-ready-api", "agent-reliability", "agent-workflow"})
_PRACTICES = frozenset({"ml-engineering", "localization-engineering", "software-engineering",
    "security-engineering", "agent-enablement", "partner-delivery",
    "project-rescue", "migration-modernization", "white-label-delivery", "infrastructure-cost"})
_REVENUE_PRACTICES = frozenset({"project-rescue", "migration-modernization",
    "white-label-delivery", "infrastructure-cost"})
_CYBER_TOPICS = frozenset({"cybersecurity", "rapid-cyber-diagnostic", "cyber-health-assessment",
    "ai-agent-security", "mcp-security-sprint", "software-security-sprint", "identity-cloud"})


def _engineering_form(vector: str, meta: dict) -> bool:
    return (vector == "web-intake" and meta.get("form_id") == "engineering-form"
            and meta.get("page") == "/engineering/"
            and meta.get("initiative") in (None, "", "noetfield"))


def engineering_attribution(vector: str, meta: dict) -> tuple[str, str, str]:
    """Derive bounded attribution from the canonical source, never payment terms."""
    if _engineering_form(vector, meta):
        offer = meta.get("engineering_offer")
        offer = offer if isinstance(offer, str) and offer in _ENGINEERING_OFFERS else ""
        practice = meta.get("engineering_practice")
        practice = practice if isinstance(practice, str) and practice in _PRACTICES else ""
        if offer in _AGENT_OFFERS or practice == "agent-enablement":
            return ("agent-enablement", "agent-enablement", offer)
        if practice == "security-engineering":
            return ("cybersecurity", practice, offer)
        if offer == "white-label-sprint":
            return ("white-label-delivery", "white-label-delivery", offer)
        if offer == "inference-tune":
            return ("infrastructure-cost", "infrastructure-cost", offer)
        if practice in _REVENUE_PRACTICES:
            return (practice, practice, offer)
        return ("", practice, offer)
    if (vector == "contact" and meta.get("form_id") == "nfClinicIntake"
            and meta.get("page") == "/clinic/contact/"
            and meta.get("initiative") in (None, "", "noetfield")):
        topic = meta.get("topic")
        if isinstance(topic, str) and topic in _CYBER_TOPICS:
            return ("cybersecurity", "security-engineering", topic)
    return ("", "", "")


def inbound_offer(record: object) -> tuple[str, str, int] | None:
    """Only genuine inbound to Noetfield itself; never Web3 or synthetic."""
    try:
        meta = json_obj(getattr(record, "metadata", None))
    except (ValueError, TypeError):
        return None
    rid = getattr(record, "request_id", None)
    email = getattr(record, "contact_email", "")
    if not isinstance(meta, dict) or is_test_intake(metadata=meta, request_id=rid, contact_email=email):
        return None
    vector = str(getattr(record, "vector", "") or "")
    if _engineering_form(vector, meta):
        # Grouping only; source offer identity is stored independently.
        # Custom engineering requires a written quote, not fixed checkout.
        return ("engineering_services", "usd", 0)
    if (vector == "contact" and meta.get("form_id") == "nfClinicIntake"
            and meta.get("page") == "/clinic/contact/"
            and meta.get("initiative") in (None, "", "noetfield")):
        # An inquiry is not a signed scope, fixed price, or payment.
        return ("clinic_technology_assessment", "cad", 0)
    if (vector == "onchain-project" and meta.get("form_id") == "nfTokenLaunchIntake"
            and meta.get("page") == "/token-launch/" and meta.get("initiative", "noetfield") in ("", "noetfield")):
        return ("token_launch_engineering", "usd", 0)
    if vector == "onchain-project" and meta.get("form_id") == "nfCapitalIntake":
        return ("rwa_technical_sprint", "usd", 95000)
    if (vector == "external-opportunities" and meta.get("form_id") == "nfConnectWizard"
            and meta.get("initiative") == "noetfield"):
        category = meta.get("category")
        if category == "business":
            # General corporate business enquiry. Never assume AI Sales OS
            # until the actual buyer scope identifies that product.
            return ("business_automation", "cad", 0)
        if category == "partnership":
            return ("strategic_partnership", "cad", 0)
    return None


async def auto_import_inbound(settings: object, record: object) -> dict[str, object]:
    """Post-persistence best effort, source-ID idempotent. Never sends outreach."""
    target = inbound_offer(record)
    if target is None:
        return {"eligible":False,"imported":False}
    offer,currency,estimate = target
    result = await import_intake(settings, intake_id=str(getattr(record, "intake_id")),
                offer=offer, owner="Noetfield Revenue",
                next_action="Review and personally qualify this sourced corporate enquiry",
                currency=currency, estimated_minor=estimate)
    return {"eligible":True,"imported":True,
            "intake_id":result["imported_from"],"deal_id":result["deal"]["id"],
            "payment_verified":False,"outreach_sent":False}


async def deal_update(settings: object, *, deal_id: str, expected_revision: int,
                      stage: str, owner: str, next_action: str,
                      next_date: str = "", estimated_minor: int = 0,
                      summary: str = "", accepted_scope_url: str = "") -> dict[str, Any]:
    identifier=uuid.UUID(uuid_text(deal_id,"DEAL_ID"))
    target=choices(stage,STAGE,"STAGE")
    if type(estimated_minor) is not int or not 0 <= estimated_minor <= 10**12:
        raise CorporateCRMError("INVALID_ESTIMATED_AMOUNT")
    scope=source_url(accepted_scope_url)
    if target in {"SIGNED","IN_DELIVERY","DELIVERED","RETAINED"} and not scope:
        raise CorporateCRMError("SIGNED_SCOPE_EVIDENCE_REQUIRED")
    db=await asyncpg.connect(_database_url(settings))
    try:
        await schema(db)
        row=await db.fetchrow("""UPDATE noetfield.corp_crm_deals SET
          stage=$3,owner=$4,next_action=$5,next_date=$6,estimated_minor=$7,
          summary=$8,accepted_scope_url=$9,revision=revision+1,updated_at=now()
          WHERE id=$1 AND revision=$2 RETURNING *""",identifier,expected_revision,target,
          required(owner,120,"OWNER"),required(next_action,400,"NEXT_ACTION"),
          date_only(next_date),estimated_minor,bounded(summary,2200),scope)
        if row is None:
            raise CorporateCRMError("DEAL_NOT_FOUND_OR_REVISION_CONFLICT")
        result=as_row(row)
    finally:
        await db.close()
    # DTD sync is best-effort: the canonical CRM update remains committed even if
    # the remote DTD callback is unavailable. Failed callbacks remain visible in
    # the integration record and can be retried by a later operator stage action.
    try:
        from noetfield_governance.demand_to_deal_integration import emit_stage_update
        callback=await emit_stage_update(settings,result)
        result["demand_to_deal_callback"]=callback
    except Exception:
        result["demand_to_deal_callback"]={"status":"failed"}
    return result



async def activity_create(settings: object, *, deal_id: str, kind: str,
                          actor: str, note: str, evidence_url: str = "", decision: dict | None = None) -> dict[str, Any]:
    identifier=uuid.UUID(uuid_text(deal_id,"DEAL_ID"))
    event=choices(kind,ACTIVITY,"ACTIVITY_KIND")
    evidence=source_url(evidence_url)
    if event in EVIDENCE_ACTIVITY and not evidence:
        raise CorporateCRMError("EXTERNAL_ACTIVITY_NEEDS_EVIDENCE")
    db=await asyncpg.connect(_database_url(settings))
    try:
        await schema(db)
        if event=="RELATIONSHIP_DECISION":
            from noetfield_governance.relationship_decision import validate_decision
            async with db.transaction():
                if not await db.fetchval("SELECT 1 FROM noetfield.corp_crm_deals WHERE id=$1 FOR UPDATE",identifier):
                    raise CorporateCRMError("DEAL_NOT_FOUND")
                previous=decision_projection(await db.fetchrow("""SELECT id,decision_data,evidence_url,actor,created_at
                    FROM noetfield.corp_crm_activities WHERE deal_id=$1 AND kind='RELATIONSHIP_DECISION'
                    ORDER BY created_at DESC,id DESC LIMIT 1""",identifier))
                try:
                    payload=validate_decision(decision,previous)
                except ValueError as exc:
                    raise CorporateCRMError(str(exc)) from exc
                if payload["decision"]=="STOP_ADDRESS":
                    # Keep Founder recruitment exclusion deal-scoped; only an invalid address
                    # warrants address-wide suppression here.
                    from noetfield_governance.corporate_outbound import record_recipient_suppression
                    person=await db.fetchval("""SELECT p.email FROM noetfield.corp_crm_deals d
                        JOIN noetfield.corp_crm_people p ON p.id=d.person_id WHERE d.id=$1""",identifier)
                    if person:
                        await record_recipient_suppression(db,str(person),actor,
                            "INVALID_ADDRESS")
                row=await db.fetchrow("""INSERT INTO noetfield.corp_crm_activities
                    (id,deal_id,kind,actor,note,evidence_url,decision_data)
                    VALUES($1,$2,$3,$4,$5,$6,$7::jsonb) RETURNING *""",uuid.uuid4(),identifier,event,
                    required(actor,120,"ACTOR"),payload["reason"],evidence,json.dumps(payload))
                return as_row(row)
        if decision is not None:
            raise CorporateCRMError("DECISION_ACTIVITY_KIND_REQUIRED")
        if not await db.fetchval("SELECT 1 FROM noetfield.corp_crm_deals WHERE id=$1",identifier):
            raise CorporateCRMError("DEAL_NOT_FOUND")
        row=await db.fetchrow("""INSERT INTO noetfield.corp_crm_activities(
           id,deal_id,kind,actor,note,evidence_url)
           VALUES($1,$2,$3,$4,$5,$6) RETURNING *""",
           uuid.uuid4(),identifier,event,required(actor,120,"ACTOR"),
           required(note,2000,"ACTIVITY_NOTE"),evidence)
        return as_row(row)
    finally:
        await db.close()


async def dashboard(settings: object, *, search: str = "", stage: str = "",
                    offer: str = "", limit: int = 100) -> dict[str, Any]:
    """Corporate-only private workspace with Stripe-backed actual cash status."""
    if stage and stage not in STAGE:
        raise CorporateCRMError("INVALID_STAGE")
    if offer and offer not in OFFER:
        raise CorporateCRMError("INVALID_OFFER")
    query=bounded(search,160)
    db=await asyncpg.connect(_database_url(settings))
    try:
        await schema(db)
        await prepare_payment_evidence(db)
        accounts=await db.fetch("""SELECT * FROM noetfield.corp_crm_accounts
                                     ORDER BY updated_at DESC LIMIT 120""")
        contacts=await db.fetch("""SELECT * FROM noetfield.corp_crm_people
                                     ORDER BY created_at DESC LIMIT 160""")
        rows=await db.fetch("""SELECT d.*,a.name AS account_name,
                   p.full_name AS contact_name, r.name AS referrer_name,
                   ci.qualification_json->'commercial_ops' AS commercial_case
                   FROM noetfield.corp_crm_deals d
                   JOIN noetfield.corp_crm_accounts a ON a.id=d.account_id
                   LEFT JOIN noetfield.corp_crm_people p ON p.id=d.person_id
                   LEFT JOIN noetfield.corp_crm_accounts r ON r.id=d.referrer_account_id
                   LEFT JOIN noetfield.public_intakes ci ON ci.intake_id=d.source_intake_id
                   WHERE ($1='' OR d.stage=$1) AND ($2='' OR d.offer=$2)
                     AND ($3='' OR a.name ILIKE ('%'||$3||'%')
                               OR d.summary ILIKE ('%'||$3||'%')
                               OR d.engineering_stream ILIKE ('%'||$3||'%')
                               OR d.engineering_practice ILIKE ('%'||$3||'%')
                               OR d.engineering_offer ILIKE ('%'||$3||'%'))
                   ORDER BY CASE WHEN d.next_date IS NULL THEN 1 ELSE 0 END,
                         d.next_date ASC,d.updated_at DESC
                   LIMIT $4""",stage,offer,query,max(1,min(int(limit),200)))
        latest=await db.fetch("""SELECT DISTINCT ON (deal_id) deal_id,id,decision_data,evidence_url,actor,created_at
            FROM noetfield.corp_crm_activities WHERE kind='RELATIONSHIP_DECISION' AND deal_id=ANY($1::uuid[])
            ORDER BY deal_id,created_at DESC,id DESC""",[row["id"] for row in rows])
        decisions={str(row["deal_id"]):decision_projection(row) for row in latest}
        items=[]
        for row in rows:
            item=as_row(row)
            commercial=json_obj(item.pop("commercial_case"))
            receipt=None
            session=str(commercial.get("payment_session_id") or "")
            if (session and item["source_intake_id"] and commercial.get("acceptance_evidence")
                    and commercial.get("stage") in {"PAYMENT_CONFIRMED","IN_DELIVERY","DELIVERED","CLOSED"}
                    and commercial.get("offer")==item["offer"]):
                proof=await db.fetchrow("""SELECT e.event_id,e.amount_minor,e.currency,
                      e.reversed,e.livemode,e.source_intake_id
                      FROM noetfield.commercial_payment_evidence e
                      WHERE e.session_id=$1""",session)
                if proof and proof["livemode"] and proof["source_intake_id"]==item["source_intake_id"]:
                    receipt={"status":"REVERSED" if proof["reversed"] else "PAID_LIVE",
                             "amount_minor":proof["amount_minor"],
                             "currency":proof["currency"],"event_id":proof["event_id"]}
            item["payment"]=receipt
            item["scope_accepted"]=bool(commercial.get("acceptance_evidence"))
            item["commercial_stage"]=commercial.get("stage")
            item["next_due"]=bool(item["next_date"] and item["next_date"]<=date.today().isoformat()
                                 and item["stage"] not in {"LOST","DELIVERED","RETAINED"})
            item["relationship_decision"]=decisions.get(item["id"])
            items.append(item)
        # KPI totals must not change just because the operator filters or pages
        # through opportunities. Only source-matched signed live Stripe evidence
        # tied to the same accepted commercial scope counts as a paid checkout.
        totals=await db.fetchrow("""SELECT
                count(*)::int AS deals,
                count(*) FILTER (WHERE stage NOT IN ('LOST','RETAINED','DELIVERED'))::int AS open,
                count(*) FILTER (WHERE next_date<=CURRENT_DATE
                    AND stage NOT IN ('LOST','RETAINED','DELIVERED'))::int AS due,
                count(*) FILTER (WHERE owner='')::int AS without_owner
                FROM noetfield.corp_crm_deals""")
        total_accounts=await db.fetchval("SELECT count(*)::int FROM noetfield.corp_crm_accounts")
        money_rows=await db.fetch("""SELECT e.currency, sum(e.amount_minor)::bigint AS total_minor
                FROM noetfield.commercial_payment_evidence e
                JOIN noetfield.corp_crm_deals d ON d.source_intake_id=e.source_intake_id
                JOIN noetfield.public_intakes i ON i.intake_id=d.source_intake_id
                WHERE e.livemode=true AND e.reversed=false AND e.source_intake_id IS NOT NULL
                  AND i.qualification_json->'commercial_ops'->>'offer'=d.offer
                  AND i.qualification_json->'commercial_ops'->>'payment_session_id'=e.session_id
                  AND i.qualification_json->'commercial_ops'->>'stage'
                       IN ('PAYMENT_CONFIRMED','IN_DELIVERY','DELIVERED','CLOSED')
                  AND nullif(i.qualification_json->'commercial_ops'->>'acceptance_evidence','') IS NOT NULL
                GROUP BY e.currency""")
        amounts={str(r["currency"]).upper():int(r["total_minor"]) for r in money_rows}
        return {"schema":"noetfield.corporate-crm.v1","scope":"NOETFIELD_CORPORATE_ONLY",
                "accounts":[as_row(a) for a in accounts],
                "people":[as_row(p) for p in contacts],
                "deals":items,"total_deals":int(totals["deals"]),
                "metrics":{"open":int(totals["open"]),
                           "due":int(totals["due"]),
                           "without_owner":int(totals["without_owner"]),
                           "total_accounts":int(total_accounts),
                           "paid_verified_by_currency_minor":amounts},
                "cash_source":"signed Stripe webhook ledger, matched to canonical scope and intake",
                "operator_activity_claims":"OPERATOR_REPORTED_NOT_PROVIDER_ATTESTED",
                "fieldwork_contact_data_included":False}
    finally:
        await db.close()



async def demand_to_deal_summary(settings: object, *, days: int = 90) -> dict[str, Any]:
    """PII-free executive source/funnel summary for the DEMAND TO DEAL integration."""
    try:
        window = int(days)
    except (TypeError, ValueError):
        raise CorporateCRMError("INVALID_REPORTING_WINDOW") from None
    if window not in {7, 30, 90, 180, 365}:
        raise CorporateCRMError("INVALID_REPORTING_WINDOW")
    db=await asyncpg.connect(_database_url(settings))
    try:
        await schema(db)
        await ensure_dtd_events(db)
        totals=await db.fetchrow("""SELECT
              count(*)::int AS inquiries,
              count(DISTINCT account_id)::int AS accounts,
              count(DISTINCT person_id)::int AS contacts,
              count(DISTINCT deal_id)::int AS deals,
              count(*) FILTER (WHERE notification_status='provider_accepted')::int AS notifications_accepted,
              count(*) FILTER (WHERE notification_status='failed')::int AS notification_failures,
              count(*) FILTER (WHERE callback_status='delivered')::int AS stage_callbacks_delivered,
              count(*) FILTER (WHERE callback_status='failed')::int AS stage_callback_failures
            FROM noetfield.corp_crm_dtd_events
            WHERE source_system=$1 AND created_at >= now() - ($2::int * interval '1 day')""",
            "demand-to-deal",window)
        by_stage=await db.fetch("""SELECT d.stage,
                count(*)::int AS deals,
                COALESCE(sum(d.estimated_minor),0)::bigint AS estimated_pipeline_minor,
                d.currency
            FROM noetfield.corp_crm_dtd_events e
            JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
            WHERE e.source_system=$1 AND e.created_at >= now() - ($2::int * interval '1 day')
            GROUP BY d.stage,d.currency
            ORDER BY d.stage,d.currency""","demand-to-deal",window)
        by_offer=await db.fetch("""SELECT d.offer,count(*)::int AS deals
            FROM noetfield.corp_crm_dtd_events e
            JOIN noetfield.corp_crm_deals d ON d.id=e.deal_id
            WHERE e.source_system=$1 AND e.created_at >= now() - ($2::int * interval '1 day')
            GROUP BY d.offer ORDER BY deals DESC,d.offer""","demand-to-deal",window)
        notification_states=await db.fetch("""SELECT notification_status,count(*)::int AS events
            FROM noetfield.corp_crm_dtd_events
            WHERE source_system=$1 AND created_at >= now() - ($2::int * interval '1 day')
            GROUP BY notification_status ORDER BY notification_status""","demand-to-deal",window)
        callback_states=await db.fetch("""SELECT callback_status,count(*)::int AS events
            FROM noetfield.corp_crm_dtd_events
            WHERE source_system=$1 AND created_at >= now() - ($2::int * interval '1 day')
            GROUP BY callback_status ORDER BY callback_status""","demand-to-deal",window)
        def rows(items):
            return [as_row(item) for item in items]
        return {
            "schema":"noetfield.corporate-crm.demand-to-deal-summary.v1",
            "source_system":"demand-to-deal",
            "window_days":window,
            "generated_at":datetime.now(UTC).isoformat(),
            "metrics":{
                "inquiries":int(totals["inquiries"] or 0),
                "accounts":int(totals["accounts"] or 0),
                "contacts":int(totals["contacts"] or 0),
                "deals":int(totals["deals"] or 0),
                "internal_notifications_provider_accepted":int(totals["notifications_accepted"] or 0),
                "internal_notification_failures":int(totals["notification_failures"] or 0),
                "stage_callbacks_delivered":int(totals["stage_callbacks_delivered"] or 0),
                "stage_callback_failures":int(totals["stage_callback_failures"] or 0),
            },
            "by_stage":rows(by_stage),
            "by_offer":rows(by_offer),
            "notification_states":rows(notification_states),
            "callback_states":rows(callback_states),
            "data_quality":{
                "revenue_claims":"NOT_INFERRED_FROM_INQUIRY_OR_ESTIMATED_PIPELINE",
                "estimated_amounts":"ZERO_UNTIL_A_HUMAN_UPDATES_THE_DEAL",
                "customer_pii_included":False,
                "source_of_truth":"NOETFIELD_CORPORATE_CRM",
            },
        }
    finally:
        await db.close()


async def detail(settings: object, *, deal_id: str) -> dict[str, Any]:
    identifier=uuid.UUID(uuid_text(deal_id,"DEAL_ID"))
    db=await asyncpg.connect(_database_url(settings))
    try:
        await schema(db)
        row=await db.fetchrow("""SELECT d.*,a.name AS account_name,p.full_name AS contact_name,
              p.email AS contact_email,
              i.qualification_json->'commercial_ops' AS commercial_case
              FROM noetfield.corp_crm_deals d
              JOIN noetfield.corp_crm_accounts a ON a.id=d.account_id
              LEFT JOIN noetfield.corp_crm_people p ON p.id=d.person_id
              LEFT JOIN noetfield.public_intakes i ON i.intake_id=d.source_intake_id
              WHERE d.id=$1""",identifier)
        if not row:
            raise CorporateCRMError("DEAL_NOT_FOUND")
        events=await db.fetch("""SELECT * FROM noetfield.corp_crm_activities
                    WHERE deal_id=$1 ORDER BY created_at DESC LIMIT 100""",identifier)
        output=as_row(row)
        output["relationship_decision"]=decision_projection(await db.fetchrow("""SELECT id,decision_data,evidence_url,actor,created_at
            FROM noetfield.corp_crm_activities WHERE deal_id=$1 AND kind='RELATIONSHIP_DECISION'
            ORDER BY created_at DESC,id DESC LIMIT 1""",identifier))
        case=json_obj(output.pop("commercial_case"))
        public_case={
            "stage":case.get("stage","NOT_OPEN"),
            "revision":int(case.get("revision") or 0),
            "scope_ref":case.get("scope_ref"),
            "acceptance_evidence":case.get("acceptance_evidence"),
            "payment_session_id":case.get("payment_session_id"),
            "delivery_evidence":case.get("delivery_evidence"),
            "customer_acceptance":case.get("customer_acceptance"),
        }
        # Offer-specific payment link is visible to the authorized operator
        # *only after* a real SOW acceptance has been recorded.
        if case.get("stage")=="SCOPE_ACCEPTED" and case.get("acceptance_evidence"):
            from noetfield_governance.commercial_pipeline import OFFER_TERMS
            terms=OFFER_TERMS.get(str(output.get("offer")))
            if terms:
                public_case["approved_checkout_url"]=terms["checkout_url"]
                public_case["amount_minor"]=terms["payment_minor"]
                public_case["currency"]=terms["currency"]
        return {"deal":output,"activity":[as_row(x) for x in events],
                "commercial_case":public_case,
                "source":"NOETFIELD_CORPORATE_CRM_ONLY"}
    finally:
        await db.close()


async def commercial_step(settings: object, *, deal_id: str, action: str,
                          expected_revision: int | None = None,
                          scope_ref: str = "", acceptance_evidence: str = "",
                          session_id: str = "", payer_authorization_url: str = "",
                          delivery_evidence: str = "", acceptance_url: str = "",
                          next_action: str = "") -> dict[str, Any]:
    """Operator action on a *real sourced corporate deal* via existing paid ledger.

    No payments, customer messages, invitations or RWA Clinic tasks are generated.
    The existing commercial_pipeline validates SOW, live signed Stripe evidence
    and delivery acceptance independently.
    """
    from noetfield_governance.commercial_pipeline import (
        CommercialError, OFFER_TERMS, operate,
    )
    identifier=uuid.UUID(uuid_text(deal_id,"DEAL_ID"))
    if action!="open" and expected_revision is None:
        raise CorporateCRMError("COMMERCIAL_REVISION_REQUIRED")
    db=await asyncpg.connect(_database_url(settings))
    try:
        await schema(db)
        deal=await db.fetchrow("""SELECT source_intake_id,offer,owner,next_action,next_date
            FROM noetfield.corp_crm_deals WHERE id=$1""",identifier)
        if not deal:
            raise CorporateCRMError("DEAL_NOT_FOUND")
        if not deal["source_intake_id"]:
            raise CorporateCRMError("CANONICAL_INTAKE_REQUIRED_FOR_PAYMENT")
        if deal["offer"] not in OFFER_TERMS:
            raise CorporateCRMError("NO_FIXED_CHECKOUT_FOR_THIS_OFFER")
        original=await db.fetchrow("""SELECT request_id,contact_email,organization,metadata,vector
            FROM noetfield.public_intakes WHERE intake_id=$1""",deal["source_intake_id"])
        validate_intake(original)
        values={
            "intake_id":deal["source_intake_id"],
            "action":action,
            "expected_revision":expected_revision,
            "offer":deal["offer"],
            "owner":deal["owner"],
            "next_action":next_action or deal["next_action"],
            "due_date":deal["next_date"].isoformat() if deal["next_date"] else "",
            "scope_ref":scope_ref,
            "acceptance_evidence":acceptance_evidence,
            "session_id":session_id,
            "payer_authorization_url":payer_authorization_url,
            "delivery_evidence":delivery_evidence,
            "acceptance_url":acceptance_url,
        }
    finally:
        await db.close()
    if action=="deliver":
        # An operator-supplied link alone never establishes a delivered outcome.
        # Require a signed independent WorkPacket verifier and actual customer
        # acceptance on the still-live Stripe-paid canonical deal.
        from noetfield_governance.corporate_workpacket import (
            check_accepted_delivery, WorkPacketError,
        )
        try:
            actual_artifact, acceptance_receipt_url = await check_accepted_delivery(
                settings,deal_id=deal_id,
                delivery_evidence=delivery_evidence,acceptance_url=acceptance_url)
            values["delivery_evidence"]=actual_artifact
            values["acceptance_url"]=acceptance_receipt_url
        except WorkPacketError as exc:
            raise CorporateCRMError(str(exc)) from exc
    try:
        result=await operate(settings, **values)
    except CommercialError as exc:
        raise CorporateCRMError(str(exc)) from exc
    safe={
        "intake_id":deal["source_intake_id"],
        "stage":result.get("stage"),
        "revision":result.get("revision"),
        "scope_ref":result.get("scope_ref"),
        "payment_event_id":result.get("payment_event_id"),
        "delivery_evidence":result.get("delivery_evidence"),
        "customer_acceptance":result.get("customer_acceptance"),
        "idempotent":bool(result.get("idempotent")),
    }
    if result.get("stage")=="SCOPE_ACCEPTED" and result.get("acceptance_evidence"):
        safe["approved_checkout_url"]=OFFER_TERMS[deal["offer"]]["checkout_url"]
    return safe
