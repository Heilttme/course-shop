# RabbitMQ: отказ исходного узла

**Что доказываем:** подтверждённое сообщение не потерялось, а новые задания обрабатываются, пока исходный RabbitMQ всё ещё выключен.

## Запуск

```bash
ssh root@147.45.216.105
cd /opt/quiet-desk
curl -fsS https://15073.koara.live/shop/api/health
python3 scripts/validation.py broker
```

Скрипт временно поднимает `rabbit2` и `rabbit3`, добавляет их в quorum queue. Останавливает worker, создаёт заказ и дожидается подтверждённой публикации. Затем аварийно выключает исходный `rabbit`, запускает worker и проверяет PDF для накопленного и нового заказа.

В конце исходный узел возвращается, дополнительные реплики удаляются из очереди и останавливаются. Подготовка и уборка занимают больше времени, чем само восстановление обработки.

## Что показать

```bash
python3 - <<'PY'
import json
r = json.load(open('evidence/broker-failover.json'))
for key in (
    'original_node_verified_down_during_processing',
    'confirmed_message_survived_leader_kill',
    'new_order_processed_with_original_node_down',
    'recovery_and_two_documents_seconds',
):
    print(f'{key}: {r[key]}')
PY
python3 -m json.tool evidence/validation-last-run.json
```

Первые три значения должны быть `True`. Последнее — время восстановления и подготовки двух PDF, без подготовки кластера и его уборки. Готовый PDF только после возврата исходного узла не доказывает отказоустойчивость.

## Проверить возврат

```bash
docker compose ps
docker inspect -f '{{.Name}} {{.State.Running}}' quiet-desk-rabbit2-1 quiet-desk-rabbit3-1
curl -fsS https://15073.koara.live/shop/api/health
```

Ожидается: основные шесть контейнеров работают, у `rabbit2` и `rabbit3` — `false`, health — `status: ok`. В админке «Состояние обработки» очередь доступна и есть хотя бы один обработчик PDF.

**Лог:** `evidence/validation-broker.log`. Из второго SSH-терминала: `tail -f /opt/quiet-desk/evidence/validation-broker.log`.

**При ошибке:** проверь лог и состояние контейнеров. Наличие JSON само по себе не означает успех: скрипт записывает его и при выполнении завершающей уборки после ошибки.

**Объяснение:** три реплики позволяют пережить отказ одного узла за счёт оставшегося большинства. Обычный режим с одним брокером такого свойства не имеет.
