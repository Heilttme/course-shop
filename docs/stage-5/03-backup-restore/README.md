# PostgreSQL: backup → restore → проверка данных

**Что доказываем:** резервная копия не только создаётся, но и восстанавливается в рабочую БД с сохранёнными таблицами и последним заказом.

## Запуск

```bash
ssh root@147.45.216.105
cd /opt/quiet-desk
curl -fsS https://15073.koara.live/shop/api/health
python3 scripts/validation.py backup
```

Скрипт создаёт dump PostgreSQL и архив PDF, считает SHA256. Затем восстанавливает dump в отдельную БД `shop_restore_verify`, проверяет таблицы и наличие последнего заказа. Проверочная БД удаляется; рабочая `shop` не заменяется.

На время проверки не оформляй новые заказы: скрипт сравнивает восстановленную копию с последним заказом в рабочей БД.

## Что показать

```bash
python3 -m json.tool evidence/backup-restore.json
python3 -m json.tool evidence/validation-last-run.json
```

Ожидается:

- `restore_verified: true`;
- `latest_order_restored: true`, если до запуска в магазине был заказ;
- `restored_counts` — количество записей восстановленных таблиц;
- `files` — размеры и SHA256 dump и архива документов;
- `created_at` — UTC-метка каталога `backups/<created_at>/`.

Если заказов нет, сначала оформи один через магазин, дождись PDF и затем запускай сценарий: так можно доказать восстановление последнего заказа.

## Проверить завершение

```bash
docker compose exec -T postgres psql -U shop -d postgres -Atc "SELECT count(*) FROM pg_database WHERE datname='shop_restore_verify';"
curl -fsS https://15073.koara.live/shop/api/health
systemctl list-timers course-shop-backup.timer --no-pager
```

Ожидается: количество проверочных БД — `0`, health — `status: ok`; таймер показывает расписание автоматического копирования. Не запускай ручное испытание одновременно с работой автоматического бэкапа: у них одинаковое имя проверочной БД.

**Лог:** `evidence/validation-backup.log`. Сам dump и PDF не помещай в презентацию или открытый архив исходников.

**Объяснение:** проверяется восстановление СУБД; обратное развёртывание архива PDF этим скриптом не испытывается. Ежедневная копия даёт целевой RPO до 24 часов при успешных запусках. Копия на том же VPS не защищает от потери VPS; [остальные параметры обслуживания](../../SERVICE.md).
