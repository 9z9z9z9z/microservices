#!/usr/bin/env bash
# Состояние consumer group варианта 3: current offset, log end offset, lag.
set -euo pipefail

KAFKA_NAMESPACE="${KAFKA_NAMESPACE:-kafka}"
KAFKA_CLUSTER="${KAFKA_CLUSTER:-lab-kafka}"
GROUP_ID="${GROUP_ID:-maintenance-events-worker-v1}"

KAFKA_POD="$(kubectl get pods -n "${KAFKA_NAMESPACE}" \
  -l "strimzi.io/cluster=${KAFKA_CLUSTER},strimzi.io/component-type=kafka" \
  -o jsonpath='{.items[0].metadata.name}')"

kubectl exec -n "${KAFKA_NAMESPACE}" "${KAFKA_POD}" -- \
  bin/kafka-consumer-groups.sh \
  --bootstrap-server localhost:9092 \
  --group "${GROUP_ID}" \
  --describe
