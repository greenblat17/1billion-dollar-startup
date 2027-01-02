"""Exercise the Telegram Trial button through real Core, Agent and LiveKit."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import ssl
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from datetime import datetime
from http.client import HTTPSConnection
from pathlib import Path
from urllib.parse import urlencode

from playwright.sync_api import Error, Page, Route, expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "verification" / "telegram"))
import run as telegram
from stack import HERE as TELEGRAM
from stack import build_tags, command, require, resources

HERE = Path(__file__).resolve().parent
type Compose = Callable[..., str]


def login(bot: str, chat: int, age: int = 0) -> str:
    fields = {
        "auth_date": str(int(time.time()) - age),
        "query_id": secrets.token_hex(8),
        "user": json.dumps({"id": chat, "first_name": "Test"}),
    }
    body = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    key = hmac.digest(b"WebAppData", bot.encode(), "sha256")
    return urlencode(fields | {"hash": hmac.digest(key, body.encode(), "sha256").hex()})


def certificate(tls: Path) -> str:
    names = "DNS:core,DNS:agent,DNS:api.telegram.org,DNS:openrouter.ai,DNS:signal,DNS:lesson.example.test,IP:127.0.0.1"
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
        "/CN=lesson.example.test",
        "-addext",
        "subjectAltName=" + names,
        "-keyout",
        tls / "key.pem",
        "-out",
        tls / "cert.pem",
    )
    (tls / "key.pem").chmod(0o644)
    public = command("openssl", "x509", "-in", tls / "cert.pem", "-pubkey", "-noout")
    der = subprocess.check_output(
        ["openssl", "pkey", "-pubin", "-outform", "DER"], input=public.encode()
    )
    return base64.b64encode(hashlib.sha256(der).digest()).decode()


def stack(tls: Path, project: str, bot: str, chat: int) -> Compose:
    env = {
        k: os.environ[k]
        for k in ("PATH", "HOME", "DOCKER_CONTEXT", "DOCKER_HOST", "DOCKER_CONFIG")
        if k in os.environ
    }
    for key in (
        "POSTGRES_PASSWORD",
        "CORE_PASSWORD",
        "AGENT_PASSWORD",
        "AGENT_TO_CORE_TOKEN",
        "CORE_TO_AGENT_TOKEN",
        "TG11_MODEL_KEY",
        "RTC_SECRET",
    ):
        env[key] = secrets.token_hex(32)
    env.update(
        TG11_CASE="family",
        TG11_FACT="fixture",
        TG11_TLS=str(tls),
        TG11_CHAT=str(chat),
        TG11_BOT=bot,
        MINI_APP_BIND="127.0.0.1:43941",
        MINI_APP_CERT=str(tls / "cert.pem"),
        MINI_APP_KEY=str(tls / "key.pem"),
        CORE_VOICE_HOST="core:9443",
        CORE_VOICE_CA=str(tls / "cert.pem"),
    )

    def compose(*args):
        return command(
            "docker",
            "compose",
            "--env-file",
            os.devnull,
            "-p",
            project,
            "-f",
            "compose.yaml",
            "-f",
            "synthetic.yaml",
            "-f",
            "../../mini-app/compose.yaml",
            "-f",
            HERE / "stack.yaml",
            *args,
            env=env,
            timeout=600,
        )

    return compose


def sql(compose: Compose, query: str) -> str:
    return compose(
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
        query,
    )


def check_https(tls: Path, path: str, bot: str, chat: int) -> None:
    context = ssl.create_default_context(cafile=str(tls / "cert.pem"))
    for target, data, status in (
        ("/internal/core/v1/", "", 404),
        (path, "", 401),
        (path, login(bot, chat) + "0", 401),
        (path, login(bot, chat, age=901), 401),
        (path, login(bot, chat), 200),
    ):
        conn = HTTPSConnection("127.0.0.1", 43941, context=context, timeout=10)
        try:
            headers = {"X-Telegram-Init-Data": data} if data else {}
            conn.request("GET", target, headers=headers)
            response = conn.getresponse()
            require(response.status == status, f"HTTPS expected {status}, got {response.status}")
            require(b"participant_token" not in response.read(), "Snapshot exposed credentials")
        finally:
            conn.close()
    print("TLS verified, private route 404, missing/invalid/expired login 401, signed login 200")


def check_page(page: Page, url: str, path: str, lesson: dict, compose: Compose) -> None:
    page.add_init_script("""
        window.TelegramWebviewProxy = { postEvent() {} };
        const mic = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
        window.peers = [];
        window.RTCPeerConnection = class extends RTCPeerConnection {
            constructor(...args) {
                super(...args);
                window.peers.push(this);
            }
        };
        window.captures = 0;
        navigator.mediaDevices.getUserMedia = async constraints => {
            window.captures++;
            if (window.deny) throw new DOMException("", "NotAllowedError");
            const stream = await mic(constraints);
            window.track = stream.getAudioTracks()[0];
            return stream;
        };
    """)
    joins: list[str] = []
    page.on("request", lambda r: joins.append(r.method) if r.url.endswith("/join") else None)
    button = page.get_by_role("button", name="Начать урок")
    with page.expect_response("**" + path) as first:
        page.goto(url)
    snapshot = first.value.json()
    require(
        snapshot["lesson_id"] == lesson["id"]
        and snapshot["started_at"] is None
        and datetime.fromisoformat(snapshot["scheduled_at"])
        == datetime.fromisoformat(lesson["starts_at"])
        and snapshot["availability"]["reason"] == "JOIN_TOO_EARLY",
        "Wrong booked Snapshot",
    )
    expect(button).to_be_disabled()
    require(not joins and page.evaluate("window.captures") == 0, "Early media")
    print("Button opens booked Snapshot over HTTPS, time matches, early entry disabled, mic off")
    moved = sql(
        compose,
        """UPDATE core.lessons SET starts_at=now(), revision=revision+1
        WHERE status='scheduled' AND lesson_type='trial' AND started_at IS NULL RETURNING id""",
    )
    require(
        moved == lesson["id"], "Failed to move the single isolated fixture into the Join window"
    )
    with page.expect_response("**" + path) as opened:
        page.reload()
    require(opened.value.json()["availability"]["can_join"], "Core did not open Join")
    expect(button).to_be_enabled()
    require(not joins and page.evaluate("window.captures") == 0, "Automatic capture")
    page.evaluate("window.deny = true")
    button.click()
    expect(page.get_by_role("alert")).to_contain_text("микрофону")
    require(
        not joins
        and sql(
            compose,
            """SELECT count(*) FROM core.lessons WHERE started_at IS NULL
            AND voice_session_id IS NULL AND NOT EXISTS (SELECT FROM core.lesson_joins)""",
        )
        == "1",
        "False start",
    )
    print("Denied microphone, no Join, no reservation, started_at null")
    page.evaluate("window.deny = false")

    check_join(page, path, lesson["id"], compose)
    require(joins == ["POST"], "Unexpected Join count")


def check_join(page: Page, path: str, lesson_id: str, compose: Compose) -> None:
    packets = 0

    def observe_audio(route: Route) -> None:
        nonlocal packets
        try:
            packets = page.wait_for_function(
                """async () => {
                    for (const pc of window.peers) {
                        if (pc.connectionState !== "connected") continue;
                        const stats = await pc.getStats();
                        for (const s of stats.values()) {
                            if (s.type === "outbound-rtp" && s.kind === "audio" && s.packetsSent > 0) return s.packetsSent;
                        }
                    }
                    return false;
                }""",
                timeout=3500,
            ).json_value()
        finally:
            route.continue_()

    page.route("**" + path + "/ready", observe_audio, times=1)
    with page.expect_response("**" + path + "/ready", timeout=20000) as ready:
        with page.expect_response("**" + path + "/join", timeout=12000) as joined:
            page.get_by_role("button", name="Начать урок").click()
        print("Join HTTP", joined.value.status)
        require(
            joined.value.status == 200 and joined.value.headers.get("cache-control") == "no-store",
            "Join rejected or cacheable",
        )
    response = joined.value.json()
    require(
        response["lesson"]["lesson_id"] == lesson_id
        and response["lesson"]["started_at"] is None
        and response["connection_epoch"] == 1,
        "Wrong Join",
    )
    require(
        ready.value.request.post_data_json
        == {"voice_session_id": response["voice_session_id"], "connection_epoch": 1, "ready": True},
        "Wrong Ready attempt",
    )
    require(packets > 0, "No outbound RTP audio")
    print("WebRTC connected, audio packets sent", packets, "Core Ready HTTP", ready.value.status)
    require(ready.value.status == 200, f"Client Ready expected HTTP 200, got {ready.value.status}")
    snapshot = ready.value.json()
    session = snapshot["voice_session"]
    require(
        snapshot["lesson_id"] == lesson_id
        and snapshot["started_at"] is None
        and session is not None
        and session["voice_session_id"] == response["voice_session_id"]
        and session["connection_epoch"] == response["connection_epoch"]
        and session["client_ready"] is True
        and session["agent_ready"] is False,
        "Ready did not confirm the joined client without a Worker",
    )
    result = sql(
        compose,
        """SELECT l.voice_session_id FROM core.lessons l JOIN agent.voice_sessions a
        ON a.id::text=l.voice_session_id AND a.student_id=l.student_id AND a.lesson_id=l.id
        AND a.connection_epoch=l.connection_epoch AND a.conversation_id::text=l.conversation_id
        WHERE l.started_at IS NULL AND a.started_at IS NULL AND l.dispatch_id IS NOT NULL
        AND l.room_name='speaky_' || l.voice_session_id AND l.client_ready AND NOT a.agent_ready""",
    )
    require(result == response["voice_session_id"], "Core and Agent disagree on dispatch")
    print("Core and Agent share session", result, "epoch 1, dispatch recorded, started_at null")


def main() -> None:
    project = "tg39-" + secrets.token_hex(8)
    bot = "101:" + secrets.token_hex(24)
    chat = secrets.randbelow(10**9) + 1
    print(project, command("git", "rev-parse", "HEAD"))
    print("Docker Compose", command("docker", "compose", "version", "--short"))
    require(not any(resources(project).values()), "Existing test project")
    with tempfile.TemporaryDirectory() as root:
        tls = Path(root) / "tls"
        tls.mkdir(mode=0o755)
        pin = certificate(tls)
        (tls / "family.json").write_bytes((TELEGRAM / "family.json").read_bytes())
        compose = stack(tls, project, bot, chat)
        try:
            print("Building services")
            compose("build", "core", "agent", "mini-app")
            print("Starting isolated booking")
            compose("up", "-d", "--no-build")
            report = {"case": "family", "chat": chat, "fail_typing": False, "fact": "fixture"}
            telegram.observe(compose, report)
            telegram.verify(compose, report)
            lesson = report["lessons"][0]
            button = report["telegram"][-1]["reply_markup"]["inline_keyboard"][0][0]
            print("Confirmed Trial, final button only, lesson_id", lesson["id"])
            path = "/v1/lessons/" + lesson["id"]
            check_https(tls, path, bot, chat)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    args=[
                        "--no-proxy-server",
                        "--host-resolver-rules=MAP lesson.example.test 127.0.0.1:43941",
                        "--ignore-certificate-errors-spki-list=" + pin,
                        "--use-fake-device-for-media-stream",
                        "--use-fake-ui-for-media-stream",
                    ]
                )
                try:
                    print("Chromium", browser.version)
                    page = browser.new_page(viewport={"width": 390, "height": 844})
                    launch = urlencode(
                        dict(
                            tgWebAppVersion="8.0",
                            tgWebAppPlatform="android",
                            tgWebAppThemeParams="{}",
                            tgWebAppData=login(bot, chat),
                        )
                    )
                    check_page(page, button["web_app"]["url"] + "#" + launch, path, lesson, compose)
                finally:
                    browser.close()
        finally:
            compose("down", "-v", "--timeout", "3")
            for tag in (*build_tags(project), project + "-mini-app:latest"):
                if command("docker", "image", "ls", "-q", tag):
                    command("docker", "image", "rm", tag)
            require(not any(resources(project).values()), "Project resources left behind")
            print("Cleanup verified")
    print("PASS booking to Client Ready")


if __name__ == "__main__":
    try:
        main()
    except (subprocess.SubprocessError, Error, AssertionError) as exc:
        for frame in traceback.extract_tb(exc.__traceback__):
            print(frame.name, frame.lineno)
        if isinstance(exc, subprocess.CalledProcessError):
            print("command", exc.cmd[:2], exc.returncode)
        print(type(exc).__name__)
        raise SystemExit(1) from None
