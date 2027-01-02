import json

import pytest

from .onboarding import GOAL, Dialogue, ProfileAPI, application, facts, send

pytestmark = pytest.mark.usefixtures("text_env", "db")


@pytest.mark.parametrize(
    "text",
    [
        "Не знаю, какой у меня уровень.",
        "Не хочу обсуждать уровень.",
        "А я с человеком разговариваю или с ИИ?",
        "А можете рассказать, как записаться на пробный?",
        "В школе было сложно, но сейчас даже не знаю.",
        "У коллеги B1, мне тоже хотелось бы.",
        "Не хочу упражнений.",
        "А можно сначала пример?",
    ],
)
def test_direct_reply_restores_actual_conversation_without_question_labels(
    text: str,
) -> None:
    dialogue, core = Dialogue(), ProfileAPI()
    answer = "Давай не будем гадать.\nА что тебе труднее всего на созвонах?"
    dialogue.replies[text] = answer
    with application(core, dialogue) as api:
        first = send(api, "1", GOAL)
        assert send(api, "2", text) == answer
        assert send(api, "2", text) == answer
        assert len(dialogue.requests) == 3
    with application(core, dialogue) as api:
        send(api, "3", "/start")
    call, result = dialogue.requests[1]["messages"][-2:]
    assert dialogue.requests[-1]["messages"][1:] == [
        dict(role="user", content=GOAL),
        call,
        result,
        dict(role="assistant", content=first),
        dict(role="user", content=text),
        dict(role="assistant", content=answer),
        dict(role="user", content="/start"),
    ]
    assert len(core.writes) == 1 and not core.patches
    state = facts(dialogue)
    assert not {"questions", "last_question", "topic", "quote"}.intersection(state)
    assert not state["self_reported_cefr"] and state["trial"] == "intro"
    for request in dialogue.requests:
        assert not request.get("response_format")
        schema = json.dumps(request.get("tools", []))
        assert not any(
            key in schema for key in ("quote", "topic", "trial_intent", '"act"')
        )


def test_correction_and_retraction_keep_unrelated_facts_after_restart() -> None:
    core, dialogue = ProfileAPI(), Dialogue()
    first = "Все правила знаю, но забываю слова. Учился в школе."
    correction = "Поправка. Грамматику не знаю. Ходил на курсы, не в школу."
    retraction = "Про грамматику я погорячился. Убери эту оценку."
    vocabulary = dict(
        skill="vocabulary", assessment="weakness", description="не хватает слов"
    )
    grammar = dict(skill="grammar", assessment="strength", description="знает правила")
    changed = dict(grammar, assessment="weakness", description="не уверен в грамматике")
    dialogue.reports[first] = dict(skills=[grammar, vocabulary], experience="школа")
    dialogue.reports[correction] = dict(
        remove_skills=[0], skills=[changed], experience="языковые курсы"
    )
    dialogue.reports[retraction] = dict(remove_skills=[1])
    with application(core, dialogue) as api:
        send(api, "1", first)
        send(api, "2", correction)
        send(api, "2", correction)
        assert core.profile["self_reported_skills"] == [vocabulary, changed]
    with application(core, dialogue) as api:
        send(api, "3", retraction)
        send(api, "4", "/start")
        assert facts(dialogue)["self_reported_skills"] == [vocabulary]
        assert facts(dialogue)["experience"] == "языковые курсы"
    assert len(core.patches) == 3 and not core.writes
