import psycopg
import pytest

from .helpers import ACK, URL, accepted
from .onboarding import GOAL, application, send
from .scheduling import Scheduling, TrialAPI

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
    dialogue.reports["да"] = dict(trial="accept")
    with application(core, dialogue) as api:
        send(api, "1", GOAL, acknowledge=False)
        original = api.get(URL + "/1").json()
        assert [m["text"] for m in original["messages"]] == parts
        assert len({m["message_id"] for m in original["messages"]}) == len(parts)
        assert not original["workflow_instance_id"] and not original["final_message_id"]
        assert db.execute(
            """SELECT body FROM agent.messages WHERE role='assistant' ORDER BY sequence_no"""
        ).fetchall() == [(part,) for part in parts]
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
        assert len(dialogue.requests) == 2
        delivered = event in ("all", "question_only", "late")
        if delivered:
            for _ in range(2):
                assert api.post(ACK, json=question).status_code == 200
        send(api, "2", "да")
        history = dialogue.requests[2]["messages"]
        assert history[2:4] == dialogue.requests[1]["messages"][-2:]
        assert [
            m["content"]
            for m in history
            if m["role"] == "assistant" and not m.get("tool_calls")
        ] == [
            part
            for i, part in enumerate(parts)
            if (delivered if i == 1 else event != "question_only")
        ]
        assert (
            '"trial": "consented"' in dialogue.requests[-1]["messages"][0]["content"]
        ) == (event in ("all", "late"))
        assert not core.commands
