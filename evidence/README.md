# Результаты проверок

Локальные отчёты, логи, PDF заказов, снимки состояния сервера и скриншоты исключены из Git. Пароли, сессии и резервные копии не публикуются.

Сводка учебного прогона: [proof.json](https://15073.koara.live/shop/materials/proof.json). Презентация и материалы: [страница проекта](https://15073.koara.live/shop/materials/).

Чтобы получить свои актуальные отчёты на настроенном VPS, из `/opt/quiet-desk`:

```bash
python3 scripts/validation.py components acceptance security
```

Сценарии отказов и восстановления запускаются отдельно: [этап 5](../docs/stage-5/README.md). Они временно меняют состояние компонентов магазина.

Для [локального стенда итоговой защиты](../docs/defense/README.md) используются отдельные отчёты. `defense-course-components.json` подтверждает SQL, CRUD, Redis и обработку события. `defense-database-auto-failover.json`, `defense-broker-failover.json` и `defense-backup-restore.json` содержат результаты испытаний надёжности. В `defense.json` сохраняются проверки балансировки, ACL, ролей, WAF, метрик и уведомлений. Вывод k6 сохраняется в `defense-load.log`.

`scripts/tools/build-materials.py` использует результаты полного прогона и локальные скриншоты. Эти входные файлы не поставляются с исходниками: их необходимо получить собственными проверками. Стиль, изображения и собранные презентации хранятся отдельно на VPS в `/opt/quiet-desk-artifacts/latest/`; они не входят в Git.
