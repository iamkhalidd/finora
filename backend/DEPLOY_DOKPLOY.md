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

## 5. Assistant: Redis and the background worker

The assistant runs its jobs (email sync, briefings, approved actions) in a separate
worker process that reads jobs from Redis. The API keeps working without them, but
approved actions then run inside the request and nothing runs on a schedule.

1. **Redis:** Create Service → Database → **Redis** (`finora-redis`). Deploy it and
   copy its **Internal Connection URL** (`redis://default:<pw>@<host>:6379`).
2. **Encryption key** for stored account tokens. Generate one locally:
   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
   Keep a copy somewhere safe: losing it means everyone has to reconnect their accounts.
3. **finora-api → Environment:** add
   ```
   REDIS_URL=<internal Redis URL>
   TOKEN_ENCRYPTION_KEY=<key from step 2>
   ```
   and redeploy.
4. **Worker:** Create Service → Application (`finora-worker`), same GitHub repo, branch,
   build type and build path as the API. Copy the API's whole environment into it.
   Under **Advanced → Run command** set:
   ```
   arq app.worker.WorkerSettings
   ```
   No domain and no port: the worker only talks to Redis and Postgres. Deploy it.
5. In the app open **Settings → Assistant**. The "System" card at the bottom should show
   the job queue connected, the background worker running and token encryption on.

To rotate the encryption key, put the new key first: `TOKEN_ENCRYPTION_KEY=<new>,<old>`.

## 6. Assistant: Gmail and DeepSeek

1. **Google Cloud:** a project with the **Gmail API** enabled, an OAuth consent screen
   (External; in Testing mode only the listed test users can connect), and an OAuth
   client of type **Web application** whose authorized redirect URI is
   `https://<api domain>/api/v1/assistant/google/callback`.
2. **DeepSeek:** an API key from platform.deepseek.com.
3. Add to **both finora-api and finora-worker** → Environment:
   ```
   GOOGLE_CLIENT_ID=<client id>
   GOOGLE_CLIENT_SECRET=<client secret>
   DEEPSEEK_API_KEY=<key>
   PUBLIC_API_URL=https://<api domain>
   FRONTEND_URL=https://<frontend domain>   # optional, defaults to the first CORS origin
   ```
   Optional: `DEEPSEEK_FAST_MODEL`, `DEEPSEEK_SMART_MODEL`, `GOOGLE_REDIRECT_URI`.
   Redeploy both.
4. In the app open **Assistant → settings (gear)**: Gmail and AI should show ready. Then on
   the Assistant page tap **Connect Gmail**, and turn the assistant on so it syncs every
   15 minutes and writes the morning briefing.

## Backups

Dokploy → finora-db → **Backups**: add an S3 destination and a daily schedule.
