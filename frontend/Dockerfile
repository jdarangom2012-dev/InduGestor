# Frontend React de InduGestor MES (servidor de desarrollo Vite).
# Construcción desde la raíz del repositorio:
#   docker compose --env-file .env -f infra/compose.yaml --profile app build frontend
FROM node:24-slim

WORKDIR /app/frontend
RUN chown node:node /app/frontend
USER node

# Dependencias exactas según package-lock.json.
COPY --chown=node:node package.json package-lock.json ./
RUN npm ci

COPY --chown=node:node . .

# Verificación de tipos y compilación de producción dentro de la imagen.
RUN npm run typecheck && npm run build

EXPOSE 5173

# Vite reenvía /api, /admin y /static a API_PROXY_TARGET (servicio backend en Compose).
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
