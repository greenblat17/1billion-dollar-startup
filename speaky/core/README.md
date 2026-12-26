# Core

Команды запуска и генерации приведены в [инструкции Speaky](../README.md#контекст-ученика-для-agent).
Из этого каталога собери бинарник и примени миграции под ролью `core` на отдельной
PostgreSQL 17 с [инициализацией Speaky](../infra/init.sql).

```sh
go build -o /tmp/speaky-core ./cmd/api
/tmp/speaky-core migrate
TG07_TEST_DATABASE_URL="$DATABASE_URL" go test -race -count=1 -v ./...
```

Тесты создают данные. Используй только временную БД и проверь отсутствие SKIP.
Для запуска API выполни `/tmp/speaky-core` с тем же `DATABASE_URL`.
Без пяти настроек приватного входа работает только health на HTTP :8080.
Частичная конфигурация завершает запуск с ошибкой. SIGTERM останавливает оба слушателя.

## Как проходит запрос

- [main.go](cmd/api/main.go) собирает подключения и запускает серверы.
  [httpserver](internal/platform/httpserver/server.go) проверяет настройки, загружает TLS
  и завершает работу серверов. [Health](internal/platform/health/health.go) использует отдельный роутер.
- [routes.go](cmd/api/routes.go) подключает общую [проверку Bearer](internal/platform/auth/bearer.go)
  к приватному HTTPS-входу и регистрирует сгенерированный Chi-интерфейс.
  [Адаптер students](internal/students/handlers/context.go) сверяет ID, преобразует DTO
  и формирует ошибки, включая отказ авторизации. Новые операции Agent подключаются через тот же роутер.
- [students](internal/students/students.go) читает контекст и владеет транзакцией регистрации.
  Для Telegram вызывай `Store.ResolveStudent` с независимо проверенным `VerifiedUserID`.
  Только /start создаёт запись. После конкурентной вставки отдельный SELECT при READ COMMITTED
  видит победителя. [Запросы sqlc](internal/students/queries.sql) закрыты внутри модуля.
  Отсутствие доступного ученика проверяй через `errors.Is(err, students.ErrNotFound)`.
