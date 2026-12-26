# Speaky Agent

Для локального запуска нужны Python 3.12.10, uv 0.7.8 и переменная окружения
`DATABASE_URL` с адресом PostgreSQL для роли Agent. Из каталога `speaky/agent`:

```sh
uv run --locked uvicorn speaky_agent.main:app --port 8000
```

`GET /health/live` проверяет доступность процесса. `GET /health/ready`
выполняет `SELECT 1` при каждом запросе. Тайм-аут 2 секунды охватывает
подключение и запрос к PostgreSQL. Readiness восстанавливается после
возобновления работы PostgreSQL без перезапуска API.

```sh
uv run --locked pytest
```
