# Защита проекта «Тихий стол»

[Требования итоговой защиты](https://docs.google.com/document/d/1w37-kGij8WZbFrwXawAd6dgzjRLsjuOO4YCvNiepr58/edit?tab=t.0#heading=h.w43rudcdw4lo)

[Интерактивные графы технических потоков](technical-flows.html) доступны как автономный HTML.

## Запуск на ноутбуке

Нужны Docker Engine и Docker Compose ≥2.24.4. Для macOS стенд проверяется в Colima с 3 CPU и 6 GiB памяти. Команды выполняются из корня проекта.

При первом развёртывании создайте локальный конфигурационный файл:

```bash
mkdir -p secrets/defense
cp compose.local.env.example secrets/defense/shop.env
chmod 600 secrets/defense/shop.env
ln -s secrets/defense/shop.env .env
```

В `secrets/defense/shop.env` замените значения `replace_...` на индивидуальные пароли (для DSN используйте hex-строки), а `DEFENSE_UID` и `DEFENSE_GID` — на результаты `id -u` и `id -g`. Если стенд уже настроен, используйте его существующие пароли и имя тома `DEFENSE_PG_VOLUME`.

Обычный цикл работы:

```bash
docker compose build
docker compose up -d --wait
docker compose ps
docker compose logs --tail 50 api worker
```

Compose выполнит настройку сертификатов, схемы и ролей БД, индексов Elasticsearch и сетевых правил через одноразовые init-контейнеры. Для них статус `Exited (0)` означает успешное завершение. После запуска проверьте HTTP-ответ:

```bash
curl --cacert secrets/defense/ca/root.crt https://localhost:18443/shop/api/hello
```

`docker compose down` останавливает стенд и сохраняет именованные тома с БД, документами и журналами.

| Интерфейс | Адрес |
|---|---|
| Витрина и личный кабинет | [https://localhost:18443/shop/](https://localhost:18443/shop/) |
| Grafana, дашборд «Тихий стол» | [http://localhost:13000/d/quiet-desk](http://localhost:13000/d/quiet-desk) |
| Проверка целей Prometheus | [http://localhost:19090/targets](http://localhost:19090/targets) |
| Kibana | [http://localhost:15601/app/discover](http://localhost:15601/app/discover) |
| Уведомления Alertmanager | [http://localhost:19093](http://localhost:19093) |

Логины и сгенерированные пароли магазина и Grafana лежат в `secrets/defense/shop.env`. Пользователь Grafana — `admin`. Для браузера доверьте публичному сертификату учебного CA `secrets/defense/ca/root.crt` в профиле для демонстрации. Приватный ключ CA находится отдельно от папки, подключаемой к WAF. Управляющие интерфейсы слушают loopback. У Elasticsearch и Kibana в этом изолированном стенде отключена встроенная аутентификация.

Режим защиты использует отдельный проект Compose `quiet-desk-defense` и собственные volumes. Обычный VPS занимает те же подсети, поэтому эти Compose-проекты запускаются на разных Docker-хостах.

## Что показывать

| Этап | Демонстрация |
|---|---|
| 1 | Каталог, корзина, личный кабинет и PDF заказа |
| 2 | Compose и ответ `hello-world` |
| 3 | CRUD товара в админке, HIT/MISS каталога, заказ и PDF от worker. Схема в `db/schema.sql`, запись заказа и события в одной транзакции |
| 4 | Все правила `OUTPUT`, соединения по разрешённым маршрутам и запрет остального. Временно запретить API → PostgreSQL и проверить ошибку и восстановление |
| 5 | SIGKILL PostgreSQL primary и автоматическое повышение standby через Patroni. SIGKILL RabbitMQ и обработка подтверждённого и нового заказов. Восстановление дампа в отдельную БД. Цели обслуживания в [SERVICE.md](../SERVICE.md) |
| 6 | HAProxy round robin между `api` и `api2`. Заголовок `X-Shop-Instance`, health checks и продолжение выдачи с одной реплики. Нагрузка k6 |
| 7 | Регистрация создаёт покупателя. В админке можно назначить и снять роль, что видно в открытой сессии. Последний администратор защищён от понижения. IP ACL на административные маршруты и TLS на входе |
| 8 | OpenResty применяет три правила. Скользящее окно 10 запросов за 60 секунд по адресу соединения, ограничение HTTP-методов и `application/json` для POST/PUT |
| 9 | Prometheus собирает Linux, обе БД PostgreSQL, Patroni, etcd, Redis, RabbitMQ, Nginx витрины, WAF, HAProxy, API и worker. Grafana показывает доступность, распределение запросов, p95, кэш, PDF и события WAF |
| 10 | Docker GELF → Logstash → Elasticsearch → Kibana. По событиям WAF Prometheus формирует предупреждение и критический алерт. Alertmanager доставляет их локальному webhook, который пишет подтверждение в Elasticsearch |

### Сегменты и правила

`edge` связывает WAF и HAProxy. `front` связывает HAProxy с витриной и обеими API-репликами. `data`, `cache` и `events` разделяют PostgreSQL, Redis и RabbitMQ. `load` — внутренняя сеть k6 и выделенного слушателя HAProxy, разрешающего только чтение каталога и liveness. `observe` соединяет мониторинг и внутренние экспортеры. `logs` соединяет компоненты ELK и сборщик событий. Внутренний сегмент `coordination` объединяет Patroni, etcd и Prometheus.

Правила OUTPUT для WAF, HAProxy, витрины, API и worker применяют сервисы `firewall-*`. Они перечисляют разрешённые назначения и разрешают ответный трафик. При явной команде `docker compose restart api` Compose повторно применяет правила API. После автоматического перезапуска контейнера самим Docker или в ходе сетевого эксперимента правила можно восстановить командой `docker compose up -d`.

```bash
# macOS, из корня проекта
colima ssh -- sudo bash -s < scripts/tests/defense-network.sh

# Linux, из корня проекта
sudo bash scripts/tests/defense-network.sh
```

### Данные, отказ и резервное копирование

Запускайте проверки по одной. Два сценария отказа временно прерывают работу локального стенда. Для наблюдения за ним используйте Prometheus или Grafana.

```bash
bash scripts/defense.sh course
bash scripts/defense.sh database
bash scripts/defense.sh broker
bash scripts/defense.sh backup
```

PostgreSQL работает в двух экземплярах. Patroni хранит право быть основным узлом в etcd. Когда основная БД перестаёт обновлять это право и срок разрешения истекает, Patroni выбирает доступную синхронную реплику и повышает её. API и worker используют адреса обеих БД с `target_session_attrs=read-write`, чтобы автоматически переподключиться к writable primary.

`bash scripts/defense.sh database` ждёт синхронной репликации, принудительно завершает текущий primary и измеряет автоматическое восстановление. Сценарий проверяет сохранность предыдущего заказа, оформление нового и скачивание PDF при выключенном бывшем primary. Затем бывший основной узел возвращается в кластер под управлением Patroni как standby. Оба экземпляра остаются включёнными, поэтому проверку можно повторять в любом направлении.

При первой миграции существующая БД сохраняет свой volume. Скрипт создаёт отдельную резервную копию данных и ролей перед передачей управления Patroni. Новая реплика использует выделенный volume. etcd находится в том же Docker-хосте, поэтому отказ всего ноутбука остаётся общей точкой отказа. Синхронный режим защищает подтверждённые записи при доступной синхронной реплике. При работе без реплики этот режим позволяет primary продолжать запись.

Посмотреть текущие роли можно командой:

```bash
docker compose exec postgres patronictl -c /etc/patroni/patroni.yml list
```

Брокер использует временный кластер с quorum queue и после проверки возвращается к одному узлу. Полный HTTP-прогон запускается командой `bash scripts/defense.sh acceptance`. Архив базы и документов остаётся локально под `backups/`.

### Балансировка, защита, мониторинг

```bash
docker compose run --rm k6 run /tests/load.js
python3 scripts/tests/defense.py
```

k6 читает каталог с целевой частотой 20 запросов в секунду в течение 20 секунд. Пороги прогона включают p95 < 500 мс, долю HTTP-ошибок < 1%, отсутствие пропущенных итераций и ответы обеих реплик. Внутренний слушатель не опубликован на хосте. Напрямую с браузера действует внешний лимит 10 запросов в минуту. Лимит общий для HTML, ресурсов и API, включая запросы из соседних вкладок. После ответа 429 дождитесь времени из `Retry-After` и повторите действие.

`scripts/tests/defense.py` использует отдельные IP тестовых контейнеров и CA стенда, проверяет 10 успешных запросов и 429 на следующем, ответы 405 и 415 для двух других правил, реальный отказ IP ACL, права до и после назначения роли и здоровье целей Prometheus. Для проверки отказа он управляет только API этого проекта, возвращает их после проверки и ищет оба доставленных уведомления в Elasticsearch. Между повторами дайте минуту истечь предыдущему окну WAF.

В Kibana создайте Data View `quiet-desk-logs-*` с полем времени `@timestamp`. Фильтры в Discover:

```text
shop_http.reason: ("rate_limit" or "method" or "media_type" or "ip_acl")
shop_http.status >= 500
shop_alert.state: "firing"
```

Предупреждение срабатывает на 3 и более запретах WAF за 2 минуты, критический алерт — при HTTP 5xx в журнале. Алерты видны в интерфейсе Alertmanager. Поля `shop_alert.name`, `severity` и `state` в Kibana появляются после приёма webhook. GELF использует неблокирующую отправку по UDP. Журналы имеют локальный кэш Docker, а индексы Elasticsearch хранятся 3 дня.

### ACL и жизненный цикл сертификата

По умолчанию ACL разрешает администрирование с loopback, шлюза учебной сети Docker и адреса выделенной проверки. Список для собственного стенда можно задать при запуске, например `SHOP_ADMIN_CIDRS=172.30.95.1/32 docker compose up -d`. Учитывается адрес TCP-соединения, который видит WAF. Заголовки от клиента не меняют результат.

```bash
bash scripts/defense.sh rotate-tls
openssl verify -crl_check -CAfile secrets/defense/ca/root.crt \
  -CRLfile secrets/defense/ca/root.crl secrets/defense/tls/server.crt
```

Ротация выпускает сертификат с новым ключом, отзывает прежний серийный номер, обновляет CRL и перезагружает WAF. Проверка старой копии сертификата через `openssl verify -crl_check` возвращает `certificate revoked`. Для учебного CA потребители должны получить свежий CRL. Для публичного HTTPS заменяют ключ и цепочку на узле TLS, перезагружают WAF и отзывают прежний сертификат через выпускающий CA. При компрометации самого CA меняют корневой сертификат и удаляют старый из доверенных.

Остановить стенд с сохранением данных можно через `docker compose down`.
