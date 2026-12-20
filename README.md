# Тихий стол

Учебный интернет-магазин вещей для рабочего стола. Покупатель выбирает товары, оформляет заказ и получает PDF. Администратор управляет каталогом и пользователями, оператор мониторинга наблюдает состояние сервисов.

[Рабочий магазин](https://15073.koara.live/shop/) · [Технические графы](docs/defense/technical-flows.html) · [Сценарий защиты](docs/defense/README.md)

## Структура проекта

```text
frontend/       интерфейс, OpenResty и статические файлы
backend/        FastAPI и worker PDF
api-gw-proxy/   HAProxy и правила WAF
db/             SQL, PostgreSQL, Patroni
rabbitmq/       настройки брокера
monitoring/     конфигурация мониторинга VPS
scripts/        первичная установка, резервное копирование и проверки
evidence/       результаты проверок
docs/           архитектура и описание этапов
```

## Архитектура VPS

```mermaid
flowchart LR
  B[Браузер] --> E[Nginx HTTPS]
  E --> W[OpenResty: frontend и WAF]
  W --> H[HAProxy]
  H --> A1[FastAPI]
  H --> A2[FastAPI 2]
  A1 & A2 --> PG[(PostgreSQL primary)]
  PG --> ST[(Standby)]
  C[Patroni и etcd] --- PG & ST
  A1 & A2 --> R[(Redis)]
  A1 & A2 --> Q[RabbitMQ]
  Q --> K[Worker PDF]
  K --> PG
```

На VPS работает один проект Compose `quiet-desk`. PostgreSQL управляется Patroni, оба API и worker подключаются к узлу, принимающему запись. RabbitMQ работает с quorum queue, дополнительные узлы запускаются для испытания отказа. Nginx завершает TLS и защищает панели мониторинга через внутренний запрос к FastAPI. OpenResty контролирует методы, тип тела и частоту обращений к API. HAProxy распределяет запросы между репликами.

Сегменты front, data, cache, events, coordination и load разделяют компоненты. `scripts/firewall.sh` применяет правила OUTPUT в сетевых пространствах контейнеров. Серверный guardian восстанавливает правила после перезапуска и контролирует нагрузку соседних сервисов.

## Сборка и запуск

Подключитесь к VPS с SSH-ключом и выполняйте команды из `/opt/quiet-desk`.

```bash
ssh root@147.45.216.105
cd /opt/quiet-desk
docker compose build
docker compose up -d --wait
docker compose ps
docker compose logs --tail 50 api worker
```

`docker compose down` останавливает магазин с сохранением именованных томов. Конфигурация `.env` хранится только на сервере; пример ключей находится в `compose.env.example`. На новой машине первоначальную установку выделенного Docker и защитных systemd-сервисов выполняют `scripts/bootstrap.sh`, `scripts/prepare.sh` и `scripts/install-runtime.sh`. Миграция ранее созданной одиночной базы выполняется один раз через `python3 scripts/migrate-db.py`; резервная копия и исходный том сохраняются.

## Мониторинг

[Настройки панелей и систем сбора событий](monitoring/server-monitor/README.md). На VPS используются Prometheus, Grafana, Alertmanager и выбранная система поиска журналов (ELK, Splunk или Graylog). Панели доступны через сайт пользователю с ролью `monitor`.

Вся нагрузка магазина ограничена `course.slice` (CPU 80% одного ядра, MemoryHigh 2688 MiB, MemoryMax 3072 MiB). На общем сервере нагрузочные тесты и переключение брокера выполняются последовательно с контролем guardian. Преждевременное срабатывание защиты требует диагностики перед возобновлением испытаний.

## Проверки

```bash
python3 scripts/tests/course.py
python3 scripts/tests/security.py
python3 scripts/tests/network.py
python3 scripts/tests/gateway.py
docker compose run --rm k6 run /tests/load.js
python3 scripts/tests/failover-db.py
python3 scripts/failover-broker.py
python3 scripts/backup.py
```

Сценарии отказа временно меняют состояние магазина. Перед ними проверьте свободную память и состояние защищаемых сервисов. Отчёты записываются в `evidence/`. [Параметры обслуживания](docs/SERVICE.md).

Пароли, пользовательские PDF, резервные копии, журналы и конфигурация окружения исключены из Git.
