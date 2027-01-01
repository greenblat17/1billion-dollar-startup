"""Create one private Compose project for the Telegram services."""

import os
import secrets
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def command(*args, env=None, timeout=90):
    return subprocess.run(
        args,
        cwd=HERE,
        env=env,
        text=True,
        capture_output=True,
        check=True,
        timeout=timeout,
    ).stdout.strip()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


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


def compose_for(project, tls, overlay, settings):
    require(not any(resources(project).values()), "Compose project already exists")
    env = {
        name: os.environ[name]
        for name in (
            "PATH",
            "HOME",
            "DOCKER_CONTEXT",
            "DOCKER_HOST",
            "DOCKER_CONFIG",
            "COMPOSE_COMPATIBILITY",
        )
        if name in os.environ
    }
    for name in (
        "POSTGRES_PASSWORD",
        "CORE_PASSWORD",
        "AGENT_PASSWORD",
        "AGENT_TO_CORE_TOKEN",
        "CORE_TO_AGENT_TOKEN",
    ):
        env[name] = secrets.token_hex(32)
    env.update(
        COMPOSE_PROJECT_NAME=project,
        TG11_TLS=str(tls),
        **settings,
    )
    names = "DNS:core,DNS:agent"
    if overlay == "synthetic.yaml":
        names += ",DNS:api.telegram.org,DNS:openrouter.ai"

    def compose(*args):
        return command(
            "docker",
            "compose",
            "--env-file",
            os.devnull,
            "-f",
            "compose.yaml",
            "-f",
            overlay,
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
        f"subjectAltName={names}",
        "-keyout",
        tls / "key.pem",
        "-out",
        tls / "cert.pem",
    )
    (tls / "key.pem").chmod(0o644)
    return compose
