import json
from typing import Literal

import httpx2
import psycopg
import pytest

from .onboarding import GOAL, Dialogue, ProfileAPI, application, facts, send

pytestmark = pytest.mark.usefixtures("text_env", "db")
CORRECTION = "Вообще-то у меня B1"


class InterruptedProfile(ProfileAPI):
    def __init__(self) -> None:
        super().__init__()
        self.profile["self_reported_cefr"] = "A2"
        self.interrupt: Literal["before", "after"] | None = "before"
        self.running = False
        self.expire_on_register: psycopg.Connection | None = None

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if (
            self.fault == "context"
            and request.method == "GET"
            and path.endswith("/profile")
        ):
            return httpx2.Response(503)
        if (
            self.expire_on_register is not None
            and path.endswith("/execution")
            and json.loads(request.content)["action"] == "register"
        ):
            self.expire_on_register.execute(
                "UPDATE agent.text_turns SET expires_at=now() WHERE status='running'"
            )
        if request.method == "PATCH" and self.interrupt == "after":
            self.profile_fault = "unavailable"
        if request.method == "PATCH" and self.interrupt == "before":
            if self.profile_fault == "before" and not self.patches:
                return super().__call__(request)
            body = json.loads(request.content)
            assert body["execution"] == self.grant
            self.patches.append(body)
            self.calls.append("patch")
            self.profile_fault = "unavailable"
            raise httpx2.ReadError("lost before commit")
        if "/profile-operations/" in path and self.running:
            self.running = False
            self.calls.append("running")
            return httpx2.Response(
                202,
                json={
                    "operation_id": self.patches[0]["operation_id"],
                    "student_id": "A",
                    "status": "running",
                },
            )
        return super().__call__(request)


@pytest.fixture
def interrupted() -> tuple[InterruptedProfile, Dialogue]:
    core = InterruptedProfile()
    dialogue = Dialogue(reports={CORRECTION: {"level": "B1"}})
    with application(core, dialogue) as api:
        assert "Не удалось подтвердить" in send(api, "original", CORRECTION)
    assert core.calls == ["register", "patch", "lookup_profile", "release"]
    assert core.profile["self_reported_cefr"] == "A2"
    core.interrupt = None
    core.profile_fault = ""
    return core, dialogue


@pytest.mark.parametrize("incoming", ["/start", GOAL])
def test_retry_missing_profile_after_restart(
    interrupted: tuple[InterruptedProfile, Dialogue],
    db: psycopg.Connection,
    incoming: str,
) -> None:
    core, dialogue = interrupted
    core.running = True
    with application(core, dialogue) as restarted:
        send(restarted, "recovery", incoming)
        assert facts(dialogue)["self_reported_cefr"] == "B1"
        send(restarted, "recovery", incoming)
        send(restarted, "later", "/start")
    assert core.calls[4:] == [
        "running",
        "lookup_profile",
        "register",
        "patch",
        *(["write"] if incoming == GOAL else []),
        "release",
    ]
    first, retry = core.patches
    assert retry["operation_id"] == first["operation_id"]
    assert retry["changes"] == first["changes"] == {"self_reported_cefr": "B1"}
    assert retry["execution"]["execution_epoch"] > first["execution"]["execution_epoch"]
    assert retry["execution"]["execution_id"] != first["execution"]["execution_id"]
    assert core.profile["self_reported_cefr"] == "B1"
    assert db.execute(
        """SELECT profile_operation_id::text, profile_changes, profile_outcome
           FROM agent.text_turns WHERE profile_operation_id IS NOT NULL"""
    ).fetchall() == [(first["operation_id"], first["changes"], "confirmed")]
    assert db.execute(
        "SELECT id::text FROM agent.text_turns WHERE request_id='recovery'"
    ).fetchone() == (retry["execution"]["execution_id"],)


@pytest.mark.parametrize("outcome", ["before", "after"])
def test_unknown_retry_only_looks_up_after_next_restart(
    interrupted: tuple[InterruptedProfile, Dialogue],
    db: psycopg.Connection,
    outcome: Literal["before", "after"],
) -> None:
    core, dialogue = interrupted
    core.interrupt = outcome
    original_requests = len(dialogue.requests)
    with application(core, dialogue) as api:
        send(api, "recovery", "/start", status=503)
    assert core.calls[-4:] == ["register", "patch", "lookup_profile", "release"]
    with application(core, dialogue) as restarted:
        send(restarted, "unresolved", "/start", status=503)
        assert len(dialogue.requests) == original_requests
        assert db.execute(
            """SELECT profile_outcome, profile_retry_started FROM agent.text_turns
               WHERE request_id='original'"""
        ).fetchone() == ("pending", True)
        core.profile_fault = ""
        core.interrupt = None
        send(restarted, "resolved", "/start")
    assert core.calls[-3:] == ["release", "lookup_profile", "lookup_profile"]
    assert len(core.patches) == 2
    assert facts(dialogue)["self_reported_cefr"] == (
        "B1" if outcome == "after" else "A2"
    )
    assert db.execute(
        "SELECT profile_outcome FROM agent.text_turns WHERE request_id='original'"
    ).fetchone() == ("confirmed" if outcome == "after" else "absent",)


def test_same_turn_retry_also_spends_the_budget() -> None:
    core = InterruptedProfile()
    core.profile_fault = "before"
    dialogue = Dialogue(reports={CORRECTION: {"level": "B1"}})
    with application(core, dialogue) as api:
        assert "Не удалось подтвердить" in send(api, "original", CORRECTION)
    assert core.calls[-4:] == ["renew", "patch", "lookup_profile", "release"]
    core.profile_fault = ""
    core.interrupt = None
    with application(core, dialogue) as restarted:
        send(restarted, "next", "/start")
    assert core.calls[-2:] == ["release", "lookup_profile"]
    assert len(core.patches) == 2
    assert core.profile["self_reported_cefr"] == "A2"


@pytest.mark.parametrize("fault", ["register", "expired"])
def test_recovery_requires_current_execution(
    interrupted: tuple[InterruptedProfile, Dialogue], db: psycopg.Connection, fault: str
) -> None:
    core, dialogue = interrupted
    if fault == "expired":
        core.expire_on_register = db
    else:
        core.fault = fault
    with application(core, dialogue) as api:
        send(api, "blocked", "/start", status=500 if fault == "expired" else 503)
    assert core.calls[4:] == ["lookup_profile", "register", "release"]
    assert len(core.patches) == 1
    assert db.execute(
        """SELECT profile_outcome, profile_retry_started FROM agent.text_turns
           WHERE request_id='original'"""
    ).fetchone() == ("pending", False)
    core.fault = ""
    core.expire_on_register = None
    with application(core, dialogue) as restarted:
        send(restarted, "recovery", "/start")
    assert len(core.patches) == 2
    assert facts(dialogue)["self_reported_cefr"] == "B1"


def test_release_after_recovery_when_fresh_profile_is_unavailable(
    interrupted: tuple[InterruptedProfile, Dialogue],
) -> None:
    core, dialogue = interrupted
    core.fault = "context"
    original_requests = len(dialogue.requests)
    with application(core, dialogue) as api:
        send(api, "recovery", "/start", status=503)
        assert core.calls[4:] == ["lookup_profile", "register", "patch", "release"]
        assert len(dialogue.requests) == original_requests
        core.fault = ""
        send(api, "next", "/start")
    assert len(core.patches) == 2
    assert facts(dialogue)["self_reported_cefr"] == "B1"
