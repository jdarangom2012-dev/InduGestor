import { defineConfig, devices } from "@playwright/test";

/**
 * Pruebas E2E en navegador real contra Django + PostgreSQL.
 *
 * - Local: con el backend y Vite ya en marcha, `E2E_BASE_URL=http://localhost:5180 npm run e2e`.
 *   `E2E_BROWSER_CHANNEL=chrome` usa el Chrome instalado (no descarga navegadores).
 * - CI: sin E2E_BASE_URL, Playwright arranca Django (puerto 8000) y Vite (5173).
 * Credenciales: E2E_USERNAME y E2E_PASSWORD (superusuario creado para la prueba; nunca en Git).
 * Sin reintentos: un fallo intermitente debe verse, no ocultarse.
 * `e2e/db-connections.mjs` falla si el flujo deja conexiones de PostgreSQL abiertas
 * (`E2E_PYTHON` = intérprete del backend; por defecto `python`).
 */
const external = process.env.E2E_BASE_URL;
const baseURL = external ?? "http://localhost:5173";

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  globalSetup: "./e2e/db-connections.mjs",
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL,
    locale: "es-CO",
    timezoneId: "America/Bogota",
    trace: "off",
    screenshot: "only-on-failure",
    channel: process.env.E2E_BROWSER_CHANNEL || undefined,
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], channel: process.env.E2E_BROWSER_CHANNEL || undefined } }],
  webServer: external
    ? undefined
    : [
        {
          command: `${process.env.E2E_PYTHON || "python"} manage.py runserver 127.0.0.1:8000 --noreload`,
          cwd: "../backend",
          // runserver usa un hilo por solicitud: sin conexiones persistentes.
          env: { POSTGRES_CONN_MAX_AGE: "0" },
          url: "http://127.0.0.1:8000/api/v1/health/",
          reuseExistingServer: false,
          timeout: 60_000,
        },
        {
          command: "npx vite --port 5173 --strictPort",
          url: "http://localhost:5173",
          env: { API_PROXY_TARGET: "http://127.0.0.1:8000" },
          reuseExistingServer: false,
          timeout: 60_000,
        },
      ],
});
