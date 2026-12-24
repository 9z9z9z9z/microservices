FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GRPC_TARGET=domain-grpc:50051 \
    GRPC_DEADLINE=0.3

WORKDIR /app

COPY rest_facade/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY proto/domain.proto ./proto/domain.proto
RUN mkdir -p /app/generated \
    && python -m grpc_tools.protoc \
       -I ./proto \
       --python_out=./generated \
       --grpc_python_out=./generated \
       ./proto/domain.proto

COPY rest_facade/main.py ./main.py
COPY rest_facade/grpc_client.py ./grpc_client.py
COPY rest_facade/observability.py ./observability.py
ENV PYTHONPATH=/app/generated:/app

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
