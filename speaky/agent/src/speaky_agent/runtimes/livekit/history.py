from typing import Any, Protocol

from livekit.agents import llm

from speaky_agent.domain.profile import StudentContext


class _Formatter(Protocol):
    def to_provider_format(
        self, format: str, **kwargs: Any
    ) -> tuple[list[dict[str, Any]], Any]: ...


class ProviderHistory(llm.ChatContext):
    def to_provider_format(
        self, format: str, **kwargs: Any
    ) -> tuple[list[dict[str, Any]], Any]:
        def serialize(context: _Formatter) -> tuple[list[dict[str, Any]], Any]:
            return context.to_provider_format(format, **kwargs)

        if format != "openai":
            return serialize(llm.ChatContext(self.items))
        seen: set[str] = set()
        messages: list[dict[str, Any]] = []
        start = 0
        for index, item in enumerate(self.items):
            if item.type != "function_call":
                continue
            if item.call_id in seen:
                messages.extend(serialize(llm.ChatContext(self.items[start:index]))[0])
                start = index
                seen.clear()
            seen.add(item.call_id)
        messages.extend(serialize(llm.ChatContext(self.items[start:]))[0])
        return messages, None


def restored_chat(context: StudentContext) -> llm.ChatContext:
    chat = llm.ChatContext()
    for item in context.history:
        chat.add_message(role=item.role, content=item.text)
        for exchange in item.exchanges:
            chat.items.extend(
                [
                    llm.FunctionCall(
                        name=exchange.call.name,
                        call_id=exchange.call.call_id,
                        arguments=exchange.call.arguments,
                    ),
                    llm.FunctionCallOutput(
                        name=exchange.call.name,
                        call_id=exchange.call.call_id,
                        output=exchange.output,
                        is_error=False,
                    ),
                ]
            )
    return chat
