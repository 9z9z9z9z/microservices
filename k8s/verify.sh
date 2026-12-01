#!/usr/bin/env bash
# Демонстрация сценариев проверки ЛР №4 (вариант 3, alerts.lab.local).
#
# Перед запуском:
#   1. Опубликовать образы 1.0.0 и 1.0.1 в Docker Hub (rolyan293).
#   2. Создать Secret db-secret (см. комментарий в 01-app-config.yaml).
#   3. kubectl apply -f k8s/
#   4. Задать NODE_IP ниже или через окружение.
#
# Запуск: ./k8s/verify.sh
set -euo pipefail

NS="${NS:-msa-v3-rolyan}"
NODE_IP="${NODE_IP:?Задайте NODE_IP — адрес ноды k3s}"
HOST="alerts.lab.local"
BACKEND_IMAGE="docker.io/rolyan293/alert-service-backend"
STEP=0

step() { STEP=$((STEP + 1)); echo; echo "=== [$STEP] $* ==="; }

step "Состояние кластера: все прикладные Pod READY, backend — 2 реплики"
kubectl -n "$NS" get pods -o wide
kubectl -n "$NS" wait --for=condition=Available deployment/backend --timeout=180s
kubectl -n "$NS" wait --for=condition=Available deployment/frontend --timeout=180s
kubectl -n "$NS" wait --for=condition=Available deployment/proxy --timeout=180s
kubectl -n "$NS" rollout status statefulset/db --timeout=180s

step "Главная страница и API доступны через Ingress (host alerts.lab.local)"
curl -sf -H "Host: $HOST" "http://$NODE_IP/" -o /dev/null && echo "GET / -> OK"
curl -sf -H "Host: $HOST" "http://$NODE_IP/api/alerts" | head -c 400; echo

step "Создание алерта через API -> запись видна в PostgreSQL"
ALERT_ID=$(curl -sf -H "Host: $HOST" -H "Content-Type: application/json" \
  -d '{"alert_code":"pump-99","description":"VIBRATION","severity":"warning"}' \
  "http://$NODE_IP/api/alerts" | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
echo "Создан алерт: $ALERT_ID"
kubectl -n "$NS" exec db-0 -- psql -U alerts -d alerts \
  -c "SELECT id, alert_code, description, status FROM alerts WHERE id = '$ALERT_ID';"

step "Self-healing Deployment: удаляем один backend Pod"
kubectl -n "$NS" get pods -l app.kubernetes.io/name=backend
BACKEND_POD=$(kubectl -n "$NS" get pod -l app.kubernetes.io/name=backend -o jsonpath='{.items[0].metadata.name}')
kubectl -n "$NS" delete pod "$BACKEND_POD"
kubectl -n "$NS" wait --for=condition=Available deployment/backend --timeout=180s
kubectl -n "$NS" get pods -l app.kubernetes.io/name=backend -o wide

step "DNS Service backend стабилен при смене Pod IP"
kubectl -n "$NS" run dns-test --rm -i --restart=Never --image=busybox:1.36 \
  -- nslookup backend | grep -A2 "Name"
kubectl -n "$NS" get endpointslices -l kubernetes.io/service-name=backend

step "Масштабирование backend 2 -> 3 -> 2"
kubectl -n "$NS" scale deployment backend --replicas=3
kubectl -n "$NS" rollout status deployment/backend --timeout=180s
kubectl -n "$NS" get deployment,rs,pods -l app.kubernetes.io/name=backend
kubectl -n "$NS" scale deployment backend --replicas=2
kubectl -n "$NS" rollout status deployment/backend --timeout=180s

step "Rolling update backend 1.0.0 -> 1.0.1 и история ревизий"
kubectl -n "$NS" set image deployment/backend "backend=$BACKEND_IMAGE:1.0.1"
kubectl -n "$NS" rollout status deployment/backend --timeout=180s
kubectl -n "$NS" rollout history deployment/backend

step "Откат rollout undo -> предыдущая ревизия"
kubectl -n "$NS" rollout undo deployment/backend
kubectl -n "$NS" rollout status deployment/backend --timeout=180s
kubectl -n "$NS" rollout history deployment/backend
kubectl -n "$NS" get deployment backend -o jsonpath='{.spec.template.spec.containers[0].image}{"\n"}'

step "Сохранность данных: удаляем db-0, PVC остаётся Bound, запись на месте"
kubectl -n "$NS" delete pod db-0
kubectl -n "$NS" rollout status statefulset/db --timeout=180s
kubectl -n "$NS" get pod db-0 -o wide
kubectl -n "$NS" get pvc
kubectl -n "$NS" exec db-0 -- psql -U alerts -d alerts \
  -c "SELECT id, alert_code, description, status FROM alerts WHERE id = '$ALERT_ID';"

step "Итоговое состояние"
kubectl -n "$NS" get all
kubectl -n "$NS" get ingress,pvc,configmap

echo
echo "Все сценарии проверки выполнены."
