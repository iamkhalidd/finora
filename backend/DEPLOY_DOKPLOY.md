# Deploying the backend and database on Dokploy

The backend is built from `backend/Dockerfile` and listens on port **8000**.
Tables are created automatically on startup (`Base.metadata.create_all`), so a new
empty database works without migrations.

## 1. Create the database

Dokploy → your project → **Create Service → Database → PostgreSQL**

- Name: `finora-db`, database `finora`, user `finora`, strong password
- Use Postgres 16 or newer (match or exceed your current database's major version)
- Deploy it. Copy the **Internal Connection URL** (it looks like
  `postgresql://finora:<pw>@<project>-finora-db-xxxx:5432/finora`).
- Leave the external port closed unless you need it for the data copy below.

## 2. Create the backend application

Dokploy → **Create Service → Application**

- **Provider:** GitHub → repo `finora`, branch `main`
- **Build Type:** Dockerfile
- **Build Path:** `/backend`, Dockerfile path: `Dockerfile`
- **Environment:**
  ```
  DATABASE_URL=<internal connection URL from step 1>
  SECRET_KEY=<new long random string, e.g. openssl rand -hex 32>
  CORS_ORIGINS=https://<your-frontend-domain>
  COOKIE_SECURE=true
  INBOUND_EMAIL_DOMAIN=<same as on Render, if you use email import>
  INBOUND_EMAIL_SECRET=<same as on Render>
  ```
  `DATABASE_URL` may be plain `postgresql://...`; the app converts it for asyncpg.
  Don't add `sslmode=require` for the internal URL: the database is on Dokploy's
  private network.
- **Domains:** add e.g. `api.yourdomain.com`, container port `8000`, HTTPS on
  (Let's Encrypt). Point an A record for that host at your Dokploy server first.
- Deploy, then open `https://api.yourdomain.com/` — it should answer
  `{"message":"Welcome to the Finora API server!"}`.

> Keeping the same `SECRET_KEY` as on Render keeps users signed in across the move.
> A new one signs everyone out once; either is fine.

## 3. Copy your existing data (optional)

Skip this if you're starting fresh. Otherwise, from any machine with the
PostgreSQL client tools:

```bash
# Dump the old database (the connection string from Render/Neon)
pg_dump --no-owner --no-acl -Fc "<OLD_DATABASE_URL>" -f finora.dump

# Restore into the Dokploy database. Temporarily expose its external port in
# Dokploy (Database → External Credentials), then:
pg_restore --no-owner --no-acl -d "postgresql://finora:<pw>@<server-ip>:<external-port>/finora" finora.dump
```

Do the restore **before** the backend's first start, or with the backend stopped,
so `create_all` doesn't create empty tables first (if it already did, add
`--clean --if-exists` to `pg_restore`). Close the external port afterwards.

## 4. Point everything at the new API

- **Frontend:** set `NEXT_PUBLIC_API_URL=https://api.yourdomain.com` (no trailing
  slash, no `/api/v1`) and redeploy the frontend.
- **Email worker:** change `API_URL` in `email-worker/wrangler.toml` and run
  `npx wrangler deploy`.
- Once everything works, suspend the Render service and the old database.

## Backups

Dokploy → finora-db → **Backups**: add an S3 destination and a daily schedule.
