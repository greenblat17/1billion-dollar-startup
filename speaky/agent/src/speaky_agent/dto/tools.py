import json


def tool_output(code: str, **data: object) -> str:
    success = code in ("SAVED", "CONFIRMED")
    return json.dumps(dict(success=success, code=code, data=data), ensure_ascii=False)
