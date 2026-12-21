# One image with everything: the built frontend + the FastAPI backend that also serves it.

# ---- Stage 1: build the frontend (HTML/JS/CSS) with Node ----
FROM node:22-alpine AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build                      # writes the finished site to /frontend/dist

# ---- Stage 2: the Python backend ----
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./
COPY --from=frontend /frontend/dist ./static

# Don't run as root inside the container
RUN useradd --create-home appuser
USER appuser

ENV PORT=8000
EXPOSE 8000
# 1) bring the database tables up to date, 2) start the server.
# --proxy-headers: behind a hosting proxy, use the visitor's real IP (needed for rate limiting).
CMD alembic upgrade head && \
    uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"