from datetime import UTC, datetime

import psycopg
import pytest

from .helpers import ACK, URL, accepted
from .onboarding import GOAL, application, send
from .scheduling import (
    CHOICE,
    COMBINED,
    EVENING,
    NEW_TIME,
    REQUEST,
    Scheduling,
    TrialAPI,
)

pytestmark = pytest.mark.usefixtures("text_env", "db")


@pytest.mark.parametrize("loss", ["", "before"])
def test_only_the_original_final_ack_completes_onboarding(
    db: psycopg.Connection, loss: str
) -> None:
    core, dialogue = TrialAPI(loss), Scheduling()
    with application(core, dialogue) as api:
        send(api, "1", REQUEST)
        assert all(
            t["function"]["name"] != "schedule_trial_lesson"
            for req in dialogue.requests
            for t in req.get("tools", [])
        )
        send(api, "2", GOAL)
        assert not dialogue.requests[-1].get("tools")
        assert '"trial": "consented"' in dialogue.requests[-1]["messages"][0]["content"]
        assert send(api, "3", CHOICE) == "Семь — это утро или вечер?"
        assert "часовом поясе" in send(api, "zone", "вечером")
        assert not core.commands
        text = send(api, "4", EVENING, acknowledge=False)
        assert "03.01.2030 в 19:00 (Europe/Moscow)" in text
        assert send(api, "4", EVENING, acknowledge=False) == text
        final = api.get(URL + "/4").json()
        workflow = final["workflow_instance_id"]
        assert (workflow,) == db.execute(
            "SELECT onboarding_id::text FROM agent.conversations"
        ).fetchone()
        assert final["final_message_id"] == final["messages"][0]["message_id"]
        ack = accepted(final)
        assert (
            api.post(
                ACK, json=ack | {"outcome": "unknown", "external_message_id": None}
            ).status_code
            == 200
        )
    count = len(dialogue.requests)
    with application(core, dialogue) as api:
        assert send(api, "5", "/start") != text
        assert not api.get(URL + "/5").json()["final_message_id"]
        assert not db.execute(
            "SELECT 1 FROM agent.messages WHERE workflow_completed_at IS NOT NULL"
        ).fetchall()
        assert api.post(ACK, json=ack).status_code == 200
        assert db.execute(
            "SELECT workflow_instance_id FROM agent.messages WHERE workflow_completed_at IS NOT NULL"
        ).fetchall() == [(workflow,)]
        assert "19:00" in send(api, "6", NEW_TIME)
    assert len(dialogue.requests) == count
    assert len(core.commands) == (2 if loss else 1)
    assert core.commands[0] == core.commands[-1]
    assert core.commands[0]["starts_at"] == "2030-01-03T16:00:00Z"


@pytest.fixture
def lost_booking() -> tuple[TrialAPI, Scheduling]:
    core, dialogue = TrialAPI("before_unavailable"), Scheduling()
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        send(api, "2", REQUEST)
        send(api, "3", CHOICE)
        assert "проверить" in send(api, "4", EVENING)
        assert not api.get(URL + "/4").json()["final_message_id"]
    assert not core.saved
    assert core.lookups == [core.commands[0]["operation_id"]]
    core.loss = ""
    return core, dialogue


@pytest.mark.parametrize(
    ("text", "intent", "decision"),
    [("нет, позже", "decline", "declined"), ("остановись", "stop", "stopped")],
)
def test_missing_trial_honours_pause_after_restart(
    lost_booking: tuple[TrialAPI, Scheduling],
    db: psycopg.Connection,
    text: str,
    intent: str,
    decision: str,
) -> None:
    core, dialogue = lost_booking
    dialogue.reports[text] = {"trial": intent}
    with application(core, dialogue) as api:
        reply = send(api, "5", text)
        assert len(core.commands) == 1
        assert not core.saved and "?" not in reply
        assert not api.get(URL + "/5").json()["final_message_id"]
    assert db.execute(
        "SELECT trial_decision FROM agent.text_turns WHERE request_id='5'"
    ).fetchone() == (decision,)
    with application(core, dialogue) as api:
        assert send(api, "6", "/start") == reply
    assert core.lookups == [core.commands[0]["operation_id"]] * 2
    assert len(core.commands) == 1


def test_start_checks_missing_trial_without_booking(
    lost_booking: tuple[TrialAPI, Scheduling],
) -> None:
    core, dialogue = lost_booking
    with application(core, dialogue) as api:
        assert "?" in send(api, "5", "/start")
        assert not api.get(URL + "/5").json()["final_message_id"]
    assert core.lookups == [core.commands[0]["operation_id"]] * 2
    assert len(core.commands) == 1 and not core.saved


@pytest.mark.parametrize(
    ("choice", "local_time"), [(NEW_TIME, "20:30"), (EVENING, "19:00")]
)
def test_missing_trial_books_only_the_current_choice(
    lost_booking: tuple[TrialAPI, Scheduling], choice: str, local_time: str
) -> None:
    core, dialogue = lost_booking
    with application(core, dialogue) as api:
        reply = send(api, "5", choice)
        assert local_time in reply
        assert api.get(URL + "/5").json()["final_message_id"]
        assert send(api, "5", choice) == reply
    first, second = core.commands
    assert core.lookups == [first["operation_id"]] * 2
    if choice == NEW_TIME:
        assert second["operation_id"] != first["operation_id"]
        assert second["starts_at"] == "2030-01-03T17:30:00Z"
    else:
        assert second == first


def test_retry_with_lost_confirmation_remains_recoverable(
    lost_booking: tuple[TrialAPI, Scheduling],
) -> None:
    core, dialogue = lost_booking
    with application(core, dialogue) as api:
        core.loss = "after"
        assert "проверить" in send(api, "5", EVENING)
        assert not api.get(URL + "/5").json()["final_message_id"]
    core.loss = ""
    with application(core, dialogue) as api:
        assert "19:00" in send(api, "6", "/start")
        assert api.get(URL + "/6").json()["final_message_id"]
    assert core.commands == [core.commands[0]] * 2
    assert core.lookups == [core.commands[0]["operation_id"]] * 4


@pytest.mark.parametrize("recovery", ["/start", "нет, позже"])
def test_conflict_then_reconcile_original_operation_after_restart(
    db: psycopg.Connection,
    recovery: str,
) -> None:
    core, dialogue = TrialAPI("after"), Scheduling()
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        send(api, "2", REQUEST)
        send(api, "3", CHOICE)
        assert "занято" in send(api, "4", EVENING)
        assert "проверить" in send(api, "5", NEW_TIME)
        assert not db.execute(
            "SELECT 1 FROM agent.messages WHERE workflow_instance_id IS NOT NULL"
        ).fetchall()
    first, second = core.commands
    assert first["operation_id"] != second["operation_id"]
    assert second["starts_at"] == "2030-01-03T17:30:00Z"
    assert db.execute(
        "SELECT trial_operation_id::text FROM agent.text_turns WHERE trial_outcome='pending'"
    ).fetchall() == [(second["operation_id"],)]
    core.loss = ""
    with application(core, dialogue) as api:
        assert "20:30" in send(api, "6", recovery)
        assert api.get(URL + "/6").json()["final_message_id"]
        core.saved["lesson"] = core.saved["lesson"] | {
            "starts_at": "2030-01-03T18:00:00Z"
        }
        assert "21:00" in send(api, "7", "/start")
    assert core.lookups == [second["operation_id"]] * 2
    assert core.commands == [first, second]
    assert len(core.writes) == 1


def test_full_request_with_goal_reuses_its_execution() -> None:
    core, dialogue = TrialAPI(), Scheduling()
    with application(core, dialogue) as api:
        assert "19:00" in send(api, "1", COMBINED)
        assert api.get(URL + "/1").json()["final_message_id"]
    assert core.calls == ["register", "write", "release"]
    assert len(core.commands) == 1


def test_tomorrow_survives_midnight_and_restart() -> None:
    core, dialogue = TrialAPI(), Scheduling()
    dialogue.now = datetime(2030, 1, 1, 20, 59, tzinfo=UTC)
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        send(api, "2", REQUEST)
        assert send(api, "3", CHOICE) == "Семь — это утро или вечер?"
        assert not core.commands

    first_pair = dialogue.requests[1]["messages"][-2:]
    dialogue = Scheduling()
    dialogue.now = datetime(2030, 1, 1, 21, 1, tzinfo=UTC)
    with application(core, dialogue) as api:
        reply = send(api, "4", EVENING)
    # The fresh provider reused call-1. Both calls keep their own results.
    messages = dialogue.requests[1]["messages"]
    assert messages[2:4] == first_pair
    call, result = messages[-2:]
    assert result["tool_call_id"] == first_pair[1]["tool_call_id"] == "call-1"
    assert call["tool_calls"][0]["function"]["name"] == "record_profile"
    assert result["content"] != first_pair[1]["content"]
    (command,) = core.commands
    assert command["starts_at"] == "2030-01-02T16:00:00Z"
    assert command["timezone"] == "Europe/Moscow"
    assert "02.01.2030 в 19:00 (Europe/Moscow)" in reply


@pytest.mark.parametrize(
    "event",
    ["accepted", "unknown", "no_ack", "expired", "changed", "legacy", "refused"],
)
def test_only_confirm_the_exact_delivered_time_after_restart(
    db: psycopg.Connection, event: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from . import onboarding

    invitation = "Тогда не обязательно искать слабое место заранее) Давай попробуем пообщаться на пробном уроке?"
    proposal = "Подойдёт 02.01.2030 в 18:00 (Europe/Moscow)?"
    core, dialogue = TrialAPI(), Scheduling()
    core.profile.update(
        self_reported_cefr="A2",
        self_reported_skills=[
            dict(skill="speaking", assessment="weakness", description="говорить трудно")
        ],
    )
    monkeypatch.setattr(onboarding, "OFFER", invitation)
    dialogue.replies[GOAL] = invitation
    dialogue.reports.update(
        {
            "да давай": {"trial": "accept"},
            "18 00 мск": {
                "schedule": dict(
                    clock="18:00",
                    period="24h",
                    timezone="Europe/Moscow",
                )
            },
            "да": {"confirm_time": True},
            "не надо": {
                "trial": "decline",
                "confirm_time": True,
            },
        }
    )
    dialogue.reports["можно сейчас?"] = {"start_now": True}
    with application(core, dialogue) as api:
        assert send(api, "1", GOAL) == invitation
        assert "часовом поясе" in send(api, "2", "да давай")
        assert (
            send(api, "3", "можно сейчас?")
            == "Сейчас из чата начать нельзя. Когда удобно позже?"
        )
        dialogue.replies["18 00 мск"] = "Подойдёт выдуманная дата?"
        assert (
            send(api, "4", "18 00 мск", acknowledge=event not in ("unknown", "no_ack"))
            == proposal
        )
        assert not core.commands
        assert db.execute("""SELECT question_topic,proposed_at,proposed_zone FROM agent.messages
            WHERE question_topic='confirm_time'""").fetchall() == [
            ("confirm_time", datetime(2030, 1, 2, 15, tzinfo=UTC), "Europe/Moscow")
        ]
        if event == "unknown":
            receipt = accepted(api.get(URL + "/4").json())
            assert (
                api.post(
                    ACK,
                    json=receipt | {"outcome": "unknown", "external_message_id": None},
                ).status_code
                == 200
            )
        elif event == "expired":
            dialogue.now = datetime(2030, 1, 2, 15, tzinfo=UTC)
        elif event == "changed":
            db.execute(
                "UPDATE agent.messages SET body='Удобен такой формат?' WHERE question_topic='confirm_time'"
            )
        elif event == "legacy":
            db.execute(
                "UPDATE agent.messages SET question_topic=NULL,question_digest=NULL,proposed_at=NULL,proposed_zone=NULL WHERE question_topic='confirm_time'"
            )
    with application(core, dialogue) as api:
        answer = "не надо" if event == "refused" else "да"
        reply = send(api, "5", answer)
        calls = len(dialogue.requests)
        assert send(api, "5", answer) == reply and len(dialogue.requests) == calls
        if event == "accepted":
            assert "02.01.2030 в 18:00 (Europe/Moscow)" in reply
            assert api.get(URL + "/5").json()["final_message_id"]
            send(api, "6", "да")
            (command,) = core.commands
            assert command["starts_at"] == "2030-01-02T15:00:00Z"
        else:
            assert (
                not core.commands and not api.get(URL + "/5").json()["final_message_id"]
            )
