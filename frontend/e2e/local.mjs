// E2E en el equipo de desarrollo: `npm run e2e:local [-- archivo o filtro]`.
//
// Cada ejecución crea la base `InduGestor_e2e`, la migra, carga los datos de demostración, corre
// Playwright con sus propios servidores y la elimina al terminar, también si algo falla. La base
// de desarrollo no se toca: solo se usa su conexión para crear y borrar la otra.
// Las contraseñas se generan en cada ejecución y no se guardan.
import { spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { fileURLToPath } from "node:url";

const DATABASE = "InduGestor_e2e";
const BACKEND = fileURLToPath(new URL("../../backend/", import.meta.url));
const FRONTEND = fileURLToPath(new URL("../", import.meta.url));
const PLAYWRIGHT = fileURLToPath(new URL("../node_modules/@playwright/test/cli.js", import.meta.url));
const PYTHON = process.env.E2E_PYTHON || "python";
const secret = () => randomBytes(18).toString("base64url");

const env = {
  ...process.env,
  DB_NAME: DATABASE,
  DB_CONN_MAX_AGE: "0",
  E2E_PYTHON: PYTHON,
  E2E_API_PORT: process.env.E2E_API_PORT || "8020",
  // Igual que la CI: las E2E abren decenas de sesiones por minuto desde la misma IP.
  LOGIN_THROTTLE_RATE: "300/min",
  E2E_WEB_PORT: process.env.E2E_WEB_PORT || "5180",
  E2E_USERNAME: "e2e",
  E2E_PASSWORD: secret(),
  E2E_DEMO_PASSWORD: secret(),
};

function run(command, args, options) {
  const result = spawnSync(command, args, { stdio: "inherit", ...options });
  if (result.error) throw result.error;
  return result.status ?? 1;
}
function manage(args, extra = {}, base = env) {
  const code = run(PYTHON, ["manage.py", ...args], { cwd: BACKEND, env: { ...base, ...extra }, stdio: ["ignore", "ignore", "inherit"] });
  if (code !== 0) throw new Error(`Falló: manage.py ${args[0]}`);
}
/** Se ejecuta desde la base de desarrollo, sobre el nombre fijo de arriba. */
const admin = (...statements) =>
  manage(["shell", "-c", `from django.db import connection as c; [c.cursor().execute(s) for s in ${JSON.stringify(statements)}]`], {}, process.env);
const DROP = `IF DB_ID('${DATABASE}') IS NOT NULL BEGIN ALTER DATABASE [${DATABASE}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [${DATABASE}] END`;
const ADMIN = { DB_ADMIN_USER: process.env.DB_ADMIN_USER || process.env.DB_USER, DB_ADMIN_PASSWORD: process.env.DB_ADMIN_PASSWORD || process.env.DB_PASSWORD };

let code = 1;
try {
  console.log(`[e2e] Preparando la base ${DATABASE}…`);
  admin(DROP);
  manage(["prepare_database"], ADMIN);
  manage(["migrate", "--noinput"]);
  manage(["createsuperuser", "--noinput", "--username", env.E2E_USERNAME, "--email", "e2e@example.invalid"], { DJANGO_SUPERUSER_PASSWORD: env.E2E_PASSWORD });
  for (const seed of ["seed_organization_demo", "seed_catalog_demo", "seed_assets_demo", "seed_recipes_demo", "seed_orders_demo", "seed_execution_demo", "seed_inventory_roles", "seed_quality_demo", "seed_downtime_demo"]) manage([seed], { DEMO_USER_PASSWORD: env.E2E_DEMO_PASSWORD });
  code = run(process.execPath, [PLAYWRIGHT, "test", ...process.argv.slice(2)], { cwd: FRONTEND, env });
} catch (error) {
  console.error(`[e2e] ${error.message}`);
} finally {
  try {
    admin(DROP);
    console.log(`[e2e] Base ${DATABASE} eliminada.`);
  } catch (error) {
    console.error(`[e2e] No se pudo eliminar ${DATABASE}: ${error.message}`);
    code = 1;
  }
}
process.exit(code);
