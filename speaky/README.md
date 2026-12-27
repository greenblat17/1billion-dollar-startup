# Новый Speaky

Начни с [индекса документации](docs/README.md). Инструкции для coding-агентов находятся в [AGENTS.md](AGENTS.md).

| Каталог | Назначение |
| --- | --- |
| [docs](docs/) | Продуктовая и архитектурные спецификации, план миграции и инженерный стандарт |
| [core](core/) | Core и его публичные контракты |
| [agent](agent/) | AI Agent Service |
| [mini-app](mini-app/) | Telegram Mini App |
| [infra](infra/) | Конфигурация окружений |
| [verification](verification/) | Проверки на стыках компонентов |

Удали `.gitkeep` из каталога, когда в нём появится первый содержательный файл.

## Локальный запуск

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
| Core | http://127.0.0.1:18080 | Готов при доступной БД, наличии схемы core и применённой миграции 2 |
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

Agent вызывает [GET Student Context](core/openapi/text-v1.yaml) с Bearer-токеном, X-Correlation-ID и X-Student-ID из доверенного turn. /start передаёт в Go только проверенный ingress. Запись цели и обработка webhook относятся к TG-13 и TG-08.

При прямом запуске `go test` задай `TG07_TEST_DATABASE_URL` с ролью Core для одноразовой базы PostgreSQL 17. Тесты оставляют синтетические записи. Без переменной прямой запуск пропускает тесты БД. Для обязательного прогона используй `make verify-core`, который сам создаёт БД.

```sh
cd core
DATABASE_URL="$TG07_TEST_DATABASE_URL" go run ./cmd/api migrate
go test -mod=readonly -count=1 -race -v ./internal/students ./cmd/api
# После изменения запросов или схемы с sqlc v1.20.0
(cd internal/students && sqlc generate)
# После изменения контракта GET Student Context
go run github.com/oapi-codegen/oapi-codegen/v2/cmd/oapi-codegen@v2.9.0 -generate types,chi-server -include-operation-ids getStudentContext -package studentapi -o internal/studentapi/context.gen.go openapi/text-v1.yaml
```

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

Для полного прогона нужны Docker Compose v2 и [sqlc v1.20.0](https://github.com/sqlc-dev/sqlc/releases/tag/v1.20.0) в PATH. Проверь версию командой `sqlc version`. Установи Go версии из [core/go.mod](core/go.mod), uv 0.7.8 и Python из [agent/.python-version](agent/.python-version). Например, для установки uv через pipx используй `pipx install uv==0.7.8`. Из каталога `speaky/`:

```sh
uv python install "$(cat agent/.python-version)"
make verify-boundaries  # границы реального кода без Docker и sqlc
make verify
```

`make verify` запускает сборку, формат, lint, типы и нативные тесты из независимых временных копий Core и Agent. В CI checkout включает только `speaky/`. Позитивные и негативные fixtures используют те же настройки анализаторов. Негативный пример подтверждается ненулевым кодом и ожидаемой диагностикой.

Для диагностики используй `make verify-core`, `make verify-agent` или `make verify-fixtures`. Устрани причину первого отказа и повтори `make verify`. В GitHub Actions открой job **Speaky Verify** и скачай артефакт **speaky-verify**. Fixture Core содержит только тестовый файл. Колесо Agent исключает тесты.

`make audit` запускает govulncheck и pip-audit по закреплённым зависимостям. CI запускает его еженедельно и по запросу. Любая находка или ошибка сканера делает audit красным. Подтверждённые High и Critical блокируют выпуск до исправления. Остальные находки разбирает владелец компонента. Для диагностики мёртвого кода Agent запусти `cd agent && uv sync --locked --no-install-project && uv run --no-sync vulture src tests`. Результат служит предупреждением. Deadcode выводит предупреждения для Core. Общая проверка включает `make smoke` и требует работающего Docker.

| Статус | Проверки | Когда подключить |
| --- | --- | --- |
| NOT APPLICABLE | TypeScript strict, ESLint, Prettier, Knip, pnpm audit, Vitest/Playwright по применимости | Первое изменение Mini App, SP-03 и SP-04 |
| ACTIVE | [Текстовый OpenAPI v1 и общие примеры Go и Python](docs/text-contract.md) | В make verify. Сравнение версий при следующем изменении, генерация getStudentContext проверяется в Core |
| NOT APPLICABLE | Проверки владения бизнес-фактами, переходов состояний и атомарности в работающих сервисах | Карточки, которые вводят соответствующий контракт или операцию, SP-01 и SP-02 |
| NOT APPLICABLE | Продуктовые E2E и AI evals | TG-11, TG-12 и TG-15 по своим критериям. Harness развивается по SP-04, verify-speaky после первого рабочего вертикального среза |


### Границы и интеграционные тесты TG-21

Основание для всех правил — [TG-19 §4](docs/TG-19-adr.md#4-проверяемые-запреты-для-tg-21).
Выполни `make verify-boundaries` для быстрой проверки импортов и размещения кода.
Для изолированных примеров выполни `make verify-fixtures`. Обе команды работают без Docker.
В [примерах Go и Python](verification/boundaries/__init__.py) каждое нарушение проверяется отдельно.

| Механизм | Допустимо | Нарушение и диагностика |
|---|---|---|
| Go AST и граф локальных импортов | [students](core/internal/students/students.go) → свой studentdb | HTTP, Chi, handlers или studentapi из предметного слоя → `CORE-TRANSPORT` |
| Go AST и go/types | [handlers](core/internal/students/handlers/context.go) → students | Драйвер, studentdb, метод SQL-драйвера в собираемом пакете handlers, в том числе через локальную переменную или ссылку на метод → `CORE-HANDLER-DB` или `CORE-HANDLER-SQL`. Реализация GetStudentContext в cmd → `CORE-ADAPTER` |
| Go internal и проверка путей | [routes](core/cmd/api/routes.go) → handlers | Чужой studentdb → `CORE-PRIVATE`. Импорт cmd → `CORE-CMD` |
| Граф импортов | [auth](core/internal/platform/auth/bearer.go) → net/http | platform → домен, handlers или studentapi → `CORE-PLATFORM` |
| depguard и проверка go.mod | Core → внешняя библиотека Chi | Legacy или Agent → `Core cannot depend on Legacy` либо `Use the public Agent service contract` |
| Import Linter и Ruff | [main](agent/src/speaky_agent/main.py) → psycopg для readiness | legacy, ai_service, app, core, speaky_core → `not allowed to import` и `TID251` |
| Будущие контракты Import Linter | api.text и адаптеры → runtimes.text | Обратное направление, SDK в сценарии или обход сценария из API → `not allowed to import` с зависимостью |
| [Smoke](infra/smoke.py) | Чтение и запись в своей схеме | В чужой схеме PostgreSQL должен вернуть `permission denied for schema` |

`verify-agent` и полный прогон отдельно запускают [контракты TG-09](verification/boundaries/agent.toml)
на синтетических пакетах. При реализации TG-09 перенеси контракты в pyproject.toml реального Agent
и адаптируй примеры. На ревью проверь смысл операций, SQL, собранный динамически, и границы транзакций.

`verify-core` и полный прогон пересоздают оба каталога генерации во временной копии.
При расхождении повтори [команды генерации](#контекст-ученика-для-agent), проверь лишние файлы.
Затем отдельный Compose-проект запускает PostgreSQL 17 с временными паролями и портом на loopback.
Миграции и тесты используют роль core. В логе проверь события run и pass для
[шести тестов TG-07](verification/postgres.py). Пропуск, в том числе подслучая, или отсутствие
результата блокирует проверку. После прогона проект и том удаляются даже при ошибке теста.

Для PR с базой вне main запусти Speaky Engineering вручную через workflow_dispatch на ветке PR.
Сверь head_sha запуска с текущим head PR, результат Speaky Verify и артефакт speaky-verify.
После изменения head нужен новый запуск.
