# Защита проекта «Тихий стол» на VPS

[Требования итоговой защиты](https://docs.google.com/document/d/1w37-kGij8WZbFrwXawAd6dgzjRLsjuOO4YCvNiepr58/edit) · [Технические графы](technical-flows.html) · [Магазин](https://15073.koara.live/shop/)

## Запуск

```sh
ssh root@147.45.216.105
cd /opt/quiet-desk
docker compose build
docker compose up -d --wait
docker compose ps
curl -fsS https://15073.koara.live/shop/api/hello
```

Compose запускает PostgreSQL с Patroni, etcd, резервную реплику, Redis, RabbitMQ, два API, worker, HAProxy и OpenResty. Одноразовый `database-init` создаёт схему и роли. Существующие сертификаты HTTPS обслуживает Nginx хоста. `docker compose down` сохраняет именованные тома.

## Демонстрация

| Этап | Что проверить |
|---|---|
| 1–3 | Каталог, корзина, личный кабинет, PDF, SQL, кэш и очередь |
| 4 | iptables OUTPUT в сетевых пространствах сервисов, разрешённые и запрещённые пакеты |
| 5 | Patroni автоматически повышает standby, RabbitMQ quorum queue переживает отказ, дамп восстанавливается |
| 6 | HAProxy распределяет обращения между API, k6 измеряет нагрузку |
| 7 | RBAC, TLS на Nginx и ACL маршрута метрик |
| 8 | WAF ограничивает API десятью запросами в минуту, проверяет метод и тип тела |
| 9 | Prometheus собирает метрики приложения, инфраструктуры и прокси, Grafana визуализирует |
| 10 | Сборщик доставляет журналы и уведомления в ELK, Splunk или Graylog |

## Проверки на сервере

```sh
python3 scripts/tests/course.py
python3 scripts/tests/network.py
python3 scripts/tests/gateway.py
docker compose run --rm k6 run /tests/load.js
python3 scripts/tests/failover-db.py
python3 scripts/failover-broker.py
python3 scripts/backup.py
python3 scripts/tests/security.py
```

Перед проверкой WAF дайте закончиться минутному окну предыдущих запросов. Проверки отказа и нагрузки запускаются по одной; при недостатке свободной памяти временно остановите тяжёлые контейнеры поиска согласно [инструкции мониторинга](../../monitoring/server-monitor/README.md), сохранив их тома. Состояние ролей PostgreSQL видно через `docker compose exec postgres patronictl -c /etc/patroni/patroni.yml list`.

Входной HTTPS Nginx проверяет сессию и роль `monitor` через внутренний запрос к FastAPI. Панели мониторинга опубликованы под `/shop/monitor/`. Пользовательские cookie в сами панели не передаются. Сертификат сайта заменяется штатным механизмом выпускающего CA оператора VPS; после обновления Nginx перечитывает цепочку сертификатов. При компрометации ключ отзывается у выпускающего CA и заменяется новым.

Результаты проверок сохраняются в `evidence/`, резервные копии — в `backups/` на VPS. [Параметры обслуживания](../SERVICE.md).
