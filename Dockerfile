FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PORT=8000
EXPOSE 8000

# SERVER_API_KEY, DATABASE_URL, and other secrets come from ECS / Secrets Manager at runtime.
CMD gunicorn server:app -k uvicorn_worker.UvicornWorker --bind 0.0.0.0:${PORT}
