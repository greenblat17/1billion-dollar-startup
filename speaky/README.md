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

## Проверки

Установи Go версии из [core/go.mod](core/go.mod), uv 0.7.8 и Python из [agent/.python-version](agent/.python-version). Например, для установки uv через pipx используй `pipx install uv==0.7.8`. Из каталога `speaky/`:

```sh
uv python install "$(cat agent/.python-version)"
make verify
```

`make verify` запускает сборку, формат, lint, типы и нативные тесты из независимых временных копий Core и Agent. В CI checkout включает только `speaky/`. Позитивные и негативные fixtures используют те же настройки анализаторов. Негативный пример подтверждается ненулевым кодом и ожидаемой диагностикой.

Для диагностики используй `make verify-core`, `make verify-agent` или `make verify-fixtures`. Устрани причину первого отказа и повтори `make verify`. В GitHub Actions открой job **Speaky Verify** и скачай артефакт **speaky-verify**. Fixture Core содержит только тестовый файл. Колесо Agent исключает тесты.

`make audit` запускает govulncheck и pip-audit по закреплённым зависимостям. CI запускает его еженедельно и по запросу. Любая находка или ошибка сканера делает audit красным. Подтверждённые High и Critical блокируют выпуск до исправления. Остальные находки разбирает владелец компонента. Для диагностики мёртвого кода Agent запусти `cd agent && uv sync --locked --no-install-project && uv run --no-sync vulture src tests`. Результат служит предупреждением. Deadcode подключается с исполняемыми пакетами Core в TG-02.

| Статус | Проверки | Когда подключить |
| --- | --- | --- |
| NOT APPLICABLE | TypeScript strict, ESLint, Prettier, Knip, pnpm audit, Vitest/Playwright по применимости | Первое изменение Mini App, SP-03 и SP-04 |
| NOT APPLICABLE | Сборка контейнеров, launch/doctor/logs, доступность сервисов и изоляция ролей на реальной PostgreSQL | TG-02 |
| NOT APPLICABLE | OpenAPI, совместимость и повторная генерация контрактов | TG-06 |
| NOT APPLICABLE | Проверки владения бизнес-фактами, переходов состояний и атомарности | Карточки, которые вводят соответствующий контракт или операцию, SP-01 и SP-02 |
| NOT APPLICABLE | Продуктовые E2E и AI evals | TG-11, TG-12 и TG-15 по своим критериям. Harness развивается по SP-04, verify-speaky после первого рабочего вертикального среза |
