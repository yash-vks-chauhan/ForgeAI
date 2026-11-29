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

### Sign in with Google

Use a Google Auth Platform **Web application** client with an **External** audience. Add the deployed site's exact HTTPS origin under **Authorized JavaScript origins**. ForgeAI uses Google Identity Services for basic identity only. Copy the public client ID into the `FORGEAI_GOOGLE_CLIENT_ID` service environment variable and set `FORGEAI_GOOGLE_ORIGIN` to the same origin, then deploy. For local testing, register `http://localhost:5173` and use the Vite proxy. [Google web client setup](https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid) · [Google audience settings](https://support.google.com/cloud/answer/15549945?hl=en)

The backend verifies the Google identity and starts an expiring browser session. Sign out revokes the session. On the single-worker service, sessions and the usage counters reset when the service restarts. Google accounts can start up to three builds or source revisions per rolling 24 hours, with twelve total across Google accounts. Chat and suggestion generation share a limit of twenty-four actions per account and 120 total per rolling hour. Deployments with a reviewer token can still open that separate workspace at `/?access=reviewer`. Google sign-in is available from the sidebar and from the build action on the home page. The public sample stays accessible from the home page.

Verify access with a second Google account from a fresh browser profile. Confirm that it can build an agent, open its test chat and download the ZIP. Sign out and switch accounts to check that each account sees only its own runs.

## Saved browser workspace

The API runs one build or chat operation at a time. Its working files are temporary and completed jobs expire after one hour. A server restart interrupts active builds. For completed, exportable agents, the browser saves the signed run snapshot and conversation history in IndexedDB. When a saved run is missing from the server, opening the agent restores its artifacts, sources, test report, and revision history from the browser copy. Hosted restores use the same sign-in method as the original workspace.

Saved agents belong to the same site origin and browser profile. Google workspaces also belong to the signed-in account. Approval applies within that workspace. The snapshot signature protects artifact integrity and binds Google snapshots to their account. Uploaded files and chat messages are readable in that profile's site storage. The browser's site-data controls can remove them. Use **Download run ZIP** for a separate copy.

Keep the deployment's signing key stable so existing browser snapshots can reopen. Set a server-only `FORGEAI_SNAPSHOT_SECRET` to keep the signing key independent of inference credentials. With Cloudflare inference, ForgeAI uses `CLOUDFLARE_API_TOKEN` as the signing secret when no dedicated secret is set. In that configuration, rotating the Cloudflare token invalidates previously saved snapshots. Local installs normally use a generated signing key stored outside the repository.
