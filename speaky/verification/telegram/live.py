"""Start the regular Telegram services with a dedicated test bot and OpenRouter."""

import argparse
import getpass
import json
import secrets
import ssl
import subprocess
import sys
import tempfile
import warnings
from http.client import HTTPSConnection, HTTPException
from pathlib import Path

from stack import cleanup, compose_for


class PreflightError(ValueError):
    """A diagnostic safe to print without credentials."""


def telegram(token: str, method: str) -> dict:
    connection = HTTPSConnection("api.telegram.org", timeout=10)
    try:
        connection.request("GET", f"/bot{token}/{method}")
        response = connection.getresponse()
        if response.status != 200:
            raise PreflightError(f"{method} returned HTTP {response.status}")
        body = json.load(response)
        if (
            not isinstance(body, dict)
            or body.get("ok") is not True
            or not isinstance(body.get("result"), dict)
        ):
            raise PreflightError(f"Unexpected {method} response")
        return body["result"]
    finally:
        connection.close()


def check_bot(token: str, bot_id: int) -> None:
    prefix, _, secret = token.partition(":")
    if (
        prefix != str(bot_id)
        or not secret
        or not all(c.isascii() and (c.isalnum() or c in "_-") for c in secret)
    ):
        raise PreflightError("Check the dedicated bot ID and token")
    if telegram(token, "getMe").get("id") != bot_id:
        raise PreflightError("Unexpected bot ID")
    info = telegram(token, "getWebhookInfo")
    if info.get("url") != "" or info.get("pending_update_count") != 0:
        raise PreflightError("Use a dedicated bot without a webhook or queued updates")


def serve(
    project: str, tls: Path, args: argparse.Namespace, bot: str, key: str
) -> None:
    compose = compose_for(
        project,
        tls,
        "live.yaml",
        {
            "TG11_CHAT": str(args.chat_id),
            "TG11_BOT": bot,
            "TG11_MODEL_KEY": key,
            "TEST_AGENT_MODEL": args.model,
        },
    )
    # HTTPX uses SSL_CERT_FILE instead of its default roots. Trust both Core and OpenRouter.
    with (tls / "ca.pem").open("w") as bundle:
        bundle.write((tls / "cert.pem").read_text())
        for cert in ssl.create_default_context().get_ca_certs(binary_form=True):
            bundle.write(ssl.DER_cert_to_PEM_cert(cert))
    try:
        compose("build", "core", "agent")
        check_bot(bot, args.bot_id)
        compose("up", "-d", "--no-build")
        print(
            "Send /start in the selected private chat. Press Enter here to stop.",
            flush=True,
        )
        input()
        compose("stop", "poll", "worker")
        summary = compose(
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
            """SELECT coalesce(outcome,'pending'), coalesce(receipt_status,'pending'), count(*)
               FROM core.telegram_deliveries GROUP BY 1,2 ORDER BY 1,2""",
        )
        print("Telegram | Agent ACK | count")
        print(summary or "No deliveries")
    finally:
        cleanup(compose, project)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bot-id", required=True, type=int, help="Dedicated test bot ID"
    )
    parser.add_argument(
        "--chat-id", required=True, type=int, help="Only allowed private chat"
    )
    parser.add_argument("--model", required=True, help="OpenRouter model ID")
    args = parser.parse_args()
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        parser.error("Use an interactive terminal for secret input")
    if not (
        0 < args.bot_id < 2**63 and 0 < args.chat_id < 2**63 and args.model.strip()
    ):
        parser.error("Expected positive IDs and a model")
    warnings.simplefilter("error", getpass.GetPassWarning)
    bot = getpass.getpass("Dedicated test bot token: ").strip()
    key = getpass.getpass("OpenRouter API key: ").strip()
    if not key or key == bot:
        raise PreflightError("Provide separate credentials")
    project = "speaky-telegram-" + secrets.token_hex(8)
    print(project, flush=True)
    with tempfile.TemporaryDirectory() as root:
        tls = Path(root) / "tls"
        tls.mkdir(mode=0o755)
        serve(project, tls, args, bot, key)


if __name__ == "__main__":
    try:
        main()
    except PreflightError as exc:
        raise SystemExit(str(exc)) from None
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except (
        OSError,
        EOFError,
        HTTPException,
        ValueError,
        subprocess.SubprocessError,
        getpass.GetPassWarning,
    ) as exc:
        # Docker diagnostics and HTTP exceptions can include credentials.
        raise SystemExit(f"Test bot stopped ({type(exc).__name__})") from None
