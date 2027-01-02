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


def answer(users):
    if users[-1] == "/start":
        return "Hello!"
    if users[-1].startswith("My pet is named "):
        return "I will remember."
    if len(users) >= 2 and users[-2].startswith("My pet is named "):
        return "Your pet is named " + users[-2].removeprefix("My pet is named ")
    return "I don't know."


def tool_call(name, arguments, index):
    print(json.dumps({"tool_call": name}))
    call = {
        "index": 0,
        "type": "function",
        "id": f"call-{index}-{name}",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }
    return {"role": "assistant", "tool_calls": [call]}, "tool_calls"


def completion(data):
    messages = data["messages"]
    names = {tool["function"]["name"] for tool in data.get("tools", [])}
    if names:
        assert data["parallel_tool_calls"] is False
    assert not data.get("response_format")
    users = [m["content"] for m in messages if m["role"] == "user"]
    index = len(users)
    assert users == INPUTS[:index]
    print(json.dumps({"model_input": users}))
    if messages[-1]["role"] == "tool":
        call, result = messages[-2:]
        (command,) = call["tool_calls"]
        assert result["tool_call_id"] == command["id"]
        payload = json.loads(result["content"])
        assert set(payload) == {"success", "code", "data"}
        print(json.dumps({"tool_result": command["function"]["name"], "code": payload["code"]}))
        if command["function"]["name"] == "schedule_trial_lesson":
            assert not names and payload["code"] == "CONFIRMED"
            return {"role": "assistant", "content": payload["data"]["message"]}, "stop"
    if names == {"schedule_trial_lesson"}:
        assert FAMILY and index == len(INPUTS) and messages[-1]["role"] == "tool"
        args = json.loads(messages[0]["content"].splitlines()[-1])
        assert set(args) == {"starts_at", "timezone"}
        return tool_call("schedule_trial_lesson", args, index)
    if names:
        assert names == {"save_goal", "record_profile"}
        if FAMILY:
            facts = FAMILY[index - 1]["facts"]
            return tool_call("save_goal" if "category" in facts else "record_profile", facts, index)
    if FAMILY:
        turn = FAMILY[index - 1]
        assert [m["content"] for m in messages if m["role"] == "assistant" and not m.get("tool_calls")] == [
            part for previous in FAMILY[:index - 1] for part in previous["reply"].split("\n\n")
        ]
        if index == 4:
            assert '"trial": "consented"' in messages[0]["content"]
        draft = turn["reply"]
    else:
        draft = answer(users)
    return {"role": "assistant", "content": draft}, "stop"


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
            sent = {**reply, "text": data["text"], "at": time.monotonic()}
            if "reply_markup" in data:
                sent["reply_markup"] = data["reply_markup"]
            print(json.dumps({"telegram": sent}))
            self.send(json.dumps({"ok": True, "result": reply}))
        elif self.path == "/api/v1/chat/completions":
            output, finish = completion(data)
            chunks = []
            for delta, reason in [(output, None), ({}, finish)]:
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
