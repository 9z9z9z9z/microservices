FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY alert_service/__init__.py ./alert_service/__init__.py
COPY alert_service/backend/__init__.py ./alert_service/backend/__init__.py
COPY alert_service/backend/main.py ./alert_service/backend/main.py
COPY alert_service/kafka_events ./alert_service/kafka_events

EXPOSE 8000
CMD ["uvicorn", "alert_service.backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--root-path", "/api"]
