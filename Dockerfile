# Bothost монтирует исходники Git поверх /app при запуске.
# Поэтому пакеты ставим в системный site-packages, а не в /app/.venv.
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /app/data && chmod 777 /app/data

ENV PYTHONPATH=/app
ENV DATA_DIR=/app/data

CMD ["python", "-m", "src.main"]
