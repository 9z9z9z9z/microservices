#!/usr/bin/env bash
# Генерация доменных событий варианта 3 (ЛР 7): создание оповещений через API.
# События рассылаются по пяти единицам оборудования (ключ = alert_code),
# чтобы проверить распределение по partitions и порядок внутри ключа.
set -euo pipefail

BASE_URL="${BASE_URL:-http://alerts.lab.local}"
EVENTS="${EVENTS:-30}"
# Уникальный префикс запуска: повторный прогон скрипта не упирается
# в бизнес-ограничение "один открытый алерт на пару код+описание".
RUN_ID="${RUN_ID:-$(date +%s)}"

for index in $(seq 1 "${EVENTS}"); do
  equipment_id="equip-$((index % 5))"
  correlation_id="lab7-${RUN_ID}-${index}"
  curl --fail --silent --show-error \
    -X POST "${BASE_URL}/api/alerts" \
    -H 'Content-Type: application/json' \
    -H "X-Correlation-ID: ${correlation_id}" \
    -d "{\"alert_code\":\"${equipment_id}\",\"description\":\"LOAD_${RUN_ID}_${index}\",\"severity\":\"warning\"}"
  printf '\n'
done
