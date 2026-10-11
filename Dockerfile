# syntax=docker/dockerfile:1

# Stage 1: Build the production frontend bundle
FROM node:24-bookworm-slim AS ui-build
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci
COPY tsconfig.json vite.config.ts index.html ./
COPY public ./public
COPY shared ./shared
COPY src ./src
COPY server ./server
RUN npm run build

# Stage 2: Install production-only runtime dependencies (tsx is in dependencies)
FROM node:24-bookworm-slim AS prod-deps
WORKDIR /deps
COPY package.json package-lock.json ./
RUN npm ci --omit=dev && npm cache clean --force

# Stage 3: Minimal non-root Node 24 + Python 3 + tzdata runtime image
FROM node:24-bookworm-slim AS runtime
RUN apt-get update \
  && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
     ca-certificates \
     python3 \
     tzdata \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN install -d -m 0700 -o node -g node /data

ENV NODE_ENV=production \
    TZ=America/Chicago \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOST=0.0.0.0 \
    PORT=3001 \
    DATABASE_PATH=/data/vehicles.sqlite \
    DIST_PATH=/app/dist \
    REQUIRE_DATA=true

# Explicit allowlisted runtime files only (no databases, .env, backups, or devDependencies)
COPY --from=prod-deps /deps/node_modules ./node_modules
COPY --from=ui-build /build/dist ./dist
COPY package.json ./package.json
COPY shared ./shared
COPY server ./server
COPY ingestion ./ingestion
COPY scripts ./scripts

USER node
EXPOSE 3001

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["node", "-e", "fetch('http://127.0.0.1:' + (process.env.PORT || 3001) + '/api/ready').then(r => process.exit(r.ok ? 0 : 1)).catch(() => process.exit(1))"]

CMD ["node", "--import", "tsx", "server/index.ts"]
