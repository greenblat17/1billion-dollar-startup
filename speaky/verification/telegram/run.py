"""Run one isolated synthetic-student experiment and keep its JSON report."""

import argparse
import json
import os
import platform
import secrets
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def command(*args, env=None, timeout=90):
    return subprocess.run(
        args, cwd=HERE, env=env, text=True, capture_output=True, check=True, timeout=timeout
    ).stdout.strip()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def events(compose):
    lines = compose("logs", "--no-log-prefix", "--no-color", "boundary").splitlines()
    return [json.loads(line) for line in lines if line.startswith("{")]


def observe(compose, report):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if report["case"] in ("disconnect", "unreadable"):
            injections = [e["injected"] for e in events(compose) if "injected" in e]
            logs = compose("logs", "--no-color", "poll")
            for stage, cause in [("decode", "unreadable"), ("transport", "disconnect")]:
                if injections and f"getUpdates {stage} failed" in logs:
                    report["injected"] = injections[0]
                    report["observed"] = cause
                    raise ValueError(f"getUpdates {stage} failed")
        else:
            history = compose(
                "exec",
                "-T",
                "postgres",
                "psql",
                "-XAtq",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "postgres",
                "-d",
                "speaky",
                "-c",
                (HERE / "history.sql").read_text(),
            )
            report["history"] = json.loads(history)
            if len(report["history"]) >= 3:
                return
        time.sleep(0.5)
    raise ValueError("Timed out waiting for Core, River and Agent evidence")


def verify(compose, report):
    captured = events(compose)
    sends = report["telegram"] = [e["telegram"] for e in captured if "telegram" in e]
    prompts = report["model_inputs"] = [e["model_input"] for e in captured if "model_input" in e]
    agent = compose("logs", "--no-color", "agent")
    report["delivery_ack_404"] = agent.count('POST /internal/agent/v1/delivery-acks HTTP/1.1" 404')
    history = report["history"]
    fact = report["fact"]
    inputs = ["/start", "My pet is named " + fact, "What is my pet's name?"]
    require(len(sends) == len(history) == len(prompts) == 3, "Expected registration and two turns")
    require(len({t["student_id"] for t in history}) == 1, "Student changed")
    for key in ("request_id", "agent_turn_id", "delivery_id", "message_id"):
        require(len({t[key] for t in history if t[key]}) == 3, "Missing or duplicate " + key)
    for index, (turn, send) in enumerate(zip(history, sends, strict=True)):
        require(turn["student"] == inputs[index] and turn["update_id"] == index + 1, "Wrong update")
        require(turn["chat_id"] == send["chat"]["id"] == report["chat"], "Wrong chat")
        require(
            turn["outcome"] == "accepted" and turn["external_id"] == str(send["message_id"]),
            "Missing Telegram acknowledgement",
        )
        require(turn["assistant"] == send["text"], "Telegram and Agent messages differ")
        require(prompts[index] == inputs[: index + 1], "Missing or unexpected user context")
        require(
            turn["receipt_status"] == "confirmed" and turn["delivery_job_state"] == "completed",
            "Core did not confirm the receipt",
        )
        for field in ("delivery_id", "outcome", "external_id"):
            require(turn["agent_" + field] == turn[field], "Agent receipt mismatch: " + field)
    require(report["delivery_ack_404"] == 0, "Agent rejected a delivery receipt")
    expected = "wrong" if report["case"] == "wrong-expectation" else fact
    require(sends[-1]["text"] == "Your pet is named " + expected, f"Expected pet name {expected}")


def build_tags(project):
    return (f"{project}-core:latest", f"{project}-agent:latest")


def resources(project):
    result = {}
    for kind in ("container", "network", "volume"):
        args = ["-a"] if kind == "container" else []
        field = "{{.Names}}" if kind == "container" else "{{.Name}}"
        result[kind] = command(
            "docker",
            kind,
            "ls",
            *args,
            "--format",
            field,
            "--filter",
            "label=com.docker.compose.project=" + project,
        ).splitlines()
    result["image"] = command(
        "docker",
        "image",
        "ls",
        "--filter",
        f"reference={project}*:latest",
        "--format",
        "{{.Repository}}:{{.Tag}}",
    ).splitlines()
    return result


def cleanup(compose, project):
    compose("down", "-v", "--timeout", "3")
    for tag in build_tags(project):
        if command("docker", "image", "ls", "-q", tag):
            command("docker", "image", "rm", tag)
    remaining = resources(project)
    require(not any(remaining.values()), f"Cleanup left project resources: {remaining}")


def run(report, tls):
    project = report["project"]
    env = os.environ.copy()
    for name in (
        "POSTGRES_PASSWORD",
        "CORE_PASSWORD",
        "AGENT_PASSWORD",
        "AGENT_TO_CORE_TOKEN",
        "CORE_TO_AGENT_TOKEN",
        "TG11_MODEL_KEY",
    ):
        env[name] = secrets.token_hex(32)
    env.update(
        COMPOSE_PROJECT_NAME=project,
        TG11_TLS=str(tls),
        TG11_BOT="101:" + secrets.token_hex(24),
        TG11_CHAT=str(report["chat"]),
        TG11_CASE=report["case"],
        TG11_FACT=report["fact"],
    )

    def compose(*args):
        return command(
            "docker",
            "compose",
            "--env-file",
            os.devnull,
            "-f",
            "compose.yaml",
            "-p",
            project,
            *args,
            env=env,
            timeout=600,
        )

    command(
        "openssl",
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-days",
        "1",
        "-subj",
        "/CN=tg11",
        "-addext",
        "subjectAltName=DNS:core,DNS:agent,DNS:api.telegram.org,DNS:openrouter.ai",
        "-keyout",
        tls / "key.pem",
        "-out",
        tls / "cert.pem",
    )
    (tls / "key.pem").chmod(0o644)
    report["revision"] = command("git", "rev-parse", "HEAD")
    report["versions"] = {
        "python": platform.python_version(),
        "compose": command("docker", "compose", "version", "--short"),
        "docker": command("docker", "version", "--format", "{{.Server.Version}}"),
    }
    require(not any(resources(project).values()), "Compose project already exists")
    try:
        compose("build", "core", "agent")
        compose("up", "-d", "--no-build")
        report["resources"] = resources(project)
        require(all(report["resources"].values()), "Missing isolated resources")
        require(
            set(report["resources"]["image"]) == set(build_tags(project)),
            "Expected Core and Agent build tags",
        )
        report["versions"]["postgres"] = compose("exec", "-T", "postgres", "postgres", "--version")
        observe(compose, report)
        verify(compose, report)
    finally:
        try:
            cleanup(compose, project)
            report["cleanup"] = "verified"
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            report["cleanup"] = str(exc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--case",
        default="dialogue",
        choices=["dialogue", "disconnect", "unreadable", "wrong-expectation"],
    )
    parser.add_argument("--out", type=Path, default=Path("reports"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    project = "tg11-" + secrets.token_hex(8)
    path = args.out / (project + ".json")
    report = {
        "case": args.case,
        "project": project,
        "status": "BLOCKED",
        "chat": secrets.randbelow(10**9) + 1,
        "fact": "Nori" + secrets.token_hex(4),
    }
    print(project, flush=True)
    try:
        with tempfile.TemporaryDirectory() as root:
            tls = Path(root) / "tls"
            tls.mkdir(mode=0o755)
            run(report, tls)
        require(report["cleanup"] == "verified", "Cleanup failed")
        report["status"] = "PASS"
    except ValueError as exc:
        report.update(status="FAIL", reason=str(exc))
    except (OSError, subprocess.SubprocessError) as exc:
        report["reason"] = str(exc)
    finally:
        path.write_text(json.dumps(report, indent=2) + "\n")
        print(path, report["status"], report.get("reason", ""))
        if report.get("delivery_ack_404"):
            print("Agent delivery-acks returned 404. See receipt_status in history.")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
