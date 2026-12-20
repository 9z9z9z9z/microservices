FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY generated/ ./generated/
COPY observability.py grpc_client.py main.py ./

EXPOSE 8000
# Access log Uvicorn отключён: каждый запрос уже пишется JSON-логом middleware.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
