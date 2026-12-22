// Comprobación global del E2E: el flujo completo no debe dejar conexiones de PostgreSQL abiertas.
//
// Se ejecuta con los servidores ya en marcha (Playwright arranca webServer antes del globalSetup
// y lo detiene después del teardown). Cuenta las conexiones de clientes a la base de datos del
// backend al empezar y al terminar; si crecen más de E2E_MAX_NEW_DB_CONNECTIONS (por defecto 5),
// la ejecución falla. Detecta conexiones persistentes con runserver (un hilo por solicitud) y
// ciclos de solicitudes en React.
//
// Archivo JavaScript (no TypeScript) porque el proyecto no incluye tipos de Node.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const BACKEND = fileURLToPath(new URL("../../backend/", import.meta.url));
const PYTHON = process.env.E2E_PYTHON || "python";
const LIMIT = Number(process.env.E2E_MAX_NEW_DB_CONNECTIONS || 5);
const QUERY = [
  "from django.db import connection",
  "c = connection.cursor()",
  "c.execute(\"SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND backend_type = 'client backend' AND pid <> pg_backend_pid()\")",
  "print('DB_CONNECTIONS', c.fetchone()[0])",
].join("; ");

function openConnections() {
  const output = execFileSync(PYTHON, ["manage.py", "shell", "-c", QUERY], {
    cwd: BACKEND,
    encoding: "utf8",
    env: { ...process.env, POSTGRES_CONN_MAX_AGE: "0" },
  });
  const match = output.match(/DB_CONNECTIONS (\d+)/);
  if (!match) throw new Error(`No se pudo contar las conexiones de PostgreSQL: ${output}`);
  return Number(match[1]);
}

/** Las pruebas crean empresas, plantas, tipos y versiones que no se pueden borrar: nunca en la base de desarrollo. */
function requireDisposableDatabase() {
  if (process.env.CI || process.env.POSTGRES_DB?.endsWith("_e2e")) return;
  throw new Error("Las pruebas E2E solo corren en una base desechable. Usa `npm run e2e:local`.");
}

export default async function globalSetup() {
  requireDisposableDatabase();
  const before = openConnections();
  console.log(`[e2e] Conexiones de PostgreSQL al empezar: ${before}`);
  return async () => {
    const after = openConnections();
    console.log(`[e2e] Conexiones de PostgreSQL al terminar: ${after} (límite: ${before} + ${LIMIT})`);
    if (after - before > LIMIT) {
      throw new Error(
        `El flujo E2E dejó ${after - before} conexiones de PostgreSQL abiertas (máximo ${LIMIT}). ` +
          "Revisa POSTGRES_CONN_MAX_AGE (debe ser 0 con runserver) y solicitudes repetidas en React.",
      );
    }
  };
}
