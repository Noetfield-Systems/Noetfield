"""Conservative domain-hint collision guard in the existing Corporate CRM.

A public website is a research hint, not independently verified ownership.
Never merge identities by a domain or infer a customer/consent from it.
"""
from __future__ import annotations

import re

# ASCII HTTPS hostname only: no credentials, nonstandard port, IP literal,
# path-derived identity or registrable-domain guessing. Python and PostgreSQL
# use the same pattern so pre-promotion and aggregate evidence agree.
_HOST_PATTERN = r"^[Hh][Tt][Tt][Pp][Ss]://([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:[.][A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*[.][A-Za-z]{2,63})[.]?(?::443)?(?:[/?#]|$)"


def source_domain_hint(website: str | None) -> str | None:
    if not isinstance(website, str):
        return None
    m = re.match(_HOST_PATTERN, website)
    if not m:
        return None
    host = m.group(1).lower()
    return host[4:] if host.startswith("www.") else host


def domain_hint_sql(column: str) -> str:
    # Only internal hard-coded columns, never request text.
    if column not in {"website", "r.website", "s.website", "a.website"}:
        raise ValueError("INVALID_DOMAIN_HINT_COLUMN")
    return f"lower(regexp_replace(substring({column} FROM '{_HOST_PATTERN}'), '^www[.]', '', 'i'))"


async def promotion_identity_conflict(db, *, source_key: str,
                                      normalized_name: str, website: str) -> str | None:
    """Called inside the existing promotion transaction before any CRM writes.

    Serialize aliases and exact account-name collisions. Existing manually
    reviewed accounts may be reused by exact name as before, but conflicting
    domain/name and a prior promoted alias require explicit operator review,
    not a second opportunity or an implicit cross-account merge.
    """
    domain = source_domain_hint(website)
    # All promotions acquire identity locks in this deterministic order.
    # Original per-source row lock is retained by the caller.
    if domain:
        await db.execute("SELECT pg_advisory_xact_lock(hashtext($1))",
                         "corporate-source-domain:" + domain)
    await db.execute("SELECT pg_advisory_xact_lock(hashtext($1))",
                     "corporate-source-name:" + normalized_name)
    existing = await db.fetchval(f"""
        SELECT 1 FROM noetfield.corp_crm_accounts a
        WHERE ($1::text IS NOT NULL AND {domain_hint_sql("a.website")}=$1
                 AND a.normalized_name<>$2)
           OR (a.normalized_name=$2 AND $1::text IS NOT NULL
                 AND {domain_hint_sql("a.website")} IS NOT NULL
                 AND {domain_hint_sql("a.website")}<>$1)
        LIMIT 1""", domain, normalized_name)
    if existing:
        return "SOURCE_ACCOUNT_IDENTITY_REVIEW_REQUIRED"
    promoted = await db.fetchval(f"""
        SELECT 1 FROM noetfield.corp_research_sources s
        JOIN noetfield.corp_crm_deals d ON d.id=s.promoted_deal_id
        JOIN noetfield.corp_crm_accounts a ON a.id=d.account_id
        WHERE s.source_key<>$1
          AND (a.normalized_name=$2 OR ($3::text IS NOT NULL
                AND ({domain_hint_sql("s.website")}=$3 OR {domain_hint_sql("a.website")}=$3)))
        LIMIT 1""", source_key, normalized_name, domain)
    if promoted:
        return "SOURCE_ALREADY_PROMOTED_ALIAS_REVIEW_REQUIRED"
    return None
