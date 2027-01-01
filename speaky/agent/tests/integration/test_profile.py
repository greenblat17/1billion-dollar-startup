import json
from typing import Any

import httpx2
import psycopg
import pytest

from .test_onboarding import Dialogue, StudentAPI, application, send

pytestmark = pytest.mark.usefixtures("text_env", "db")


class ProfileAPI(StudentAPI):
    def __init__(self, fault: str = "") -> None:
        super().__init__()
        self.profile_fault = fault
        self.patches: list[dict[str, Any]] = []
        self.saved: dict[str, Any] = {}

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if "/profile-operations/" in request.url.path:
            key = self.patches[-1]["operation_id"]
            assert request.url.path.endswith(key)
            self.calls.append("lookup_profile")
            if (
                self.profile_fault == "before"
                and self.calls.count("lookup_profile") == 1
            ):
                return httpx2.Response(
                    202,
                    json={"operation_id": key, "student_id": "A", "status": "running"},
                )
            if self.profile_fault == "unavailable":
                return httpx2.Response(503)
            if self.saved:
                return httpx2.Response(200, json=self.saved)
            return httpx2.Response(
                404,
                json={
                    "request_id": "r",
                    "correlation_id": "trace",
                    "error": {
                        "code": "NOT_FOUND",
                        "message": "not found",
                        "retryable": False,
                    },
                },
            )
        if request.method != "PATCH":
            return super().__call__(request)
        assert request.url.path == "/internal/core/v1/students/A/profile"
        assert request.headers["X-Student-ID"] == "A"
        body = json.loads(request.content)
        assert body["execution"] == self.grant
        self.patches.append(body)
        self.calls.append("patch")
        if self.profile_fault == "before" and len(self.patches) == 1:
            raise httpx2.ReadError("lost before commit")
        self.profile.update(body["changes"])
        self.saved = {
            "student_id": "A",
            "operation_id": body["operation_id"],
            "status": "completed",
            "profile": self.profile.copy(),
        }
        if self.profile_fault == "unavailable":
            raise httpx2.ReadError("lost after commit")
        return httpx2.Response(200, json=self.saved)


def facts(dialogue: Dialogue) -> dict[str, Any]:
    prompt = dialogue.requests[-1]["messages"][0]["content"]
    return json.loads(prompt[prompt.index("{") :])


def test_combined_answer_and_retry(db: psycopg.Connection) -> None:
    text = "Для работы, у меня A2, понимаю хорошо, говорить трудно"
    skills = [
        {
            "skill": "listening",
            "assessment": "strength",
            "description": "понимаю хорошо",
        },
        {
            "skill": "speaking",
            "assessment": "weakness",
            "description": "говорить трудно",
        },
    ]
    dialogue = Dialogue(
        reports={text: {"category": "work", "level": "A2", "skills": skills}}
    )
    core = ProfileAPI("before")
    with application(core, dialogue) as api:
        send(api, "1", text)
        send(api, "1", text)
    assert core.calls == [
        "register",
        "write",
        "patch",
        "lookup_profile",
        "lookup_profile",
        "renew",
        "patch",
        "release",
    ]
    first, retry = core.patches
    assert (
        first["operation_id"] == retry["operation_id"] != core.writes[0]["operation_id"]
    )
    assert (
        first["changes"]
        == retry["changes"]
        == {"self_reported_cefr": "A2", "self_reported_skills": skills}
    )
    assert db.execute(
        "SELECT profile_operation_id::text,profile_changes,profile_outcome FROM agent.text_turns"
    ).fetchone() == (first["operation_id"], first["changes"], "confirmed")
    assert facts(dialogue)["goal_category"] == "work"
    assert facts(dialogue)["questions"] == {
        "level": "answered",
        "experience": "skipped",
        "strength": "answered",
        "weakness": "answered",
    }
    assert not dialogue.requests[-1].get("tools")


def test_gradual_profile_survives_restart_and_retraction() -> None:
    grammar = [
        {"skill": "grammar", "assessment": "strength", "description": "Правила знаю"},
        {
            "skill": "grammar",
            "assessment": "weakness",
            "description": "применять трудно",
        },
    ]
    vocabulary = {
        "skill": "vocabulary",
        "assessment": "weakness",
        "description": "слова забываю",
    }
    dialogue = Dialogue(
        reports={
            "Учил в школе, A2, читать легко": {
                "experience": "Учил в школе",
                "level": "A2",
                "skills": [
                    {
                        "skill": "reading",
                        "assessment": "strength",
                        "description": "читать легко",
                    }
                ],
            },
            "Правила знаю, применять трудно": {"skills": grammar},
            "слова забываю": {"skills": [vocabulary]},
            "Снимаю свою оценку": {"level": "retract"},
        }
    )
    core = ProfileAPI()
    dialogue.readings["Снимаю свою оценку"] = {"level_quote": "Снимаю свою оценку"}
    with application(core, dialogue) as api:
        send(api, "1", "Учил в школе, A2, читать легко")
        send(api, "2", "Правила знаю, применять трудно")
    with application(core, dialogue) as api:
        send(api, "3", "слова забываю")
        send(api, "4", "Снимаю свою оценку")
        send(api, "5", "/start")
    assert [p["changes"] for p in core.patches] == [
        {"experience": "Учил в школе", "self_reported_cefr": "A2"},
        {"self_reported_skills": grammar},
        {"self_reported_skills": [*grammar, vocabulary]},
        {"self_reported_cefr": None},
    ]
    assert not core.writes
    assert facts(dialogue)["self_reported_skills"] == [*grammar, vocabulary]
    assert facts(dialogue)["experience"] == "Учил в школе"
    assert facts(dialogue)["self_reported_cefr"] is None


def test_decline_and_unknown_do_not_write_or_repeat() -> None:
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            "не знаю": {
                "skip_quote": "не знаю",
                "unknown": ["level"],
                "experience": "не знаю",
            },
            "не хочу обсуждать": {
                "skip_quote": "не хочу обсуждать",
                "declined": ["strength", "weakness"],
            },
        },
    )
    core = ProfileAPI()
    with application(core, dialogue) as api:
        send(api, "1", "для работы", acknowledge=False)
        send(api, "2", "/start")
        assert facts(dialogue)["questions"] == {}
        send(api, "3", "не знаю")
        assert facts(dialogue)["step"] == "experience"
        send(api, "3b", "/start")
        assert facts(dialogue)["questions"] == {
            "experience": "asked",
            "level": "unknown",
        }
        send(api, "4", "не хочу обсуждать")
    with application(core, dialogue) as api:
        send(api, "5", "/start")
    assert core.calls == ["register", "write", "release"]
    assert facts(dialogue)["questions"] == {
        "experience": "asked",
        "level": "unknown",
        "strength": "declined",
        "weakness": "declined",
    }
    assert facts(dialogue)["self_reported_cefr"] is None


@pytest.mark.parametrize(
    ("experience", "declined"),
    [
        (None, ["strength", "weakness"]),
        ("не знаю", ["experience", "strength", "weakness"]),
    ],
)
def test_missing_skip_quotes_survive_restart_without_profile_writes(
    experience: str | None, declined: list[str]
) -> None:
    dialogue = Dialogue(
        {"для поездок": "travel"},
        reports={
            "не знаю": {
                "unknown": ["level"],
                "declined": None,
                "skip_quote": None,
                "experience": experience,
            },
            "не хочу обсуждать": {
                "unknown": None,
                "declined": declined,
                "skip_quote": None,
            },
        },
    )
    core = ProfileAPI()
    dialogue.readings["не знаю"] = {"skip_quote": "не знаю"}
    dialogue.readings["не хочу обсуждать"] = {
        "skip_quote": "не хочу обсуждать",
        "declined": ["strength", "weakness"],
    }
    with application(core, dialogue) as api:
        send(api, "10", "/start")
        send(api, "11", "для поездок")
        assert facts(dialogue)["step"] == "level"
        send(api, "12", "не знаю")
        assert facts(dialogue)["step"] == "experience"
        send(api, "12a", "/start")
        assert facts(dialogue)["step"] == "strength"
        send(api, "12b", "/start")
        assert facts(dialogue)["step"] == "weakness"
        send(api, "13", "не хочу обсуждать")
    with application(core, dialogue) as api:
        send(api, "14", "/start")
    assert not core.patches
    assert facts(dialogue)["self_reported_cefr"] is None
    assert facts(dialogue)["questions"] == {
        "experience": "asked",
        "level": "unknown",
        "strength": "declined",
        "weakness": "declined",
    }
    assert facts(dialogue)["step"] == "offered"


@pytest.mark.parametrize(
    ("text", "report"),
    [
        ("не знаю, когда удобно", {"unknown": ["level"]}),
        ("не хочу обсуждать", {"unknown": ["level"]}),
        ("не знаю", {"declined": ["level"]}),
        ("не знаю", {"unknown": ["strength"]}),
        ("не знаю", {"unknown": ["level"], "skip_quote": "без понятия"}),
        ("не хочу обсуждать", {"declined": ["level"], "skip_quote": " "}),
    ],
)
def test_unconfirmed_skip_does_not_close_topics(
    text: str, report: dict[str, Any]
) -> None:
    dialogue = Dialogue({"для работы": "work"}, reports={text: report})
    core = ProfileAPI()
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        assert facts(dialogue)["step"] == "level"
        send(api, "1b", "/start")
        assert facts(dialogue)["step"] == "experience"
        send(api, "2", text)
    assert facts(dialogue)["questions"] == {"experience": "asked", "level": "asked"}
    assert facts(dialogue)["step"] == "strength"
    assert not core.patches


def test_lookup_after_restart_uses_fresh_profile() -> None:
    core = ProfileAPI("unavailable")
    dialogue = Dialogue(reports={"у меня A2": {"level": "A2"}})
    with application(core, dialogue) as api:
        assert "Не удалось подтвердить" in send(api, "1", "у меня A2")
    with application(core, dialogue) as api:
        send(api, "2", "/start", status=503)
        assert len(dialogue.requests) == 1
        core.profile_fault = ""
        core.profile["self_reported_cefr"] = "C2"
        send(api, "3", "/start")
    assert len(core.patches) == 1
    assert facts(dialogue)["self_reported_cefr"] == "C2"
    assert all(m["role"] != "tool" for m in dialogue.requests[-1]["messages"])
    assert [m.get("content") for m in dialogue.requests[-1]["messages"]].count(
        "у меня A2"
    ) == 1


def test_level_correction_cannot_reuse_old_goal_as_new_evidence() -> None:
    core = ProfileAPI()
    dialogue = Dialogue(
        {"для поездок": "travel"},
        reports={
            "Вообще-то у меня B1": {
                "category": "travel",
                "goal_quote": "для поездок",
                "level": "B1",
            }
        },
    )
    with application(core, dialogue) as api:
        send(api, "1", "для поездок")
        send(api, "2", "Вообще-то у меня B1")
    assert len(core.writes) == 1
    assert facts(dialogue)["goal"] == "для поездок"
    assert facts(dialogue)["self_reported_cefr"] == "B1"


def test_tool_markup_is_never_delivered_or_treated_as_an_offer() -> None:
    text = "Для работы, у меня A2, говорить трудно"
    markup = '<｜DSML｜ calls><｜DSML｜ invoke name="record_profile">'

    class LeakingProvider(Dialogue):
        async def handle_async_request(
            self, request: httpx2.Request
        ) -> httpx2.Response:
            response = await super().handle_async_request(request)
            if (
                request.method == "POST"
                and len(self.requests) == 2
                and not json.loads(await request.aread()).get("response_format")
            ):
                return self.stream(
                    {
                        "role": "assistant",
                        "content": markup + " Хочешь на бесплатный пробный урок?",
                    },
                    "stop",
                )
            return response

    dialogue = LeakingProvider(
        reports={
            text: {
                "category": "work",
                "level": "A2",
                "skills": [
                    {
                        "skill": "speaking",
                        "assessment": "weakness",
                        "description": "говорить трудно",
                    }
                ],
            }
        }
    )
    core = ProfileAPI()
    dialogue.inspections[markup + " Хочешь на бесплатный пробный урок?"] = "unsafe"
    with application(core, dialogue) as api:
        reply = send(api, "1", text)
        assert markup not in reply and "?" not in reply
    with application(core, dialogue) as api:
        send(api, "2", "да")
    assert len(core.patches) == 1
    request = dialogue.requests[2]
    assert markup not in json.dumps(request, ensure_ascii=False)
    assert [
        m["content"]
        for m in request["messages"]
        if m["role"] == "assistant" and m.get("content")
    ] == [reply]
    assert facts(dialogue)["trial"] == "intro"
    assert facts(dialogue)["step"] == "offer_trial"


def test_misclassified_written_comprehension_never_reaches_core() -> None:
    text = "В меню всё понятно. А поменять заказ вслух не могу."
    written = {
        "skill": "listening",
        "assessment": "strength",
        "description": "В меню всё понятно",
    }
    spoken = {
        "skill": "speaking",
        "assessment": "weakness",
        "description": "поменять заказ вслух не могу",
    }
    core = ProfileAPI()
    dialogue = Dialogue(reports={text: {"skills": [written, spoken]}})
    dialogue.readings[text] = {"rejected_skills": [0]}
    with application(core, dialogue) as api:
        send(api, "1", text)
    assert [patch["changes"] for patch in core.patches] == [
        {"self_reported_skills": [spoken]}
    ]
    assert facts(dialogue)["self_reported_skills"] == [spoken]


@pytest.mark.parametrize("repair", ["valid", "invalid", "consent", "skill"])
def test_skill_quote_retry_is_bounded_and_cannot_change_intent(repair: str) -> None:
    text = "Я понимаю коллег, но трудно самой начать встречу."
    heard = {
        "skill": "listening",
        "assessment": "strength",
        "description": "понимаю коллег",
    }
    invalid = {
        "skill": "speaking",
        "assessment": "weakness",
        "description": "трудно самой начать встречи",
    }
    valid = dict(invalid, description="трудно самой начать встречу")

    class Repair(Dialogue):
        async def handle_async_request(
            self, request: httpx2.Request
        ) -> httpx2.Response:
            if len(self.requests) == 3:
                self.reports[text] = {
                    "skills": [heard, invalid if repair == "invalid" else valid]
                }
                if repair == "skill":
                    self.reports[text]["skills"] = [dict(valid, skill="grammar")]
                if repair == "consent":
                    self.reports[text].update(
                        trial_intent="request", trial_quote="встречу"
                    )
            return await super().handle_async_request(request)

    core = ProfileAPI()
    dialogue = Repair(
        {"для работы": "work"}, reports={text: {"skills": [heard, invalid]}}
    )
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        reply = send(api, "2", text)
        assert len(dialogue.requests) == (5 if repair == "valid" else 4)
        repeated = dialogue.requests[3]
        assert repeated["response_format"] == {"type": "json_object"}
        assert "Повтори извлечение только навыков" in repeated["messages"][0]["content"]
        assert repeated["messages"][-1] == {"role": "user", "content": text}
        assert invalid["description"] not in json.dumps(repeated, ensure_ascii=False)
        if repair == "valid":
            assert facts(dialogue)["trial"] == "intro"
        else:
            assert "Не удалось подтвердить" in reply
        send(api, "3", "/start")
    assert len(dialogue.requests) == (6 if repair == "valid" else 5)
    assert invalid["description"] not in json.dumps(
        dialogue.requests[-1], ensure_ascii=False
    )
    assert (
        "повтори извлечение"
        not in json.dumps(dialogue.requests[-1], ensure_ascii=False).lower()
    )
    expected = [{"self_reported_skills": [heard, valid]}] if repair == "valid" else []
    assert [patch["changes"] for patch in core.patches] == expected


def test_rejected_quote_cannot_authorize_another_call_in_the_same_reply() -> None:
    text = "Мне трудно самой начать встречу."
    invalid = {
        "skill": "speaking",
        "assessment": "weakness",
        "description": "начать встречи",
    }
    valid = dict(invalid, description="трудно самой начать встречу")

    class ExtraCall(Dialogue):
        @staticmethod
        def stream(delta: dict[str, Any], reason: str) -> httpx2.Response:
            if len(dialogue.requests) == 3:
                delta["content"] += json.dumps({"skills": [valid]})
            return Dialogue.stream(delta, reason)

    core = ProfileAPI()
    dialogue = ExtraCall({"для работы": "work"}, reports={text: {"skills": [invalid]}})
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        assert "Не удалось подтвердить" in send(api, "2", text)
    assert len(dialogue.requests) == 3
    assert not core.patches


@pytest.mark.parametrize(
    "report",
    [
        {"declined": ["strength", "weakness"], "skip_quote": None},
        {"declined": ["weakness"], "skip_quote": "Не хочу обсуждать навыки."},
        {"trial_intent": "decline", "trial_quote": "Не хочу"},
    ],
)
def test_explicit_skill_refusal_closes_only_skills(report: dict[str, Any]) -> None:
    intro = "Для работы, с нуля."
    decline = "Не хочу обсуждать навыки."
    dialogue = Dialogue(
        reports={
            intro: {"category": "work", "level": "from_scratch"},
            decline: report,
        }
    )
    core = ProfileAPI()
    dialogue.readings[intro] = {"level_quote": "с нуля"}
    dialogue.readings[decline] = {
        "trial_intent": None,
        "declined": ["strength", "weakness"],
        "skip_quote": decline,
    }
    with application(core, dialogue) as api:
        send(api, "1", intro)
        assert facts(dialogue)["step"] == "weakness"
        writes = len(core.patches)
        send(api, "2", decline)
        assert facts(dialogue)["step"] == "offer_trial"
        assert dialogue.requests[-2]["response_format"] == {"type": "json_object"}
    with application(core, dialogue) as api:
        send(api, "3", "/start")
    assert len(core.patches) == writes
    assert facts(dialogue)["questions"] == {
        "level": "answered",
        "experience": "skipped",
        "weakness": "declined",
        "strength": "declined",
    }
    assert facts(dialogue)["trial"] == "offered"


@pytest.mark.parametrize(
    ("skill", "quote", "expected"),
    [
        ("writing", "трудно писать письма", "offer_trial"),
        ("reading", "трудно читать письма", "offer_trial"),
        ("writing", "трудно вести переписку", "weakness"),
    ],
)
def test_quoted_difficulty_outside_core_skill_list_survives_restart(
    skill: str, quote: str, expected: str
) -> None:
    text = "У меня B2, трудно писать письма, трудно читать письма. Как ты поможешь?"
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            text: {
                "level": "B2",
                "skills": [
                    {"skill": skill, "assessment": "weakness", "description": quote}
                ],
            }
        },
    )
    core = ProfileAPI()
    dialogue.readings[text] = {"act": "question"}
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", text)
        assert facts(dialogue)["step"] == "reply"
    with application(core, dialogue) as api:
        send(api, "3", "/start")
    assert [patch["changes"] for patch in core.patches] == [
        {"self_reported_cefr": "B2"}
    ]
    assert facts(dialogue)["step"] == expected
    assert facts(dialogue)["trial"] == "intro"
    assert facts(dialogue)["self_reported_skills"] == []


@pytest.mark.parametrize(
    ("statement", "quote"),
    [
        ("теряю нить при смене темы", "теряю нить"),
        ("не смогу описать симптомы врачу", "не смогу описать симптомы врачу"),
        ("боюсь перепутать адрес доставки", "боюсь перепутать адрес доставки"),
        ("не знаю, как возразить", "не знаю, как возразить"),
        ("сложнее всего уточнить цену", "сложнее всего уточнить цену"),
    ],
)
def test_situational_obstacle_needs_no_guessed_language_skill(
    statement: str, quote: str
) -> None:
    text = f"У меня B1, я {statement}"
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            text: {
                "level": "B1",
                "skills": [
                    {
                        "skill": "other",
                        "assessment": "weakness",
                        "description": quote,
                    }
                ],
            }
        },
    )
    core = ProfileAPI()
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", text)
    assert [patch["changes"] for patch in core.patches] == [
        {"self_reported_cefr": "B1"}
    ]
    assert facts(dialogue)["step"] == "offer_trial"
    assert facts(dialogue)["trial"] == "intro"


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        ("У меня B1. Веду экскурсии по городу.", "Веду экскурсии по городу"),
        ("У меня B1. Хочу выступать на конференциях.", "Хочу выступать"),
        ("У меня B1. Про трудности не хочу говорить.", "не хочу говорить"),
        ("У меня B1. Неверно, я не теряю нить.", "теряю нить"),
        ("У меня B1. Боюсь летать.", "Боюсь летать"),
        ("У меня B1. Не смогу прийти в среду.", "Не смогу прийти в среду"),
        ("У меня B1. Уже не боюсь перепутать этажи.", "боюсь перепутать этажи"),
        ("У меня B1. Стало не сложнее.", "сложнее"),
        ("У меня B1. Не знаю, какой будет график.", "Не знаю, какой будет график"),
    ],
)
def test_a_verbatim_context_fragment_is_not_a_difficulty(text: str, quote: str) -> None:
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            text: {
                "level": "B1",
                "skills": [
                    {"skill": "other", "assessment": "weakness", "description": quote}
                ],
            }
        },
    )
    dialogue.readings[text] = {"rejected": ["skills"]}
    with application(ProfileAPI(), dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", text)
    assert facts(dialogue)["questions"].get("weakness") != "answered"
    assert facts(dialogue)["step"] != "offer_trial"


def test_corrected_obstacle_after_a_question_does_not_trigger_a_trial() -> None:
    initial = "Английский B1, я теряю нить на встречах. Можно говорить медленно?"
    correction = "Точнее, я не теряю нить. Просто такие встречи редкие."
    obstacle = {"skill": "other", "assessment": "weakness", "description": "теряю нить"}
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            initial: {"level": "B1", "skills": [obstacle]},
            correction: {"skills": [obstacle]},
        },
    )
    core = ProfileAPI()
    dialogue.readings[initial] = {"act": "question"}
    dialogue.readings[correction] = {"rejected": ["skills"]}
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", initial)
        assert facts(dialogue)["step"] == "reply"
    with application(core, dialogue) as api:
        send(api, "3", correction)
    assert facts(dialogue)["step"] == "weakness"
    assert facts(dialogue)["trial"] == "intro"
    assert facts(dialogue)["self_reported_skills"] == []


def test_quoted_feedback_followed_by_inability_is_a_current_obstacle() -> None:
    text = "У меня B2. Мне пишут, что мысли скачут, а я не понимаю, где именно."
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            text: {
                "level": "B2",
                "skills": [
                    {
                        "skill": "other",
                        "assessment": "weakness",
                        "description": "мысли скачут",
                    }
                ],
            }
        },
    )
    core = ProfileAPI()
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", text)
    assert facts(dialogue)["step"] == "offer_trial"
    assert facts(dialogue)["trial"] == "intro"
    assert facts(dialogue)["self_reported_skills"] == []


@pytest.mark.parametrize(
    ("skill", "target"),
    [("listening", "аудирование"), ("reading", "чтение"), ("writing", "письмо")],
)
def test_wish_leaves_room_for_level_correction_and_real_difficulty(
    skill: str, target: str
) -> None:
    wish = f"У меня B1, хочу подтянуть {target}."
    difficulty = "На лекции я теряю нить рассказа"
    report = {
        "skill": "listening",
        "assessment": "weakness",
        "description": "теряю нить рассказа",
    }
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            wish: {
                "level": "B1",
                "skills": [
                    {"skill": skill, "assessment": "weakness", "description": target}
                ],
            },
            "Поправка, у меня B2": {"level": "B2"},
            difficulty: {"skills": [report]},
        },
    )
    core = ProfileAPI()
    dialogue.readings[wish] = {"rejected": ["skills"]}
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", wish)
        assert facts(dialogue)["step"] != "offer_trial"
        assert facts(dialogue)["questions"].get("weakness") != "answered"
    with application(core, dialogue) as api:
        send(api, "3", "Поправка, у меня B2")
        assert facts(dialogue)["trial"] == "intro"
        assert facts(dialogue)["self_reported_skills"] == []
        send(api, "4", difficulty)
    assert [patch["changes"] for patch in core.patches] == [
        {"self_reported_cefr": "B1"},
        {"self_reported_cefr": "B2"},
        {"self_reported_skills": [report]},
    ]
    assert facts(dialogue)["step"] == "offer_trial"


@pytest.mark.parametrize(
    ("situation", "result", "expected"),
    [
        ("Оставил голосовое", "пришлось повторить всё по буквам", "offer_trial"),
        ("«Оставил голосовое»", "«пришлось повторить всё по буквам»", "offer_trial"),
        (
            "Оставил голосовое, пришлось повторить",
            "пришлось повторить всё по буквам",
            "offer_trial",
        ),
        ("Оставил голосовое", "пришлось просить о помощи", "weakness"),
        ("Записал сообщение", "пришлось повторить всё по буквам", "weakness"),
        ("Оставил голосовое", "Оставил голосовое", "weakness"),
    ],
)
def test_unsuccessful_attempt_is_not_a_skill_assessment(
    situation: str, result: str, expected: str
) -> None:
    text = "У меня B1. Оставил голосовое, пришлось повторить всё по буквам."
    core = ProfileAPI()
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            text: {
                "level": "B1",
                "experience": situation.strip("«»"),
                "setback_quote": result.strip("«»"),
            }
        },
    )
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", text)
        assert facts(dialogue)["step"] == expected
        assert facts(dialogue)["trial"] == "intro"
        assert facts(dialogue)["self_reported_skills"] == []


@pytest.mark.parametrize(
    ("scene", "interpretation", "joiner", "expected"),
    [
        (
            "Меня просили перенести встречу",
            "я решил, что её отменили",
            ", а ",
            "offer_trial",
        ),
        (
            "Меня просили перенести встречу",
            "я решила, что её отменили",
            ", ",
            "offer_trial",
        ),
        ("Меня просили перенести встречу", "я поняла всё сразу", ", ", "strength"),
        (
            "Меня просили отменить встречу",
            "я решил, что её отменили",
            ", а ",
            "strength",
        ),
        (None, "я решил, что её отменили", ", а ", "strength"),
    ],
)
def test_contrasting_interpretation_needs_the_original_request(
    scene: str | None, interpretation: str, joiner: str, expected: str
) -> None:
    text = f"Меня просили перенести встречу{joiner}{interpretation}."
    core = ProfileAPI()
    core.profile["self_reported_cefr"] = "B2"
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            text: {
                "experience": scene,
                "skills": [
                    {
                        "skill": "other",
                        "assessment": "weakness",
                        "description": interpretation,
                    }
                ],
            }
        },
    )
    if (
        not scene
        or scene == "Меня просили отменить встречу"
        or interpretation == "я поняла всё сразу"
    ):
        dialogue.readings[text] = {"rejected": ["skills"]}
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        send(api, "2", text)
        assert facts(dialogue)["step"] == expected
        assert facts(dialogue)["self_reported_skills"] == []


def test_score_and_lack_of_attempt_leave_room_for_a_specific_difficulty() -> None:
    intro = "Для учёбы. По чтению пока 60 баллов."
    detail = "Занимался в группе, но настоящий тест пока не проходил. У меня B2."
    obstacle = "Сложно понять, к какому абзацу относится заголовок."
    dialogue = Dialogue(
        reports={
            intro: {
                "category": "study",
                "skills": [
                    {
                        "skill": "reading",
                        "assessment": "weakness",
                        "description": "пока 60 баллов",
                    }
                ],
            },
            detail: {
                "experience": "Занимался в группе",
                "setback_quote": "настоящий тест пока не проходил",
                "level": "B2",
            },
            obstacle: {
                "skills": [
                    {
                        "skill": "reading",
                        "assessment": "weakness",
                        "description": obstacle,
                    }
                ],
            },
        }
    )
    dialogue.readings[intro] = {"rejected": ["skills"]}
    dialogue.readings[detail] = {"rejected": ["setback"]}
    with application(ProfileAPI(), dialogue) as api:
        send(api, "1", intro)
        assert "weakness" not in facts(dialogue)["questions"]
        send(api, "2", detail)
        assert facts(dialogue)["step"] == "weakness"
        send(api, "3", obstacle)
        assert facts(dialogue)["step"] == "offer_trial"


def test_story_answers_the_difficulty_question_without_asking_for_a_strength() -> None:
    core = ProfileAPI()
    core.profile["self_reported_cefr"] = "B1"
    text = "Я объяснил дорогу, но гость ушёл в другую сторону."
    dialogue = Dialogue(
        {"для работы": "work"},
        reports={
            text: {
                "experience": "Я объяснил дорогу",
                "setback_quote": "гость ушёл в другую сторону",
            }
        },
    )
    with application(core, dialogue) as api:
        send(api, "1", "для работы")
        assert facts(dialogue)["step"] == "weakness"
        send(api, "2", text)
        assert facts(dialogue)["step"] == "offer_trial"
        assert facts(dialogue)["self_reported_skills"] == []
        assert "strength" not in facts(dialogue)["questions"]
