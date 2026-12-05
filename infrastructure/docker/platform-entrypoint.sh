#!/bin/sh
set -eu

# Keep .deploy_git_sha aligned with Railway runtime identity so health git_sha
# matches repo HEAD even when the image stamp is from an older build layer.
_deploy_sha=""
for _key in GIT_SHA RAILWAY_GIT_COMMIT_SHA VERCEL_GIT_COMMIT_SHA; do
  eval "_val=\${$_key:-}"
  if [ -n "$_val" ]; then
    _deploy_sha="$_val"
    break
  fi
done
if [ -n "$_deploy_sha" ]; then
  printf '%s\n' "$_deploy_sha" > /app/.deploy_git_sha
  export GIT_SHA="$_deploy_sha"
fi

# One-time, source-owned CF349 database cutover; original path remains default.
if [ "${PLATFORM_CUTOVER_TO_NEON:-0}" = "1" ]; then
  exec python3 -m noetfield_governance.platform_cutover
fi

# Railway / Render often provide postgresql:// — normalize for asyncpg consumers.
case "${DATABASE_URL:-}" in
  postgresql://*)
    export DATABASE_URL="postgresql+asyncpg://${DATABASE_URL#postgresql://}"
    ;;
  postgres://*)
    export DATABASE_URL="postgresql+asyncpg://${DATABASE_URL#postgres://}"
    ;;
esac

export RUNTIME_EVENT_STORE="${RUNTIME_EVENT_STORE:-postgres}"
export INTAKE_PERSISTENCE="${INTAKE_PERSISTENCE:-auto}"
export NOETFIELD_ENV="${NOETFIELD_ENV:-prod}"
export PUBLIC_CHAT_ENABLED="${PUBLIC_CHAT_ENABLED:-true}"
export PUBLIC_INTAKE_ENABLED="${PUBLIC_INTAKE_ENABLED:-true}"
export TELEGRAM_WEBHOOK_BASE_URL="${TELEGRAM_WEBHOOK_BASE_URL:-https://platform.noetfield.com}"

PORT="${PORT:-8001}"

if [ -n "${DATABASE_URL:-}" ]; then
  python3 scripts/apply_postgres_migrations.py || {
    echo "WARN: migrations failed — continuing for health probe" >&2
  }
fi

exec uvicorn noetfield_governance.api:app \
  --host 0.0.0.0 \
  --port "$PORT" \
  --app-dir services/governance
