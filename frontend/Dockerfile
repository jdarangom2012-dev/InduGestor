# Frontend React de InduGestor MES. SOLO DESARROLLO: servidor Vite con proxy a Django;
# no reutilizar en pilotos ni producción.
# Construcción desde la raíz del repositorio:
#   docker compose --env-file .env -f infra/compose.yaml --profile app build frontend
# Versión de parche fija; actualizar de forma explícita y probada.
FROM node:24.24.0-bookworm-slim AS development

WORKDIR /app/frontend
RUN chown node:node /app/frontend
USER node

# Dependencias exactas según package-lock.json.
COPY --chown=node:node package.json package-lock.json ./
RUN npm ci

COPY --chown=node:node . .

# Verificación de tipos y compilación de producción dentro de la imagen.
RUN npm run typecheck && npm test && npm run build

EXPOSE 5173

# Vite reenvía /api, /admin y /static a API_PROXY_TARGET (servicio backend en Compose).
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
