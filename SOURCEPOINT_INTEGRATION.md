# StockAI integration with SourcePoint

StockAI runs as a module with its own image and production workflow. SourcePoint remains the entry point for users: its gateway handles the existing route, authentication, admin/developer authorization, and signed single sign-on tokens.

## Runtime contract

- The gateway calls the `stockai` host alias at `http://stockai:5001` on the shared `source-point_default` Docker network.
- StockAI listens on container port `5001`; it does not publish a host port.
- Production sets `SOURCEPOINT_SSO_REQUIRED=true` and supplies the same `STOCK_AI_SSO_SECRET` value to the gateway and StockAI.
- The StockAI app connects to `stockai-db:5432` using the dedicated `stock_market` database.
- The repository owns the application image and module Compose definition. SourcePoint's main Compose deployment must not rebuild or restart the StockAI app or database.

## Server configuration

The Mac mini keeps the production settings in:

```text
/Users/gaurav/Developer/SourcePoint_StockAi/.env.production
```

The file is restricted to the deployment account and is not in Git. It contains the existing production database credentials and SSO secret. The repository includes only placeholders in `.env.example`.

## Persistent data

The module Compose file reuses the existing external volumes:

- `source-point_stockai_db_data` at `/var/lib/postgresql`
- `source-point_stockai_model_data` at `/app/models`

Both names are explicit and external. A deployment does not run a seed, restore a dump, or recreate the database container. The pipeline backs up the database and model volume before changing the app image and verifies that existing row counts remain intact.

See [production-architecture.md](docs/production-architecture.md) for the topology, data tables, deployment checks, and recovery details.
