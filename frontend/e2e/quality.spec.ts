import { expect, test, type Page } from "@playwright/test";

/**
 * Sprint 09 en navegador real: demostración de aceptación de calidad.
 * Requiere los seeds de demostración hasta `seed_execution_demo` y `seed_quality_demo`.
 *
 * - Preparación por API (auditada): receta aprobada para MASA-001, plan de producto terminado
 *   con el parámetro crítico HUM (lo diseña calidad.a; se reutiliza si ya existe), orden
 *   liberada y ejecución iniciada, declarada y cerrada por supervisor.a.
 * - jefe.calidad.a aprueba el plan desde la pantalla.
 * - calidad.a toma una muestra con HUM fuera de rango: el lote queda bloqueado al instante.
 * - Una muestra nueva conforme no libera sola; calidad.a libera y el historial muestra ambas decisiones.
 */
const PASSWORD = process.env.E2E_DEMO_PASSWORD ?? "";
const ADMIN = process.env.E2E_USERNAME ?? "e2e";
const ADMIN_PASSWORD = process.env.E2E_PASSWORD ?? "";
const RUN = Date.now().toString(36).slice(-5).toUpperCase();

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

let planId = "";
let needsApproval = false;
let batchId = "";
let batchCode = "";

test("preparación: plan de calidad, receta, orden y lote producido", async ({ page }) => {
  test.skip(!PASSWORD || !ADMIN_PASSWORD, "Define las contraseñas E2E para ejecutar la prueba.");
  await login(page, ADMIN, ADMIN_PASSWORD);
  const company = (await ok(page, "GET", "/me/context/")).companies.find((c: { code: string }) => c.code.toUpperCase() === "DEMO-A");
  const line = (await ok(page, "GET", `/lines/?company=${company.id}&page_size=100`)).results.find((l: { code: string }) => l.code === "L-02");

  await login(page, "calidad.a");
  const product = await first(page, `/catalog/products/?company=${company.id}&search=MASA-001`);
  const existing = (await ok(page, "GET", `/quality-plans/?company=${company.id}&product=${product.id}&stage=finished&active=true`)).results[0];
  if (existing?.approved_version) {
    planId = existing.id;
  } else {
    const plan = existing ?? (await ok(page, "POST", "/quality-plans/", { company: company.id, product: product.id, stage: "finished", code: "PT-MASA", name: "Producto terminado masa" }));
    planId = plan.id;
    const draft = plan.open_version ?? plan.versions[0];
    if (draft.status === "draft") {
      await ok(page, "PATCH", `/quality-plan-versions/${draft.id}/`, {
        frequency: "per_batch",
        parameters: [{ code: "HUM", name: "Humedad", method: "Estufa 105 °C", data_type: "numeric", min_value: "10", max_value: "12", min_inclusive: true, max_inclusive: true, required: true, critical: true }],
      });
      await ok(page, "POST", `/quality-plan-versions/${draft.id}/submit/`);
    }
    needsApproval = true;
  }

  await login(page, "formulador.a");
  const type = await first(page, `/recipe-types/?company=${company.id}&search=MEZCLA&ordering=code`);
  const kg = (await ok(page, "GET", "/catalog/units/?page_size=100")).results.find((u: { code: string }) => u.code === "kg");
  const har = await first(page, `/catalog/materials/?company=${company.id}&search=HAR-001`);
  const azu = await first(page, `/catalog/materials/?company=${company.id}&search=AZU-001`);
  const recipe = await ok(page, "POST", "/recipes/", { company: company.id, code: `REC-CAL-${RUN}`, name: `Masa calidad ${RUN}`, product: product.id, recipe_type: type.id });
  const version = await ok(page, "POST", `/recipes/${recipe.id}/versions/`, {
    base_quantity: "1000", base_uom: kg.id, expected_yield_percent: null, min_scale_quantity: null, max_scale_quantity: null,
    effective_from: day(-1), effective_to: null, change_summary: "Receta para la prueba de calidad.",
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
    plant: line.plant, product: product.id, planned_quantity: "1000", uom: kg.id, recipe_version: version.id, line: line.id,
    planned_start: `${day(1)}T11:00:00Z`, planned_end: `${day(1)}T19:00:00Z`,
  });
  await ok(page, "POST", `/production-orders/${order.id}/validate/`);
  await ok(page, "POST", `/production-orders/${order.id}/release/`);

  await login(page, "supervisor.a");
  // Otra prueba (inventario) puede dejar una ejecución abierta en L-02: se cierra antes de iniciar.
  for (const state of ["running", "paused"]) {
    for (const open of (await ok(page, "GET", `/production-runs/?line=${line.id}&status=${state}`)).results) {
      if (state === "paused") await ok(page, "POST", `/production-runs/${open.id}/resume/`);
      await ok(page, "POST", `/production-runs/${open.id}/declare/`, { good_qty: "1" });
      await ok(page, "POST", `/production-runs/${open.id}/complete/`, { confirm_summary: true, short_close: true, reason: "Cierre para la prueba de calidad" });
    }
  }
  const shift = await first(page, `/shifts/?plant=${line.plant}&ordering=code`);
  const run = await ok(page, "POST", `/production-orders/${order.id}/start-run/`, { line: line.id, shift: shift.id, shift_reason: "Prueba fuera del calendario de turnos" });
  await ok(page, "POST", `/production-runs/${run.id}/declare/`, { good_qty: "1000" });
  await ok(page, "POST", `/production-runs/${run.id}/complete/`, { confirm_summary: true });
  batchId = run.batch.id;
  batchCode = run.batch.code;
});

test("jefe de calidad: aprueba el plan", async ({ page }) => {
  test.skip(!PASSWORD || !planId, "Requiere la preparación.");
  test.skip(!needsApproval, "El plan ya estaba aprobado.");
  await login(page, "jefe.calidad.a");
  await page.goto(`/#/calidad/plan?id=${planId}`);
  await page.getByRole("button", { name: "Aprobar" }).click();
  const dialog = page.getByRole("dialog", { name: "Aprobar" });
  await dialog.getByRole("button", { name: "Confirmar" }).click();
  await expect(page.getByText(/es inmutable/)).toBeVisible();
});

async function sample(page: Page, humidity: string) {
  await page.goto(`/#/calidad/lote?id=${batchId}`);
  await page.getByRole("button", { name: "Tomar muestra" }).click();
  await page.getByRole("dialog", { name: `Tomar muestra del lote ${batchCode}` }).getByRole("button", { name: "Crear inspección" }).click();
  await expect(page.getByRole("heading", { name: `Inspección del lote ${batchCode}` })).toBeVisible();
  await page.getByLabel("Resultado de HUM").fill(humidity);
  await page.getByRole("button", { name: "Guardar resultados" }).click();
  await page.getByRole("dialog", { name: "Guardar resultados" }).getByRole("button", { name: "Guardar" }).click();
  await expect(page.getByText("1 resultado(s) registrado(s).")).toBeVisible();
  await page.getByRole("button", { name: "Completar" }).click();
  await page.getByRole("dialog", { name: "Completar inspección" }).getByRole("button", { name: "Completar" }).click();
  await expect(page.getByText(/Inspección completada/)).toBeVisible();
}

test("calidad: resultado crítico fuera de rango bloquea; muestra nueva y liberación con historial", async ({ page }) => {
  test.skip(!PASSWORD || !batchId, "Requiere la preparación.");
  await login(page, "calidad.a");
  await sample(page, "12,5");
  await page.goto(`/#/calidad/lote?id=${batchId}`);
  await expect(page.getByText("Bloqueado").first()).toBeVisible();
  await expect(page.getByText(/Resultado crítico fuera de límites: HUM/)).toBeVisible();

  await sample(page, "11");
  await page.goto(`/#/calidad/lote?id=${batchId}`);
  await expect(page.getByText("Bloqueado").first()).toBeVisible();
  await page.getByRole("button", { name: "Liberar", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: `Liberar el lote ${batchCode}` });
  await dialog.getByLabel(/^Motivo/).fill("Muestra nueva dentro de especificación");
  await dialog.getByRole("button", { name: "Confirmar" }).click();
  await expect(page.getByText("Decisión registrada: Liberado.")).toBeVisible();
  const history = page.locator("ol").filter({ hasText: "antes:" });
  await expect(history.locator("li")).toHaveCount(2);
  await expect(history.locator("li").first()).toContainText("Liberado");
  await expect(history.locator("li").nth(1)).toContainText("Automática");
});
