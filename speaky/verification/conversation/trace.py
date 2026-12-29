"""Retain streamed tool arguments separately from the facts accepted by Core."""


def collect_tool_calls(entry, chunk):
    for choice in chunk.get("choices", []):
        for part in choice.get("delta", {}).get("tool_calls") or []:
            function = part.get("function") or {}
            key = f"{choice.get('index', 0)}:{part.get('index', 0)}"
            calls = entry.setdefault("tool_calls", {})
            call = calls.setdefault(key, {"name": "", "arguments": ""})
            for field in ("name", "arguments"):
                call[field] += function.get(field) or ""
