# CDS Canary

> **Educational simulation only.** Synthetic data, illustrative rules, no clinical use, no connection to real systems.

Monitors simulated hospital clinical decision support (CDS) alert rules like production services. Design: [TECHNICAL_DESIGN.md](TECHNICAL_DESIGN.md).

## Quickstart

```sh
docker compose up --build   # http://127.0.0.1:8000
make dev                    # backend :8000 + Vite :5173 (needs Python 3.12, Node 22)
make test
```
