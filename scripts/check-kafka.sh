#!/usr/bin/env bash
# Проверка состояния учебного Kafka кластера (ЛР 7, вариант 3).
set -euo pipefail

KAFKA_NAMESPACE="${KAFKA_NAMESPACE:-kafka}"
KAFKA_CLUSTER="${KAFKA_CLUSTER:-lab-kafka}"

kubectl get kafka,kafkanodepool,kafkatopic -n "${KAFKA_NAMESPACE}"
kubectl get pods,pvc -n "${KAFKA_NAMESPACE}" -o wide

KAFKA_POD="$(kubectl get pods -n "${KAFKA_NAMESPACE}" \
  -l "strimzi.io/cluster=${KAFKA_CLUSTER},strimzi.io/component-type=kafka" \
  -o jsonpath='{.items[0].metadata.name}')"

if [[ -z "${KAFKA_POD}" ]]; then
  echo "Kafka Pod не найден" >&2
  exit 1
fi

kubectl exec -n "${KAFKA_NAMESPACE}" "${KAFKA_POD}" -- \
  bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
