import { expect, test, type Page } from "@playwright/test";

/**
 * Sprint 10 en navegador real: paros, calendario y OEE.
 * Requiere los seeds de demostración hasta `seed_execution_demo` y `seed_downtime_demo`.
 *
 * - supervisor.a registra un paro sin causa en L-03: queda en la bandeja; lo clasifica con la causa
 *   más específica y después lo corrige con motivo. El paro original se conserva (antes y después).
 * - planta.a agrega un festivo: el calendario sube de versión y la versión anterior sigue visible.
 * - analista.a abre el tablero OEE con la fórmula y las fuentes y guarda un snapshot con motivo.
 */
const PASSWORD = process.env.E2E_DEMO_PASSWORD ?? "";
const RUN = Date.now().toString(36).slice(-5).toUpperCase();

const pad = (n: number) => String(n).padStart(2, "0");
const local = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
/** Ayer a las 09:00 hora del navegador, más un desplazamiento por ejecución para no cruzarse. */
const base = new Date();
base.setDate(base.getDate() - 1);
base.setHours(9, Number.parseInt(RUN, 36) % 50, 0, 0);
const at = (minutes: number) => local(new Date(base.getTime() + minutes * 60_000));

async function login(page: Page, username: string) {
  // Primero se sale de la aplicación: una consulta en vuelo devolvería la cookie de sesión recién borrada.
  await page.goto("about:blank");
  await page.context().clearCookies();
  await page.goto("/#/login");
  await page.getByLabel("Usuario o correo").fill(username);
  await page.getByLabel("Contraseña", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Ingresar" }).click();
  await expect(page.getByRole("heading", { name: "Resumen de planta" })).toBeVisible();
}

test.describe.configure({ mode: "serial" });

test("supervisor registra, clasifica y corrige un paro", async ({ page }) => {
  test.skip(!PASSWORD, "Define las contraseñas E2E para ejecutar la prueba.");
  await login(page, "supervisor.a");
  await page.goto("/#/paros?bandeja=1");
  await expect(page.getByRole("heading", { name: "Paros", exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Registrar paro" }).click();
  let dialog = page.getByRole("dialog");
  await dialog.getByLabel(/^Línea/).selectOption({ label: "L-03 · Línea de envasado" });
  await dialog.getByLabel(/^Inicio/).fill(at(0));
  await dialog.getByLabel(/^Fin/).fill(at(20));
  await dialog.getByLabel(/^Comentario/).fill(`E2E ${RUN}`);
  await dialog.getByRole("button", { name: "Registrar" }).click();
  await expect(page.getByText("Paro registrado.")).toBeVisible();

  const row = page.getByRole("row").filter({ hasText: "L-03" }).filter({ hasText: "20 min" }).first();
  await expect(row.getByText("Sin clasificar")).toBeVisible();
  await row.getByRole("button", { name: "Clasificar" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel(/^Causa/).selectOption({ label: "MEC-MOT-ROD · Rodamiento" });
  await dialog.getByRole("button", { name: "Clasificar" }).click();
  await expect(page.getByText("Paro clasificado.")).toBeVisible();

  // En la línea de tiempo de ayer aparece clasificado; el supervisor lo corrige con motivo.
  await page.goto(`/#/paros?dia=${at(0).slice(0, 10)}`);
  const classified = page.getByRole("row").filter({ hasText: "MEC-MOT-ROD" }).filter({ hasText: "20 min" }).first();
  await expect(classified).toBeVisible();
  await expect(page.getByRole("img", { name: "Paros de la línea L-03" })).toBeVisible();
  await classified.getByRole("button", { name: "Corregir" }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel(/^Causa nueva/).selectOption({ label: "MEC-BAN · Banda transportadora" });
  await dialog.getByLabel(/^Fin/).fill(at(30));
  await dialog.getByLabel(/^Motivo de la corrección/).fill("Era la banda y duró 30 minutos");
  await dialog.getByRole("button", { name: "Corregir" }).click();
  await expect(page.getByText("Corrección registrada: el paro original se conserva.")).toBeVisible();

  const corrected = page.getByRole("row").filter({ hasText: "MEC-BAN" }).filter({ hasText: "30 min" }).first();
  await corrected.getByRole("button", { name: "Antes y después" }).click();
  dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Original (reemplazado)")).toBeVisible();
  await expect(dialog.getByText("Corrección 1 (vigente)")).toBeVisible();
  await expect(dialog.getByText("Era la banda y duró 30 minutos")).toBeVisible();
});

test("administrador de planta agrega un festivo y el calendario sube de versión", async ({ page }) => {
  test.skip(!PASSWORD, "Define las contraseñas E2E para ejecutar la prueba.");
  await login(page, "planta.a");
  await page.goto("/#/paros/calendario");
  await expect(page.getByRole("heading", { name: "Calendario productivo" })).toBeVisible();
  await expect(page.getByText("Almuerzo: 10:00 · 30 min").first()).toBeVisible();
  await page.getByRole("button", { name: "Agregar excepción" }).click();
  const dialog = page.getByRole("dialog");
  const year = new Date().getFullYear() + 2;
  await dialog.getByLabel(/^Fecha/).fill(`${year}-12-25`);
  await dialog.getByLabel(/^Nombre/).fill(`Navidad ${RUN}`);
  await dialog.getByRole("button", { name: "Agregar" }).click();
  await expect(page.getByText("Excepción agregada: el calendario sube de versión.")).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: `Navidad ${RUN}` })).toBeVisible();
  // La versión anterior sigue disponible y no muestra el festivo.
  await page.getByLabel("Versión").selectOption({ label: "v1" });
  await expect(page.getByText("Estás viendo la versión 1.")).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: `Navidad ${RUN}` })).toHaveCount(0);
});

test("analista consulta el OEE con fórmula y fuentes y guarda un snapshot", async ({ page }) => {
  test.skip(!PASSWORD, "Define las contraseñas E2E para ejecutar la prueba.");
  await login(page, "analista.a");
  await page.goto(`/#/oee?granularidad=day&hasta=${at(0).slice(0, 10)}`);
  await expect(page.getByRole("heading", { name: "OEE", exact: true })).toBeVisible();
  await expect(page.getByText("Fórmula oee-v1 y fuentes")).toBeVisible();
  await expect(page.getByText("Disponibilidad × rendimiento × calidad").first()).toBeVisible();
  await expect(page.getByRole("table", { name: "OEE por periodo" })).toBeVisible();
  await page.getByRole("button", { name: "Guardar snapshot" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(/^Motivo/).fill(`Cierre semanal E2E ${RUN}`);
  await dialog.getByRole("button", { name: "Guardar" }).click();
  await expect(page.getByText(/snapshot\(s\) guardado\(s\)/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Antes y después" })).toBeVisible();
  await page.goto("/#/oee/snapshots");
  await expect(page.getByRole("cell", { name: `Cierre semanal E2E ${RUN}` }).first()).toBeVisible();
});
