FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=10000 DATABASE_PATH=/app/runtime/twiggy.sqlite3
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ ./app/
COPY data/twiggy_genie_v1/*.json ./data/twiggy_genie_v1/
COPY data/twiggy_genie_v1/*.json.gz ./data/twiggy_genie_v1/
COPY data/twiggy_genie_v1/README.md ./data/twiggy_genie_v1/
COPY --from=frontend /build/dist ./web/dist
RUN useradd --create-home --uid 10001 twiggy && mkdir -p /app/runtime && chown -R twiggy:twiggy /app/runtime
USER twiggy
EXPOSE 10000
CMD ["sh","-c","exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]
