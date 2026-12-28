"""HTTPS peers for a single synthetic Telegram chat and streamed LLM requests."""

import json
import os
import ssl
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

CHAT = int(os.environ["CHAT"])
INPUTS = ["/start", "My pet is named " + os.environ["FACT"], "What is my pet's name?"]


def answer(messages):
    users = []
    for message in messages:
        if message["role"] != "user":
            continue
        content = message["content"]
        if isinstance(content, list):
            content = "".join(part["text"] for part in content)
        users.append(content)
    print(json.dumps({"model_input": users}))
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

    def send(self, body, mime="application/json"):
        self.send_response(200)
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
        if index < len(INPUTS) and index <= self.server.sent:
            message = {
                "message_id": 101 + index,
                "chat": {"id": CHAT, "type": "private"},
                "from": {"id": CHAT, "is_bot": False},
                "text": INPUTS[index],
            }
            updates.append({"update_id": index + 1, "message": message})
        else:
            time.sleep(0.2)
        self.send(json.dumps({"ok": True, "result": updates}))

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.endswith("/sendMessage"):
            self.server.sent += 1
            reply = {"message_id": 200 + self.server.sent, "chat": {"id": data["chat_id"]}}
            print(json.dumps({"telegram": {**reply, "text": data["text"]}}))
            self.send(json.dumps({"ok": True, "result": reply}))
        elif self.path == "/api/v1/chat/completions":
            text = answer(data["messages"])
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
