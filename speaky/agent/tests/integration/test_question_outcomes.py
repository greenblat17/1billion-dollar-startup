import httpx2
import psycopg
import pytest

from .onboarding import GOAL, OFFER, Dialogue, ProfileAPI, application, facts, send

pytestmark = pytest.mark.usefixtures("text_env", "db")


def test_unknown_level_and_declined_weakness_survive_failed_reply_and_correction(
    db: psycopg.Connection,
) -> None:
    unknown = "Не знаю, какой у меня уровень."
    decline = "Не хочу обсуждать трудности."
    correction = "Уточнил, у меня B1."

    class Interrupted(Dialogue):
        def reply(self, text: str) -> httpx2.Response:
            if text == "Хорошо.":
                return self.stream({"role": "assistant", "content": text}, "length")
            return super().reply(text)

    core = ProfileAPI()
    dialogue = Interrupted(
        reports={unknown: {"unknown": ["level"]}, decline: {"declined": ["weakness"]}}
    )
    dialogue.replies[unknown] = "Что даётся труднее всего?"
    dialogue.replies[decline] = "Хорошо."
    with application(core, dialogue) as api:
        send(api, "1", GOAL)
        assert facts(dialogue)["question_outcomes"] == {}
        for tool in dialogue.requests[0]["tools"]:
            fields = tool["function"]["parameters"]["properties"]
            assert "unknown" in fields and "declined" in fields
        send(api, "2", unknown)
        assert facts(dialogue)["question_outcomes"] == {"level": "unknown"}
        send(api, "3", decline, status=500)
    expected = {"level": "unknown", "weakness": "declined"}
    assert facts(dialogue)["question_outcomes"] == expected
    assert db.execute(
        "SELECT status, question_outcomes FROM agent.text_turns WHERE request_id='3'"
    ).fetchone() == ("failed", {"weakness": "declined"})
    assert not core.patches

    class Returning(Dialogue):
        def reply(self, text: str) -> httpx2.Response:
            context = facts(self)
            outcomes = context["question_outcomes"]
            if outcomes.get("weakness") == "declined":
                if context["self_reported_cefr"]:
                    return super().reply("Учту твой уровень.")
                if outcomes.get("level") == "unknown":
                    return super().reply(OFFER)
            return super().reply(text)

    resumed = Returning(reports={correction: {"level": "B1"}})
    with application(core, resumed) as api:
        assert send(api, "4", "/start") == OFFER
        assert facts(resumed)["question_outcomes"] == expected
        assert facts(resumed)["self_reported_cefr"] is None
        assert any(
            m.get("content") == decline for m in resumed.requests[-1]["messages"]
        )
        send(api, "5", correction)
        assert facts(resumed)["question_outcomes"] == {"weakness": "declined"}
    with application(core, resumed) as api:
        assert send(api, "6", "/start") == "Учту твой уровень."
        assert facts(resumed)["question_outcomes"] == {"weakness": "declined"}
        assert facts(resumed)["self_reported_cefr"] == "B1"
    assert [p["changes"] for p in core.patches] == [{"self_reported_cefr": "B1"}]


def test_goal_with_outcomes_and_partial_profile_write() -> None:
    initial = "Для работы. Не знаю сильных сторон, про опыт не хочу говорить."
    correction = "Учился в школе. Про трудности не хочу говорить."
    core = ProfileAPI("unavailable")
    dialogue = Dialogue(
        reports={
            initial: {
                "category": "work",
                "unknown": ["strength"],
                "declined": ["experience"],
            },
            correction: {"experience": "школа", "declined": ["weakness"]},
        }
    )
    with application(core, dialogue) as api:
        send(api, "1", initial)
        assert facts(dialogue)["question_outcomes"] == {
            "strength": "unknown",
            "experience": "declined",
        }
        assert "Не удалось подтвердить" in send(api, "2", correction)
        assert facts(dialogue)["question_outcomes"] == {
            "strength": "unknown",
            "experience": "declined",
            "weakness": "declined",
        }
    core.profile_fault = ""
    with application(core, dialogue) as api:
        send(api, "3", "/start")
        assert facts(dialogue)["experience"] == "школа"
        assert facts(dialogue)["question_outcomes"] == {
            "strength": "unknown",
            "weakness": "declined",
        }
    assert len(core.writes) == 1
    assert [patch["changes"] for patch in core.patches] == [{"experience": "школа"}]


def test_unconfirmed_fact_does_not_clear_an_outcome() -> None:
    unknown = "Не знаю свой уровень."
    correction = "Скорее B1, а трудности обсуждать не хочу."
    core = ProfileAPI()
    core.fault = "register"
    dialogue = Dialogue(
        reports={
            unknown: {"unknown": ["level"]},
            correction: {"level": "B1", "declined": ["weakness"]},
        }
    )
    with application(core, dialogue) as api:
        send(api, "1", unknown)
        assert "Не удалось подтвердить" in send(api, "2", correction)
    with application(core, dialogue) as api:
        send(api, "3", "/start")
    assert facts(dialogue)["self_reported_cefr"] is None
    assert facts(dialogue)["question_outcomes"] == {
        "level": "unknown",
        "weakness": "declined",
    }
    assert not core.patches


def test_skill_patch_only_clears_the_explicitly_corrected_topic() -> None:
    grammar = dict(skill="grammar", assessment="strength", description="знаю правила")
    speaking = dict(
        skill="speaking", assessment="weakness", description="говорить трудно"
    )
    core = ProfileAPI()
    core.profile["self_reported_skills"] = [grammar]
    decline = "Дальше ни сильные стороны, ни трудности обсуждать не хочу."
    correction = "Всё-таки расскажу. Говорить трудно."
    dialogue = Dialogue(
        reports={
            decline: {"declined": ["strength", "weakness"]},
            correction: {"skills": [speaking]},
        }
    )
    with application(core, dialogue) as api:
        send(api, "1", decline)
        assert facts(dialogue)["self_reported_skills"] == [grammar]
        send(api, "2", correction)
    with application(core, dialogue) as api:
        send(api, "3", "/start")
        assert facts(dialogue)["self_reported_skills"] == [grammar, speaking]
        assert facts(dialogue)["question_outcomes"] == {"strength": "declined"}
