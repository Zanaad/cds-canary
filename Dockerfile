FROM node:22-alpine AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app/backend
COPY backend/ ./
RUN pip install --no-cache-dir -e .
COPY --from=web /app/frontend/dist /app/frontend/dist
ENV CANARY_HOST=0.0.0.0
EXPOSE 8000
CMD ["python", "-m", "canary.main"]
