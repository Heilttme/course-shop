"""Build public, secret-free project materials from actual test artifacts."""
import hashlib
import html
import json
import pathlib
import re
import shutil
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
E = ROOT / 'evidence'
OUT = ROOT / 'frontend/public/materials'
OUT.mkdir(exist_ok=True)


def read(name):
    return json.loads((E / name).read_text())


def code(value):
    return '<pre>' + html.escape(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)) + '</pre>'


def generate():
    run = read('validation-run.json')
    assert run['status'] == 'passed' and len(run['phases']) == 9
    assert all(p['exit_code'] == 0 and p['protected_services_unchanged'] for p in run['phases'])
    comp = read('course-components.json')
    db = read('database-failover.json')
    mq = read('broker-failover.json')
    backup = read('backup-restore.json')
    network = read('network.json')
    sec = read('security.json')
    assert all(comp['checks'].values())
    assert db['new_order_and_pdf_on_promoted_standby'] and db['failback_preserves_post_failover_order']
    assert mq['original_node_verified_down_during_processing'] and mq['confirmed_message_survived_leader_kill']
    assert backup['restore_verified'] and backup['latest_order_restored']
    cases = sec['cases']
    assert len(cases) == 14 and all(c['status'] == 'passed' for c in cases)
    proof = {
        'run_started_at': run['started_at'], 'run_completed_at': run['updated_at'],
        'phases': run['phases'], 'components': comp['checks'],
        'data_flow': comp['trace'], 'network': network,
        'database': {k: db[k] for k in ('streaming_replication_caught_up','manual_recovery_seconds','new_order_and_pdf_on_promoted_standby','failback_preserves_post_failover_order')},
        'broker': {k: mq[k] for k in ('original_node_verified_down_during_processing','confirmed_message_survived_leader_kill','new_order_processed_with_original_node_down','recovery_and_two_documents_seconds')},
        'backup': {'created_at': backup['created_at'], 'restore_verified': backup['restore_verified'], 'latest_order_restored': backup['latest_order_restored'], 'files': backup['files']},
        'security': [{'id': c['id'], 'status': c['status']} for c in cases],
    }
    (OUT / 'proof.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2))
    proofs = {
        'components': {'command':'docker compose ps; curl /shop/api/hello', 'checked_at': comp['checked_at'], 'checks':{k:v for k,v in comp['checks'].items() if k.startswith('2.')}},
        'data': {'command':'python3 scripts/tests/course.py', 'checks':{k:v for k,v in comp['checks'].items() if k.startswith('3.')}, 'trace': comp['trace'], 'test_data_removed': comp['test_data_removed']},
        'network': {'command':'python3 scripts/tests/network.py','checks':network},
        'database': {'command':'python3 scripts/failover-db.py', **proof['database']},
        'broker': {'command':'python3 scripts/failover-broker.py', **proof['broker']},
        'backup': {'command':'python3 scripts/backup.py', **proof['backup']},
        'build': next(p for p in run['phases'] if p['phase']=='build'),
        'security': {'command':'python3 scripts/tests/security.py','scenarios':len(cases),'all_passed':True,'test_data_cleaned':sec['test_data_cleaned']},
    }
    for name, value in proofs.items():
        (OUT / ('proof-'+name+'.html')).write_text('<!doctype html><html lang="ru"><meta charset="utf-8"><title>Фактический прогон — '+name+'</title><link rel="stylesheet" href="deck.css"><body class="proof-page"><div class="proof-label">ТИХИЙ СТОЛ / ФАКТИЧЕСКИЙ ПРОГОН</div><h1>'+{'components':'Компоненты и запуск','data':'БД → кэш → событие → PDF','network':'Сетевые разрешения и запреты','database':'Аварийное переключение БД','broker':'Отказ исходного брокера','backup':'Резервная копия и восстановление','build':'Сборка и деплой','security':'Прикладная безопасность'}[name]+'</h1><p>Командный прогон: '+html.escape(run['started_at'])+'</p>'+code(value)+'</body></html>')
    for src, dst in [('validation-store.png','store.png'),('orders-desktop.png','orders.png'),('validation-admin-processing.png','processing.png')]:
        shutil.copyfile(E / src, OUT / dst)
    slides = []
    def slide(title, body, label='ТИХИЙ СТОЛ / ПРОВЕРКИ'):
        slides.append('<section class="slide"><div class="kicker">'+label+'</div><h1>'+title+'</h1>'+body+'<footer><span>Безопасность высоконагруженных систем · 2026</span><span>'+str(len(slides)+1).zfill(2)+'</span></footer></section>')
    def shot(name):
        return '<img class="proof-shot" src="proof-'+name+'.png" alt="Снимок результатов фактического прогона: '+name+'">'
    def cols(a,b):return '<div class="columns"><div>'+a+'</div><div>'+b+'</div></div>'
    slide('Тихий стол<span class="dot">.</span>',cols('<p class="lead">Интернет-магазин вещей<br>для рабочего стола</p><p>Каталог → корзина → заказ → PDF.</p><p class="small">Учебный сервис без платежей и доставки.<br>Индивидуальный проект. Код создан с помощью ИИ.</p>','<img class="hero-photo" src="../assets/hero-v2.jpg" alt="Вещи для рабочего стола">'))
    slide('Продукт и сценарий',cols('<ul><li>Покупатель выбирает вещи и сохраняет состав заказа в PDF.</li><li>Администратор управляет каталогом и следит за подготовкой документов.</li><li>Фоновая генерация не задерживает приём заказа.</li></ul>','<img class="screen-shot" src="store.png" alt="Работающий магазин">'),'ЭТАП 1 / НАЗНАЧЕНИЕ')
    nodes=''.join('<div class="node"><strong>'+a+'</strong><span>'+b+'</span></div>' for a,b in [('Nginx / Frontend','HTTPS и интерфейс'),('API / FastAPI','Заказы, каталог, доступ'),('PostgreSQL','Транзакции и outbox'),('Redis','Кэш публичного каталога'),('RabbitMQ','Надёжная доставка события'),('PDF worker','Документ и подтверждение')])
    slide('Каждый компонент делает работу','<div class="architecture">'+nodes+'</div><p class="flow">Браузер → Frontend → API → PostgreSQL / Redis<br>API → RabbitMQ → worker → PDF и статус в PostgreSQL</p><p>База, кэш и очередь решают разные задачи. Заказ и событие сохраняются одной транзакцией; повторная доставка безопасна.</p>','ЭТАП 2 / АРХИТЕКТУРА')
    slide('Сервисы запускаются отдельно',cols('<ul><li>Compose: web, api, worker, postgres, redis, rabbit.</li><li><code>/api/hello</code>: liveness без БД.</li><li><code>/api/health</code>: readiness с БД.</li><li>SQL-схема и разделённые роли БД входят в исходники.</li></ul>',shot('components')),'ЭТАП 2 / ЗАПУСК')
    slide('CRUD и кэш проверены',cols('<ul><li>Создать → прочитать → изменить → удалить товар.</li><li>Чтение каталога: MISS → PostgreSQL → запись в Redis → HIT.</li><li>Изменение цены сбрасывает кэш; покупатель видит новую цену.</li><li>Цена заказа определяется сервером.</li></ul>',shot('data')),'ЭТАП 3 / ДАННЫЕ')
    slide('Событие заканчивается документом',cols('<ul><li>Заказ + outbox — одна транзакция.</li><li>Publisher confirm фиксирует доставку брокеру.</li><li>Worker сохраняет PDF и статус, затем отправляет ACK.</li><li>Повторная обработка не создаёт второй заказ.</li></ul><p>Проверены published_at, событие document_ready и скачивание настоящего PDF.</p>','<img class="screen-shot" src="orders.png" alt="Скачиваемый PDF в личном кабинете">'),'ЭТАП 3 / БРОКЕР И CONSUMER')
    slide('Сети разделены по назначению','<table><tr><th>Сегмент</th><th>Подсеть</th><th>Разрешено</th></tr><tr><td>front</td><td>172.30.91.0/24</td><td>web → API:8000</td></tr><tr><td>data</td><td>172.30.92.0/24</td><td>API, worker → PostgreSQL:5432</td></tr><tr><td>cache</td><td>172.30.93.0/24</td><td>API → Redis:6379</td></tr><tr><td>events</td><td>172.30.94.0/24</td><td>API, worker → RabbitMQ:5672</td></tr></table><p>Явные разрешения в OUTPUT; остальное запрещено. Правила меняются в сетевых пространствах собственных контейнеров.</p>','ЭТАП 4 / СЕГМЕНТАЦИЯ')
    slide('Запрет проверен реальным соединением',cols('<ul><li>web → API: разрешено.</li><li>web → БД: запрещено.</li><li>worker → Redis: запрещено.</li><li>После REJECT API → БД получена реальная ошибка соединения.</li><li>После возврата правила соединение восстановлено.</li></ul>',shot('network')),'ЭТАП 4 / ALLOW, DENY, ВОССТАНОВЛЕНИЕ')
    slide('БД: авария primary → standby',cols('<ul><li>Проверена streaming replication и применение WAL.</li><li>Primary завершён через SIGKILL.</li><li>Standby повышен вручную.</li><li>На новой primary созданы заказ и PDF.</li><li>Возврат сохранил новый заказ.</li></ul><p class="small">Нулевой RPO относится к этому согласованному прогону; асинхронная репликация при произвольной аварии может потерять последние записи.</p>',shot('database')),'ЭТАП 5 / ОТКАЗОУСТОЙЧИВОСТЬ БД')
    slide('Брокер: исходный узел выключен',cols('<ul><li>На время испытания включены три узла quorum queue.</li><li>Подтверждённое сообщение оставлено в очереди.</li><li>Исходный узел аварийно выключен.</li><li>Накопленный и новый заказы обработаны без его возврата.</li><li>После испытания дополнительные узлы выключены.</li></ul>',shot('broker')),'ЭТАП 5 / ОТКАЗОУСТОЙЧИВОСТЬ БРОКЕРА')
    slide('Резервная копия действительно восстанавливается',cols('<ul><li>Ежедневный dump PostgreSQL и архив документов.</li><li>Контрольные SHA256.</li><li>Восстановление в отдельную проверочную БД.</li><li>Проверены таблицы и последний заказ.</li></ul><p class="small">Живая БД не подменялась. Копия на том же VPS не защищает от потери всего VPS.</p>',shot('backup')),'ЭТАП 5 / BACKUP И RESTORE')
    slide('Обслуживание: цели и границы','<table><tr><th>Показатель</th><th>Цель</th><th>Обоснование</th></tr><tr><td>SLO</td><td>99,5% / месяц</td><td>Учебный магазин без платежей; цель, месячный результат не измерен</td></tr><tr><td>SLI</td><td>Успешность и p95 каталога; PDF ≤30 с</td><td>Измерение запросов и контроль задержанных документов</td></tr><tr><td>RTO переключения</td><td>≤120 с в подготовленном HA-профиле</td><td>Малая БД, локальная сеть, оператор присутствует</td></tr><tr><td>RPO дампа</td><td>≤24 ч</td><td>Ежедневный проверенный бэкап учебных данных</td></tr><tr><td>MTTR / MTBF</td><td>Не установлены</td><td>Нужна статистика инцидентов; один прогон даёт TTR</td></tr></table><p class="small">Один VPS — общая точка отказа. Обычный режим: один PostgreSQL и один RabbitMQ; непрерывная HA не заявляется.</p>','ЭТАП 5 / SLO, SLI, RTO, RPO')
    slide('Сборка и деплой воспроизведены',cols('<ol><li>Снимок прежней версии.</li><li>Docker build с лимитами CPU/RAM.</li><li>Compose пересоздаёт только API/worker.</li><li>Проверка readiness и сетевых правил.</li><li>При неуспехе readiness — возврат прежнего образа.</li></ol><p><code>python3 scripts/validation.py build</code></p>',shot('build')),'ПРОЦЕДУРА СБОРКИ И РАЗМЕЩЕНИЯ')
    slide('Оператор видит задержки',cols('<ul><li>Доступность базы и очереди.</li><li>Число обработчиков PDF.</li><li>Задержанные документы и самое долгое ожидание.</li><li>Журнал действий и отказов доступа.</li></ul><p class="small">Дополнительных служб мониторинга для этой функции не требуется.</p>','<img class="screen-shot" src="processing.png" alt="Текущая админка обработки документов">'),'ПОЛЕЗНАЯ ФУНКЦИЯ / ДИАГНОСТИКА')
    slide('Безопасность проверяется сценариями',cols('<ul><li>Права администратора и изоляция заказов/PDF.</li><li>CSRF, подмена цены и роли, повторная отправка.</li><li>SQL-подобные строки, валидация, cookie и выход.</li><li>Ограничение входа, заголовки, закрытые файлы.</li><li>Браузерный сценарий XSS — отдельный отчёт.</li></ul><p class="small">Это ограниченные проверки защит, а не полный аудит или испытание DDoS.</p>',shot('security')),'ПРИЛОЖЕНИЕ / ПРОВЕРКИ БЕЗОПАСНОСТИ')
    rules=(E/'firewall-rules.txt').read_text()
    (OUT/'index.html').write_text('<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Тихий стол — материалы демонстрации</title><link rel="stylesheet" href="../fonts.css"><link rel="stylesheet" href="deck.css"></head><body><nav class="toolbar"><a href="../">← Магазин</a><a href="presentation.pdf">Скачать презентацию PDF</a><a href="project-source.zip">Исходники ZIP</a><a href="defense-guide.txt">Сценарий демонстрации</a></nav>'+''.join(slides)+'</body></html>')
    (OUT/'defense-guide.txt').write_text((ROOT/'docs/OPERATIONS.md').read_text())
    (OUT/'firewall-rules.txt').write_text(rules)
    source_files=[]
    source_extensions = {'.py', '.sh', '.js', '.cjs', '.html', '.css', '.md', '.yml', '.yaml', '.sql',
                         '.conf', '.json', '.lua', '.service', '.svg', '.jpg', '.woff2', '.ttf', '.txt'}
    source_names = {'Dockerfile', '.dockerignore', 'enabled_plugins', 'dc', 'switch'}
    for folder in ('backend', 'frontend', 'api-gw-proxy', 'rabbitmq', 'db', 'monitoring', 'scripts', 'docs'):
        for f in (ROOT / folder).rglob('*'):
            if not f.is_file() or any(part in ('__pycache__', 'materials', 'course') for part in f.relative_to(ROOT).parts):
                continue
            if f.suffix in source_extensions or f.name in source_names:
                source_files.append(f)
    for name in ('README.md', 'compose.yml', 'compose.ha.yml', 'compose.defense.yml', 'compose.local.env.example', '.gitignore', '.dockerignore'):
        source_files.append(ROOT / name)
    # Published evidence is restricted to own test outcomes, never runtime data.
    for name in ('course-components.json','validation-run.json','firewall-rules.txt','network.json','database-failover.json','broker-failover.json','backup-restore.json','security.json'):
        source_files.append(E/name)
    manifests={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(set(source_files))}
    (E/'source-sha256-validation.json').write_text(json.dumps(manifests,indent=2))
    with zipfile.ZipFile(OUT/'project-source.zip','w',zipfile.ZIP_DEFLATED) as z:
        for f in sorted(set(source_files)):z.write(f,arcname='course-shop/'+str(f.relative_to(ROOT)))
        z.writestr('course-shop/SHA256.json',json.dumps(manifests,indent=2))
    print(json.dumps({'slides':len(slides),'source_files':len(manifests),'generated_from':run['updated_at']}))


if __name__=='__main__':generate()
