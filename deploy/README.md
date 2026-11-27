# Browser app

## Local

Use Python 3.12 and Node.js 22.12 or newer. With Ollama running, start the API from the repository root.

```sh
uv sync --locked
uv run uvicorn forgeai.api:app --host 127.0.0.1 --port 8000
```

Browser builds have a 900-second time budget by default. For a local rehearsal on slower hardware, start the API with `FORGEAI_BUILD_BUDGET_SECONDS=2400 uv run --locked forgeai serve` to allow up to 40 minutes per build.

In a second terminal, start the browser interface. Vite proxies `/api` to the local API.

```sh
cd web
npm ci
npm run dev
```

## Free hosting configuration

- Render runs the API on one Free web service. Use `deploy/render.yaml` as the Blueprint path, with the repository root as the service directory. Supply the Cloudflare Workers AI Free account ID and token, and set `FORGEAI_WEB_ORIGIN` to the Vercel project's exact HTTPS origin. Render generates a reviewer token for the Blueprint, which the deployer can retrieve from the service environment and share privately. [Render Blueprint configuration](https://render.com/docs/infrastructure-as-code)
- Vercel Hobby serves the Vite app. Set the project root to `web` and set `VITE_API_BASE_URL` to the Render service's base HTTPS URL. The browser sends requests directly to Render. `VITE_API_BASE_URL` is public. Keep Cloudflare credentials and the reviewer token out of the frontend environment. [Vercel Hobby](https://vercel.com/docs/plans/hobby)
- Before relying on a hosted link, confirm that an independent browser can authenticate, upload documents, run evaluation, download artifacts, and chat. Keep the deployment on free plans. Render can sleep or restart, and Workers AI Free can exhaust its daily quota. [Render Free limits](https://render.com/docs/free) · [Cloudflare Workers AI limits](https://developers.cloudflare.com/workers-ai/platform/pricing/)

Validate the backend Blueprint against your Render workspace before applying it.

```sh
render workspaces --output json
render blueprints validate deploy/render.yaml --workspace WORKSPACE_ID
```

For a Render Static Site instead of Vercel, use `web/` as its root, `npm ci && npm run build` as its build command, and `dist` as its publish directory. Use the same `VITE_API_BASE_URL` and set the API's allowed origin to the Static Site's HTTPS URL. [Render Static Sites](https://render.com/docs/static-sites)

### Single Render service

Use `deploy/render-single.yaml` as the Blueprint path to serve the frontend and API from one Free Render web service. Render's Python runtime includes Node and npm for the Vite build. The Blueprint enables `FORGEAI_SERVE_WEB=true` so FastAPI serves the built `web/dist` page and assets. Open the service's HTTPS URL to launch the app. Vite uses relative `/api` requests when `VITE_API_BASE_URL` is unset, so this setup omits both that variable and `FORGEAI_WEB_ORIGIN`. [Render native runtimes](https://render.com/docs/native-runtimes)

Allow Render's GitHub app to read the private repository. Supply the account ID and a Workers AI REST API token through Render's environment settings. The Blueprint generates the reviewer token for protected API requests. [Render GitHub access](https://render.com/docs/git-provider) · [Workers AI token setup](https://developers.cloudflare.com/workers-ai/get-started/rest-api/)

```sh
render blueprints validate deploy/render-single.yaml --workspace WORKSPACE_ID
```

To check the same layout locally, build the web app and run the API from the repository root with the frontend enabled.

```sh
npm --prefix web ci --include=dev
npm --prefix web run build
FORGEAI_SERVE_WEB=true uv run --locked uvicorn forgeai.api:app --host 127.0.0.1 --port 8000
```

The API only runs one build or chat operation at a time. It stores runs in temporary per-job folders, removes completed jobs after one hour, and loses job state if the process restarts. Download material while the run is available.
