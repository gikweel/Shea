# Deploying the SHEA web server

This guide covers hosting the SHEA web UI + API so it is always running and you
do not have to start the desktop server yourself.

> **Why not Cloudflare Workers?** Workers runs JavaScript/Pyodide, has no
> filesystem, and cannot run a real Python server process, SQLite file storage,
> or the OS keyring. `wrangler deploy` on this repository fails with
> *"Could not detect a directory containing static files"* because SHEA is not a
> static site or a Worker. Deploy the Docker image below to a Python-capable
> host instead. (You can still put Cloudflare in front — see
> [Cloudflare in front](#cloudflare-in-front-tunnel--access).)

## What the container does

- Runs `uvicorn shea.api.server:create_app --factory --host 0.0.0.0` on
  `$PORT` (default `8080`).
- Serves the bundled web GUI at `/` and the API under `/api/`.
- Stores the SQLite database at `/data/shea.db` — **mount a persistent volume
  on `/data`** or your data is lost on redeploy.

Configuration via environment variables (all optional):

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `8080` | Listen port (set automatically by most platforms) |
| `SHEA_DB_PATH` | `/data/shea.db` | SQLite database location |
| `SHEA_WORKSPACE` | `/data/workspace` | Workspace root for file operations |
| `SHEA_MODEL_PROVIDER` / `SHEA_MODEL_NAME` / `SHEA_MODEL_API_KEY` | — | Model backend configured from the environment |
| `SHEA_ALLOWED_ORIGINS` | `*` | CORS origins; set this if you serve the UI from a different origin |

Health check endpoint: `GET /api/observability/health`.

## Option A — Railway (simplest)

1. Push this repository to GitHub (already done).
2. In Railway, **New Project → Deploy from GitHub repo** and pick `Shea`.
   Railway auto-detects the `Dockerfile`.
3. Add a **volume**: Service → Volumes → mount at `/data`.
4. Set any environment variables you need (e.g. `SHEA_MODEL_API_KEY`).
5. Railway assigns a public domain under Settings → Networking; the container
   already listens on Railway's `$PORT`.

## Option B — Fly.io

```bash
fly launch --no-deploy          # detects the Dockerfile, pick a region
fly volumes create shea_data --size 1 --region <your-region>
fly deploy
```

Fly routes HTTPS to your app automatically. Make sure `fly.toml` maps to the
internal port 8080 (or set `PORT` to match whatever internal port you choose).

## Option C — Any VPS / Docker host

```bash
docker build -t shea .
docker volume create shea_data
docker run -d --name shea -p 8080:8080 \
  -v shea_data:/data \
  -e SHEA_MODEL_API_KEY=... \
  --restart unless-stopped \
  shea
```

Put nginx/Caddy in front for TLS, or use a Cloudflare Tunnel (below).

## ⚠️ Security: the API currently has no authentication

SHEA was designed as a localhost desktop app, and the API exposes chat,
memory, credentials, and tool-execution routes with **no login**. Before
exposing a hosted instance to the internet, put an authentication layer in
front of it. Do **not** rely on URL obscurity.

## Cloudflare in front (Tunnel + Access)

This keeps Cloudflare in the picture without Workers:

1. Run SHEA anywhere (VPS, home server, Railway) using the instructions above.
2. Install `cloudflared` on the host and create a tunnel that points at
   `http://localhost:8080`.
3. Attach a **Cloudflare Access** application to the tunnel hostname.
   Access puts a login (Google/GitHub/email OTP) in front of the whole app,
   which closes the no-auth gap without changing any SHEA code.

This gives you a `shea.yourdomain.com` URL, TLS, DDoS protection, and SSO —
the parts of Cloudflare that actually fit SHEA's architecture.

## Notes for server deployments

- **OS keyring is unavailable** in containers. Model credentials saved through
  the settings UI fall back to best-effort behaviour (a warning is logged);
  prefer the `SHEA_MODEL_*` environment variables on a server.
- The desktop auto-update / rollback features do not apply to container
  deployments; update by pulling a new image.
