from datetime import UTC, datetime

import psycopg
import pytest

from .helpers import ACK, URL, accepted
from .onboarding import GOAL, application, send
from .scheduling import REQUEST, Scheduling, TrialAPI

pytestmark = pytest.mark.usefixtures("text_env", "db")


@pytest.mark.parametrize(
    "event", ["all", "question_only", "no_ack", "unknown", "failed", "late"]
)
def test_accept_only_the_delivered_invitation_after_restart(
    db: psycopg.Connection, event: str
) -> None:
    core, dialogue = TrialAPI(), Scheduling()
    parts = [
        "На занятиях можем уделить больше времени разговорной практике.",
        "Давай начнём с пробного урока?",
        "Поговорим минут двадцать голосом, без видео.",
    ]
    draft = "\n\n".join(parts)
    dialogue.replies[GOAL] = draft
    dialogue.inspections[draft] = "trial"
    dialogue.quotes[draft] = parts[1]
    dialogue.reports["да"] = dict(trial_intent="accept", trial_quote="да")
    with application(core, dialogue) as api:
        send(api, "1", GOAL, acknowledge=False)
        original = api.get(URL + "/1").json()
        assert [m["text"] for m in original["messages"]] == parts
        assert len({m["message_id"] for m in original["messages"]}) == len(parts)
        assert not original["workflow_instance_id"] and not original["final_message_id"]
        assert db.execute("""SELECT body,question_topic FROM agent.messages
            WHERE role='assistant' ORDER BY sequence_no""").fetchall() == [
            (parts[0], None),
            (parts[1], "trial"),
            (parts[2], None),
        ]
        if event != "question_only":
            for index in (2, 0):
                assert api.post(ACK, json=accepted(original, index)).status_code == 200
        question = accepted(original, 1)
        if event in ("unknown", "failed", "late"):
            receipt = question | dict(
                outcome="failed" if event == "failed" else "unknown",
                external_message_id=None,
            )
            assert api.post(ACK, json=receipt).status_code == 200
    with application(core, dialogue) as api:
        send(api, "1", GOAL, acknowledge=False)
        assert api.get(URL + "/1").json() == original
        assert len(dialogue.requests) == len(dialogue.checks) == 2
        delivered = event in ("all", "question_only", "late")
        if delivered:
            for _ in range(2):
                assert api.post(ACK, json=question).status_code == 200
        send(api, "2", "да")
        history = dialogue.requests[2]["messages"]
        assert [m["content"] for m in history if m["role"] == "assistant"] == [
            part
            for i, part in enumerate(parts)
            if (delivered if i == 1 else event != "question_only")
        ]
        assert ('"last_question": "trial"' in history[0]["content"]) == delivered
        assert (
            '"trial": "consented"' in dialogue.requests[-1]["messages"][0]["content"]
        ) == delivered
        assert not core.commands


@pytest.mark.parametrize("event", ["accepted", "unknown", "no_ack"])
def test_booking_depends_on_the_time_question_not_the_explanation(
    db: psycopg.Connection, event: str
) -> None:
    core, dialogue = TrialAPI(), Scheduling()
    question = "Подойдёт 2 января в 18:00 по Москве?"
    draft = question + "\n\nУрок займёт около двадцати минут."
    dialogue.replies["18 00 мск"] = draft
    dialogue.quotes[draft] = question
    dialogue.inspections[draft] = "confirm_time"
    dialogue.proposals[draft] = dict(
        proposed_at="2030-01-02T18:00:00+03:00", proposed_zone="Europe/Moscow"
    )
    dialogue.reports["18 00 мск"] = dict(
        schedule=dict(
            clock="18:00",
            clock_quote="18 00",
            period="24h",
            timezone="Europe/Moscow",
            zone_quote="мск",
        )
    )
    dialogue.reports["да"] = dict(confirm_time_quote="да")
    dialogue.readings["да"] = dict(time="confirm")
    with application(core, dialogue) as api:
        send(api, "1", REQUEST)
        send(api, "2", GOAL)
        send(api, "3", "18 00 мск", acknowledge=False)
        proposal = api.get(URL + "/3").json()
        assert [m["text"] for m in proposal["messages"]] == draft.split("\n\n")
        assert db.execute(
            """SELECT body,question_topic,proposed_at,proposed_zone FROM agent.messages
            WHERE turn_id=%s AND role='assistant' ORDER BY sequence_no""",
            (proposal["turn_id"],),
        ).fetchall() == [
            (
                question,
                "confirm_time",
                datetime(2030, 1, 2, 15, tzinfo=UTC),
                "Europe/Moscow",
            ),
            ("Урок займёт около двадцати минут.", None, None, None),
        ]
        assert api.post(ACK, json=accepted(proposal, 1)).status_code == 200
        if event != "no_ack":
            receipt = accepted(proposal)
            if event == "unknown":
                receipt.update(outcome="unknown", external_message_id=None)
            assert api.post(ACK, json=receipt).status_code == 200
    with application(core, dialogue) as api:
        send(api, "4", "да")
        answer = api.get(URL + "/4").json()
        send(api, "4", "да")
        assert api.get(URL + "/4").json() == answer
        if event == "accepted":
            (command,) = core.commands
            assert command["starts_at"] == "2030-01-02T15:00:00Z"
            (confirmation,) = answer["messages"]
            assert answer["final_message_id"] == confirmation["message_id"]
            assert db.execute(
                "SELECT message_id FROM agent.messages WHERE workflow_completed_at IS NOT NULL"
            ).fetchall() == [(confirmation["message_id"],)]
        else:
            assert not core.commands and not answer["final_message_id"]
