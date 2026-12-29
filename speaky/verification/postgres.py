"""Run Core tests with a private migrated database and require student API evidence."""

import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODULE = (ROOT / "core/go.mod").read_text().split()[1]
REQUIRED = {
    (MODULE + "/tests/integration", name)
    for name in (
        "TestStartPreservesProfileAndCurrentGoal",
        "TestResolveRejectsUntrustedOrUnregisteredMessages",
        "TestRegistrationRollsBackOnDisconnectBeforeCommit",
        "TestConcurrentStartsBeforeFirstCommit",
        "TestPendingDeletionCannotBeReopened",
        "TestStudentContextHTTPS",
        "TestGoalHistory",
        "TestConcurrentGoalWrites",
        "TestGoalAuthorizationAndRollback",
        "TestExpiredGoalLease",
        "TestExecutionLifecycle",
        "TestStudentProfileHistory",
        "TestStudentProfileChanges",
        "TestStudentProfileAuthorization",
        "TestStudentProfileValidation",
        "TestStudentProfileRollback",
        "TestTrialRecovery",
        "TestTrialConcurrentBookings",
        "TestTrialGuards",
        "TestTrialEligibility",
        "TestTrialRollback",
    )
}


def evidence(output):
    events = {key: [] for key in REQUIRED}
    for line in output.splitlines():
        event = json.loads(line)
        test = event.get("Test", "")
        key = event.get("Package"), test.partition("/")[0]
        if key not in events:
            continue
        action = event["Action"]
        if action in ("skip", "fail"):
            raise SystemExit(f"TG-07/TG-13/TG-24/TG-29 {action}: {key[0]} {test}")
        if test == key[1] and action in ("run", "pass"):
            events[key].append(action)
    for key, actions in sorted(events.items()):
        if actions != ["run", "pass"]:
            raise SystemExit(f"TG-07/TG-13/TG-24/TG-29 missing run/pass for {key}: {actions}")


def test_core(core, env):
    passwords = {
        name: secrets.token_hex(32)
        for name in (
            "POSTGRES_PASSWORD",
            "CORE_PASSWORD",
            "AGENT_PASSWORD",
            "LIVEKIT_SECRET",
        )
    }

    def execute(command, cwd, extra):
        print(f"[{cwd.name}] $ {' '.join(command)}", flush=True)
        result = subprocess.run(
            command, cwd=cwd, env=env | extra, text=True, capture_output=True
        )
        out, err = result.stdout, result.stderr
        for secret in passwords.values():
            out = out.replace(secret, "[redacted]")
            err = err.replace(secret, "[redacted]")
        print(out, err, sep="", end="", flush=True)
        if result.returncode:
            raise SystemExit(result.returncode)
        return out.strip()

    with tempfile.TemporaryDirectory() as directory:
        override = Path(directory) / "ports.yaml"
        override.write_text(
            'services:\n  postgres:\n    networks: [default]\n    ports: ["127.0.0.1::5432"]\n'
        )
        project = "speaky-tg07-" + secrets.token_hex(8)

        def compose(*args):
            return execute(
                [
                    "docker",
                    "compose",
                    "--env-file",
                    os.devnull,
                    "-p",
                    project,
                    "-f",
                    "compose.yaml",
                    "-f",
                    str(override),
                    *args,
                ],
                ROOT,
                passwords,
            )

        try:
            compose("up", "-d", "--wait", "--wait-timeout", "90", "postgres")
            address = compose("port", "postgres", "5432")
            if not address.startswith("127.0.0.1:"):
                raise SystemExit("Expected private PostgreSQL port")
            dsn = f"postgresql://core:{passwords['CORE_PASSWORD']}@{address}/speaky?sslmode=disable"
            execute(
                ["go", "run", "-mod=readonly", "./cmd/api", "migrate"],
                core,
                {"DATABASE_URL": dsn},
            )
            evidence(
                execute(
                    ["go", "test", "-mod=readonly", "-count=1", "-json", "./..."],
                    core,
                    {"TG07_TEST_DATABASE_URL": dsn},
                )
            )
            for key in sorted(REQUIRED):
                print("PASS TG-07/TG-13/TG-24/TG-29", *key)
        finally:
            compose("down", "-v", "--remove-orphans")
