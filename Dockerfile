FROM node:22-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/*.py backend/
COPY --from=frontend /app/frontend/dist frontend/dist

# Run without root rights, with one folder that the app may write to.
RUN useradd --system app && mkdir data && chown app data
USER app
# The page has the same address as the API, so no other site needs access.
ENV PYTHONUNBUFFERED=1 CACHE_DB_PATH=/app/data/cin_cache.db CORS_ORIGINS=""
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
