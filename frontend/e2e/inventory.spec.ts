import { expect, test, type Page } from "@playwright/test";

/**
 * Sprint 08 en navegador real: inventario operativo, consumo manual y trazabilidad.
 * Requiere los seeds de demostración hasta `seed_execution_demo` y `seed_inventory_roles`.
 *
 * - Preparación por API (auditada): bodega y ubicación de línea en la planta de L-02, receta
 *   aprobada para MASA-001, orden liberada y ejecución iniciada por supervisor.a.
 * - supervisor.a recibe un lote de HAR-001 en bodega y lo entrega a la línea desde la pantalla.
 * - En la terminal registra el consumo leyendo el código del lote; la conciliación y la
 *   genealogía hacia atrás muestran el lote consumido.
 */
const PASSWORD = process.env.E2E_DEMO_PASSWORD ?? "";
const ADMIN = process.env.E2E_USERNAME ?? "e2e";
const ADMIN_PASSWORD = process.env.E2E_PASSWORD ?? "";
const RUN = Date.now().toString(36).slice(-5).toUpperCase();
const LOT = `HAR-${RUN}`;

const pad = (n: number) => String(n).padStart(2, "0");
const day = (offset: number) => {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
};

async function login(page: Page, username: string, password = PASSWORD) {
  // Primero se sale de la aplicación: una consulta en vuelo devolvería la cookie de sesión recién borrada.
  await page.goto("about:blank");
  await page.context().clearCookies();
  await page.goto("/#/login");
  await page.getByLabel("Usuario o correo").fill(username);
  await page.getByLabel("Contraseña", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Ingresar" }).click();
  await expect(page.getByRole("heading", { name: "Resumen de planta" })).toBeVisible();
}

type Reply = { status: number; body: any };
function call(page: Page, method: string, path: string, body?: unknown): Promise<Reply> {
  return page.evaluate(async ([m, p, b]) => {
    const token = document.cookie.split("; ").find((c) => c.startsWith("csrftoken="))?.split("=")[1] ?? "";
    const response = await fetch(`/api/v1${p}`, {
      method: m as string,
      headers: { "Content-Type": "application/json", "X-CSRFToken": token, "Idempotency-Key": crypto.randomUUID() },
      body: b === undefined ? undefined : JSON.stringify(b),
    });
    return { status: response.status, body: response.status === 204 ? null : await response.json() };
  }, [method, path, body] as const);
}

async function ok(page: Page, method: string, path: string, body?: unknown) {
  const reply = await call(page, method, path, body);
  expect(reply.status, `${method} ${path}: ${JSON.stringify(reply.body)}`).toBeLessThan(300);
  return reply.body;
}
const first = async (page: Page, path: string) => (await ok(page, "GET", path)).results[0];

test.describe.configure({ mode: "serial" });

let plantId = "";
let lineId = "";
let batchId = "";
let runId = "";

test("preparación: ubicaciones, receta, orden liberada y ejecución iniciada", async ({ page }) => {
  test.skip(!PASSWORD || !ADMIN_PASSWORD, "Define las contraseñas E2E para ejecutar la prueba.");
  await login(page, ADMIN, ADMIN_PASSWORD);
  const company = (await ok(page, "GET", "/me/context/")).companies.find((c: { code: string }) => c.code.toUpperCase() === "DEMO-A");
  const l02 = (await ok(page, "GET", `/lines/?company=${company.id}&page_size=100`)).results.find((l: { code: string }) => l.code === "L-02");
  plantId = l02.plant;
  lineId = l02.id;
  const har = await first(page, `/catalog/materials/?company=${company.id}&search=HAR-001`);
  const existing = (await ok(page, "GET", `/storage-locations/?plant=${plantId}&page_size=100`)).results as { code: string }[];
  if (!existing.some((l) => l.code === "BOD-E2E")) {
    await ok(page, "POST", "/storage-locations/", { plant: plantId, code: "BOD-E2E", name: "Bodega de materias primas E2E", kind: "warehouse" });
  }
  if (!existing.some((l) => l.code === "PRC-E2E-HAR")) {
    await ok(page, "POST", "/storage-locations/", { plant: plantId, code: "PRC-E2E-HAR", name: "Tolva de harina L-02", kind: "process", line: lineId, assigned_material: har.id });
  }

  await login(page, "formulador.a");
  const product = await first(page, `/catalog/products/?company=${company.id}&search=MASA-001`);
  const type = await first(page, `/recipe-types/?company=${company.id}&search=MEZCLA&ordering=code`);
  const kg = (await ok(page, "GET", "/catalog/units/?page_size=100")).results.find((u: { code: string }) => u.code === "kg");
  const azu = await first(page, `/catalog/materials/?company=${company.id}&search=AZU-001`);
  const recipe = await ok(page, "POST", "/recipes/", { company: company.id, code: `REC-INV-${RUN}`, name: `Masa inventario ${RUN}`, product: product.id, recipe_type: type.id });
  const version = await ok(page, "POST", `/recipes/${recipe.id}/versions/`, {
    base_quantity: "1000", base_uom: kg.id, expected_yield_percent: null, min_scale_quantity: null, max_scale_quantity: null,
    effective_from: day(-1), effective_to: null, change_summary: "Receta para la prueba de inventario.",
  });
  const component = (n: number, material: string, quantity: string) => ({
    line_no: n, sequence: n, phase: "", material, quantity, uom: kg.id, tolerance_mode: "percentage", lower_tolerance: "1", upper_tolerance: "1", optional: false, is_balance: n === 2,
  });
  await ok(page, "PUT", `/recipe-versions/${version.id}/components/`, { components: [component(1, har.id, "600"), component(2, azu.id, "400")] });
  await ok(page, "POST", `/recipe-versions/${version.id}/submit/`, { comment: "" });
  await login(page, "aprobador.a");
  await ok(page, "POST", `/recipe-versions/${version.id}/approve/`, { comment: "" });

  await login(page, "planificador.a");
  const order = await ok(page, "POST", "/production-orders/", {
    plant: plantId, product: product.id, planned_quantity: "1000", uom: kg.id, recipe_version: version.id, line: lineId,
    planned_start: `${day(1)}T11:00:00Z`, planned_end: `${day(1)}T19:00:00Z`,
  });
  await ok(page, "POST", `/production-orders/${order.id}/validate/`);
  await ok(page, "POST", `/production-orders/${order.id}/release/`);

  await login(page, "supervisor.a");
  const shift = await first(page, `/shifts/?plant=${plantId}&ordering=code`);
  const run = await ok(page, "POST", `/production-orders/${order.id}/start-run/`, { line: lineId, shift: shift.id, shift_reason: "Prueba fuera del calendario de turnos" });
  runId = run.id;
  batchId = run.batch.id;
});

test("bodega: recibir el lote y entregarlo a la línea", async ({ page }) => {
  test.skip(!PASSWORD || !runId, "Requiere la preparación.");
  await login(page, "supervisor.a");
  await page.goto(`/#/materiales?planta=${plantId}`);
  await page.getByRole("button", { name: "Recibir" }).click();
  let dialog = page.getByRole("dialog", { name: "Recepción" });
  await dialog.getByLabel(/^Material/).selectOption({ label: "HAR-001 · Harina de trigo" });
  await dialog.getByLabel(/^Lote/).fill(LOT);
  await dialog.getByLabel(/^Vencimiento/).fill(day(120));
  await dialog.getByLabel(/^Destino/).selectOption({ label: "BOD-E2E · Bodega de materias primas E2E" });
  await dialog.getByLabel(/^Cantidad/).fill("1000");
  await dialog.getByLabel(/^Unidad/).selectOption({ label: "kg · kilogramo" });
  await dialog.getByRole("button", { name: "Registrar" }).click();
  await expect(page.getByText(`Recepción registrada: 1.000 kg del lote ${LOT}.`)).toBeVisible();

  await page.getByRole("button", { name: "Mover o ajustar" }).click();
  dialog = page.getByRole("dialog", { name: "Entrega a línea" });
  await dialog.getByLabel(/^Origen/).selectOption({ label: "BOD-E2E · Bodega de materias primas E2E" });
  const option = dialog.getByLabel(/^Lote/).locator("option", { hasText: LOT });
  await expect(option).toHaveCount(1);
  await dialog.getByLabel(/^Lote/).selectOption((await option.getAttribute("value"))!);
  await dialog.getByLabel(/^Destino/).selectOption({ label: "PRC-E2E-HAR · Tolva de harina L-02" });
  await dialog.getByLabel(/^Cantidad/).fill("700");
  await dialog.getByLabel(/^Unidad/).selectOption({ label: "kg · kilogramo" });
  await dialog.getByRole("button", { name: "Registrar" }).click();
  await expect(page.getByText(new RegExp(`registrada: 700 kg del lote ${LOT}`))).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "PRC-E2E-HAR" }).filter({ hasText: LOT })).toContainText("700 kg");
});

test("terminal: consumo leyendo el lote; conciliación y genealogía", async ({ page }) => {
  test.skip(!PASSWORD || !runId, "Requiere la preparación.");
  await login(page, "supervisor.a");
  await page.goto(`/#/produccion?linea=${lineId}`);
  await page.getByRole("button", { name: "Consumo" }).click();
  const dialog = page.getByRole("dialog", { name: "Registrar consumo" });
  await dialog.getByLabel(/^Lote \(escanea/).fill(LOT);
  await dialog.getByLabel(/^Lote \(escanea/).press("Enter");
  await expect(dialog.getByText(/saldo en planta 1\.000 kg/)).toBeVisible();
  await dialog.getByLabel(/^Cantidad/).fill("598");
  await dialog.getByLabel(/^Unidad/).selectOption({ label: "kg · kilogramo" });
  await dialog.getByRole("button", { name: "Registrar consumo" }).click();
  await expect(page.getByText(`Consumo registrado: lote ${LOT}.`)).toBeVisible();

  await page.goto(`/#/produccion/ejecucion?id=${runId}`);
  await expect(page.getByRole("heading", { name: "Conciliación teórico-real" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Consumos de la ejecución" })).toContainText(LOT);

  await page.goto(`/#/materiales/trazabilidad?planta=${plantId}&lote_producido=${batchId}`);
  await expect(page.getByRole("table", { name: "Vínculos de genealogía" })).toContainText(LOT);
});
