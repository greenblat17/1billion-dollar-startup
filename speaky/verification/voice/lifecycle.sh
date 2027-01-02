#!/bin/sh
# Disposable local stack. The RTC driver uses macOS say and controlled providers.
set -eu
cd "$(dirname "$0")/../.."
work=$(mktemp -d)
project=speaky-tg38-$(openssl rand -hex 8)
export POSTGRES_PASSWORD=$(openssl rand -hex 32)
export CORE_PASSWORD=$(openssl rand -hex 32)
export AGENT_PASSWORD=$(openssl rand -hex 32)
export LIVEKIT_SECRET=$(openssl rand -hex 32)
export LIVEKIT_PORT=0 LIVEKIT_API_KEY=local LIVEKIT_API_SECRET="$LIVEKIT_SECRET"
export LIVEKIT_AGENT_NAME="$project"
udp=${TG38_UDP_PORT:-27883}
cat >"$work/compose.yaml" <<YAML
services:
  postgres:
    networks: [default]
    ports: ["127.0.0.1::5432"]
  livekit:
    command: ["--node-ip", "127.0.0.1", "--udp-port", "$udp"]
    ports: ["127.0.0.1:$udp:$udp/udp"]
YAML
compose() {
 docker compose --env-file /dev/null -p "$project" -f compose.yaml -f "$work/compose.yaml" "$@"
}
cleanup(){
 if [ -n "${agent_pid:-}" ]; then kill "$agent_pid" 2>/dev/null || true; wait "$agent_pid" || true; fi
 if [ -n "${core_pid:-}" ]; then kill "$core_pid" 2>/dev/null || true; wait "$core_pid" || true; fi
 compose down -v
 rm -rf "$work"
}
trap cleanup EXIT
(cd core && go build -mod=readonly -o "$work/core" ./tests/voice)
(cd agent && uv sync --locked)
compose up -d --wait --wait-timeout 90 postgres livekit
export LIVEKIT_URL="ws://$(compose port livekit 7880)"
export LIVEKIT_PUBLIC_URL="wss://127.0.0.1"
export CORE_VOICE_ADDR=127.0.0.1:28443 CORE_CONTEXT_ADDR=127.0.0.1:28444
export CORE_URL=https://$CORE_CONTEXT_ADDR AGENT_BASE_URL=https://127.0.0.1:28445
export CORE_TLS_CERT_FILE="$work/cert.pem" CORE_TLS_KEY_FILE="$work/key.pem"
export SSL_CERT_FILE="$CORE_TLS_CERT_FILE" CORE_VOICE_TLS_CERT_FILE="$CORE_TLS_CERT_FILE" CORE_VOICE_TLS_KEY_FILE="$CORE_TLS_KEY_FILE"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -keyout "$CORE_TLS_KEY_FILE" -out "$CORE_TLS_CERT_FILE" -subj '/CN=localhost' -addext 'subjectAltName=IP:127.0.0.1' 2>/dev/null
export CORE_CONTEXT_TIMEOUT=5s CORE_VOICE_TIMEOUT=10s VOICE_STARTUP_SECONDS=30
export CORE_TO_AGENT_TOKEN=$(openssl rand -hex 24)
export AGENT_TO_CORE_TOKEN=$(openssl rand -hex 24)
export TELEGRAM_BOT_TOKEN=$(openssl rand -hex 24)
db=$(compose port postgres 5432)
export DATABASE_URL="postgresql://core:$CORE_PASSWORD@$db/speaky?sslmode=disable"
"$work/core" migrate 2>"$work/migrations.log" || { tail "$work/migrations.log"; exit 1; }
compose exec -T postgres psql -U postgres -d speaky -v ON_ERROR_STOP=1 <<'SQL'
INSERT INTO core.students(id,telegram_user_id,current_cefr) VALUES ('one',381,'A1'),('two',382,'A1');
INSERT INTO core.learning_goals(student_id,category_id,original_text) SELECT id,'work','practice' FROM core.students;
INSERT INTO core.lessons(id,student_id,lesson_type,status,starts_at,timezone,duration_minutes)
SELECT id,id,'trial','scheduled',now(),'UTC',20 FROM core.students;
SQL
"$work/core" &
core_pid=$!
export DATABASE_URL="postgresql://agent:$AGENT_PASSWORD@$db/speaky?sslmode=disable"
export AGENT_LOCK_FILE="$work/agent.lock" OPENROUTER_API_KEY=synthetic AGENT_MODEL=synthetic
export AGENT_IO_TIMEOUT=5 AGENT_TURN_TIMEOUT=15 AGENT_LEASE_SECONDS=20 AGENT_MAX_BODY_BYTES=4096 AGENT_MODEL_RETRIES=0
touch "$AGENT_LOCK_FILE"
agent/.venv/bin/python -m uvicorn speaky_agent.main:app --host 127.0.0.1 --port 28445 --ssl-certfile "$CORE_TLS_CERT_FILE" --ssl-keyfile "$CORE_TLS_KEY_FILE" &
agent_pid=$!
curl --retry 240 --retry-connrefused --retry-delay 1 -fs --cacert "$CORE_TLS_CERT_FILE" "$AGENT_BASE_URL/health/ready"
curl --retry 90 --retry-connrefused --retry-delay 1 -fs http://127.0.0.1:8080/health/ready
kill -0 "$agent_pid" "$core_pid"
(cd agent && .venv/bin/python -m pytest -sv --tb=short tests/integration/voice_lifecycle.py --show-capture=no "$@")
compose exec -T postgres psql -U postgres -d speaky -v ON_ERROR_STOP=1 <<'SQL'
SELECT id,status,started_at,ended_at,duration_seconds,voice_result->>'termination_reason' AS reason,voice_command FROM core.lessons;
SQL
