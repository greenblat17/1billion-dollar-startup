# Core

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
