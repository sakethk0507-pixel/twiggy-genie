#!/usr/bin/env bash
set -euo pipefail

PORT="${PORT:-8000}"

# Default the agent's internal MCP client to loopback inside this container so
# /api/agent/chat calls /mcp with zero external TLS hairpin latency.
if [[ -z "${MCP_SERVER_URL:-}" ]]; then
  export MCP_SERVER_URL="http://127.0.0.1:${PORT}/mcp"
fi

# Preserve FastMCP DNS rebinding protection while automatically allowing the
# exact hostname assigned by Render (FastMCP does not support leading wildcards).
if [[ -n "${RENDER_EXTERNAL_HOSTNAME:-}" ]]; then
  CURRENT_HOSTS="${MCP_ALLOWED_HOSTS:-127.0.0.1:*,localhost:*,[::1]:*}"
  if [[ ",${CURRENT_HOSTS}," != *",${RENDER_EXTERNAL_HOSTNAME},"* ]]; then
    export MCP_ALLOWED_HOSTS="${CURRENT_HOSTS},${RENDER_EXTERNAL_HOSTNAME},${RENDER_EXTERNAL_HOSTNAME}:*"
  fi
fi

# Retry database migrations briefly to tolerate managed/serverless DB cold starts.
echo "Running Alembic migrations..."
for attempt in 1 2 3 4 5; do
  if alembic upgrade head; then
    break
  fi
  if [[ "$attempt" -eq 5 ]]; then
    echo "Alembic migration failed after ${attempt} attempts." >&2
    exit 1
  fi
  echo "Database not ready yet (attempt ${attempt}/5); retrying in 3s..."
  sleep 3
done

# Idempotently seed the 120 restaurants and 3,000 dishes without touching user data.
echo "Ensuring catalog dataset is seeded..."
python -m app.cli.seed

echo "Starting Twiggy Commerce API + MCP server on 0.0.0.0:${PORT}..."
exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port "${PORT}"
