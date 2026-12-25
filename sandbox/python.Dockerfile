# Runs the Python target's tests. Built by `bughunt sandbox build`.
FROM python:3.12-slim
RUN pip install --no-cache-dir "pytest>=8,<10"
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=UTC
WORKDIR /work
