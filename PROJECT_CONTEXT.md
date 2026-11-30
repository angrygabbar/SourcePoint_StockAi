# StockAI developer context

## Purpose

StockAI is a Python application for BSE/Indian-market research, historical price analysis, signal generation, portfolio tracking, and model training. It is served inside SourcePoint through a gateway that handles user authentication and role authorization. Production requires signed SourcePoint SSO tokens.

Predictions are analytical outputs. The code and model do not guarantee accuracy or investment returns.

## Runtime

- Python 3.11, Flask, Flask-SocketIO, PostgreSQL, pandas, scikit-learn, and CPU XGBoost.
- The web application listens on port 5001.
- `scheduler_core.py` starts scheduled data and research jobs with the application.
- `stock_ai_brain_v2.pkl` is the model bundle copied into the application image. Trained model files can also be stored in the persistent `/app/models` directory.
- `SOURCEPOINT_SSO_REQUIRED=true` must remain set in production. The web app is reachable through the SourcePoint gateway and does not publish its port to the host.

## Main code areas

| File or group | Responsibility |
| --- | --- |
| `app.py` | Flask routes, HTTP APIs, templates, and SSO validation |
| `db_manager.py` | PostgreSQL setup and BSE daily-price writes |
| `ai_engine.py`, `model.py`, `prediction_features.py` | Feature preparation and model inference |
| `daily_hunter.py`, `scheduler_core.py`, `backfiller.py` | Signal scans, scheduled jobs, and price-history backfills |
| `financial_loader_v2.py`, `macro_loader.py`, `research_data.py` | Financial, macro, and supplemental research data |
| `portfolio_manager.py` | Portfolio persistence and calculations |
| `train_model.py`, `train_worker.py`, `training_process.py` | Model training and worker coordination |
| `templates/`, `static/` | User interface and static assets |

## Production database

The database is `stock_market` in the existing PostgreSQL 18 service. Current public tables are:

- `daily_prices`: BSE symbol/date price and volume history.
- `daily_signals`: generated signal and confidence records.
- `external_stock_research_cache`: cached supplemental company research payloads.
- `macro_indicators`: date-indexed macro-market values.
- `portfolio`: portfolio positions.
- `quarterly_financials`: company financial-period data.

The existing database has a large historical `daily_prices` table. Do not reset, reseed, or restore repository dumps over the production volume. Routine startup changes should be additive. Deployments take an encrypted backup and ensure no existing table or row count decreases.

## Ownership and integration

This repository owns the StockAI image, production Compose service definitions, CI/image publishing, deployment and operations workflows, and encrypted database/model backups. Production reuses the existing volumes `source-point_stockai_db_data` and `source-point_stockai_model_data` and the network `source-point_default`.

The SourcePoint gateway keeps the `/stock-ai` route and the `STOCK_AI_URL` and `STOCK_AI_SSO_SECRET` settings. It resolves the app at `http://stockai:5001`. The SourcePoint core repository must not build, restart, or remove StockAI containers or volumes.

See [README.md](README.md), [SOURCEPOINT_INTEGRATION.md](SOURCEPOINT_INTEGRATION.md), and [production-architecture.md](docs/production-architecture.md) for local setup, deployment, and recovery details.
