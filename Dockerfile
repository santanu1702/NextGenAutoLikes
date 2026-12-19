FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

# build tools are only needed if a tgcrypto wheel is unavailable for your platform
RUN apt-get update -y && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir -r requirements.txt

COPY . .
# keep the SQLite file on a volume so language choices survive redeploys
VOLUME ["/app/data"]
CMD ["python", "main.py"]
