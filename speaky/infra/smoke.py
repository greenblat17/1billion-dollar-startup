import base64
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import time
from http.client import HTTPConnection
from pathlib import Path

PROJECT = "speaky-test-" + secrets.token_hex(6)
PORTS = {"agent": 8000, "core": 8080, "livekit": 7880}
ENV = {
    key: secrets.token_hex(32) if not value else "0"
    for line in Path(".env.example").read_text().splitlines()
    if line and not line.startswith("#")
    for key, value in [line.split("=", 1)]
}


def compose(*args, fail=False):
    result = subprocess.run(
        ["docker", "compose", "-f", "compose.yaml", "-p", PROJECT, *args],
        env=os.environ | ENV,
        text=True,
        capture_output=True,
    )
    output = (result.stdout + result.stderr).strip()
    for value in ENV.values():
        if len(value) > 1:
            output = output.replace(value, "[redacted]")
    if bool(result.returncode) != fail:
        raise RuntimeError(f"{args[0]} exit {result.returncode}: {output[-1800:]}")
    return output if fail or args[0] == "logs" else result.stdout.strip()


def sql(role, statement, fail=False):
    return compose(
        "exec",
        "-T",
        "postgres",
        "psql",
        "-XAtq",
        "-v",
        "ON_ERROR_STOP=1",
        "-U",
        role,
        "-d",
        "speaky",
        "-c",
        statement,
        fail=fail,
    )


def check_database():
    print(
        "pgvector",
        sql("agent", "SELECT extversion FROM pg_extension WHERE extname='vector'"),
    )
    assert sql("agent", "SELECT '[1,2]'::vector <-> '[4,6]'::vector") == "5"
    version = "SELECT max(version_id) FROM public.goose_db_version WHERE is_applied"
    before = sql("core", version)
    print("Goose", before, compose("run", "--rm", "--no-deps", "migrate"))
    assert int(before) > 0 and sql("core", version) == before
    print("vector distance 5, repeated Goose version", before)
    for role in ("core", "agent"):
        sql(
            role,
            f"CREATE TABLE {role}.probe(id int); INSERT INTO {role}.probe VALUES (42)",
        )
    for role, other in (("core", "agent"), ("agent", "core")):
        assert sql(role, f"SELECT * FROM {role}.probe") == "42"
        print(role, "own write/read 42")
        for query in (
            f"SELECT * FROM {other}.probe",
            f"INSERT INTO {other}.probe VALUES (7)",
        ):
            error = sql(role, query, fail=True)
            assert "permission denied for schema " + other in error, error
            print(role, query, error.splitlines()[0])


def port(service):
    return int(compose("port", service, str(PORTS[service])).rsplit(":", 1)[1])


def health(service, endpoint, expected, wait=False):
    address = port(service)
    deadline = time.monotonic() + 40
    while True:
        connection = HTTPConnection("127.0.0.1", address, timeout=4)
        start = time.monotonic()
        try:
            connection.request("GET", "/health/" + endpoint)
            response = connection.getresponse()
            body = response.read()
            elapsed = time.monotonic() - start
            if response.status == expected or not wait or time.monotonic() >= deadline:
                break
        except OSError:
            if not wait or time.monotonic() >= deadline:
                raise
        finally:
            connection.close()
        time.sleep(0.5)
    print(service, endpoint, response.status, body.decode().strip(), f"{elapsed:.3f}s")
    assert response.status == expected
    if service == "agent":
        assert elapsed < 2.5
        if endpoint == "live":
            assert json.loads(body) == {"status": "ok"}
        elif expected == 200:
            assert json.loads(body) == {"status": "ready", "checks": {"postgres": "ok"}}
        else:
            assert json.loads(body) == {
                "status": "not_ready",
                "checks": {"postgres": "unavailable"},
            }


def encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def livekit():
    claims = {"iss": "local", "exp": int(time.time()) + 60, "video": {"roomList": True}}
    data = (
        encode(b'{"alg":"HS256","typ":"JWT"}')
        + b"."
        + encode(json.dumps(claims).encode())
    )
    signature = hmac.digest(ENV["LIVEKIT_SECRET"].encode(), data, hashlib.sha256)
    token = (data + b"." + encode(signature)).decode()
    connection = HTTPConnection("127.0.0.1", port("livekit"), timeout=5)
    connection.request(
        "POST",
        "/twirp/livekit.RoomService/ListRooms",
        b"{}",
        {"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    response = connection.getresponse()
    rooms = json.loads(response.read())
    assert response.status == 200 and rooms.get("rooms", []) == []
    print("LiveKit ListRooms 200, rooms=0")
    connection.close()


def identity(service):
    cid = compose("ps", "-q", service)
    started = subprocess.check_output(
        ["docker", "inspect", "-f", "{{.State.StartedAt}}", cid], text=True
    )
    print(service, cid, started.strip())
    return cid, started


def smoke():
    print(PROJECT, flush=True)
    compose("up", "-d", "--wait", "postgres")
    assert sql("core", "SELECT to_regnamespace('core') IS NULL") == "t"
    compose("up", "-d", "--build", "--no-deps", "core")
    health("core", "live", 200, wait=True)
    health("core", "ready", 503)
    compose("rm", "-sf", "core")
    compose("up", "-d", "--build")
    print("up exit 0", compose("ps", "-a"))
    services = ("agent", "core")
    for service in services:
        health(service, "live", 200, wait=True)
        health(service, "ready", 200, wait=True)
    ids = [identity(s) for s in services]
    check_database()
    livekit()
    compose("stop", "livekit")
    health("agent", "ready", 200)
    print("Stopping PostgreSQL")
    compose("stop", "postgres")
    for service in services:
        health(service, "live", 200)
        health(service, "ready", 503)
    print("Restoring PostgreSQL")
    compose("start", "postgres")
    for service in services:
        health(service, "ready", 200, wait=True)
        health(service, "live", 200)
        assert sql(service, f"SELECT * FROM {service}.probe") == "42"
        print(service, "persisted 42")
    assert ids == [identity(s) for s in services]
    image = compose("images", "-q", "agent")
    archive = subprocess.check_output(["docker", "save", image])
    for key, value in ENV.items():
        if not key.endswith("_PORT"):
            assert value.encode() not in archive, key
    print("Agent image", image, "no test secrets in layers or config")
    uid = compose("exec", "-T", "agent", "id", "-u")
    assert int(uid) > 0
    secret = secrets.token_hex(16)
    error = compose(
        "run",
        "--rm",
        "--no-deps",
        "-e",
        "DATABASE_URL=invalid://" + secret,
        "agent",
        fail=True,
    )
    assert "DATABASE_URL" in error and secret not in error
    print("Agent UID", uid, "invalid DATABASE_URL rejected without canary")
    compose("stop", "agent")
    state = subprocess.check_output(
        ["docker", "inspect", "-f", "{{.State.ExitCode}}", ids[0][0]], text=True
    )
    print("SIGTERM exit", state.strip())
    assert state.strip() in {"0", "143"} and "Application shutdown complete" in compose(
        "logs", "agent"
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without Python optimization")
    try:
        smoke()
    finally:
        compose("down", "-v", "--remove-orphans", "--rmi", "local")
