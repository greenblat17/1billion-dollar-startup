# Новый Speaky

Начни с [индекса документации](docs/README.md). Инструкции для coding-агентов находятся в [AGENTS.md](AGENTS.md).

| Каталог | Назначение |
| --- | --- |
| [docs](docs/) | Продуктовая и архитектурные спецификации, план миграции и инженерный стандарт |
| [core](core/) | Core и его публичные контракты |
| [agent](agent/) | AI Agent Service |
| [mini-app](mini-app/README.md) | Telegram Mini App и HTTPS-стенд звонка |
| [infra](infra/) | Конфигурация окружений |
| [verification](verification/) | Проверки на стыках компонентов |

Удали `.gitkeep` из каталога, когда в нём появится первый содержательный файл.

## Локальный запуск

Для диалога через очереди Core и HTTP Agent выбери [изолированный сценарий
или выделенного бота с OpenRouter](verification/telegram/README.md).
Ниже описан запуск базовых сервисов без Telegram.

Нужны Docker с Compose v2, Make, OpenSSL и curl. Из корня чистого checkout выполни
`cd speaky`, затем один раз `make env`. Команда создаёт локальный `.env` по
[шаблону](.env.example) со случайными паролями и ключом LiveKit. Существующий
файл сохраняется. Используй 64 шестнадцатеричные цифры для каждого секрета.
Если порты заняты, измени их в `.env` до запуска.

```sh
make up
make health
make logs
docker compose run --rm --no-deps migrate
make down
```

`make up` собирает образы, поднимает PostgreSQL 17 с pgvector 0.8.1,
LiveKit 1.9.9 и оба API. Compose ждёт готовности БД. Одноразовый процесс
`migrate` применяет Goose до запуска Core. Повторный запуск сохраняет версию.
`make health` показывает состояние контейнеров и запрашивает готовность обоих API.
`make down` сохраняет именованный том проекта. Роли и пароли задаются только
при создании БД. Сохрани исходный `.env` для повторного подключения.

| Сервис | Адрес по умолчанию | Проверка |
| --- | --- | --- |
| Agent | http://127.0.0.1:18000 | Готов после асинхронного `SELECT 1`. Тайм-аут подключения и запроса вместе составляет 2 с |
| Core | http://127.0.0.1:18080 | Готов, когда БД доступна, таблица `core.river_job` существует и применена миграция, указанная в [`requiredVersion`](core/migrations/migrations.go#L18) |
| LiveKit | http://127.0.0.1:17880 | RoomService.ListRooms с ключом local и LIVEKIT_SECRET |
| PostgreSQL | postgres:5432 во внутренней сети | База speaky, отдельные роли agent и core |

Оба API отвечают на `GET /health/live` кодом 200 независимо от БД.
`GET /health/ready` возвращает 200 при готовности и 503 при отказе.
После восстановления БД следующий успешный запрос возвращает 200.
LiveKit не участвует в проверке Agent. Здесь проверяется только API LiveKit.

### Контекст ученика для Agent

Для отдельного HTTPS-входа Core задай все пять переменных. Без них работает только HTTP-порт проверок состояния. Частичная конфигурация останавливает запуск.

- `CORE_CONTEXT_ADDR` задаёт адрес и порт в приватной сети.
- `CORE_TLS_CERT_FILE` и `CORE_TLS_KEY_FILE` указывают на файлы сертификата и ключа, доступные процессу Core.
- `AGENT_TO_CORE_TOKEN` передавай через окружение из хранилища секретов.
- `CORE_CONTEXT_TIMEOUT` задаёт положительную длительность Go для чтения запроса и обращения к БД. Бюджет записи ответа учитывает оба этапа. Численные параметры согласуются в TG-07.

Agent вызывает [GET Student Context](core/api/openapi/text-v1.yaml) с Bearer-токеном, X-Correlation-ID и X-Student-ID из доверенного turn. /start передаёт в Go только проверенный ingress. В TG-08 [приём сообщений через long polling](core/README.md#приём-сообщений-telegram) и обработчик River запускаются отдельно.

Перед записью цели Agent регистрирует право через `PUT /internal/core/v1/students/{student_id}/execution` с действием `register`. Для `renew` и `release` используй тот же маршрут. Передавай подтверждённый срок в UTC с точностью до микросекунды. Для каждой команды нужен собственный стабильный `operation_id`. Повтор возвращает исходное подтверждение и не восстанавливает отозванное право.

`PUT /internal/core/v1/students/{student_id}/goal` принимает одну категорию из `GoalCategory`, исходную фразу и зарегистрированное право. После потери ответа прочитай исходный результат через `GET /internal/core/v1/operations/{operation_id}`. Текущая цель в Student Context может быть новее. Вызовы со стороны Agent входят в TG-14.

После изменения SQL, схемы БД или OpenAPI выполни `make generate` из `speaky/`. Для запуска тестов с временной БД используй `make verify-core`. [Ручной запуск Core](core/README.md).

### Проверка отказа и восстановления

`make smoke` запускает отдельный проект `speaky-test-<случайный суффикс>`
с динамическими портами, собственным томом и одноразовыми ключами. Сценарий
проверяет Core до миграции, повторный запуск Goose, pgvector, права ролей,
запрос к LiveKit, остановку LiveKit и PostgreSQL, восстановление данных,
неизменность процессов API и завершение Agent по SIGTERM. В конце он удаляет
только тестовый проект и его том. После принудительного прерывания сверь имя
из первой строки сценария с `docker compose ls -a`. Для сброса используй
`docker compose -p ИМЯ_ТЕСТОВОГО_ПРОЕКТА down -v --remove-orphans`
из каталога с локальным `.env`. Для обычного окружения используй `make down`.

## Проверки

[Качество знакомства с Сашей](verification/conversation/README.md) проверяем на синтетических диалогах. Офлайн-тесты входят в verify. Сравнение с реальными моделями запускаем отдельно с бюджетом.

Для полного прогона нужны Node.js 24, pnpm 10.12.4, Docker Compose v2 и [sqlc v1.20.0](https://github.com/sqlc-dev/sqlc/releases/tag/v1.20.0) в PATH. Проверь версию командой `sqlc version`. Установи Go версии из [core/go.mod](core/go.mod), uv 0.7.8 и Python из [agent/.python-version](agent/.python-version). Например, для установки uv через pipx используй `pipx install uv==0.7.8`. Из каталога `speaky/`:

```sh
uv python install "$(cat agent/.python-version)"
make verify-boundaries  # границы реального кода без Docker и sqlc
make verify
```

`make verify` запускает сборку, формат, lint, типы и нативные тесты из независимых временных копий Core и Agent. В CI checkout включает только `speaky/`. Позитивные и негативные fixtures используют те же настройки анализаторов. Негативный пример подтверждается ненулевым кодом и ожидаемой диагностикой.

Для диагностики используй `make verify-frontend`, `make verify-core`, `make verify-agent` или `make verify-fixtures`. Устрани причину первого отказа и повтори `make verify`. В GitHub Actions открой job **Speaky Verify** и скачай артефакт **speaky-verify**. Fixture Core содержит только тестовый файл. Колесо Agent исключает тесты.

`make audit` запускает pnpm audit, govulncheck и pip-audit по закреплённым зависимостям. CI запускает его еженедельно и по запросу. Любая находка или ошибка сканера делает audit красным. Подтверждённые High и Critical блокируют выпуск до исправления. Остальные находки разбирает владелец компонента. Для диагностики мёртвого кода Agent запусти `cd agent && uv sync --locked --no-install-project && uv run --no-sync vulture src tests`. Результат служит предупреждением. Deadcode выводит предупреждения для Core. Общая проверка включает `make smoke` и требует работающего Docker.

| Запуск | Проверки | Где искать |
| --- | --- | --- |
| CI и `make verify` | OpenAPI, TypeScript strict, ESLint, Prettier, Knip, Vitest, Vite, Playwright | [Mini App](mini-app/README.md) |
| CI и `make verify` | OpenAPI v1 [Core](core/api/openapi/text-v1.yaml) и [Agent](agent/openapi/text-v1.yaml), [общие примеры](verification/text/cases.json), интеграционные тесты Core и Agent | Job **Speaky Verify** |
| Отдельно | Сквозные сценарии текстового диалога, знакомства и записи на пробный урок | [Карта verify-speaky](../.agents/skills/verify-speaky/features/README.md) и [стенд Telegram](verification/telegram/README.md) |
| Отдельно | Оценки качества диалога TG-32 | [Офлайн-проверка и запуск с моделью](verification/conversation/README.md) |


### Границы и интеграционные тесты TG-21

`make verify-boundaries` проверяет границы модулей, а `make verify-fixtures` запускает [примеры нарушений](verification/boundaries/__init__.py). Обе команды работают без Docker.

В Go и Python запрещены комментарии, в том числе в тестах и проверочных скриптах. `GO-COMMENT` и `PY-COMMENT` показывают файл, строку и столбец. Исключения для Go — сгенерированные файлы, `//go:build` и `//go:embed`. В Python допускается заголовок зависимостей uv в `verification/text/verify.py`. Строковые литералы и docstring не считаются комментариями. Обоснования решений сохраняй в документации.

В Core правило `CORE-ENTITY` проверяет объявления `struct`, включая локальные и анонимные. Доменные данные размещай в `internal/<модуль>/entity`, данные обмена в `internal/<модуль>/dto`. HTTP-типы, зависящие от сгенерированного `studentapi`, живут в `students/handlers/dto`, чтобы сервисы не импортировали HTTP-контракт. Для инфраструктурных типов [проверка](verification/boundaries/core.go) разрешает конкретные пары пакета и имени на верхнем уровне. При добавлении нового адаптера добавь такую пару и проверь, что она не разрешает вложенные структуры. Правило пропускает `*_test.go` и файлы со стандартной отметкой Go о генерации.

В Agent [проверка размещения моделей](verification/boundaries/agent.py) обходит `agent/src/speaky_agent`. Диагностика `AGENT-DATACLASS` относится к `@dataclass`. Для моделей Pydantic, `TypedDict`, `NamedTuple` и функциональных объявлений действует `AGENT-MODEL`. Проверка учитывает явные импорты, псевдонимы и цепочки наследования между модулями. [Тесты](verification/test_verification.py) охватывают оба правила. Их запускают `verify-fixtures` и полный `verify`. Сами правила также работают в `verify-agent` и `verify-boundaries`.

Размещай доменные модели в `domain/`, прикладные входы и результаты в `dto/`, схемы LiveKit в `runtimes/livekit/dto/`, HTTP-контракты в `api/dto/` и `infrastructure/clients/<клиент>/dto.py`. Для настроек разрешены `Settings` и `TextSettings` на базе `BaseSettings` в `config.py`. Для технических dataclass проверка разрешает конкретные пары модуля и имени, например `Scope` в `services/scope.py`. Оба исключения действуют только на верхнем уровне модуля.

`verify-agent` и полный прогон проверяют [контракты импортов](agent/pyproject.toml) на реальных пакетах Agent.
В изолированной копии они добавляют каждый запрещённый импорт из [перечня TG-21](verification/boundaries/agent.toml) и сверяют диагностику.
Полный прогон также запускает [интеграционные тесты Agent](agent/tests/integration/) на одноразовой PostgreSQL 17.
На ревью проверь смысл операций, SQL, собранный динамически, и границы транзакций.

`make verify-core` проверяет генерацию во временной копии и запускает [интеграционные тесты](verification/postgres.py) на одноразовой PostgreSQL 17 под ролью `core`. Если `make generate` сообщает о лишних файлах, проверь их вручную.

Для PR с базой вне main запусти Speaky Engineering вручную через workflow_dispatch на ветке PR.
Сверь head_sha запуска с текущим head PR, результат Speaky Verify и артефакт speaky-verify.
После изменения head нужен новый запуск.
