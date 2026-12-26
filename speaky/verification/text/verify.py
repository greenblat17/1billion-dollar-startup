# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["openapi-core==0.19.5", "requests==2.32.5"]
# ///

import json
from pathlib import Path

from openapi_core import OpenAPI
from openapi_core.contrib.requests import (
    RequestsOpenAPIRequest,
    RequestsOpenAPIResponse,
)
from openapi_core.validation.request.exceptions import (
    InvalidRequestBody,
    SecurityValidationError,
)
from openapi_core.validation.response.exceptions import InvalidData
from requests import Request, Response

HERE = Path(__file__).resolve().parent


def validate(api, case):
    request = RequestsOpenAPIRequest(
        Request(
            case["method"],
            "https://" + case["path"].split("/")[2] + case["path"],
            headers=case["headers"],
            json=case.get("body"),
        ).prepare()
    )
    response = Response()
    response.status_code = case["status"]
    response.headers["Content-Type"] = "application/json"
    response._content = json.dumps(case["response"]).encode()
    invalid = case.get("invalid")
    try:
        api.validate_request(request)
    except (InvalidRequestBody, SecurityValidationError) as error:
        expected = "auth" if isinstance(error, SecurityValidationError) else "request"
        assert invalid == expected, case["name"]
    else:
        assert invalid not in ("auth", "request"), case["name"]
    try:
        api.validate_response(request, RequestsOpenAPIResponse(response))
    except InvalidData:
        assert invalid == "response", case["name"]
    else:
        assert invalid != "response", case["name"]


def check_turns(cases):
    start = cases["start"]["body"]["input"]
    assert start["type"] == "start" and "messages" not in start
    batch = cases["batch"]["body"]
    sources = batch["input"]["messages"]
    assert [m["update_id"] for m in sources] == ["11", "12"]
    assert [m["message_id"] for m in sources] == ["21", "22"]
    result = cases["batch"]["response"]
    assert [m["message_id"] for m in result["messages"]] == ["m1", "m2"]
    assert cases["replay"]["body"] == batch == cases["running"]["body"]
    assert result == cases["replay"]["response"] == cases["turn-lookup"]["response"]
    assert cases["poll"]["response"] == cases["running"]["response"]
    for name in ("reordered", "changed-text"):
        changed = cases[name]
        assert changed["body"]["request_id"] == batch["request_id"]
        assert changed["body"]["input"] != batch["input"]
        assert changed["response"]["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert cases["busy"]["body"]["request_id"] != batch["request_id"]
    assert cases["busy"]["response"]["error"]["retryable"] is True
    for name, status in (
        ("turn-unavailable", 503),
        ("turn-timeout", 504),
        ("turn-rollback", 500),
    ):
        assert cases[name]["status"] == status and cases[name]["body"] == batch


def check_goals(cases):
    empty = cases["empty"]["response"]
    assert empty["current_cefr"] is None and empty["goal"] is None
    assert cases["level-only"]["response"]["goal"] is None
    assert cases["with-goal"]["response"]["current_cefr"] is None
    assert cases["core-down"]["status"] == 503
    assert cases["missing-student"]["status"] == 404
    assert cases["timeout-before-commit"]["status"] == 404
    assert (
        cases["timeout-before-commit"]["path"] == cases["timeout-after-commit"]["path"]
    )
    assert cases["goal-running"]["path"] == cases["timeout-after-commit"]["path"]
    assert cases["goal-running"]["status"] == 202
    assert cases["timeout-after-commit"]["response"] == cases["write"]["response"]

    committed = {}
    current = None
    for name in ("write", "refine", "repeat-first", "goal-conflict"):
        item = cases[name]
        payload = item["body"].copy()
        payload.pop("execution")
        key = payload.pop("operation_id")
        if key in committed:
            original, result = committed[key]
            if original == payload:
                assert item["response"] == result
            else:
                assert item["response"]["error"]["code"] == "IDEMPOTENCY_CONFLICT"
            continue
        result = item["response"]
        assert result["operation_id"] == key
        current = result["goal"]
        assert current == {"goal_id": "g1", **payload}
        committed[key] = (payload, result)
    assert len(committed) == 2
    assert cases["with-goal"]["response"]["goal"] != current
    assert cases["latest"]["response"]["goal"] == current


def check_receipts(cases):
    turn = cases["batch"]["response"]
    messages = [m["message_id"] for m in turn["messages"]]
    accepted = cases["accepted"]["body"]
    assert accepted["outcome"] == "accepted" and accepted["external_message_id"]
    assert accepted == cases["repeat-ack"]["body"]
    assert cases["accepted"]["response"] == cases["repeat-ack"]["response"]
    for name in ("failed", "unknown-before", "unknown-after"):
        other = cases[name]["body"]
        assert [accepted["message_id"], other["message_id"]] == messages
        assert accepted["delivery_id"] != other["delivery_id"]
        assert other["external_message_id"] is None
        assert other["outcome"] == ("failed" if name == "failed" else "unknown")
    assert cases["unknown-before"]["body"] == cases["unknown-after"]["body"]
    late = cases["late-ack"]["body"]
    assert late["outcome"] == "accepted"
    conflict = cases["receipt-conflict"]
    assert conflict["status"] == 409
    assert conflict["body"] == dict(accepted, external_message_id="different")
    other = cases["unknown-after"]["body"]
    for field in (
        "delivery_id",
        "message_id",
        "workflow_instance_id",
        "final_message_id",
    ):
        assert late[field] == other[field]
    assert late["workflow_instance_id"] == turn["workflow_instance_id"] != "w2"
    assert late["message_id"] == turn["final_message_id"]
    for name in ("wrong-workflow", "wrong-message"):
        assert cases[name]["status"] == 403
        assert cases[name]["body"]["delivery_id"] == late["delivery_id"]


def check_delivery_traces(cases):
    turn = cases["batch"]["response"]
    traces = json.loads((HERE / "delivery.json").read_text())
    assert {t["receipt"] for t in traces} == {
        "failed",
        "unknown-before",
        "unknown-after",
        "late-ack",
    }
    for trace in traces:
        receipt = cases[trace["receipt"]]["body"]
        sent = []
        completed = []
        accepted_by_provider = False
        active = turn["workflow_instance_id"]
        state = "pending"
        for event in trace["events"]:
            match event:
                case "send":
                    assert state == "pending"
                    sent.append(turn["messages"][1])
                    state = "sending"
                case "telegram-accepted":
                    assert state == "sending"
                    accepted_by_provider = True
                case "restart" | "timeout":
                    if state == "sending":
                        state = "unknown"
                case "refused":
                    assert not accepted_by_provider and state == "sending"
                    state = "failed"
                case "new-workflow":
                    active = "w2"
                case "late-confirmation":
                    assert state == "unknown" and accepted_by_provider
                    state = "accepted"
                case "repeat-receipt":
                    pass
                case _:
                    raise ValueError(event)
            if state == "accepted" and receipt["workflow_instance_id"] not in completed:
                completed.append(receipt["workflow_instance_id"])
        assert len(sent) == trace["sends"] == 1
        assert sent[0]["message_id"] == receipt["message_id"]
        assert accepted_by_provider == (
            trace["receipt"] in ("unknown-after", "late-ack")
        )
        assert state == receipt["outcome"]
        assert completed == trace["completed"]
        if active == "w2":
            assert active not in completed


def main():
    if not __debug__:
        raise SystemExit("Assertions required")
    specs = {
        service: OpenAPI.from_file_path(
            HERE.parents[1] / service / "openapi/text-v1.yaml"
        )
        for service in ("agent", "core")
    }
    examples = json.loads((HERE / "cases.json").read_text())
    cases = {case["name"]: case for case in examples}
    assert len(cases) == len(examples)
    for name, case in cases.items():
        service = case["path"].split("/")[2]
        print("Python", name, flush=True)
        validate(specs[service], case)
        student = case["headers"]["X-Student-ID"]
        for side in ("body", "response"):
            owner = case.get(side, {}).get("student_id", student)
            assert (owner != student) == (side == "body" and name == "foreign-student")
        if "error" in case["response"]:
            assert (
                case["response"]["correlation_id"]
                == case["headers"]["X-Correlation-ID"]
            )
        elif case["path"].endswith("/delivery-acks"):
            for field in ("delivery_id", "message_id"):
                assert case["body"][field] == case["response"][field]
            for field in ("student_id", "turn_id", "request_id"):
                assert case["body"][field] == cases["batch"]["response"][field]
        elif case["method"] == "GET" and not case["path"].endswith("/context"):
            key = "request_id" if service == "agent" else "operation_id"
            assert case["path"].endswith("/" + case["response"][key])
        elif case["method"] == "POST":
            assert case["body"]["request_id"] == case["response"]["request_id"]
    assert cases["foreign-context"]["status"] == 403
    assert cases["missing-input"]["invalid"] == "request"
    assert cases["untrusted"]["invalid"] == cases["no-auth-core"]["invalid"] == "auth"
    assert (
        cases["foreign-context"]["path"].split("/")[-2]
        != cases["foreign-context"]["headers"]["X-Student-ID"]
    )
    assert cases["foreign-student"]["status"] == cases["stale-owner"]["status"] == 403
    check_turns(cases)
    check_goals(cases)
    check_receipts(cases)
    check_delivery_traces(cases)
    print(
        f"PASS Python: {len(cases)} exchanges, turn replay, goal ordering and receipts"
    )


if __name__ == "__main__":
    main()
