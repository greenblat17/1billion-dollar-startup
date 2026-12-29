# Текстовый диалог

Ученик сообщает кличку питомца. На вопрос о питомце бот отвечает той же кличкой.

## Sub-features

- `start` — зарегистрироваться в личном чате.
- `tell` — сообщить кличку и получить ответ.
- `recall` — получить кличку в ответ на вопрос без подсказки.

## How to get to it (user POV)

Открой личный чат с ботом и отправь `/start`. После приветствия назови питомца.
Дождись ответа и задай вопрос в том же чате.

## Driving it with run.py

Preconditions:

- Выполни [Doctor](../SKILL.md#doctor) и создай `out` по [Launch](../SKILL.md#launch).
- Одна команда проводит все три шага автоматически. Если выполнил Launch целиком, открой его JSON.

```sh
env -u COMPOSE_COMPATIBILITY uv run --no-project --python 3.12.10 python speaky/verification/telegram/run.py --out "$out"
```

- **start** — `/start` → `Hello!`.
- **tell** — `My pet is named <fact>` → `I will remember.`. Возьми случайную кличку из `fact` отчёта.
- **recall** — `What is my pet's name?` → `Your pet is named <fact>`. В `model_inputs[2]` проверь три сообщения ученика по порядку, в `history[2].assistant` и `telegram[2].text` — одинаковый ответ.

## Gotchas

Тестовый HTTPS-сервер заменяет Telegram и OpenRouter. Прогон проверяет передачу контекста
через реальные Core и Agent. Качество модели, живой Telegram, onboarding, голос и Mini App
вне проверки. Отдельно сверь [подтверждение доставки](../SKILL.md#evidence).
