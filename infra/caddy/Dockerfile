# Proxy HTTPS e interfaz compilada de InduGestor MES (Sprint 17, ADR-0012).
# Construcción desde la raíz del repositorio (lo hace infra/compose.prod.yaml).
FROM node:24.24.0-bookworm-slim AS build
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run typecheck && npm run build && node scripts/build-manifest.mjs dist

FROM caddy:2.11.9-alpine AS production
COPY infra/caddy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/frontend/dist /srv/www
EXPOSE 80 443
