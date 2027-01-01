"""HTTPS peers for a single synthetic Telegram chat and streamed LLM requests."""

import json
import os
import ssl
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

CHAT = int(os.environ["CHAT"])
INPUTS = ["/start", "My pet is named " + os.environ["FACT"], "What is my pet's name?"]


FAMILY = json.loads(Path("/tls/family.json").read_text()) if os.environ["CASE"] == "family" else []
if FAMILY:
    INPUTS = [turn["user"] for turn in FAMILY]


def sent_before(index):
    if not FAMILY:
        return index
    return sum(len(turn["reply"].split("\n\n")) for turn in FAMILY[:index])


def answer(messages, extraction):
    users = []
    for message in messages:
        if message["role"] != "user":
            continue
        content = message["content"]
        if isinstance(content, list):
            content = "".join(part["text"] for part in content)
        users.append(content)
    prompt = messages[0]["content"]
    if prompt.startswith("Проверь текст ответа"):
        draft = users.pop()
        assert extraction and not users
        if not FAMILY:
            return json.dumps(dict(safe=True, topic="none", quote=None))
        (turn,) = [item for item in FAMILY if item.get("reply") == draft]
        return json.dumps(dict(safe=True, topic=turn["topic"], quote=turn.get("quote", draft)))
    if prompt.startswith("Проверь извлечение"):
        assert extraction and users == INPUTS[: len(users)]
        facts = FAMILY[len(users) - 1]["facts"] if FAMILY else {}
        return json.dumps(
            dict(
                act="ordinary",
                trial_intent=facts.get("trial_intent"),
                trial_quote=facts.get("trial_quote"),
                time="choice" if "schedule" in facts else "none",
                level=facts.get("level"),
                level_quote=facts.get("level_quote"),
                rejected=[],
            )
        )
    print(json.dumps({"extraction_input" if extraction else "model_input": users}))
    if FAMILY:
        turn = FAMILY[len(users) - 1]
        assert users == INPUTS[: len(users)]
        if len(users) == 4:
            assert [m["content"] for m in messages if m["role"] == "assistant"] == [
                part for previous in FAMILY[:3] for part in previous["reply"].split("\n\n")
            ]
            if not extraction:
                assert '"trial": "consented"' in messages[0]["content"]
        return json.dumps(turn["facts"]) if extraction else turn["reply"]
    if extraction:
        return "{}"
    if users[-1] == "/start":
        return "Hello!"
    if users[-1].startswith("My pet is named "):
        return "I will remember."
    if len(users) >= 2 and users[-2].startswith("My pet is named "):
        return "Your pet is named " + users[-2].removeprefix("My pet is named ")
    return "I don't know."


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, body, mime="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        url = urlsplit(self.path)
        if not url.path.endswith("/getUpdates"):
            return self.send_error(404)
        if os.environ["CASE"] == "disconnect":
            print(json.dumps({"injected": "disconnect"}))
            self.close_connection = True
            return
        if os.environ["CASE"] == "unreadable":
            print(json.dumps({"injected": "unreadable"}))
            return self.send("invalid JSON")
        offset = int(parse_qs(url.query)["offset"][0])
        if offset:
            self.server.acknowledged = offset - 1
        index = self.server.acknowledged
        updates = []
        if index < len(INPUTS) and sent_before(index) <= self.server.sent:
            message = {
                "message_id": 101 + index,
                "chat": {"id": CHAT, "type": "private"},
                "from": {"id": CHAT, "is_bot": False},
                "text": INPUTS[index],
            }
            updates.append({"update_id": index + 1, "message": message})
            if FAMILY and index == len(INPUTS) - 1:
                other = {
                    "message_id": 1,
                    "chat": {"id": CHAT + 1, "type": "private"},
                    "from": {"id": CHAT + 1, "is_bot": False},
                    "text": "/start",
                }
                updates.append({"update_id": index + 2, "message": other})
        else:
            time.sleep(0.2)
        self.send(json.dumps({"ok": True, "result": updates}))

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.endswith("/sendChatAction"):
            status = 503 if os.environ["FAIL_TYPING"] == "1" else 200
            action = {**data, "after": self.server.sent, "at": time.monotonic(), "status": status}
            print(json.dumps({"chat_action": action}))
            self.send(json.dumps({"ok": status == 200, "result": status == 200}), status=status)
        elif self.path.endswith("/sendMessage"):
            self.server.sent += 1
            reply = {"message_id": 200 + self.server.sent, "chat": {"id": data["chat_id"]}}
            print(json.dumps({"telegram": {**reply, "text": data["text"], "at": time.monotonic()}}))
            self.send(json.dumps({"ok": True, "result": reply}))
        elif self.path == "/api/v1/chat/completions":
            assert not data.get("tools") and not data.get("tool_choice")
            text = answer(data["messages"], data.get("response_format") == {"type": "json_object"})
            chunks = []
            for delta, reason in [({"role": "assistant", "content": text}, None), ({}, "stop")]:
                chunk = {
                    "id": "chatcmpl-test",
                    "object": "chat.completion.chunk",
                    "model": "synthetic",
                    "created": 1,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
                }
                chunks.append("data: " + json.dumps(chunk) + "\n\n")
            self.send("".join(chunks) + "data: [DONE]\n\n", "text/event-stream")
        else:
            self.send_error(404)


if __name__ == "__main__":
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain("/tls/cert.pem", "/tls/key.pem")
    with HTTPServer(("", 443), Handler) as server:
        server.acknowledged = server.sent = 0
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        server.serve_forever()
