# Environment Configuration

VISOR uses Vite for the browser application and FastAPI for the reconstruction API. Copy `.env.example` as a reference; do not commit real environment files or secrets.

## Frontend

Create `.env.local` in the repository root:

```env
VITE_API_BASE_URL=http://localhost:8000
```

| Variable | Required | Default / example | Description |
|---|---|---|---|
| `VITE_API_BASE_URL` | No | `http://localhost:8000` | Base URL of the FastAPI service used by the browser application. |

Vite exposes variables prefixed with `VITE_` to client-side code. Never put secrets, private tokens or credentials in a `VITE_*` variable.

Restart the Vite development server after changing environment variables.

## Backend

The API reads these variables from its process environment:

| Variable | Required | Default | Description |
|---|---|---|---|
| `VISOR_DATA_DIR` | No | `/data/jobs` | Directory where uploaded videos, job metadata, extracted frames and generated artifacts are stored. |
| `VISOR_WORKERS` | No | `1` | Maximum number of reconstruction worker threads in the local process. Increasing this can significantly increase CPU, RAM and GPU use. |
| `VISOR_CORS_ORIGINS` | No | `*` in the current Compose file; otherwise API default is `*` | Comma-separated browser origins allowed by FastAPI CORS middleware. Use explicit trusted origins for deployments. |

The root `docker-compose.yml` currently sets the backend variables directly and mounts a named volume at `/data/jobs`. If you change the values in Compose, update this guide and the example file.

## Local development

### Frontend

```bash
npm install
npm run dev
```

### API

```bash
docker compose up --build
```

The API listens on port `8000`. The frontend development server normally listens on port `5173`.

## Deployment and safety notes

- Do not commit `.env`, `.env.local`, access tokens, passwords or private keys.
- Do not put backend secrets in Vite variables; Vite variables are bundled into browser code.
- Restrict `VISOR_CORS_ORIGINS` to the actual frontend origin for a deployed API.
- Store `VISOR_DATA_DIR` on a persistent volume with appropriate access controls and retention limits.
- The current API has no authentication, rate limiting or multi-user isolation. Do not expose it publicly as a production service without addressing these gaps.
- The current worker may require CUDA-enabled COLMAP and compatible NVIDIA GPU support for dense reconstruction.
