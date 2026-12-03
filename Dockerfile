FROM node:22-alpine AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Dependencies only: this layer is rebuilt when pyproject.toml changes, not on every code edit.
FROM python:3.12-slim AS deps
COPY backend/pyproject.toml /tmp/
RUN python -m venv /venv && python -c "import tomllib, subprocess; \
deps = tomllib.load(open('/tmp/pyproject.toml', 'rb'))['project']['dependencies']; \
subprocess.check_call(['/venv/bin/pip', 'install', '--no-cache-dir', *deps])"

FROM python:3.12-slim
RUN useradd --system --no-create-home canary
COPY --from=deps /venv /venv
ENV PATH=/venv/bin:$PATH CANARY_HOST=0.0.0.0
WORKDIR /app/backend
COPY backend/canary ./canary
COPY --from=web /app/frontend/dist /app/frontend/dist
RUN mkdir data && chown canary data  # SQLite (§3); a volume keeps it across restarts
USER canary
EXPOSE 8000
CMD ["python", "-m", "canary.main"]
