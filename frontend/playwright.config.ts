import { defineConfig, devices } from "@playwright/test";

/**
 * Pruebas E2E en navegador real contra Django + PostgreSQL.
 *
 * - Local: `npm run e2e:local` (`e2e/local.mjs`) crea una base desechable y la elimina al terminar.
 *   `E2E_BROWSER_CHANNEL=chrome` usa el Chrome instalado (no descarga navegadores).
 * - CI: `npm run e2e` sobre la base desechable del job.
 * Playwright arranca siempre sus propios Django (E2E_API_PORT, 8000) y Vite (E2E_WEB_PORT, 5173).
 * Credenciales: E2E_USERNAME y E2E_PASSWORD (superusuario creado para la prueba; nunca en Git).
 * Sin reintentos: un fallo intermitente debe verse, no ocultarse.
 * `e2e/db-connections.mjs` falla si el flujo deja conexiones de PostgreSQL abiertas
 * (`E2E_PYTHON` = intérprete del backend; por defecto `python`).
 */
const apiPort = process.env.E2E_API_PORT || "8000";
const webPort = process.env.E2E_WEB_PORT || "5173";
const baseURL = `http://localhost:${webPort}`;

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
  webServer: [
    {
      command: `${process.env.E2E_PYTHON || "python"} manage.py runserver 127.0.0.1:${apiPort} --noreload`,
      cwd: "../backend",
      // runserver usa un hilo por solicitud: sin conexiones persistentes.
      env: { POSTGRES_CONN_MAX_AGE: "0" },
      url: `http://127.0.0.1:${apiPort}/api/v1/health/`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `npx vite --port ${webPort} --strictPort`,
      url: baseURL,
      env: { API_PROXY_TARGET: `http://127.0.0.1:${apiPort}` },
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
