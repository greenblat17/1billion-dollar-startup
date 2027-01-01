import httpx2
import psycopg
import pytest

from .onboarding import GOAL, Dialogue, ProfileAPI, application, facts, send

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
        send(api, "2", unknown)
        assert facts(dialogue)["question_outcomes"] == {"level": "unknown"}
        send(api, "3", decline, status=500)
    expected = {"level": "unknown", "weakness": "declined"}
    assert facts(dialogue)["question_outcomes"] == expected
    assert db.execute(
        "SELECT status, question_outcomes FROM agent.text_turns WHERE request_id='3'"
    ).fetchone() == ("failed", {"weakness": "declined"})
    assert not core.patches

    resumed = Dialogue(reports={correction: {"level": "B1"}})
    with application(core, resumed) as api:
        send(api, "4", "/start")
        assert facts(resumed)["question_outcomes"] == expected
        assert facts(resumed)["self_reported_cefr"] is None
        assert any(
            m.get("content") == decline for m in resumed.requests[-1]["messages"]
        )
        send(api, "5", correction)
        assert facts(resumed)["question_outcomes"] == {"weakness": "declined"}
    with application(core, resumed) as api:
        send(api, "6", "/start")
        assert facts(resumed)["question_outcomes"] == {"weakness": "declined"}
        assert facts(resumed)["self_reported_cefr"] == "B1"
    assert [p["changes"] for p in core.patches] == [{"self_reported_cefr": "B1"}]
