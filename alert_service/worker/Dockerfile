FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY alert_service/__init__.py ./alert_service/__init__.py
COPY alert_service/backend/__init__.py ./alert_service/backend/__init__.py
COPY alert_service/backend/events.py ./alert_service/backend/events.py
COPY alert_service/worker/__init__.py ./alert_service/worker/__init__.py
COPY alert_service/worker/consumer.py ./alert_service/worker/consumer.py

EXPOSE 8001
CMD ["python", "-m", "alert_service.worker.consumer"]
