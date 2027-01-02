from speaky_agent.domain.turn import Reply


def telegram_messages(draft: str) -> list[Reply]:
    replies: list[Reply] = []
    lines: list[str] = []
    for line in draft.replace("\r\n", "\n").split("\n"):
        if line.strip():
            lines.append(line)
        elif lines:
            replies.append(Reply("\n".join(lines).strip()))
            lines.clear()
    if lines:
        replies.append(Reply("\n".join(lines).strip()))
    return replies
