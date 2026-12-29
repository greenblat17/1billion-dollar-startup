"""Keep actual model text and arguments separate from accepted facts and delivered replies."""


def collect_completion(entry, chunk):
    for choice in chunk.get("choices", []):
        delta = choice.get("delta", {})
        if choice.get("index", 0) == 0 and isinstance(delta.get("content"), str):
            entry["reply"] = entry.get("reply", "") + delta["content"]
        for part in delta.get("tool_calls") or []:
            function = part.get("function") or {}
            key = f"{choice.get('index', 0)}:{part.get('index', 0)}"
            calls = entry.setdefault("tool_calls", {})
            call = calls.setdefault(key, {"name": "", "arguments": ""})
            for field in ("name", "arguments"):
                call[field] += function.get(field) or ""
