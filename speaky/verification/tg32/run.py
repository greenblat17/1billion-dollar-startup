import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VARIANTS = ("principles", "examples", "minimal", "conversation")
GREETING = (
    "Привет! Я Саша, твой AI-репетитор по английскому 😊 Давай немного познакомимся. "
    "Для чего тебе английский? Для работы, эмиграции, путешествий или просто для себя?"
)
PROTOCOL = """
Не используй инструменты. На входе JSON-история сообщений user и assistant.
Ответь следующим сообщением Саши ученику, без метки роли.
"""


def cli_input(history):
    return json.dumps(history, ensure_ascii=False)


def generate(model, system, history, *, observe=None):
    with tempfile.TemporaryDirectory() as work:
        instructions = Path(work).resolve() / "system.txt"
        instructions.write_text(system, encoding="utf-8")
        command = [
            "codex",
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--skip-git-repo-check",
            "--no-read-memories",
            "--no-subagents",
            "--web-search",
            "disabled",
            "--sandbox",
            "read-only",
            "--disable",
            "shell_tool",
            "--disable",
            "unified_exec",
            "--disable",
            "incremental_exec_tools",
            "--disable",
            "apps",
            "--disable",
            "in_app_browser",
            "--enable",
            "skip_host_skill_discovery",
            "-c",
            "project_doc_max_bytes=0",
            "-c",
            "suppress_unstable_features_warning=true",
            "-c",
            f"model_instructions_file={json.dumps(str(instructions))}",
            "--json",
            "--model",
            model,
            "-",
        ]
        stdin = cli_input(history)
        if observe:
            observe("cli", model=model, system=system, stdin=stdin, sent=True)
        start = time.monotonic()
        result = subprocess.run(
            command,
            cwd=work,
            input=stdin,
            capture_output=True,
            encoding="utf-8",
            timeout=180,
        )
        elapsed = round(time.monotonic() - start, 3)
    events = [json.loads(line) for line in result.stdout.splitlines()]
    if result.returncode or not events or events[-1]["type"] != "turn.completed":
        raise RuntimeError(result.stdout or result.stderr)
    items = [e["item"] for e in events if e["type"] == "item.completed"]
    warnings = []
    for item in items:
        if item["type"] in {"agent_message", "reasoning"}:
            continue
        if (
            item["type"] == "error"
            and item.get("severity") == "warning"
            and item["message"].startswith(
                "Falling back from WebSockets to HTTPS transport."
            )
        ):
            warnings.append(item["message"])
        else:
            raise RuntimeError(item)
    (answer,) = [i["text"] for i in items if i["type"] == "agent_message"]
    stats = {"seconds": elapsed, "usage": events[-1].get("usage")}
    if warnings:
        stats["warnings"] = warnings
    return answer, stats


def interactive():
    while True:
        try:
            line = input("Вы > ")
        except EOFError:
            return
        if line:
            yield line


def trial_prompt():
    base = (ROOT / "contrast/trial.txt").read_text(encoding="utf-8")
    return base + (ROOT / "boundaries.txt").read_text(encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model")
    parser.add_argument(
        "--variant", choices=(*VARIANTS, "trial-v2"), default="principles"
    )
    parser.add_argument("--batch", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.model is None:
        args.model = "gpt-6.2-sol" if args.variant == "trial-v2" else "gpt-6-luna"
    prompt = (
        trial_prompt()
        if args.variant == "trial-v2"
        else (ROOT / f"{args.variant}.txt").read_text(encoding="utf-8") + PROTOCOL
    )
    cases = (
        json.loads((ROOT / "cases.json").read_text(encoding="utf-8"))
        if args.batch
        else {"chat": interactive()}
    )
    run = dict(model=args.model, variant=args.variant, system=prompt, dialogues={})
    with args.out.open("x", encoding="utf-8") as output:
        for name, lines in cases.items():
            history = [dict(role="assistant", content=GREETING)]
            metrics = []
            print(name, ">", GREETING, flush=True)
            run["dialogues"][name] = dict(messages=history, metrics=metrics)
            for line in lines:
                history.append(dict(role="user", content=line))
                answer, stats = generate(args.model, prompt, history)
                history.append(dict(role="assistant", content=answer))
                metrics.append(stats)
                output.seek(0)
                json.dump(run, output, ensure_ascii=False, indent=2)
                output.truncate()
                output.flush()
                print(name, ">", answer, flush=True)


if __name__ == "__main__":
    main()
