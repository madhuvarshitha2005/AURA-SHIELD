# Reproducible single-container build: Vite frontend + FastAPI backend.
FROM node:20-bookworm-slim AS frontend-build
WORKDIR /src/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AURA_PRELOAD_CITIES=0
WORKDIR /app
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ ./backend/
COPY ml/ ./ml/
# Model binaries are generated locally and are intentionally Git-ignored. Build both supported-city
# models from the checked-in datasets so a clean checkout produces a usable container image.
RUN python /app/ml/train.py --city bengaluru \
    && python /app/ml/train.py --city hyderabad
COPY --from=frontend-build /src/backend/static ./backend/static
EXPOSE 8000
WORKDIR /app/backend
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
