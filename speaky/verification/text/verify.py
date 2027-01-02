# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["openapi-core==0.19.5", "requests==2.32.5"]
# ///

from datetime import datetime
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


def validate(specs, case):
    path = case["path"]
    service = "core" if path.startswith("/v1/lessons/") else path.split("/")[2]
    api = specs[service]
    request = RequestsOpenAPIRequest(
        Request(
            case["method"],
            "https://" + service + path,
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
    assert cases["batch"]["status"] == cases["replay"]["status"] == 200
    assert cases["replay"]["body"] == batch == cases["running"]["body"]
    assert result == cases["replay"]["response"] == cases["turn-lookup"]["response"]
    assert cases["poll"]["response"] == cases["running"]["response"]
    for name in ("running", "poll"):
        assert cases[name]["status"] == 202
        assert cases[name]["response"] == {
            "request_id": batch["request_id"],
            "student_id": batch["student_id"],
            "status": "running",
        }
    for name in ("reordered", "changed-text", "busy"):
        item = cases[name]
        assert item["path"] == cases["batch"]["path"] and item["status"] == 409
        request = item["body"]
        assert request["student_id"] == batch["student_id"]
        error = item["response"]["error"]
        if name == "busy":
            assert request["request_id"] != batch["request_id"]
            assert error["code"] == "TURN_IN_PROGRESS" and error["retryable"] is True
        else:
            assert request["request_id"] == batch["request_id"]
            assert (
                error["code"] == "IDEMPOTENCY_CONFLICT" and error["retryable"] is False
            )
            changed = request["input"]["messages"]
            if name == "reordered":
                assert changed == sources[::-1]
            else:
                assert changed == [
                    sources[0],
                    dict(sources[1], text=sources[1]["text"] + " "),
                ]
    for name, status in (
        ("turn-unavailable", 503),
        ("turn-timeout", 504),
        ("turn-rollback", 500),
    ):
        assert cases[name]["status"] == status and cases[name]["body"] == batch


def check_goals(cases):
    student = cases["batch"]["body"]["student_id"]
    student_path = f"/internal/core/v1/students/{student}"
    for name in ("empty", "level-only", "with-goal", "latest", "core-down"):
        item = cases[name]
        assert item["path"] == student_path + "/context"
        assert item["status"] == (503 if name == "core-down" else 200)
    empty = cases["empty"]["response"]
    assert empty["current_cefr"] is None and empty["goal"] is None
    level = cases["level-only"]["response"]
    assert level["current_cefr"] == "B1" and level["goal"] is None
    assert cases["missing-student"]["status"] == 404

    for action in ("register", "renew", "release"):
        command = cases["execution-" + action]
        assert command["method"] == "PUT" and command["path"] == student_path + "/execution"
        assert command["body"]["action"] == action and command["status"] == 200
        assert command["response"]["operation_id"] == command["body"]["operation_id"]

    first = cases["write"]
    second = cases["refine"]
    replay = cases["repeat-first"]
    conflict = cases["goal-conflict"]
    for item in (first, second, replay, conflict):
        assert item["path"] == student_path + "/goal" and item["method"] == "PUT"
        assert item["headers"]["X-Student-ID"] == student

    for item in (first, second):
        assert item["status"] == 200
        body, result = item["body"], item["response"]
        assert result["operation_id"] == body["operation_id"]
        assert result["student_id"] == student
        for field in ("category_id", "original_text"):
            assert result["goal"][field] == body[field]
    initial = first["response"]["goal"]
    current = second["response"]["goal"]
    assert first["body"]["operation_id"] != second["body"]["operation_id"]
    assert initial["goal_id"] == current["goal_id"] and initial != current
    assert cases["with-goal"]["response"]["goal"] == initial
    assert cases["with-goal"]["response"]["current_cefr"] is None
    assert cases["latest"]["response"]["goal"] == current

    def business(item):
        return {key: value for key, value in item["body"].items() if key != "execution"}

    assert replay["status"] == 200 and business(replay) == business(first)
    assert replay["response"] == first["response"]
    assert conflict["body"]["operation_id"] == first["body"]["operation_id"]
    assert business(conflict) != business(first)
    assert conflict["status"] == 409
    assert conflict["response"]["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert conflict["response"]["error"]["retryable"] is False

    foreign = cases["foreign-replay"]
    assert foreign["body"] == replay["body"] and foreign["headers"] == replay["headers"]
    assert foreign["status"] == 403
    for name, status in (
        ("timeout-before-commit", 404),
        ("timeout-after-commit", 200),
        ("goal-running", 202),
    ):
        lookup = cases[name]
        assert (
            lookup["path"]
            == "/internal/core/v1/operations/" + first["body"]["operation_id"]
        )
        assert lookup["headers"]["X-Student-ID"] == student
        assert lookup["status"] == status
    assert cases["timeout-after-commit"]["response"] == first["response"]


def check_profiles(cases):
    initial = cases["profile-a2"]["response"]
    correction = cases["profile-correction"]
    assert correction["body"]["changes"] == {"self_reported_cefr": "B1"}
    updated = dict(initial["profile"], self_reported_cefr="B1")
    assert correction["response"]["profile"] == updated
    assert cases["profile-b1"]["response"]["profile"] == updated
    assert cases["profile-recover"]["response"] == initial
    assert cases["profile-retract"]["body"]["changes"] == {"self_reported_cefr": None}
    beginner = cases["profile-from-scratch"]["response"]
    assert beginner["profile"]["self_reported_cefr"] == "from_scratch"
    advanced = cases["profile-c2"]["response"]
    assert advanced["profile"]["self_reported_cefr"] == "C2"
    assert advanced["context"]["current_cefr"] == "B2"
    for name in ("profile-unknown", "profile-declined", "profile-b1"):
        snapshot = cases[name]["response"]
        assert snapshot["context"]["current_cefr"] is None
        assert snapshot["context"]["goal"]["category_id"] == "work"
        if name != "profile-b1":
            assert snapshot["profile"]["self_reported_cefr"] is None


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
    assert turn["final_message_id"] == messages[1]
    assert turn["workflow_instance_id"] and turn["workflow_instance_id"] != "w2"
    for name in (
        "accepted",
        "repeat-ack",
        "failed",
        "unknown-before",
        "unknown-after",
        "late-ack",
    ):
        receipt = cases[name]["body"]
        assert cases[name]["status"] == 200
        final = name not in ("accepted", "repeat-ack")
        assert receipt["message_id"] == messages[1 if final else 0]
        assert receipt["delivery_id"] == (late if final else accepted)["delivery_id"]
        for field in ("workflow_instance_id", "final_message_id"):
            assert receipt[field] == (turn[field] if final else None)
    for name, field, value in (
        ("wrong-workflow", "workflow_instance_id", "w2"),
        ("wrong-message", "message_id", messages[0]),
        ("wrong-final", "final_message_id", messages[0]),
    ):
        rejected = cases[name]
        assert rejected["status"] == 403
        assert value != late[field]
        assert rejected["body"] == {**late, field: value}


def check_delivery_traces(cases):
    turn = cases["batch"]["response"]
    frozen = turn["messages"][1]
    traces = json.loads((HERE / "delivery.json").read_text())
    covered = set()
    for trace in traces:
        name = trace["receipt"]
        receipt = cases[name]["body"]
        sent = []
        completed = []
        active = turn["workflow_instance_id"]
        state = "pending"
        accepted_by_provider = False
        for event in trace["events"]:
            match event:
                case "reserve":
                    assert state == "pending"
                    state = "reserved"
                case "send":
                    assert state == "reserved"
                    sent.append(frozen.copy())
                    state = "sending"
                case "telegram-accepted":
                    assert state == "sending"
                    accepted_by_provider = True
                case "restart":
                    if state in ("reserved", "sending"):
                        state = "unknown"
                case "timeout":
                    assert state == "sending"
                    state = "unknown"
                case "refused":
                    assert not accepted_by_provider and state == "sending"
                    state = "failed"
                case "new-workflow":
                    assert state == "unknown"
                    active = "w2"
                case "late-confirmation":
                    assert state == "unknown" and accepted_by_provider
                    assert active != receipt["workflow_instance_id"]
                    state = "accepted"
                case "repeat-receipt":
                    assert state == receipt["outcome"]
                case _:
                    raise ValueError(event)
            if state == "accepted" and receipt["workflow_instance_id"] not in completed:
                completed.append(receipt["workflow_instance_id"])
        assert sent == trace["sent"]
        if name == "unknown-before" and sent:
            assert "timeout" in trace["events"]
        assert len(sent) <= 1 and all(message == frozen for message in sent)
        assert frozen["message_id"] == receipt["message_id"]
        assert accepted_by_provider == (name in ("unknown-after", "late-ack"))
        assert state == receipt["outcome"]
        assert completed == trace["completed"]
        if name == "late-ack":
            assert (
                completed == [turn["workflow_instance_id"]] and active not in completed
            )
        else:
            assert "restart" in trace["events"]
        if name != "failed":
            assert trace["events"][-1] == "repeat-receipt"
        covered.add((name, len(sent)))
    assert any(trace["events"][:2] == ["restart", "reserve"] for trace in traces)
    assert covered == {
        ("unknown-before", 0),
        ("unknown-before", 1),
        ("unknown-after", 1),
        ("failed", 1),
        ("late-ack", 1),
    }


def load_specs(channel):
    return {
        service: OpenAPI.from_file_path(
            HERE.parents[1] / directory / f"openapi/{channel}-v1.yaml"
        )
        for service, directory in (("agent", "agent"), ("core", "core/api"))
    }


def main():
    if not __debug__:
        raise SystemExit("Assertions required")
    specs = load_specs("text")
    examples = json.loads((HERE / "cases.json").read_text())
    cases = {case["name"]: case for case in examples}
    assert len(cases) == len(examples)
    for name, case in cases.items():
        service = case["path"].split("/")[2]
        print("Python", name, flush=True)
        validate(specs, case)
        student = case["headers"]["X-Student-ID"]
        if case["path"].startswith("/internal/core/v1/students/"):
            path_student = case["path"].split("/")[-2]
            assert (path_student != student) == (
                name in ("foreign-context", "foreign-replay")
            )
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
        elif case["method"] == "GET" and case["path"].endswith("/profile"):
            assert case["response"]["context"]["student_id"] == student
        elif case["method"] == "GET" and case["path"].endswith("/trial"):
            assert case["response"]["lesson"] == cases["schedule-trial"]["response"]["lesson"]
        elif case["method"] == "PATCH":
            assert case["response"]["operation_id"] == case["body"]["operation_id"]
            for field, value in case["body"]["changes"].items():
                assert case["response"]["profile"][field] == value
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
    check_profiles(cases)
    trial = cases["schedule-trial"]
    saved = trial["response"]
    assert saved == cases["recover-trial"]["response"]
    assert trial["body"]["operation_id"] == saved["operation_id"]
    for field in ("timezone", "duration_minutes"):
        assert trial["body"][field] == saved["lesson"][field]
    assert datetime.fromisoformat(trial["body"]["starts_at"]) == datetime.fromisoformat(
        saved["lesson"]["starts_at"]
    )
    check_receipts(cases)
    check_delivery_traces(cases)
    print(
        f"PASS Python: {len(cases)} exchanges, turn replay, goal ordering and receipts"
    )

    voice = load_specs("voice")
    exchanges = json.loads((HERE.parent / "voice/cases.json").read_text())
    assert exchanges
    for case in exchanges:
        print("Python voice", case["name"], flush=True)
        validate(voice, case)
    print(f"PASS Python: {len(exchanges)} voice exchanges")


if __name__ == "__main__":
    main()
