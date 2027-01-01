import json

import psycopg
import pytest

from .helpers import ACK, URL, accepted
from .onboarding import GOAL, Dialogue, ProfileAPI, application, facts, send
from .scheduling import AGREED, Scheduling, TrialAPI

pytestmark = pytest.mark.usefixtures("text_env", "db")


def test_work_calls_trial_and_final_ack(db: psycopg.Connection) -> None:
    intro = (
        "Привет! Мне для работы, веду созвоны с поставщиками. У меня B1, на слух их понимаю хорошо, "
        "а говорить трудно. Пока переведу в голове ответ, они уже про другое говорят."
    )
    invitation = [
        "На пробном пообщаемся минут двадцать голосом в комфортном темпе.",
        "Давай попробуем? В конце поделюсь тем, что заметила.",
    ]
    reply = "Да, давай на пробный! Завтра в 19:00 по Москве можно?"
    skills = [
        dict(
            skill="listening",
            assessment="strength",
            description="Понимание поставщиков на слух",
        ),
        dict(
            skill="speaking",
            assessment="weakness",
            description="Не успевает ответить без перевода",
        ),
    ]
    core, dialogue = TrialAPI(), Scheduling()
    dialogue.reports[intro] = dict(category="work", level="B1", skills=skills)
    dialogue.replies[intro] = "\n\n".join(invitation)
    dialogue.reports[reply] = dict(
        trial="accept",
        schedule=dict(
            day="tomorrow", clock="19:00", period="24h", timezone="Europe/Moscow"
        ),
    )
    with application(core, dialogue) as api:
        send(api, "1", intro, acknowledge=False)
        first = api.get(URL + "/1").json()
        assert [m["text"] for m in first["messages"]] == invitation
        for index in range(2):
            assert api.post(ACK, json=accepted(first, index)).status_code == 200
        assert facts(dialogue)["trial"] == "intro"
    with application(core, dialogue) as api:
        answer = send(api, "2", reply, acknowledge=False)
        final = api.get(URL + "/2").json()
        assert final["final_message_id"] == final["messages"][0]["message_id"]
        assert "19:00 (Europe/Moscow)" in answer
        assert send(api, "2", reply, acknowledge=False) == answer
        assert not db.execute(
            "SELECT 1 FROM agent.messages WHERE workflow_completed_at IS NOT NULL"
        ).fetchall()
        for _ in range(2):
            assert api.post(ACK, json=accepted(final)).status_code == 200
    assert len(dialogue.requests) == 5
    assert [
        m["content"]
        for m in dialogue.requests[2]["messages"]
        if m["role"] == "assistant" and not m.get("tool_calls")
    ] == invitation
    assert [
        json.loads(m["content"])["code"]
        for m in dialogue.requests[-1]["messages"]
        if m["role"] == "tool"
    ] == ["SAVED", "SAVED", "CONFIRMED"]
    assert core.result["goal"]["original_text"] == intro
    assert core.result["goal"]["category_id"] == "work"
    assert core.profile["self_reported_cefr"] == "B1"
    assert core.profile["self_reported_skills"] == skills
    assert len(core.commands) == len(core.patches) == len(core.writes) == 1
    assert db.execute(
        "SELECT trial_decision,trial_outcome FROM agent.text_turns WHERE request_id='2'"
    ).fetchone() == ("consented", "confirmed")
    assert db.execute(
        "SELECT message_id FROM agent.messages WHERE workflow_completed_at IS NOT NULL"
    ).fetchall() == [(final["final_message_id"],)]


@pytest.mark.parametrize(
    "reply",
    [
        "Да",
        "Да?",
        "Понятно",
        "Да, но не сейчас",
        "Можно подробнее?",
        "А сколько стоит?",
        "Завтра в 19:00 по Москве",
    ],
)
def test_reply_to_correction_discussion_does_not_authorize_scheduling(
    reply: str, db: psycopg.Connection
) -> None:
    question = "Вам удобно, если я буду поправлять ошибки в конце разговора?"
    core, dialogue = TrialAPI(), Scheduling()
    dialogue.replies[GOAL] = question
    dialogue.replies[reply] = "Хорошо. Попробуем на пробном?"
    with application(core, dialogue) as api:
        assert send(api, "1", GOAL) == question
    with application(core, dialogue) as api:
        send(api, "2", reply)
        assert len(dialogue.requests) == 3
        assert dialogue.requests[-1]["messages"][-2] == dict(
            role="assistant", content=question
        )
        dialogue.choices["тогда завтра в семь вечера по Москве"] = dict(AGREED)
        send(api, "3", "тогда завтра в семь вечера по Москве")
        assert facts(dialogue)["trial"] == "intro"
    assert not core.commands
    assert not db.execute(
        "SELECT 1 FROM agent.text_turns WHERE trial_decision IS NOT NULL OR trial_operation_id IS NOT NULL"
    ).fetchall()


@pytest.mark.parametrize(
    "text", ["Не сейчас", "Нет, спасибо!", "Maybe later.", "С пробным пока подожду."]
)
def test_explicit_trial_pause_survives_restart(text: str) -> None:
    core, dialogue = TrialAPI(), Scheduling()
    dialogue.replies[GOAL] = "Давай попробуем?"
    dialogue.reports[text] = dict(trial="decline", schedule=AGREED)
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        pause = send(api, "2", text)
    with application(core, dialogue) as api:
        assert send(api, "3", "/start") == pause
        assert facts(dialogue)["trial"] == "declined"
        dialogue.reports["да"] = dict(trial="accept", schedule=AGREED)
        send(api, "4", "да")
        assert facts(dialogue)["trial"] == "declined"
    assert not core.commands


@pytest.mark.parametrize(
    "bad",
    [
        dict(category="study", level="bad"),
        dict(category="work", remove_skills=[0]),
        dict(category="work", schedule={"clock": "19:00", "period": "bad"}),
        dict(category="travel", trial="maybe"),
    ],
)
def test_invalid_arguments_reject_entire_command(
    bad: dict[str, object], db: psycopg.Connection
) -> None:
    core = ProfileAPI()
    dialogue = Dialogue(reports={GOAL: bad})
    with application(core, dialogue) as api:
        assert "Не удалось подтвердить" in send(api, "1", GOAL)
    assert not core.writes and not core.patches
    assert (
        json.loads(dialogue.requests[-1]["messages"][-1]["content"])["code"]
        == "INVALID_ARGUMENTS"
    )
    assert db.execute(
        "SELECT trial_decision,trial_operation_id FROM agent.text_turns"
    ).fetchone() == (None, None)
