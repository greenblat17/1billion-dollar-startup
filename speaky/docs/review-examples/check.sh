#!/bin/sh
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for id in 34 52; do
    cp -R "$id" "$tmp/$id"
    cp context_test.go "$tmp/$id/cmd/api/"
    echo "Case $id"
    (cd "$tmp/$id" && GOWORK=off go test -count=1 -v ./...)
done
export UV_PROJECT_ENVIRONMENT="$tmp/venv"
uv sync --project "${AGENT_DIR:-../../agent}" --frozen --no-install-project --python 3.12.10
for id in 17 89; do
    cp -R "$id" "$tmp/$id"
    cp sdk.py test_turn.py "$tmp/$id/"
    echo "Case $id"
    (cd "$tmp/$id" && "$tmp/venv/bin/python" -m pytest -qs test_turn.py)
done
