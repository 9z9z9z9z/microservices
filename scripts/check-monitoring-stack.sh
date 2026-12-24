#!/usr/bin/env sh
set -eu

echo "===== HELM RELEASES ====="
helm list -n monitoring

echo "===== MONITORING PODS ====="
kubectl get pods -n monitoring -o wide

echo "===== MONITORING SERVICES / PVC ====="
kubectl get svc,pvc -n monitoring

echo "===== APPLICATION MONITORING OBJECTS ====="
kubectl get servicemonitor,prometheusrule -n msa-v3-drlivsie

echo "===== ALLOY RECENT LOGS ====="
kubectl logs -n monitoring daemonset/alloy --tail=40
