# Запуск и проверка кандидата

## Локальный запуск

Из корня проекта с Python 3.12:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m rental.cli customer customer
.venv/bin/python -m rental.cli staff staff
.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8000 --no-access-log
```

Команда подготовки учётной записи запрашивает пароль интерактивно. Используй разные учебные пароли длиной не менее 12 символов. По умолчанию база находится в `var/photo-rental.sqlite3`. Для новой демонстрации можно указать отдельный файл через `PHOTO_RENTAL_DB`, оставив существующую базу доступной.

В [Swagger](http://127.0.0.1:8000/docs) открой каталог. Для защищённого запроса получи токен через `POST /sessions` и установи его в **Authorize**. Клиент отправляет `POST /requests` с `catalog_id` равным 1. Сотрудник одобряет заявку через `POST /requests/{id}/decision`, берёт доступный экземпляр через `GET /inventory`, оформляет выдачу через `POST /requests/{id}/issue` и закрывает её через `POST /requests/{id}/return`. В карточке видны состояния `submitted → approved → issued → returned`. Технический тест открытого каталога — `curl -i http://127.0.0.1:8000/catalog`, ожидаются HTTP 200 и три позиции.

Для быстрой демонстрации контрольного свойства:

```bash
.venv/bin/python -m pytest -q -W error
.venv/bin/python -m pytest -q tests/test_rental.py -k parallel_issue
```

Второй тест использует две сессии клиентов, две одобренные заявки, общий экземпляр и две одновременные операции. Сверяются HTTP 200 и 409, состояние проигравшей заявки, одна активная выдача и новая выдача после возврата.

## Контейнер и результаты

Из исходного коммита кандидата:

```bash
docker build --label "org.opencontainers.image.revision=$(git rev-parse HEAD)" -t photo-rental:ek3 .
docker image inspect --format '{{.Id}} {{.Os}}/{{.Architecture}}' photo-rental:ek3
scripts/check_container.sh photo-rental:ek3 .ek3-tools/reports
```

Сценарий создаёт отдельную внутреннюю сеть Docker без опубликованных портов, запускает приложение от UID 10001 с файловой системой только для чтения и временной SQLite, выполняет обычный рабочий процесс под ролями клиента, второго клиента и сотрудника. Пассивный режим ZAP анализирует этот ограниченный обмен. В JSON сохраняются проверенные пути, роли, коды и метаданные правил. Пароли, токены и содержимое запросов исключены из экспорта.

Параметр `smoke` после каталога отчётов запускает прямую проверку HTTP. Полный сценарий дополнительно сохраняет `http-via-zap.json` и `zap-passive.json` после обработки очереди.

Чтобы повторить пассивную проверку тем же образом ZAP, передай его идентификатор через `ZAP_IMAGE`.

```bash
ZAP_IMAGE="$(cat evidence/zap-image.txt)" scripts/check_container.sh photo-rental:ek3 .ek3-tools/reports
```

Команды для pytest, Bandit, Gitleaks, pip-audit, Trivy и CycloneDX указаны в [workflow](.github/workflows/ek3.yml). В нём результаты сохраняются как артефакты GitHub Actions. Порядок запуска на ARM и x86 одинаков, идентификатор образа и системные компоненты зависят от архитектуры. Используй [индекс свидетельств](EVIDENCE_INDEX.md) для проверки, к какому образу относится конкретный результат.

Дополнительное сравнение с Alpine SecDB работает по уже полученному SBOM. Для образа Alpine 3.25 можно повторить сравнение следующими командами.

```bash
mkdir -p .ek3-tools/secdb
curl -fsSL https://secdb.alpinelinux.org/v3.25/main.json -o .ek3-tools/secdb/alpine-main.json
curl -fsSL https://secdb.alpinelinux.org/v3.25/community.json -o .ek3-tools/secdb/alpine-community.json
.venv/bin/python -m pip install univers==32.0.1
.venv/bin/python scripts/inspect_alpine.py evidence/image.cdx.json evidence/image.txt .ek3-tools/secdb
```

При повторе с новой базой сравни дату, хеши источников и версии пакетов. Текущие совпадения и их применимость описаны в [реестре](FINDINGS.md).

## Короткая демонстрация

Для сценария целостности запусти тест `parallel_issue` и объясни, почему один запрос получил 409, а после возврата тот же экземпляр можно выдать снова. Для сценария контроля доступа запусти `customer_reads_only_owned_requests` и покажи разницу между своей карточкой клиента, чужой карточкой и выдачей под ролью сотрудника. Для решения о выпуске покажи G-04 и объясни, какие свидетельства ещё нужны для закрытия F-03. [Критерий и итог](RELEASE_DECISION.md)
