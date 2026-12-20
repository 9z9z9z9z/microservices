# Microservices — учебный проект

Ветка `lab4` содержит сервис оповещений оборудования (вариант 3) и его развертывание в односерверном кластере k3s.

**Манифесты Kubernetes и сценарии проверки:** каталог [k8s/](k8s/), отчёт — [reports/REPORT_LAB4.md](reports/REPORT_LAB4.md).

**ЛР №5 (gRPC, REST-фасад, API Gateway, надёжность):** отчёт — [reports/REPORT_LAB5.md](reports/REPORT_LAB5.md); контракт — [proto/notice.proto](proto/notice.proto), сервисы — [alert_service/grpc_service/](alert_service/grpc_service/) и [alert_service/rest_facade/](alert_service/rest_facade/).

**ЛР №6 (мониторинг: Prometheus, Grafana, Loki, Alloy):** отчёт — [reports/REPORT_LAB6.md](reports/REPORT_LAB6.md); values — [helm/](helm/), манифесты наблюдаемости — [k8s/10-service-monitor.yaml](k8s/10-service-monitor.yaml), [k8s/11-prometheus-rule.yaml](k8s/11-prometheus-rule.yaml), [k8s/12-dashboard-configmap.yaml](k8s/12-dashboard-configmap.yaml), сценарии — [scripts/](scripts/), инструментация — [alert_service/rest_facade/observability.py](alert_service/rest_facade/observability.py).

**Запуск через Docker Compose, схема сервисов, API и проверки:** см. [reports/README_lab3.md](reports/README_lab3.md).

Отчёты и описания предыдущих лабораторных собраны в каталоге [reports/](reports/).
