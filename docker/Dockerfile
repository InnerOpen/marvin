ARG IMAGE="python"
ARG VARIENT="3.12-slim"
ARG UV_IMAGE="ghcr.io/astral-sh/uv"
ARG UV_VARIENT="python3.12-bookworm"
# node:22-slim is Debian bookworm and python:3.12-slim is trixie: the node binary copied into the
# runtime below was built against the older glibc, so it runs on the newer one.
ARG NODE_IMAGE="node"
ARG NODE_VARIENT="22-slim"

##################################
# Builder Image - Frontend (Astro SSR)
##################################
# The frontend is output: "server" (@astrojs/node standalone): a Node program, not static files,
# so it is built here and run alongside the API in the production image.
FROM ${NODE_IMAGE}:${NODE_VARIENT} AS frontend-builder

WORKDIR /frontend

# No PUBLIC_MARVIN_API_URL build arg: the backend URL is resolved at runtime, not baked in. The
# frontend reads it from the environment on the server and injects it into each page for the
# browser (see frontend/src/lib/api/config.ts + RuntimeConfig.astro), so one image serves any
# deployment. Set PUBLIC_MARVIN_API_URL / MARVIN_API_URL on the running container instead.

# Install against the lockfile first so this layer caches on dependency changes only.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
# `npm run build` is `astro build` only: the type check (`npm run check`) has a known error backlog and would fail the
# image without affecting the compiled output (astro strips types at build time regardless).
# Dev dependencies (Biome, the type checker) are not needed once built, so they stay out of both runtime images; the SSR
# adapter (@astrojs/node) is a runtime dependency and stays.
RUN npm run build && npm prune --omit=dev

##################################
# Builder Image - Python
##################################

FROM ${IMAGE}:${VARIENT} AS python-base

ENV MARVIN_HOME="/app"

# Debian's security fixes reach the python tag only when it is rebuilt, so apply them here (backend and
# production build on this stage).
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

# The runtime stages drop to this user (`USER 1000` below: numeric, so a Kubernetes runAsNonRoot check can verify it).
RUN useradd -U -u 1000 -d $MARVIN_HOME -s /bin/bash app && \
    usermod -G users app && \
    mkdir $MARVIN_HOME

##################################
# Base Image - uv
##################################
FROM ${UV_IMAGE}:${UV_VARIENT} AS uv-base

# Install the project into `/app`
WORKDIR /app

# Enable bytecode compilation
ENV UV_COMPILE_BYTECODE=1

# Copy from the cache instead of linking since its a mounted vol
ENV UV_LINK_MODE=copy

# Generate proper TOML lockfile first
RUN --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=docker/plugin-git-auth.sh,target=/plugin-git-auth.sh \
    --mount=type=secret,id=plugin_git_token,required=false \
    . /plugin-git-auth.sh && uv lock

# The Postgres driver (psycopg2) is a core dependency: the same image runs on SQLite (the default) or Postgres. --group plugins bakes in the site-wide
# plugins (integrations, marvin-storage-s3, marvin-ai-openai) at the commits uv.lock pins, so a pod
# never downloads them at start-up. Other backend groups (ldap, vault, bitwarden) stay opt-in — add
# --group <name> here if a deployment needs them. A PRIVATE plugin repo is fetched with the optional BuildKit secret plugin_git_token
# (docker/plugin-git-auth.sh); without it the steps behave exactly as before.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=docker/plugin-git-auth.sh,target=/plugin-git-auth.sh \
    --mount=type=secret,id=plugin_git_token,required=false \
    . /plugin-git-auth.sh && uv sync --frozen --no-install-project --no-dev --no-editable --group plugins

# The, add the rest of the projects source code and install it
ADD . /app
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=docker/plugin-git-auth.sh,target=/plugin-git-auth.sh \
    --mount=type=secret,id=plugin_git_token,required=false \
    . /plugin-git-auth.sh && uv sync --frozen --no-dev --no-editable --group plugins

# Remove unnecessary files from the virtual env before copying
RUN find /app/.venv -name '__pycache__' -type d -exec rm -rf {} + && \
    find /app/.venv -name '*.pyc' -delete && \
    find /app/.venv -name '*.pyo' -delete && \
    echo "Cleaned .venv"


# ##################################
# Production Base Image
# ##################################
# Slim runtime: the venv is compiled in uv-base, so the runtime needs neither the build
# toolchain nor the LDAP/SASL dev libs — base on python-base and copy only the venv.
FROM python-base AS build-base

COPY --from=uv-base --chown=app:app /app/.venv /app/.venv
ENV BASE_DIR=$MARVIN_HOME
# Release notes behind the admin update banner's "What's new" list. The venv holds only the
# package, so the changelog is copied beside it; services/changelog.py looks in BASE_DIR.
# UNRELEASED.txt (docker/write-unreleased.sh, run by CI before the build) lists the commits since
# the last release, which this image's changelog can't have yet. It is optional: the [t] glob lets
# a plain local `docker build` without it succeed, since COPY only fails when nothing matches at all.
COPY --chown=app:app CHANGELOG.md UNRELEASED.tx[t] $MARVIN_HOME/
# The user manual, for the agents' search_docs / read_doc tools (services/docs.py looks in
# BASE_DIR/docs/manual), so they answer from the docs of the version actually running.
COPY --chown=app:app docs/manual $MARVIN_HOME/docs/manual
# Marvin's built-in embedding model (services/ai/embeddings.py BUILTIN_EMBEDDING_MODEL), for workspaces whose AI
# provider has no embeddings (Anthropic): fetched once here (~65 MB) so a pod never downloads it at run time.
ENV EMBEDDINGS_BUILTIN_CACHE=$MARVIN_HOME/models/fastembed
# Owned by app and group 0 with group permissions equal to the owner's: OpenShift runs the container as an arbitrary
# UID that is always in group 0, and it must be able to use (and, for the library's lock files, write) the cache too.
RUN /app/.venv/bin/python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='$EMBEDDINGS_BUILTIN_CACHE')" \
    && chown -R app:0 $MARVIN_HOME/models && chmod -R g=u $MARVIN_HOME/models

# ##################################
# Backend Image — the API only (no frontend, no Node)
# ##################################
# The base for both the standalone backend (split mode) and the combined production image below.
FROM build-base AS backend

# pg_dump/pg_restore for the off-site backup's Postgres dump (marvin.scripts.backup). Debian's
# client is the newest major (17 on trixie), which dumps any older server.
RUN apt-get update && apt-get install --no-install-recommends -y postgresql-client && rm -rf /var/lib/apt/lists/*

# Headless Chromium for workflow render steps (services/ai/media/render.py screenshots HTML templates with it;
# found on PATH as /usr/bin/chromium-headless-shell) and the fonts its templates name. ~300 MB. Runs as the
# container's non-root user (USER below) with --no-sandbox, because Chromium's own sandbox needs user namespaces or a
# setuid helper that a default container does not grant; the container's user and the page's Content-Security-Policy
# (which keeps it off the network) are what contain it, not Chromium.
RUN apt-get update && apt-get install --no-install-recommends -y \
        chromium-headless-shell \
        fonts-dejavu-core fonts-liberation fonts-noto-color-emoji fonts-open-sans fonts-lato \
    && rm -rf /var/lib/apt/lists/*

ENV PRODUCTION=True
ENV TESTING=False
ENV DATA_DIR="$MARVIN_HOME/data"
# create directory used for Docker Secrets
RUN mkdir -p /run/secrets

# The data directory (SQLite file, assets, .secret, logs, backups). It must exist, owned by app, BEFORE the VOLUME
# instruction: a new Docker volume is seeded with the image's directory and its ownership, and nothing changed under a
# VOLUME afterwards persists. Group 0 with g=u is for OpenShift, whose restricted SCC runs the container as an arbitrary
# UID in group 0 (an attached PVC is fsGroup-managed there, but a bare emptyDir or hostPath is not).
RUN mkdir -p "$DATA_DIR" && chown app:0 "$DATA_DIR" && chmod g=u "$DATA_DIR"

VOLUME [ "$MARVIN_HOME/data/" ]

ENV API_PORT=8080
EXPOSE ${API_PORT}

ARG COMMIT
ENV GIT_COMMIT_HASH=${COMMIT}

ENV PATH="/app/.venv/bin:$PATH"
ENV HOST=0.0.0.0

# Liveness probe: the healthcheck script hits the public root /healthz endpoint. start-period
# covers first-boot migrations + seeding so the container isn't marked unhealthy while starting.
HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=3 \
    CMD python -m marvin.scripts.healthcheck || exit 1

# Every step that needs root is above. The API (and the Chromium it spawns) runs as app, not root. Numeric, so
# Kubernetes' runAsNonRoot can verify it; OpenShift overrides it with an arbitrary UID in group 0, which the g=u
# permissions above cover.
USER 1000

# API only — uvicorn via the console script. No frontend, no supervisor.
ENTRYPOINT ["marvin-server"]

# ##################################
# Frontend Image — the server-rendered UI only (no Python/venv)
# ##################################
# A node-only image an order of magnitude away from a Python runtime. The backend URL is resolved
# at request time (PUBLIC_MARVIN_API_URL / MARVIN_API_URL) and injected per page, so one built
# image serves any deployment — see frontend/src/lib/api/config.ts + RuntimeConfig.astro.
FROM ${NODE_IMAGE}:${NODE_VARIENT} AS frontend
# The build's commit, so the SSR server can tell open tabs when a newer admin has been deployed
# (frontend/src/lib/version.ts → /version.json → the update banner in AppLayout).
ARG COMMIT
ENV GIT_COMMIT_HASH=${COMMIT}

# Debian's security fixes ahead of the node tag's next rebuild. npm, npx, corepack and yarn are build tools: the
# start script and healthcheck run plain `node`, and npm's bundled packages carry their own CVEs.
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y && rm -rf /var/lib/apt/lists/* \
    && rm -rf /usr/local/lib/node_modules /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack \
        /opt/yarn-* /usr/local/bin/yarn /usr/local/bin/yarnpkg

WORKDIR /app/frontend
ENV NODE_ENV=production

# The built SSR server plus its runtime node_modules. The standalone build does not fully bundle —
# entry.mjs imports cookie/send/unstorage/@astrojs/* from node_modules — so they ship too.
COPY --from=frontend-builder /frontend/dist /app/frontend/dist
COPY --from=frontend-builder /frontend/node_modules /app/frontend/node_modules
# Trust-proxy launcher that honors X-Forwarded-Proto (keeps Astro's checkOrigin working behind a
# TLS-terminating route); the start script runs it with ASTRO_NODE_AUTOSTART=disabled.
COPY --from=frontend-builder /frontend/server.mjs /app/frontend/server.mjs

# Default bind port; a deployment (e.g. the Helm chart) overrides FRONTEND_PORT to match its Service.
ENV FRONTEND_PORT=4322
EXPOSE ${FRONTEND_PORT}

# Liveness proxy: /healthz is a static 200 from the SSR server (no page render, no backend call),
# so it's a clean "the SSR server is up" signal. Uses node itself — the slim image has no curl.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD node -e "require('http').get('http://127.0.0.1:'+(process.env.FRONTEND_PORT||4322)+'/healthz',r=>process.exit(r.statusCode<500?0:1)).on('error',()=>process.exit(1))" || exit 1

COPY --chmod=0755 docker/start-frontend.sh /app/start-frontend.sh

# The node image's own unprivileged `node` user (UID 1000). The server only reads /app/frontend, so nothing needs to be
# owned by it, and an arbitrary OpenShift UID works the same way.
USER 1000
ENTRYPOINT ["/app/start-frontend.sh"]

# ##################################
# Production Image — API + frontend in one container (combined mode)
# ##################################
FROM backend AS production

# Node runtime for the server-rendered frontend. Copying just the binary from the matching Debian
# base keeps the image lean — no npm/toolchain at runtime, only `node dist/server/entry.mjs`.
COPY --from=frontend-builder /usr/local/bin/node /usr/local/bin/node
# The built SSR server plus its runtime node_modules (see the frontend stage's note).
COPY --from=frontend-builder --chown=app:app /frontend/dist /app/frontend/dist
COPY --from=frontend-builder --chown=app:app /frontend/node_modules /app/frontend/node_modules
# Trust-proxy launcher (see the frontend stage's note); start.sh runs it with auto-start disabled.
COPY --from=frontend-builder --chown=app:app /frontend/server.mjs /app/frontend/server.mjs

# FRONTEND_PORT is deliberately not pinned here. start.sh resolves it from AppSettings, which
# derives it from FRONTEND_URL, so setting either one in the environment or .env moves the port the
# frontend actually binds to. A baked-in ENV would win over both and is how the advertised port
# (4322) and the served port (4321) drifted apart. Deployments that need a fixed containerPort —
# the Helm chart, which has to match its Service — still set FRONTEND_PORT explicitly.

# API and frontend, respectively. EXPOSE is documentation only; the frontend value is the default
# that FRONTEND_URL resolves to.
EXPOSE ${API_PORT} 4322

# Supervise the API and the frontend SSR server together; either exiting brings the container down.
# Overrides the backend stage's API-only entrypoint.
COPY --chown=app:app --chmod=0755 docker/start.sh /app/start.sh

# Already app from the backend stage; stated again so this image never depends on that by accident.
USER 1000
ENTRYPOINT ["/app/start.sh"]
