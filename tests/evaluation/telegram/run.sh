#!/usr/bin/env bash
# Isolated benchmark. Never use the application's database or Telegram credentials.
set -euo pipefail
cd "$(dirname "$0")/../../.."
limit="${1:-90}"
[[ "$limit" =~ ^([1-9]|[1-8][0-9]|90)$ ]] || { echo 'Use 1 to 90 turns.' >&2; exit 2; }
db=$(docker run --rm -d -p 127.0.0.1::5432 -e POSTGRES_USER=news_agent \
    -e POSTGRES_PASSWORD=news_agent -e POSTGRES_DB=news_agent_alert_tests pgvector/pgvector:pg16)
trap 'docker stop "$db" >/dev/null' EXIT
for i in {1..30}; do
    if docker exec "$db" pg_isready -h 127.0.0.1 -U news_agent -d news_agent_alert_tests -q; then break; fi
    sleep 1
done
endpoint=$(docker port "$db" 5432/tcp)
url="postgresql+asyncpg://news_agent:news_agent@$endpoint/news_agent_alert_tests"
isolated() {
    env -i HOME="$HOME" PATH="$PATH" PYTHONPATH=src:tests/regression \
        DATABASE_URL="$url" NEWS_AGENT_TEST_DATABASE_URL="$url" OPENAI_API_KEY="" \
        TELEGRAM_BOT_TOKEN="" "$@"
}
isolated .venv/bin/alembic upgrade head
isolated .venv/bin/python tests/evaluation/telegram/run.py --limit "$limit"
