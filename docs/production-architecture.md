# StockAI production architecture

## Service boundary

StockAI is deployed from this repository and published as its own Linux ARM64 image. The SourcePoint repository owns the authenticated gateway. StockAI does not publish a host port; the gateway communicates with it over the existing Docker network and its `stockai` alias.

```text
Browser
  -> SourcePoint gateway (authentication and role checks)
  -> http://stockai:5001 on source-point_default
  -> sourcepoint_stockai
       -> sourcepoint_stockai_db on stockai-db:5432
       -> source-point_stockai_model_data mounted at /app/models
```

The app is reachable through the existing SourcePoint StockAI route. SSO is required in production and the gateway/app use the same existing SSO secret. The module repository does not contain that secret.

## Production persistence and migration

The production Compose file names the external resources directly:

| Resource | Existing production name | Purpose |
| --- | --- | --- |
| Docker network | `source-point_default` | Gateway-to-module and app-to-database traffic |
| PostgreSQL volume | `source-point_stockai_db_data` | Existing `stock_market` production database |
| Model volume | `source-point_stockai_model_data` | Runtime model files under `/app/models` |

The database currently contains `daily_prices`, `daily_signals`, `external_stock_research_cache`, `macro_indicators`, `portfolio`, and `quarterly_financials`. Its exact row counts are captured in the deployment job before updating the app. The job makes an encrypted backup, updates only the app container, and verifies each pre-existing table still exists with at least its previous row count. The PostgreSQL container ID is also checked to confirm app deployment did not restart it.

The image includes the versioned baseline model `stock_ai_brain_v2.pkl`. The model volume remains mounted across deployments, so model files generated at runtime survive image replacement. Existing database content is never imported from a repository dump during deployment.

## Application internals

- `app.py`: Flask routes, templates, SSO verification, and Socket.IO setup.
- `db_manager.py`: PostgreSQL connectivity, core table initialization, and BSE price-history writes.
- `ai_engine.py`, `prediction_features.py`, `model.py`: feature construction and inference.
- `daily_hunter.py`, `scheduler_core.py`, `backfiller.py`: recurring research, signal, and history tasks.
- `financial_loader_v2.py`, `macro_loader.py`, `research_data.py`: financial, macro, and supplemental research data.
- `portfolio_manager.py`: portfolio data operations.
- `train_model.py`, `train_worker.py`, `training_process.py`: model training and worker processes.
- `templates/` and `static/`: server-rendered user interface and styles.

The application initializes tables when it starts. Changes should remain additive and must not drop or recreate production tables as part of routine deployment.

## CI/CD and operations

GitHub Actions separates image building from production deployment. CI validates the Compose file and builds the image. A publish workflow builds and pushes ARM64 images to GHCR. A manual deployment selects a published tag and runs on the repository's dedicated `stock-ai-deploy` runner on the Mac mini. The production job stages the public image through the host network, avoiding a slow Docker layer download path in the VM-backed Docker engine.

Operational workflows control the StockAI app and database only. Database stop/restart actions interrupt StockAI and should be used only when needed. Deployment does not restart the database.

## Encrypted backup and recovery

The manual backup workflow exports the live PostgreSQL database in custom format and archives `/app/models`. It encrypts both archives with AES-256-CBC and PBKDF2, verifies decryption and the PostgreSQL archive index, then stores them with a manifest in the protected Mac mini backup directory. The backup key is stored separately from the backups. Recovery requires the key; copy it to a second protected location before depending on the backups for disaster recovery.

For recovery, decrypt the database archive and restore it into a PostgreSQL 18 instance with `pg_restore`; decrypt and extract the model archive into the persistent `/app/models` volume. Validate the restored tables and row counts before reconnecting the SourcePoint gateway.
