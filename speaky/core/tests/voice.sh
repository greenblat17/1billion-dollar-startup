#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
project=speaky-tg36-$(openssl rand -hex 8)
override=$(mktemp)
export POSTGRES_PASSWORD=$(openssl rand -hex 32)
export CORE_PASSWORD=$(openssl rand -hex 32)
export AGENT_PASSWORD=$(openssl rand -hex 32)
export LIVEKIT_SECRET=$(openssl rand -hex 32)
export LIVEKIT_PORT=0
udp=${TG36_UDP_PORT:-27882}
cat > "$override" <<YAML
services:
  postgres:
    networks: [default]
    ports: ["127.0.0.1::5432"]
  livekit:
    command: ["--node-ip", "127.0.0.1", "--udp-port", "$udp"]
    ports: ["127.0.0.1:$udp:$udp/udp"]
YAML
compose() {
  docker compose --env-file /dev/null -p "$project" -f ../compose.yaml -f "$override" "$@"
}
trap 'compose down -v --remove-orphans; rm -f "$override"' EXIT
compose up -d --wait --wait-timeout 90 postgres livekit
export DATABASE_URL="postgresql://core:$CORE_PASSWORD@$(compose port postgres 5432)/speaky?sslmode=disable"
export TG07_TEST_DATABASE_URL="$DATABASE_URL"
export TG36_LIVEKIT_URL="http://$(compose port livekit 7880)"
go version
go run -mod=readonly ./cmd/api migrate
go test -mod=readonly -tags livekit -run '^TestVoice' -count=1 -v "$@" ./tests/integration
