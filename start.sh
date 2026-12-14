#!/bin/bash
cd "$(dirname "$0")"

echo "Запускаю PostgreSQL..."
docker compose up -d db

echo "Жду, пока база будет готова..."
until docker compose exec -T db pg_isready -q; do
  sleep 1
done

echo "Запускаю бота..."
source venv/Scripts/activate
python -m app.main