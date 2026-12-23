FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GRPC_PORT=50051

WORKDIR /app

COPY grpc_service/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY proto/domain.proto ./proto/domain.proto
RUN mkdir -p /app/generated \
    && python -m grpc_tools.protoc \
       -I ./proto \
       --python_out=./generated \
       --grpc_python_out=./generated \
       ./proto/domain.proto

COPY grpc_service/server.py ./server.py
COPY grpc_service/repository.py ./repository.py
ENV PYTHONPATH=/app/generated:/app

EXPOSE 50051
CMD ["python", "server.py"]
