# Проверьте два текстовых хода через Telegram Bot API

Нужны Git, Docker с Compose v2, OpenSSL с `req -addext` и uv с Python 3.12.10.
Запускайте из корня чистого checkout. Укажите доступный для записи каталог вне checkout.

```sh
uv run --no-project --python 3.12.10 python speaky/verification/telegram/run.py --out /tmp/tg11-reports
```

Повторите команду с `COMPOSE_COMPATIBILITY=1` перед `uv`.
Каждый запуск создаёт собственный проект Compose с внутренней сетью,
томом PostgreSQL и одноразовыми ключами. Порты на хосте не открываются.
Образы Core и Agent собираются из checkout. Используйте локальный Docker с доступом
к каталогу репозитория и временным файлам. Ключи Telegram и OpenRouter не нужны.

## Проверьте результат

Откройте два файла `tg11-*.json` по путям из вывода. У обоих должен быть статус
`PASS`, код выхода 0 и `cleanup=verified`. Сверьте разные имена ресурсов в
`resources`, идентификаторы учеников и случайные клички питомцев.
В обоих режимах `resources.image` содержит теги `<project>-core:latest` и
`<project>-agent:latest`. После очистки `docker image ls -q <тег>` для каждого
из них должен вернуть пустой вывод.

1. В `history` найдите регистрацию через `/start`, сообщение с кличкой и вопрос без клички.
   Запрос [history.sql](history.sql) выполняется в транзакции `READ ONLY`.
   Он связывает обновление Core, три задания River, запрос и ход Agent,
   сохранённые реплики и доставку по их идентификаторам.
2. Сравните `model_inputs` с историей. Это пользовательские реплики из запросов
   настоящего Agent через LiveKit Agents к тестовому OpenRouter.
   Для ответа на вопрос модель извлекает кличку из предыдущей реплики в запросе.
3. Сверьте `telegram` с ответами Agent и внешними ID в Core.
   Тестовый HTTPS-сервер выдаёт следующий update после `sendMessage`.
   Сетевые имена Telegram и OpenRouter указывают на этот сервер только внутри проекта.
4. Убедитесь, что `delivery_ack_404=0`. Для каждого ответа ожидайте `receipt_status=confirmed`
   и `delivery_job_state=completed`. Сверьте `agent_delivery_id`, `agent_outcome` и `agent_external_id`
   с `delivery_id`, `outcome` и `external_id` в Core. Telegram принял сообщение. Прочтение неизвестно.

## Проверьте диагностику

Выполните каждую команду отдельно. Ожидайте код выхода 1, статус `FAIL`
и сохранённый отчёт с `cleanup=verified`.

```sh
uv run --no-project --python 3.12.10 python speaky/verification/telegram/run.py --out /tmp/tg11-reports --case disconnect
uv run --no-project --python 3.12.10 python speaky/verification/telegram/run.py --out /tmp/tg11-reports --case unreadable
uv run --no-project --python 3.12.10 python speaky/verification/telegram/run.py --out /tmp/tg11-reports --case wrong-expectation
```

| Случай | Что сверить |
| --- | --- |
| `disconnect` | Соединение закрыто до ответа на `getUpdates`. Core сообщает `getUpdates transport failed`. |
| `unreadable` | Telegram вернул HTTP 200 и некорректный JSON. Core сообщает `getUpdates decode failed`. |
| `wrong-expectation` | Правильная кличка в ответе отличается от ожидаемой `wrong`. Причина содержит `Expected pet name wrong`. |

Для первых двух случаев сравните `injected` из журнала HTTPS-сервера и `observed`
из журнала Core. Отсутствие обязательного инструмента даёт `BLOCKED`.
При аварийном прерывании проверьте ресурсы по имени проекта из первой строки вывода.
Штатная очистка удаляет контейнеры, сеть, том и локальные теги сборки этого запуска.
JSON остаётся в указанном каталоге.

Сценарий проверяет передачу контекста с управляемой моделью. Качество ответов
реальной модели, голос, onboarding и реальный Telegram в него не входят.


## Семейное приглашение TG-32

Из корня репозитория запустите
`uv run --no-project --python 3.12.10 python speaky/verification/telegram/run.py --case family --out /tmp/tg32-reports`.

[Сценарий](family.json) задаёт пять входящих сообщений и управляемые ответы провайдера.
Сервер отвечает отдельно на извлечение и проверку данных, генерацию и проверку черновика.
В `history` поле `question_topic` должно содержать `trial` на сообщении с приглашением.
Драйвер сравнивает каждый сгенерированный ответ с текстом, который получил Bot API.
Для «да» он проверяет восстановление приглашения и согласие. После выбора времени
он сверяет запись в Core с датой исходной реплики по Москве и с финальным сообщением.
Третья реплика Саши разделена пустой строкой. Ожидаются два вызова `sendMessage`
с одной парой `request_id` и `agent_turn_id`, позициями 0 и 1 и разными идентификаторами
сообщений и доставок. Приглашение находится во второй части. На следующем ходу
провайдер проверяет обе части в истории. В отчёте должны быть один урок,
шесть подтверждённых доставок и время завершения
знакомства только на последней реплике. Telegram и провайдер модели имитируются.
