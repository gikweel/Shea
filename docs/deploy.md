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
  `$PORT` (default `7860`).
- Serves the bundled web GUI at `/` and the API under `/api/`.
- Stores the SQLite database at `/data/shea.db` — **mount a persistent volume
  on `/data`** or your data is lost on redeploy.

Configuration via environment variables (all optional):

| Variable | Default | Purpose |
|---|---|---|
| `PORT` | `7860` | Listen port (set automatically by most platforms) |
| `SHEA_DB_PATH` | `/data/shea.db` | SQLite database location |
| `SHEA_WORKSPACE` | `/data/workspace` | Workspace root for file operations |
| `SHEA_MODEL_PROVIDER` / `SHEA_MODEL_NAME` / `SHEA_MODEL_API_KEY` | — | Model backend configured from the environment |
| `SHEA_ALLOWED_ORIGINS` | `*` | CORS origins; set this if you serve the UI from a different origin |
| `SHEA_API_TOKEN` | *(unset)* | **Access token.** When set, every `/api` request requires it (via the web login screen or `Authorization: Bearer`). Strongly recommended on any hosted deployment — generate one with `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` |

Health check endpoint: `GET /healthz` (unauthenticated liveness probe for
hosting platforms). The richer authenticated status lives at
`GET /api/observability/health`.

## Option A — Render (blueprint included)

This repository ships a `render.yaml` Blueprint:

1. Push this repository to GitHub (already done).
2. In Render, **New → Blueprint** and pick the `Shea` repository. Render
   detects `render.yaml`, builds the `Dockerfile`, and provisions a 1 GB
   disk mounted at `/data` for the SQLite database.
3. When prompted, paste a value for `SHEA_API_TOKEN` — this is the access
   token you will type into the web login screen. Generate it locally with
   `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` and store
   it in your password manager. Rotate it anytime via Render → Environment.
4. Render assigns a public `*.onrender.com` HTTPS URL; the container already
   listens on Render's `$PORT`.

> **Free tier behaviour (intentional here):** Render's free plan keeps the
> container's filesystem **ephemeral** — chats, memory, and settings reset
> on restart and redeploy — and the service **sleeps after 15 minutes of
> inactivity** (a cold start of ~30s on the next visit). For a hosted web
> version that should not retain user content this is a feature, not a bug.
> If you later want persistence, add a paid plan and a disk mounted at
> `/data` (see the commented block in `render.yaml`).

## Option B — Hugging Face Spaces

> **⚠️ Requires a paid plan (PRO, ~$9/mo).** Since mid-2026, Hugging Face no
> longer allows free accounts to create Docker (or Gradio) Spaces — only
> static Spaces are free. If you have PRO, the instructions below work.

Hugging Face Spaces hosts Docker containers at a public
`https://<username>-<space>.hf.space` URL. Spaces sleep after 48 hours of
inactivity and reset on wake/restart (ephemeral filesystem — the SQLite data
is session-lived).

1. Create a free account at [huggingface.co](https://huggingface.co).
2. Create a Space: **New Space** → name it (e.g. `shea`) → SDK: **Docker** →
   public → create.
3. Add your access token as a Space secret: Space **Settings → Variables and
   secrets** → new secret `SHEA_API_TOKEN` with a generated value
   (`python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`).
4. Push this repository into the Space (Spaces are Git repos; use an HF
   token as the password):

   ```bash
   git clone https://github.com/<you>/Shea && cd Shea
   git remote add space https://<hf-username>:<hf-token>@huggingface.co/spaces/<hf-username>/shea
   git push space main
   ```

   The `README.md` already carries the Space front-matter (`sdk: docker`,
   `app_port: 7860`) and the Dockerfile defaults to port 7860, which is what
   Spaces expects.
5. The Space builds (~2–3 min) and serves at the Space URL. The login screen
   appears on first visit; paste `SHEA_API_TOKEN` to unlock.

> Waking a sleeping Space: just open the URL. Building/deploying new versions
> happens automatically on `git push space main`.

## Option C — Railway

1. Push this repository to GitHub (already done).
2. In Railway, **New Project → Deploy from GitHub repo** and pick `Shea`.
   Railway auto-detects the `Dockerfile`.
3. Add a **volume**: Service → Volumes → mount at `/data`.
4. Set the environment variables you need — including `SHEA_API_TOKEN`.
5. Railway assigns a public domain under Settings → Networking; the container
   already listens on Railway's `$PORT`.

## Option D — Fly.io

```bash
fly launch --no-deploy          # detects the Dockerfile, pick a region
fly volumes create shea_data --size 1 --region <your-region>
fly deploy
```

Fly routes HTTPS to your app automatically. Make sure `fly.toml` maps to the
internal port 7860 (or set `PORT` to match whatever internal port you choose).

## Option E — Any VPS / Docker host

```bash
docker build -t shea .
docker volume create shea_data
docker run -d --name shea -p 7860:7860 \
  -v shea_data:/data \
  -e SHEA_API_TOKEN=... \
  -e SHEA_MODEL_API_KEY=... \
  --restart unless-stopped \
  shea
```

Put nginx/Caddy in front for TLS, or use a Cloudflare Tunnel (below).

## ⚠️ Security: protect a hosted instance

SHEA was designed as a localhost desktop app, and the API exposes chat,
memory, credentials, and tool-execution routes. Before exposing a hosted
instance to the internet, do **one** of the following (both is fine):

- **Set `SHEA_API_TOKEN`** (built-in, recommended). The API then rejects
  unauthenticated requests, and the web UI shows a login screen that
  exchanges the token for an HTTP-only cookie. Works on any host, no domain
  required.
- **Put Cloudflare Access in front** (see below) for SSO-style login without
  changing the app.

Do **not** rely on URL obscurity.

## Cloudflare in front (Tunnel + Access)

This keeps Cloudflare in the picture without Workers:

1. Run SHEA anywhere (VPS, home server, Railway) using the instructions above.
2. Install `cloudflared` on the host and create a tunnel that points at
   `http://localhost:7860`.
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
