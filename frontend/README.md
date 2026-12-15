# Marvin frontend

The server-rendered web UI for Marvin, built with Astro.

## Setup

Needs Node 22 (`../.nvmrc`) and a running Marvin backend (`http://localhost:8080` by default).

```bash
cd frontend
npm install
npm run dev       # http://localhost:4322
```

## Environment variables

Copy `.env.example` to `.env`. The backend address is read at run time, not built in.

| Variable | Use |
| --- | --- |
| `PUBLIC_MARVIN_API_URL` | Backend address the browser uses. |
| `MARVIN_API_URL` | Backend address the server uses, when it differs (split deployment). |
| `FRONTEND_URL`, `FRONTEND_PORT` | Where the frontend listens (port 4322 by default). |

## Scripts

| Command | What it does |
| --- | --- |
| `npm run dev` | Development server. |
| `npm run build` | `astro build`. The type check is `npm run check`, run on its own (it still reports old errors). |
| `npm run preview` | Serve the built site. |
| `npm run check` | Type check. |
| `npm test` | Unit tests (`node --test`). |
| `npm run lint`, `npm run format` | Biome. |
| `npm run icons` | Regenerate the PWA icons. |

Pages are file-routed under `src/pages/`; API clients are in `src/lib/api/`.
