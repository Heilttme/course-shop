# PostgreSQL: авария primary → standby

**Что доказываем:** после аварии основной БД можно вручную повысить реплику, создать заказ и PDF, затем вернуться на основную БД без потери нового заказа.

## Запуск

```bash
ssh root@147.45.216.105
cd /opt/quiet-desk
curl -fsS https://15073.koara.live/shop/api/health
python3 scripts/validation.py database
```

Скрипт сам готовит актуальную реплику, останавливает запись и ждёт применения WAL. Затем завершает primary через SIGKILL, повышает standby, переключает API/worker и создаёт тестовый заказ с PDF. В конце переносит новые данные обратно, сохраняет прежнюю БД под отдельным именем и выключает standby.

## Что показать

```bash
python3 -m json.tool evidence/database-failover.json
python3 -m json.tool evidence/validation-last-run.json
```

В результате сценария ожидаются:

- `streaming_replication_caught_up: true`;
- `new_order_and_pdf_on_promoted_standby: true`;
- `failback_preserves_post_failover_order: true`;
- `manual_recovery_seconds` — время от начала повышения standby до готовности API;
- `promoted_order_id` — заказ, созданный на новой primary.

## Проверить возврат

```bash
docker compose ps
docker compose exec -T postgres psql -U shop -d shop -Atc 'SELECT pg_is_in_recovery();'
docker inspect -f '{{.State.Running}}' quiet-desk-standby-1
curl -fsS https://15073.koara.live/shop/api/health
```

Ожидается: основные шесть контейнеров работают, PostgreSQL возвращает `f`, standby — `false`, health — `status: ok`.

**Лог:** `evidence/validation-database.log`. Смотреть из второго SSH-терминала: `tail -f /opt/quiet-desk/evidence/validation-database.log`.

**При ошибке:** сохрани лог и проверь `evidence/database-failover-incomplete.json`. Не запускай повторно и не меняй `.env` вслепую: актуальные данные могут находиться на standby.

**Объяснение:** переключение ручное. Нулевой RPO относится к этому прогону с остановленной записью и проверенным WAL; при произвольной аварии асинхронная реплика может отстать.
