FROM node:24-slim AS web-builder
WORKDIR /build/web
COPY web/package.json ./
RUN npm install --no-package-lock
COPY web/ ./
RUN npm run build

FROM python:3.14-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY scripts ./scripts
COPY --from=web-builder /build/web/dist ./web/dist
ENV QUERYPULSE_DB_PATH=/data/querypulse.db
EXPOSE 8000
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
