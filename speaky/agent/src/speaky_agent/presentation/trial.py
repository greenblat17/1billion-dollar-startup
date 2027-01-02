from speaky_agent.domain.trial import Booking, Rejection, Schedule
from speaky_agent.domain.turn import Reply
from speaky_agent.dto.trial import TrialResult

UNCONFIRMED = TrialResult(
    "UNKNOWN", "Не могу подтвердить актуальное время пробного урока."
)
IN_PROGRESS = TrialResult("IN_PROGRESS", "Пробный урок уже идёт.")
UNRESOLVED = "Пока не удалось проверить запись на пробный урок. Повторить проверку можно через /start."


def _format_trial_time(schedule: Schedule) -> str:
    return f"{schedule.local_start:%d.%m.%Y в %H:%M} ({schedule.timezone})"


def time_proposal(schedule: Schedule) -> Reply:
    return Reply(f"Подойдёт {_format_trial_time(schedule)}?", schedule)


def rejection_reply(result: Rejection) -> TrialResult:
    if result == "TRIAL_USED":
        return TrialResult(
            result, "Пробный урок уже использован. Новую запись создать не могу."
        )
    if result == "LESSON_CONFLICT":
        return TrialResult(
            result, "Это время занято. Когда ещё удобно провести пробный урок?"
        )
    return TrialResult(
        result,
        "На это время записаться не получилось. Какие дата, время и часовой пояс подойдут?",
    )


def confirmed_reply(booking: Booking, schedule: Schedule) -> TrialResult:
    when = _format_trial_time(schedule)
    if booking.completed_at is not None:
        return TrialResult("CONFIRMED", f"Пробный урок запланирован на {when}.")
    if booking.final_message_id is not None:
        return TrialResult(
            "CONFIRMED", f"В расписании уже есть пробный урок на {when}."
        )
    return TrialResult(
        "CONFIRMED",
        f"Запись на пробный урок подтверждена! Встречаемся {when}.",
        confirmed_time=when,
    )
