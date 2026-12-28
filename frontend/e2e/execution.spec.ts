import { expect, test, type Page } from "@playwright/test";

/**
 * Sprint 07 en navegador real: ejecución manual de una orden en la terminal táctil.
 * Requiere los seeds de demostración hasta `seed_execution_demo`.
 *
 * - Preparación por API (auditada): receta aprobada para MASA-001 y una orden liberada en L-02.
 * - supervisor.a inicia el lote (los turnos de demostración rigen desde 2027: elige el turno con
 *   motivo) y asigna a operario.a.
 * - operario.a declara, pausa, reanuda y cierra el lote; la orden queda terminada.
 * - Una línea con destino de ejecución externo (L-01 → hmi_lite) es solo consulta.
 */
const PASSWORD = process.env.E2E_DEMO_PASSWORD ?? "";
const ADMIN = process.env.E2E_USERNAME ?? "e2e";
const ADMIN_PASSWORD = process.env.E2E_PASSWORD ?? "";
const RUN = Date.now().toString(36).slice(-5).toUpperCase();
const CODE = `REC-EXE-${RUN}`;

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
      headers: { "Content-Type": "application/json", "X-CSRFToken": token },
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

let orderNo = "";
let lineId = "";
let plantId = "";

test("preparación: receta aprobada y orden liberada en L-02", async ({ page }) => {
  test.skip(!PASSWORD || !ADMIN_PASSWORD, "Define las contraseñas E2E para ejecutar la prueba.");
  await login(page, "formulador.a");
  const company = (await ok(page, "GET", "/me/context/")).companies.find((c: { code: string }) => c.code.toUpperCase() === "DEMO-A");
  const product = await first(page, `/catalog/products/?company=${company.id}&search=MASA-001`);
  const type = await first(page, `/recipe-types/?company=${company.id}&search=MEZCLA&ordering=code`);
  const kg = (await ok(page, "GET", "/catalog/units/?page_size=100")).results.find((u: { code: string }) => u.code === "kg");
  const har = await first(page, `/catalog/materials/?company=${company.id}&search=HAR-001`);
  const azu = await first(page, `/catalog/materials/?company=${company.id}&search=AZU-001`);
  const recipe = await ok(page, "POST", "/recipes/", { company: company.id, code: CODE, name: `Masa ejecución ${RUN}`, product: product.id, recipe_type: type.id });
  const version = await ok(page, "POST", `/recipes/${recipe.id}/versions/`, {
    base_quantity: "1000", base_uom: kg.id, expected_yield_percent: null, min_scale_quantity: null, max_scale_quantity: null,
    effective_from: day(-1), effective_to: null, change_summary: "Receta para la prueba de ejecución.",
  });
  const line = (n: number, material: string, quantity: string) => ({
    line_no: n, sequence: n, phase: "", material, quantity, uom: kg.id, tolerance_mode: "percentage", lower_tolerance: "1", upper_tolerance: "1", optional: false, is_balance: n === 2,
  });
  await ok(page, "PUT", `/recipe-versions/${version.id}/components/`, { components: [line(1, har.id, "600"), line(2, azu.id, "400")] });
  await ok(page, "POST", `/recipe-versions/${version.id}/submit/`, { comment: "" });
  await login(page, "aprobador.a");
  await ok(page, "POST", `/recipe-versions/${version.id}/approve/`, { comment: "" });

  await login(page, "planificador.a");
  const lines = (await ok(page, "GET", `/lines/?company=${company.id}&page_size=100`)).results;
  const l02 = lines.find((l: { code: string }) => l.code === "L-02");
  const order = await ok(page, "POST", "/production-orders/", {
    plant: l02.plant, product: product.id, planned_quantity: "1000", uom: kg.id, recipe_version: version.id, line: l02.id,
    planned_start: `${day(1)}T11:00:00Z`, planned_end: `${day(1)}T19:00:00Z`,
  });
  await ok(page, "POST", `/production-orders/${order.id}/validate/`);
  await ok(page, "POST", `/production-orders/${order.id}/release/`);
  orderNo = order.order_no;
  lineId = l02.id;
  plantId = l02.plant;
});

test("terminal: iniciar, asignar, declarar, pausar, reanudar y cerrar el lote", async ({ page }) => {
  test.skip(!PASSWORD || !orderNo, "Requiere la preparación.");
  await login(page, "supervisor.a");
  await page.goto("/#/produccion");
  await page.getByRole("link", { name: /L-02 · Línea de mezcla 2/ }).click();
  const item = page.getByRole("listitem").filter({ hasText: orderNo });
  await item.getByRole("button", { name: "Iniciar" }).click();
  const start = page.getByRole("dialog", { name: /^Iniciar orden/ });
  await expect(start.getByLabel(/^Turno \(supervisor\)/)).toBeVisible();
  await start.getByLabel(/^Turno \(supervisor\)/).selectOption({ label: "T1 · Turno mañana" });
  await start.getByLabel(/^Motivo del turno elegido/).fill("Prueba fuera del calendario de turnos");
  await start.getByRole("button", { name: "Iniciar lote" }).click();
  const started = page.getByText(/^Lote LOT-\d{5} iniciado\.$/);
  await expect(started).toBeVisible();
  const batch = (await started.textContent())!.match(/LOT-\d{5}/)![0];

  await page.getByRole("button", { name: "Operadores" }).click();
  const team = page.getByRole("dialog", { name: "Operadores asignados" });
  await team.getByRole("checkbox", { name: /operario\.a/ }).check();
  await team.getByLabel(/^Motivo/).fill("Asignación del operador de turno");
  await team.getByRole("button", { name: "Guardar" }).click();
  await expect(page.getByText("Operadores actualizados.")).toBeVisible();

  // operario.a puede tener otras plantas (assets.spec.ts le asigna una): se abre la línea directamente.
  await login(page, "operario.a");
  await page.goto(`/#/produccion?linea=${lineId}`);
  await expect(page.getByRole("heading", { name: new RegExp(`Lote ${batch}`) })).toBeVisible();
  await page.getByRole("button", { name: "Declarar" }).click();
  let dialog = page.getByRole("dialog", { name: "Declarar producción" });
  await dialog.getByLabel(/^Buena/).fill("600");
  await dialog.getByRole("button", { name: "Declarar" }).click();
  await expect(page.getByText("Cantidad declarada.")).toBeVisible();

  await page.getByRole("button", { name: "Pausar" }).click();
  dialog = page.getByRole("dialog", { name: "Pausar" });
  await dialog.getByLabel(/^Causa/).selectOption({ label: "MAT · Falta de material" });
  await dialog.getByRole("button", { name: "Pausar" }).click();
  await expect(page.getByText(/En pausa desde .* Falta de material/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Declarar" })).toBeDisabled();
  await page.getByRole("button", { name: "Reanudar" }).click();
  await page.getByRole("dialog", { name: "Reanudar" }).getByRole("button", { name: "Reanudar" }).click();
  await expect(page.getByText("Ejecución reanudada.")).toBeVisible();

  await page.getByRole("button", { name: "Declarar" }).click();
  dialog = page.getByRole("dialog", { name: "Declarar producción" });
  await dialog.getByLabel(/^Buena/).fill("400");
  await dialog.getByRole("button", { name: "Declarar" }).click();
  await expect(page.getByText("Cantidad declarada.")).toBeVisible();

  await page.getByRole("button", { name: "Cerrar lote" }).click();
  dialog = page.getByRole("dialog", { name: `Cerrar lote ${batch}` });
  await expect(dialog.getByRole("button", { name: "Cerrar lote" })).toBeDisabled();
  await dialog.getByRole("checkbox", { name: /Revisé el resumen/ }).check();
  await dialog.getByRole("button", { name: "Cerrar lote" }).click();
  await expect(page.getByText(`Lote ${batch} cerrado.`)).toBeVisible();
  await expect(page.getByText(orderNo)).toHaveCount(0);

  await page.goto(`/#/produccion/lotes?planta=${plantId}`);
  await page.getByRole("link", { name: batch }).click();
  await expect(page.getByText("Terminada").first()).toBeVisible();
  for (const label of ["Ejecución iniciada", "Cantidades declaradas", "Ejecución pausada", "Ejecución reanudada", "Ejecución terminada"]) {
    await expect(page.getByText(label).first()).toBeVisible();
  }
});

test("línea con control externo: solo consulta", async ({ page }) => {
  test.skip(!PASSWORD || !ADMIN_PASSWORD, "Define las contraseñas E2E para ejecutar la prueba.");
  await login(page, ADMIN, ADMIN_PASSWORD);
  const company = (await ok(page, "GET", "/me/context/")).companies.find((c: { code: string }) => c.code.toUpperCase() === "DEMO-A");
  const l03 = (await ok(page, "GET", `/lines/?company=${company.id}&page_size=100`)).results.find((l: { code: string }) => l.code === "L-03");
  const routes = await ok(page, "GET", `/execution-routes/?plant=${l03.plant}`);
  if (!routes.results.some((r: { line: { id: string } | null }) => r.line?.id === l03.id)) {
    await ok(page, "POST", "/execution-routes/", { plant: l03.plant, line: l03.id, target: "existing_scada" });
  }
  await login(page, "supervisor.a");
  await page.goto("/#/produccion");
  await page.getByRole("link", { name: /L-03 · Línea de envasado/ }).click();
  await expect(page.getByText(/Control externo; solo consulta\. Esta línea la ejecuta otro sistema/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Iniciar" })).toHaveCount(0);
});
