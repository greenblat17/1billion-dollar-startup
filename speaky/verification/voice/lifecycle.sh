#!/bin/sh
# Disposable local stack. The RTC driver uses macOS say and controlled providers.
set -eu
cd "$(dirname "$0")/../.."
unset PYTHONOPTIMIZE
project=speaky-tg38-$(openssl rand -hex 8)
if [ -n "${VOICE_OUT:-}" ]; then
 case "$VOICE_OUT" in
  /*) ;;
  *) echo 'VOICE_OUT must be an absolute path to a new directory' >&2; exit 2 ;;
 esac
 revision=$(git rev-parse HEAD)
 mkdir -m 700 "$VOICE_OUT"
 echo "Voice evidence: $VOICE_OUT"
fi
echo "Voice project: $project"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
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
 compose down -v || { rm -rf "$work"; exit 1; }
 rm -rf "$work"
 label="label=com.docker.compose.project=$project"
 containers=$(docker ps -aq --filter "$label")
 networks=$(docker network ls -q --filter "$label")
 volumes=$(docker volume ls -q --filter "$label")
 if [ -n "$containers$networks$volumes" ]; then
  echo "Resources left behind for $project" >&2
  exit 1
 fi
 echo "Cleanup verified: $project"
}
agent_pid=
core_pid=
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
export AGENT_LOCK_FILE="$work/agent.lock" OPENROUTER_API_KEY=synthetic AGENT_MODEL=synthetic
export AGENT_IO_TIMEOUT=5 AGENT_TURN_TIMEOUT=15 AGENT_LEASE_SECONDS=20 AGENT_MAX_BODY_BYTES=4096 AGENT_MODEL_RETRIES=0
touch "$AGENT_LOCK_FILE"
start_services() {
 db=$(compose port postgres 5432)
 export DATABASE_URL="postgresql://agent:$AGENT_PASSWORD@$db/speaky?sslmode=disable"
 DATABASE_URL="postgresql://core:$CORE_PASSWORD@$db/speaky?sslmode=disable" "$work/core" &
 core_pid=$!
 agent/.venv/bin/python -m uvicorn speaky_agent.main:app --host 127.0.0.1 --port 28445 --ssl-certfile "$CORE_TLS_CERT_FILE" --ssl-keyfile "$CORE_TLS_KEY_FILE" &
 agent_pid=$!
 curl --retry 240 --retry-connrefused --retry-delay 1 -fs --cacert "$CORE_TLS_CERT_FILE" "$AGENT_BASE_URL/health/ready"
 curl --retry 90 --retry-connrefused --retry-delay 1 -fs http://127.0.0.1:8080/health/ready
 kill -0 "$agent_pid" "$core_pid"
}
snapshot() {
 compose exec -T postgres psql -U postgres -d speaky -At -v ON_ERROR_STOP=1 <<'SQL'
SELECT json_build_object('lesson',l.id,'revision',l.revision,'status',l.status,'started_at',l.started_at,
    'ended_at',l.ended_at,'duration',l.duration_seconds,'result',l.voice_result,
    'session',v.id,'student',v.student_id,'conversation',v.conversation_id,
    'elapsed_ms',v.elapsed_ms,'cutoff',v.transcript_to_sequence_no,'complete',v.transcript_complete,
    'messages',(SELECT jsonb_agg(m ORDER BY sequence_no) FROM agent.voice_messages m WHERE m.session_id=v.id))
FROM core.lessons l JOIN agent.voice_sessions v ON l.voice_session_id=v.id::text
WHERE l.result_id=v.id::text AND l.conversation_id=v.conversation_id::text AND l.student_id=v.student_id
  AND v.lesson_id=l.id AND v.result_delivered_at IS NOT NULL AND l.voice_command IS NULL ORDER BY l.id;
SQL
}
start_services
(cd agent && .venv/bin/python -m pytest -sv --tb=short tests/integration/voice_lifecycle.py --show-capture=no "$@")
snapshot >"$work/before"
cat "$work/before"
if [ -n "${VOICE_OUT:-}" ]; then
 cp "$work/before" "$VOICE_OUT/before.jsonl"
 if [ "$(wc -l <"$work/before")" -ne 2 ]; then
  echo 'Expected both completed calls for voice evidence' >&2
  exit 1
 fi
fi
kill "$agent_pid" "$core_pid"
wait "$agent_pid" || true
wait "$core_pid" || true
agent_pid=
core_pid=
compose restart postgres
compose up -d --wait --wait-timeout 90 postgres
start_services
(cd agent && .venv/bin/python -m tests.integration.voice_replay "$work/before")
snapshot >"$work/after"
if [ -n "${VOICE_OUT:-}" ]; then cp "$work/after" "$VOICE_OUT/after.jsonl"; fi
cmp "$work/before" "$work/after"
echo 'Verified unchanged Core and Agent records after restart and replay'
trap - EXIT
cleanup
if [ -n "${VOICE_OUT:-}" ]; then
 printf '{"revision":"%s","project":"%s","providers":"fixture","restart":"verified","cleanup":"verified"}\n' \
  "$revision" "$project" >"$VOICE_OUT/report.json"
fi
