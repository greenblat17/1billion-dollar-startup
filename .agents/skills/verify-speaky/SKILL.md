---
name: verify-speaky
description: "Проверяй Speaky на работающих сервисах по AC задачи. Выбери диалог Telegram, знакомство, запись Trial, вход в Mini App или звонок LiveKit с восстановлением, End и чтением истории."
---

# Проверка Speaky

Выбери сценарий по AC и Verification задачи в [карте функций](features/README.md).
Сборку, линтеры, типы, контракты и нативные тесты проверяй отдельно через
[`make -C speaky verify`](../../../speaky/README.md#проверки). Обязательный CI и независимое ревью TG-16 сохраняются.

Для сравнения качества знакомства начни с [офлайн-проверки TG-32](features/conversation.md). Платный запуск вынесен из обычной проверки доставки и CI.

## Launch

Работай из корня чистого checkout проверяемого SHA. Повторяй Doctor перед каждым изолированным запуском и после сбоя.
Для TG-41 открой [проверку звонка](features/voice.md). В ней есть отдельные команды для
[записи и Mini App](features/voice.md#вход-из-подтверждения), двух запусков
`VOICE_OUT=… sh speaky/verification/voice/lifecycle.sh -x` и условия внешних проверок.
Платные вызовы, отправку в Telegram и запись экрана выполняй только с разрешения владельца.

Ниже Launch, Drive, Evidence и Cleanup относятся к текстовому диалогу.
В одной оболочке создай каталог вне checkout и запусти обычный режим. При ошибке создания каталога остановись.

```sh
out=$(mktemp -d /tmp/verify-speaky.XXXXXXXX) &&
env -u COMPOSE_COMPATIBILITY uv run --no-project --python 3.12.10 python speaky/verification/telegram/run.py --out "$out"
```

Каждый вызов `run.py` выполняет весь цикл до очистки. Запиши имя проекта из первой строки,
путь JSON и код выхода. Драйвер собирает Core и Agent из checkout, создаёт для каждого проекта
внутреннюю сеть, том PostgreSQL, TLS-сертификат и ключи. Порты на хосте не публикуются. Не нужны
`make up`, локальный `.env`, ручной seed или реальные токены.

## Doctor

Проверь среду без запуска сервисов. На Mac при необходимости сначала выполни
`export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH" DOCKER_CONTEXT=desktop-linux`.

```sh
unset PYTHONOPTIMIZE
git status --porcelain
git rev-parse HEAD
uv --version
uv python find --offline --no-project 3.12.10
openssl req -help 2>&1 | grep -- -addext
docker context show
docker version
docker compose version
test -w /tmp
```

Проверь, что статус Git пуст, HEAD совпадает с проверяемым SHA, OpenSSL поддерживает
`-addext`, а локальный Docker с Compose v2 видит checkout и временные файлы. Если обязательная зависимость недоступна,
укажи `BLOCKED`, команду и причину.

Внутри текстового запуска Compose ждёт готовности PostgreSQL, успешной миграции и ответа
`/health/ready` от Agent и Core до старта poll и worker. После запуска сверь
`revision`, `versions`, `resources` и три записи `history` по Evidence.
Драйвер ждёт историю 60 с после старта. Лимит одной команды Compose — 600 с,
прочих подпроцессов — 90 с. При таймауте сохрани `reason` и проверь Cleanup.

## Drive

Для проверки повторяемости запусти [тот же диалог](features/text-dialogue.md) в режиме совместимости.
Отдельно проверь неверное ожидание. Запускай команды по одной, фиксируй код каждой.

```sh
COMPOSE_COMPATIBILITY=1 uv run --no-project --python 3.12.10 python speaky/verification/telegram/run.py --out "$out"
env -u COMPOSE_COMPATIBILITY uv run --no-project --python 3.12.10 python speaky/verification/telegram/run.py --out "$out" --case wrong-expectation
```

Оба `dialogue` должны дать код 0 и `PASS`. Сравни проекты, имена ресурсов,
`student_id`, `chat` и `fact` — у каждого запуска свои.
Для `wrong-expectation` нужны код 1, `FAIL`, `reason` с `Expected pet name wrong`
и правильная кличка в последнем ответе. Любая другая причина или `BLOCKED` не подтверждает этот контроль.

## Evidence

После завершения открой отчёты командой `cat "$out"/tg11-*.json`.

- Сверь `project` с первой строкой вывода, `case` с командой, `revision` с HEAD. В `history` у одного ученика три `update_id` от 1 до 3. Для каждого проследи `request_id`, задания River, `agent_turn_id`, `message_id` и `delivery_id`.
- Сравни реплики `student` с нарастающей историей в `model_inputs`, `assistant` с `telegram[].text`, `external_id` с `telegram[].message_id`. Проверь чат и `outcome=accepted`.
- Требуй `delivery_ack_404=0`, `receipt_status=confirmed` и `delivery_job_state=completed` для всех трёх отправок.
  Сверь значения `agent_delivery_id`, `agent_outcome` и `agent_external_id` с соответствующими полями Core без префикса `agent_`.
  Подтверждение Telegram не доказывает прочтение учеником.

В [отчёт PR](../../../speaky/docs/verification-evidence.md) внеси по AC источник, SHA, команду,
версии, ожидание и факт, код, ID и ссылку на очищенный от секретов артефакт. До очистки временного каталога скопируй JSON в постоянный каталог доказательств вне checkout.

## Cleanup

После попытки сборки даже при ошибке драйвер выполняет `down -v --timeout 3` для своего проекта,
удаляет теги сборки и проверяет остатки. Требуй `cleanup=verified` и читаемый JSON
после каждого прогона. Для независимой проверки тегов из `resources.image`
выполни команды ниже. Ожидай пустой вывод для обоих тегов каждого проекта.

```sh
for report in "$out"/tg11-*.json; do
    project=$(basename "$report" .json)
    docker image ls -q "$project-core:latest"
    docker image ls -q "$project-agent:latest"
done
```

При обрыве сверяй ресурсы по метке `com.docker.compose.project` с именем из первой строки. Удаляй только свои.
Без отчёта или подтверждения очистки не засчитывай прогон.

## Helpers

[Драйвер и диагностика](../../../speaky/verification/telegram/README.md) ·
[run.py](../../../speaky/verification/telegram/run.py) ·
[Compose](../../../speaky/verification/telegram/compose.yaml) ·
[HTTPS-стенд](../../../speaky/verification/telegram/boundary.py) ·
[история READ ONLY](../../../speaky/verification/telegram/history.sql)
