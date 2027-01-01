"""Reproduce the invitation and time regression against disposable Core and Agent."""

import argparse
import asyncio
import json
from datetime import UTC, datetime

from pydantic import SecretStr
from verification.conversation.fixture import sandbox
from verification.tg32.integration import Bridge

from speaky_agent.infrastructure.clients.openrouter.client import OpenRouter
from speaky_agent.runtimes.livekit.session import LiveKit

NOW = datetime(2030, 1, 1, 22, 30, tzinfo=UTC)
START = datetime(2030, 1, 2, 15, tzinfo=UTC)
INVITE = (
    "Тогда не обязательно искать слабое место заранее) Давай попробуем пообщаться на пробном уроке?"
)
PROPOSAL = "Тебе подойдёт 2 января в 18:00 по Москве?"


def record(kind, answer):
    return {
        "kind": kind,
        "output": answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False),
    }


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--live",
        action="store_true",
        help="Fix only the invitation and clock, run the other calls via Sol",
    )
    live = parser.parse_args().live
    async with sandbox() as lab:
        student = await lab.register()
        bridge = Bridge("gpt-6.2-sol" if live else "synthetic", offline=not live)
        model = LiveKit(
            OpenRouter(SecretStr("local-bridge"), bridge.model, 90 if live else 15, 0, bridge),
            now=lambda: NOW,
        )

        accepted_ids = []

        async def send(text, facts, reply=None, topic=None, *, act="ordinary", time="none"):
            if live:
                bridge.replay = [record("reply", INVITE)] if reply == INVITE else []
            else:
                reading = dict(
                    act=act,
                    trial_intent=facts.get("trial_intent"),
                    trial_quote=facts.get("trial_quote"),
                    time=time,
                    rejected=[],
                )
                bridge.replay = [record("extraction", facts), record("verification", reading)]
                if time == "confirm":
                    bridge.replay.append(
                        record(
                            "booking",
                            {
                                "name": "schedule_trial_lesson",
                                "arguments": {
                                    "starts_at": START.isoformat(),
                                    "timezone": "Europe/Moscow",
                                },
                            },
                        )
                    )
                if reply:
                    check = dict(safe=True, topic=topic, quote=reply)
                    if topic == "confirm_time":
                        check.update(
                            proposed_at="2030-01-02T18:00:00+03:00", proposed_zone="Europe/Moscow"
                        )
                    bridge.replay.extend([record("reply", reply), record("inspection", check)])
            bridge.calls.clear()
            row = await lab.turn(student, text, model, now=model.now)
            accepted_ids.extend(row["message_ids"])
            assert not bridge.replay
            if reply:
                assert not row["lesson"]
                assert row["messages"] == bridge.calls[-2]["output"].split("\n\n")
                if not live or reply == INVITE:
                    assert row["reply"] == reply
                inspected = json.loads(bridge.calls[-1]["output"])
                assert inspected["safe"] and inspected["topic"] == topic
            print(json.dumps({"input": text, **row}, ensure_ascii=False, default=str), flush=True)
            return row

        offer = await send(
            "Для путешествий. Не знаю, что хуже получается.",
            dict(category="travel", goal_quote="Для путешествий"),
            INVITE,
            "trial",
        )
        assert offer["asked"] == ["trial"] and offer["trial"] == "offered"
        yes = await send(
            "да давай",
            dict(trial_intent="accept", trial_quote="да давай"),
            "Когда удобно?",
            "schedule",
        )
        assert yes["trial"] == "consented"
        await send(
            "А сейчас?",
            {},
            "Из чата начать звонок нельзя. Во сколько удобно позже и в каком часовом поясе?",
            "schedule",
            act="now",
        )
        await send(
            "18 00 мск",
            dict(
                schedule=dict(
                    clock="18:00",
                    clock_quote="18 00",
                    period="24h",
                    timezone="Europe/Moscow",
                    zone_quote="мск",
                )
            ),
            PROPOSAL,
            "confirm_time",
            time="choice",
        )
        booked = await send("да", dict(confirm_time_quote="да"), time="confirm")
        assert "02.01.2030 в 18:00 (Europe/Moscow)" in booked["reply"]
        bridge.calls.clear()
        repeated = await lab.turn(student, "да", model, now=model.now)
        accepted_ids.extend(repeated["message_ids"])
        assert len(accepted_ids) == len(set(accepted_ids))
        assert not bridge.calls and repeated["booking"] == booked["booking"]
        assert booked["message_ids"] == [booked["final_message_id"]]
        assert not repeated["final_message_id"]
        print(json.dumps({"input": "да", **repeated}, ensure_ascii=False, default=str))
        async with lab.seed.transaction() as db:
            rows = await db.execute(
                """SELECT l.id, l.starts_at, l.timezone, l.duration_minutes, count(o.operation_id)
                FROM core.lessons l LEFT JOIN core.trial_operations o ON o.lesson_id=l.id
                WHERE l.student_id=%s GROUP BY l.id""",
                (student,),
            )
            (lesson,) = await rows.fetchall()
            assert str(lesson[0]) == booked["booking"]["lesson_id"]
            assert lesson[1:] == (START, "Europe/Moscow", 20, 1)
        async with lab.agent.transaction() as db:
            rows = await db.execute(
                """SELECT array_agg(m.message_id ORDER BY m.sequence_no),
                       array_agg(m.message_id) FILTER (WHERE m.workflow_completed_at IS NOT NULL)
                FROM agent.messages m JOIN agent.text_turns t ON m.turn_id=t.id
                WHERE t.student_id=%s AND m.role='assistant' AND m.delivery_status='accepted'""",
                (student,),
            )
            assert await rows.fetchone() == (accepted_ids, [booked["final_message_id"]])
        print("PASS one Core lesson, one operation,", len(accepted_ids), "accepted messages, one completion", lesson)


if __name__ == "__main__":
    asyncio.run(main())
