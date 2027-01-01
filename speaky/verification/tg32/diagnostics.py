"""Append-only diagnostics for synthetic integration runs only."""

import json
import sys
from contextlib import contextmanager
from difflib import unified_diff
from html import escape


def pretty(value):
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


@contextmanager
def recording(out):
    directory = out.resolve().with_name(out.name + ".trace")
    directory.mkdir(mode=0o700)
    (directory / ".gitignore").write_text("*\n")
    report = directory / "report.html"
    print(f"[TG-32] {report}", file=sys.stderr, flush=True)
    with (
        (directory / "events.jsonl").open("x", encoding="utf-8") as events,
        report.open("x", encoding="utf-8") as stream,
    ):
        trace = Trace(events, stream)
        try:
            yield trace
        except BaseException as error:
            trace.emit("run.error", error=type(error).__name__)
            raise
        trace.emit("run.done")


class Trace:
    def __init__(self, events, report):
        self.events = events
        self.report = report
        print(
            """<!doctype html><meta charset=utf-8><title>TG-32</title>
<style>body{font:16px/1.5 system-ui;max-width:980px;margin:2em auto;padding:0 1em}
summary{cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f2f5f8;padding:1em}
h2{border-top:2px solid;padding-top:1em}h3{color:#145487}</style>
<h1>TG-32 · сценарий / ход / вызов</h1>
<p>0 — до первого запроса SDK. Квитанции синтетические. Нажмите на строку для подробностей.</p>""",
            file=report,
            flush=True,
        )
        self.case = "-"
        self.turn = self.call = self.http = 0
        self.previous = None

    def begin(self, case, turn, text, student):
        self.case, self.turn, self.call = case, turn, 0
        if turn == 1:
            self.previous = None
        self.emit("student", text=text, student=student)

    def sdk(self, data, source):
        self.call += 1
        self.emit("sdk", source=source, request=data)
        if self.call > 1:
            # Earlier turns can reuse call IDs. Only the trailing tool message
            # belongs to this continuation.
            last = data["messages"][-1]
            if last["role"] == "tool":
                self.emit("tool.result", **last)

    async def request(self, request):
        self.http += 1
        request.extensions["trace_id"] = self.http
        self.emit(
            "core.request",
            id=self.http,
            method=request.method,
            path=request.url.path,
            body=body(await request.aread()),
        )

    async def response(self, response):
        self.emit(
            "core.response",
            id=response.request.extensions["trace_id"],
            status=response.status_code,
            body=body(await response.aread()),
        )

    def emit(self, event, **fields):
        record = dict(
            case=self.case, turn=self.turn, call=self.call, event=event, **fields
        )
        print(
            json.dumps(record, ensure_ascii=False, default=str),
            file=self.events,
            flush=True,
        )
        label = f"[{self.case}/{self.turn}/{self.call}] {event}"
        if event == "sdk":
            label += " " + fields["source"]
        elif event.endswith(".error"):
            label += " " + fields["error"]
        elif event == "core.response":
            label += f" #{fields['id']} HTTP {fields['status']}"
        elif event == "core.request":
            label += (
                f" #{fields['id']} {fields['method']} {fields['path'].split('/')[-1]}"
            )
        if not event.startswith("core.") or fields.get("status", 0) >= 400:
            print(label, file=sys.stderr, flush=True)
        self.show(event, label, fields)
        self.report.flush()

    def details(self, title, text):
        print(
            f"<details><summary>{escape(title)}</summary><pre>{escape(text)}</pre></details>",
            file=self.report,
        )

    def show(self, event, label, fields):
        if event == "sdk":
            data = fields["request"]
            system, *history = data["messages"]
            prompt = system["content"]
            names = [tool["function"]["name"] for tool in data.get("tools", [])]
            before, old = self.previous or ([], "")
            print(
                f"<h3>{escape(label)} · {escape(str(before))} → {escape(str(names))}</h3>",
                file=self.report,
            )
            if self.previous and old != prompt:
                diff = unified_diff(
                    old.splitlines(True),
                    prompt.splitlines(True),
                    "system предыдущий",
                    "system текущий",
                    lineterm="",
                )
                self.details(
                    "system изменён · показать diff",
                    "\n".join(line.rstrip("\n") for line in diff),
                )
            self.previous = names, prompt
            self.details("system" if old != prompt else "system без изменений", prompt)
            self.details("История SDK", pretty(history))
            self.details(
                "Инструменты и параметры",
                pretty({k: v for k, v in data.items() if k != "messages"}),
            )
        elif event == "cli":
            mode = "CLI" if fields["sent"] else "Реконструкция, CLI не вызван"
            self.details(
                f"{mode} · {fields['model']}",
                fields["system"] + "\n\nstdin:\n" + fields["stdin"],
            )
        elif event == "student":
            print(
                f"<h2>{escape(label)} · {escape(fields['text'])}</h2>", file=self.report
            )
        elif event == "turn.done":
            self.details(
                f"{label} · {fields['trial_outcome']} · {fields['reply']}",
                pretty(fields),
            )
        elif event == "delivery":
            self.details(f"{label} · ACK matched={fields['matched']}", pretty(fields))
        elif event.startswith("core."):
            self.details(label, pretty(fields))
        else:
            print(f"<b>{escape(label)}</b>", file=self.report)
            if fields:
                print(f"<pre>{escape(pretty(fields))}</pre>", file=self.report)


def body(raw):
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (UnicodeError, ValueError):
        return {"non_json_bytes": len(raw)}
