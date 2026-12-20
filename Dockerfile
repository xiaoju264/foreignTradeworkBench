FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN corepack enable && corepack prepare pnpm@11.25.0 --activate && pnpm install --frozen-lockfile --ignore-scripts
COPY frontend/ ./
RUN node node_modules/typescript/bin/tsc --noEmit && node node_modules/vite/bin/vite.js build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 WORKBENCH_DATA=/data WORKBENCH_PRODUCTION=1
COPY backend/requirements.txt backend/requirements-ocr.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-ocr.txt
COPY backend/ ./backend/
COPY --from=frontend /build/dist ./frontend/dist/
RUN mkdir -p /data
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
