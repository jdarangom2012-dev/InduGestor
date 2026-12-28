import { expect, test, type Page } from "@playwright/test";

/**
 * Sprint 06 en navegador real: orden manual de punta a punta e importación de archivos ficticios
 * con la forma AORD/AMAT. Requiere los seeds de demostración hasta `seed_orders_demo`.
 *
 * - Preparación por API (auditada): formulador.a crea y envía una receta de 1.000 kg para
 *   MASA-001, aprobador.a la aprueba, y el superusuario aprueba el perfil AORD-DEMO y define el
 *   destino de ejecución de L-01 (solo registra mensajes pendientes; nada se transmite).
 * - planificador.a crea, planifica y libera desde la interfaz, ve la cola y carga, revisa y
 *   confirma los archivos.
 */
const PASSWORD = process.env.E2E_DEMO_PASSWORD ?? "";
const ADMIN = process.env.E2E_USERNAME ?? "e2e";
const ADMIN_PASSWORD = process.env.E2E_PASSWORD ?? "";
const RUN = Date.now().toString(36).slice(-5).toUpperCase();
const CODE = `REC-ORD-${RUN}`;
const REASON = "Preparación de la prueba de órdenes";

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

// Mismo truco que catalog.spec.ts: el tipo Buffer de Node no coincide con el de Playwright en este tsconfig.
const bytes = (text: string) => Buffer.from(new TextEncoder().encode(text)) as never;

test.describe.configure({ mode: "serial" });

test("preparación: receta aprobada, perfil aprobado y destino de ejecución", async ({ page }) => {
  test.skip(!PASSWORD || !ADMIN_PASSWORD, "Define las contraseñas E2E para ejecutar la prueba.");
  await login(page, "formulador.a");
  const company = (await ok(page, "GET", "/me/context/")).companies.find((c: { code: string }) => c.code.toUpperCase() === "DEMO-A");
  const product = await first(page, `/catalog/products/?company=${company.id}&search=MASA-001`);
  const type = await first(page, `/recipe-types/?company=${company.id}&search=MEZCLA&ordering=code`);
  const kg = (await ok(page, "GET", "/catalog/units/?page_size=100")).results.find((u: { code: string }) => u.code === "kg");
  const har = await first(page, `/catalog/materials/?company=${company.id}&search=HAR-001`);
  const azu = await first(page, `/catalog/materials/?company=${company.id}&search=AZU-001`);
  const recipe = await ok(page, "POST", "/recipes/", { company: company.id, code: CODE, name: `Masa órdenes ${RUN}`, product: product.id, recipe_type: type.id });
  const version = await ok(page, "POST", `/recipes/${recipe.id}/versions/`, {
    base_quantity: "1000", base_uom: kg.id, expected_yield_percent: null, min_scale_quantity: null, max_scale_quantity: null,
    effective_from: day(-1), effective_to: null, change_summary: "Receta para la prueba de órdenes.",
  });
  const line = (n: number, material: string, quantity: string) => ({
    line_no: n, sequence: n, phase: "", material, quantity, uom: kg.id, tolerance_mode: "percentage", lower_tolerance: "1", upper_tolerance: "1", optional: false, is_balance: n === 2,
  });
  await ok(page, "PUT", `/recipe-versions/${version.id}/components/`, { components: [line(1, har.id, "600"), line(2, azu.id, "400")] });
  await ok(page, "POST", `/recipe-versions/${version.id}/submit/`, { comment: "" });
  await login(page, "aprobador.a");
  await ok(page, "POST", `/recipe-versions/${version.id}/approve/`, { comment: "" });

  await login(page, ADMIN, ADMIN_PASSWORD);
  const profile = await first(page, `/import-profiles/?company=${company.id}&search=AORD-DEMO`);
  if (!profile.approved_version) {
    const detail = await ok(page, "GET", `/import-profiles/${profile.id}/`);
    await ok(page, "POST", `/import-profile-versions/${detail.versions[0].id}/approve/`, { reason: REASON });
  }
  const l01 = (await ok(page, "GET", `/lines/?company=${company.id}&page_size=100`)).results.find((l: { code: string }) => l.code === "L-01");
  const routes = await ok(page, "GET", `/execution-routes/?plant=${l01.plant}`);
  if (!routes.results.some((r: { line: { id: string } | null }) => r.line?.id === l01.id)) {
    await ok(page, "POST", "/execution-routes/", { plant: l01.plant, line: l01.id, target: "hmi_lite" });
  }
});

test("orden manual: crear, planificar, liberar y verla en la cola", async ({ page }) => {
  test.skip(!PASSWORD, "Define E2E_DEMO_PASSWORD.");
  await login(page, "planificador.a");
  await page.goto("/#/ordenes");
  await page.getByRole("link", { name: "Nueva orden" }).click();
  const form = page.getByRole("dialog", { name: /^Nueva orden/ });
  await form.getByLabel(/^Producto/).selectOption({ label: "MASA-001 · Masa para galletas (granel)" });
  await form.getByLabel(/^Inicio planeado/).fill(`${day(1)}T06:00`);
  await form.getByLabel(/^Fin planeado/).fill(`${day(1)}T14:00`);
  await form.getByLabel(/^Versión de receta/).selectOption({ label: `${CODE} v1` });
  await form.getByLabel(/^Cantidad planeada/).fill("2000");
  await form.getByLabel(/^Unidad/).selectOption({ label: "kg · kilogramo" });
  await form.getByLabel(/^Línea/).selectOption({ label: "L-01 · Línea de mezcla 1" });
  await form.getByRole("button", { name: "Crear orden" }).click();
  const heading = page.getByRole("heading", { name: /^Orden OPM-\d{5}$/ });
  await expect(heading).toBeVisible();
  const orderNo = (await heading.textContent())!.replace("Orden ", "");
  await expect(page.getByText(`Orden ${orderNo} creada como borrador.`)).toBeVisible();
  // La receta escalada al doble: 1.200 kg de harina y 800 de azúcar.
  await expect(page.getByRole("cell", { name: "1.200 kg" })).toBeVisible();

  await page.getByRole("button", { name: "Planificar" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Planificar" }).click();
  await expect(page.getByText(`${orderNo}: planificar realizado.`)).toBeVisible();
  await page.getByRole("button", { name: "Liberar" }).click();
  const release = page.getByRole("dialog");
  await expect(release.getByText(/Nada se transmite ni se escribe al PLC/)).toBeVisible();
  await release.getByRole("button", { name: "Liberar" }).click();
  await expect(page.getByText(`${orderNo}: liberar realizado.`)).toBeVisible();
  await expect(page.getByText("Pendiente de integración; no transmitida").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /transmitir|enviar/i })).toHaveCount(0);
  // Una orden liberada ya no se modifica.
  await expect(page.getByRole("button", { name: "Modificar" })).toHaveCount(0);

  await page.getByRole("link", { name: "Cola por línea" }).click();
  await page.getByRole("combobox", { name: /^Línea/ }).selectOption({ label: "Línea de mezcla 1" });
  await expect(page.getByRole("link", { name: new RegExp(orderNo) })).toBeVisible();
});

test("importación AORD/AMAT ficticia: errores, corrección, vista previa, confirmación y duplicado", async ({ page }) => {
  test.skip(!PASSWORD, "Define E2E_DEMO_PASSWORD.");
  await login(page, "planificador.a");
  const number = `DEMO-${RUN}`;
  const PROFILE = "AORD-DEMO · Órdenes ERP de demostración (cabecera y detalle) (v1, ERP-DEMO)";
  const header = `HDR;${number};40001;10;KG\r\n`;
  const bad = `DTL;${number};0010;M1001;6;KG\r\nDTL;${number};0020;M9999;4;KG\r\n`;
  // La posición 0020 repartida en dos lotes del ERP: suma 10 kg exactos.
  const good = `DTL;${number};0010;M1001;6;KG\r\nDTL;${number};0020;M1002;2.5;KG\r\nDTL;${number};0020;M1002;1.5;KG\r\n`;
  const fill = async (dialogName: string, detail: string, suffix: string) => {
    const wizard = page.getByRole("dialog", { name: dialogName });
    await wizard.getByLabel(/^Perfil/).selectOption({ label: PROFILE });
    await wizard.getByLabel(/^Archivo de cabeceras/).setInputFiles({ name: `HDR_${suffix}.txt`, mimeType: "text/plain", buffer: bytes(header) });
    await wizard.getByLabel(/^Archivo de detalle/).setInputFiles({ name: `DTL_${suffix}.txt`, mimeType: "text/plain", buffer: bytes(detail) });
    await wizard.getByRole("button", { name: "Analizar" }).click();
  };

  await page.goto("/#/ordenes/importaciones");
  await page.getByRole("button", { name: "Cargar archivos" }).click();
  await fill("Cargar archivos", bad, "1");
  await expect(page.getByText(/no se puede confirmar/)).toBeVisible();
  await expect(page.getByText(/M9999/).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Confirmar" })).toHaveCount(0);

  await page.getByRole("button", { name: "Volver a analizar" }).click();
  await fill("Volver a analizar", good, "2");
  await expect(page.getByText(number)).toBeVisible();
  await expect(page.getByText("Nueva", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Confirmar" }).click();
  const dialog = page.getByRole("dialog", { name: "Confirmar importación" });
  await expect(dialog.getByText(/todas las órdenes o ninguna/)).toBeVisible();
  await dialog.getByRole("button", { name: "Confirmar" }).click();
  await expect(page.getByText("Lote completado.")).toBeVisible();
  await page.getByRole("link", { name: "Ver orden" }).click();
  await expect(page.getByRole("heading", { name: /^Orden OPM-\d{5}$/ })).toBeVisible();
  await expect(page.getByText(`Importación de archivo · ERP-DEMO ${number}`)).toBeVisible();
  await expect(page.getByText("Recibidos del ERP; la receta no los reemplaza.")).toBeVisible();

  // El mismo contenido otra vez: el perfil bloquea archivos duplicados (409) y no crea otra orden.
  await page.goto("/#/ordenes/importaciones");
  await page.getByRole("button", { name: "Cargar archivos" }).click();
  await fill("Cargar archivos", good, "3");
  await expect(page.getByRole("dialog", { name: "Cargar archivos" }).getByText(/Conflicto/)).toBeVisible();
});
