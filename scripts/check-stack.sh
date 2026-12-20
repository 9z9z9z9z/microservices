#!/usr/bin/env sh
set -eu

NAMESPACE=${MONITORING_NAMESPACE:-monitoring}

kubectl get pods -n "$NAMESPACE" -o wide
echo "\n\n"
kubectl get svc -n "$NAMESPACE"
echo "\n\n"
kubectl get pvc -n "$NAMESPACE"
echo "\n\n"
kubectl get servicemonitor,prometheusrule -A

echo "\nПроверка завершена. Убедитесь, что основные Pod имеют состояние Running и Ready."

