# 17. Deploying to Render

**Code:** [`render.yaml`](../../render.yaml) · **Spec:** R-7 · **Live details:**
[`deployed.md`](../../deployed.md)

The live demo is one free Render web service, described in `render.yaml` (a "Blueprint"):
Render reads the file and creates the service with those settings.

## What Render does

1. **Build** (once per deploy): `pip install -r requirements.txt`, then
   `python -m rag.ingest --rebuild`, which parses the corpus, chunks it, embeds it and writes the
   Chroma index (189 chunks, 12 documents). Building the index here means no database is needed
   (R-7.3): the corpus and mock data are in the repository, and the index is rebuilt from them.
2. **Start:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Render chooses the port.
   The app starts the MCP server as a child process over stdio, as it does locally.
3. **Health check:** Render calls `/health` and only switches traffic to the new version once it
   answers. A broken build therefore never replaces a working one.

## Design decisions

- **The model cache is inside the project folder.** fastembed normally caches the 67 MB model in
  the system temp folder. Render keeps only the project folder (`/opt/render/project/src`)
  between the build and the running service, so the model would be downloaded again on the first
  question after every deploy. `FASTEMBED_CACHE_PATH` and `HF_HOME` point inside the project, so
  the build's download is reused.
- **Deploys come only from CI.** `autoDeploy: false`; the CI `deploy` job calls Render's deploy
  hook after the tests pass on `main` (explainer 16).
- **The API key is not in the file.** `OPENROUTER_API_KEY` is marked `sync: false`, so Render
  asks for it when the Blueprint is created and stores it as a secret. The MCP server never
  receives it (the `SERVER_ENV_VARS` allow-list).
- **Settings match `.env.example`**, including the fixed reference date (2027-01-06) so the demo
  questions give the same dates as in the documentation.
- **Mock data resets on restart.** Tickets and traces are written to `runtime/` on the service's
  temporary disk. After a restart, Demo B's ticket is HR-1006 again, which keeps the demo
  repeatable. Nothing real is stored.

## Memory (512 MB on the free plan)

Measured locally (Windows) with Demo A once and Demo B twice:

| Process | After startup | Peak |
|---|---|---|
| Web app (FastAPI, agent) | 114 MB | 120 MB |
| MCP server (Chroma, embedding model) | 142 MB | 317 MB |
| **Total** | **256 MB** | **~437 MB** |

The MCP server grows on the first question, when the embedding model loads. This leaves about
75 MB to spare. If it is too close, the first thing to try is limiting ONNX Runtime threads.

**Measuring it on Render.** The free plan has no memory graph, so `/health` reports it:
`memory: {current_mb, peak_mb, limit_mb}` ([`app/memory.py`](../../app/memory.py)). Linux keeps
the whole container's memory (app plus MCP server) in its cgroup files, and that total is what
the 512 MB limit is checked against. Reading two small files needs no extra package. Off Linux
the value is `null`. The figures measured on Render are in `deployed.md`.

## Cold start

The free plan stops the service after about 15 minutes without traffic. The next request wakes
it: the page takes a while to appear, then the first question also loads the embedding model.
The demo opens `/health` first for this reason (R-7.4). Measured times are in `deployed.md`.

## One-time setup (done by the account owner)

These need the Render and GitHub accounts, and the key is a secret, so they are done by hand:

1. Render → **New → Blueprint** → connect the GitHub repository; Render finds `render.yaml` on
   `main`. Enter the OpenRouter key when asked.
2. Wait for the first build and check `https://<service>.onrender.com/health` says `ok`.
3. Service → **Settings → Deploy Hook**: copy the URL. Then, in a terminal:
   `gh secret set RENDER_DEPLOY_HOOK_URL` and paste it at the prompt (it is never shown or saved
   in a file).
4. Check **Settings → Auto-Deploy** is off.
