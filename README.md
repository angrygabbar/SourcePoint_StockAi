# SourcePoint StockAI

Standalone StockAI application for the SourcePoint platform. SourcePoint continues to authenticate users and route approved requests to StockAI; this repository owns the StockAI application image, PostgreSQL service definition, production deployment, operations, and backups.

## Production layout

- Flask and Socket.IO application: container `sourcepoint_stockai`, private port `5001`.
- PostgreSQL: container `sourcepoint_stockai_db`, database `stock_market`.
- The app and database have no host-published ports. They communicate over Docker network `source-point_default`.
- SourcePoint reaches the app at `http://stockai:5001`; the `stockai` network alias remains available to the gateway.
- The app requires SourcePoint SSO in production. Its SSO secret is held in the Mac mini's protected `.env.production` file.
- Production uses the existing external volumes `source-point_stockai_db_data` and `source-point_stockai_model_data`. They are declared external so Compose cannot create replacements or delete them.
- The current PostgreSQL volume contains the existing StockAI tables and history. Deployment checks compare row counts before and after and refuse to accept a decrease.

## Development

Install Python 3.11 and the packages in `requirements.txt`, provide the variables in `.env.example` with a local PostgreSQL instance, and run:

```bash
python db_manager.py
python app.py
```

The development app listens on port `5001`. Production keeps SSO required and is reached through the SourcePoint gateway.

## GitHub pipelines

- `ci.yml` validates the production Compose configuration and builds the container image.
- `publish-image.yml` publishes a `linux/arm64` image to `ghcr.io/angrygabbar/sourcepoint-stockai`, tagged with the commit and `main`.
- `deploy-production.yml` is a manual pipeline. Select a published tag; it checks the current containers and volumes, saves an encrypted database/model backup, updates only the StockAI app image, checks health and gateway connectivity, and verifies that existing table row counts did not decrease. The existing database container is not restarted during an app deployment.
- `operations.yml` provides separate start, stop, restart, and status operations for the app and database.
- `backup-production.yml` creates an encrypted, verified database and model-volume backup.

Production workflows run on the dedicated `stock-ai-deploy` self-hosted runner on the Mac mini. CI and image publication run on GitHub-hosted runners.

## Protected backups

Backups are stored under `~/.config/sourcepoint/backups/stockai/` on the Mac mini. The encryption key is kept separately at `~/.config/sourcepoint/keys/stockai-backup.key`; both directories and the files are restricted to the Mac mini deployment account. Each backup includes a PostgreSQL custom-format dump, an archive of `/app/models`, a manifest, and checks that the encrypted files decrypt and the database archive can be listed. Keep a protected copy of the key outside the Mac mini before relying on these backups for disaster recovery.

## Local production Compose validation

```bash
docker compose --project-name sourcepoint-stockai --env-file .env.example -f docker-compose.prod.yml config --quiet
```

Do not run `docker compose down -v` against the production project. Production volumes are external and hold the retained StockAI data.
