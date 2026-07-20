# Bothost при запуске монтирует Git в /app — пакеты нельзя держать в /app/.venv.
# pip ставит их в системный site-packages (/usr/local/...), они переживают mount.
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /app/data && chmod 777 /app/data

ENV PYTHONPATH=/app
ENV DATA_DIR=/app/data
ENV PYTHONUNBUFFERED=1

CMD ["python", "main.py"]
