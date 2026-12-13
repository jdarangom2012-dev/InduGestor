import { expect, test, type Page } from "@playwright/test";

/**
 * Flujo crítico del Sprint 01 en navegador real:
 * Empresa → Sede → Planta → Área → Línea → Turno (diurno y nocturno), con validaciones de negocio.
 */
const USER = process.env.E2E_USERNAME ?? "e2e";
const PASSWORD = process.env.E2E_PASSWORD ?? "";
const RUN = Date.now().toString(36).toUpperCase().slice(-5);
const CODE = `E2E-${RUN}`;
/** Límites del flujo completo (en desarrollo, React StrictMode monta dos veces cada vista). */
const MAX_SAME_REQUEST = 12;
const MAX_API_REQUESTS = 400;

async function openPanel(page: Page, button: RegExp, title: string) {
  await page.getByRole("button", { name: button }).click();
  const dialog = page.getByRole("dialog", { name: title });
  await expect(dialog).toBeVisible();
  return dialog;
}

/** Tras guardar, el panel muestra el detalle del registro; se espera y se cierra. */
async function closeDetail(page: Page, name: RegExp) {
  await expect(page.getByRole("dialog", { name })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
}

async function goTo(page: Page, label: string) {
  await page.getByRole("navigation", { name: "Maestros de organización" }).getByRole("link", { name: label, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: label })).toBeVisible();
}

test("crea la jerarquía Empresa → Sede → Planta → Área → Línea → Turno", async ({ page }) => {
  test.skip(!PASSWORD, "Define E2E_PASSWORD para ejecutar la prueba E2E.");

  // Registro de solicitudes a la API para detectar ciclos de consultas o montajes repetidos.
  const calls = new Map<string, number>();
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (!url.pathname.startsWith("/api/")) return;
    const key = `${request.method()} ${url.pathname}${url.search}`;
    calls.set(key, (calls.get(key) ?? 0) + 1);
  });

  await page.goto("/#/login");
  await page.getByLabel("Usuario o correo").fill(USER);
  await page.getByLabel("Contraseña", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Ingresar" }).click();
  await expect(page.getByRole("heading", { name: "Resumen de planta" })).toBeVisible();

  // Empresa
  await page.goto("/#/maestros/organizacion/empresas");
  let dialog = await openPanel(page, /Nueva empresa/, "Nueva empresa");
  await dialog.getByRole("button", { name: "Crear" }).click();
  await expect(dialog.getByText("Este campo es obligatorio.").first()).toBeVisible();
  await dialog.getByLabel(/^Código/).fill(CODE);
  await dialog.getByLabel(/^Nombre comercial/).fill(`Empresa ${RUN}`);
  await dialog.getByLabel(/^Razón social/).fill(`Empresa ${RUN} S.A.S.`);
  await dialog.getByLabel(/^Identificación tributaria/).fill("900999999");
  await dialog.getByLabel(/^País/).selectOption("CO");
  await dialog.getByLabel(/^Zona horaria predeterminada/).fill("America/Bogota");
  await dialog.getByRole("button", { name: "Crear" }).click();
  await expect(page.getByRole("dialog", { name: new RegExp(CODE) })).toBeVisible();
  await page.keyboard.press("Escape");

  // Código duplicado (sin distinguir mayúsculas)
  dialog = await openPanel(page, /Nueva empresa/, "Nueva empresa");
  await dialog.getByLabel(/^Código/).fill(CODE.toLowerCase());
  await dialog.getByLabel(/^Nombre comercial/).fill("Duplicada");
  await dialog.getByLabel(/^Razón social/).fill("Duplicada");
  await dialog.getByLabel(/^Identificación tributaria/).fill("1");
  await dialog.getByLabel(/^País/).selectOption("CO");
  await dialog.getByLabel(/^Zona horaria predeterminada/).fill("America/Bogota");
  await dialog.getByRole("button", { name: "Crear" }).click();
  await expect(dialog.getByText("Ya existe una empresa con este código.")).toBeVisible();
  await dialog.getByRole("button", { name: "Cancelar" }).click();

  // Contexto: la empresa nueva
  await page.getByLabel("Empresa activa").selectOption({ label: `${CODE} · Empresa ${RUN}` });

  // Sede
  await goTo(page, "Sedes");
  await expect(page.getByText(/^Contexto activo/)).toContainText(CODE);
  dialog = await openPanel(page, /Nueva sede/, "Nueva sede");
  await dialog.getByLabel(/^Código/).fill("S1");
  await dialog.getByLabel(/^Nombre/).fill("Sede E2E");
  await dialog.getByLabel(/^Ciudad/).fill("Ciudad E2E");
  await expect(dialog.getByLabel(/^País/)).toHaveValue("CO");
  await expect(dialog.getByLabel(/^Zona horaria/)).toHaveValue("America/Bogota");
  await dialog.getByRole("button", { name: "Crear" }).click();
  await expect(page.getByRole("dialog", { name: /S1 · Sede E2E/ })).toBeVisible();
  await page.keyboard.press("Escape");

  // Planta (zona horaria propuesta desde la sede)
  await goTo(page, "Plantas");
  dialog = await openPanel(page, /Nueva planta/, "Nueva planta");
  await dialog.getByLabel(/^Sede/).selectOption({ label: "S1 · Sede E2E" });
  await dialog.getByLabel(/^Código/).fill("P1");
  await dialog.getByLabel(/^Nombre/).fill("Planta E2E");
  await expect(dialog.getByLabel(/^Zona horaria local/)).toHaveValue("America/Bogota");
  await dialog.getByRole("button", { name: "Crear" }).click();
  await expect(page.getByRole("dialog", { name: /P1 · Planta E2E/ })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByLabel("Planta activa").selectOption({ label: "Planta E2E · Sede E2E" });

  // Áreas padre e hija
  await goTo(page, "Áreas");
  await expect(page.getByText(/^Contexto activo/)).toContainText("Planta E2E");
  dialog = await openPanel(page, /Nueva área/, "Nueva área");
  await dialog.getByLabel(/^Código/).fill("PROD");
  await dialog.getByLabel(/^Nombre/).fill("Producción");
  await dialog.getByRole("button", { name: "Crear" }).click();
  await closeDetail(page, /PROD · Producción/);
  dialog = await openPanel(page, /Nueva área/, "Nueva área");
  await dialog.getByLabel(/^Área superior/).selectOption({ label: "PROD · Producción" });
  await dialog.getByLabel(/^Código/).fill("MEZ");
  await dialog.getByLabel(/^Nombre/).fill("Mezclado");
  await dialog.getByRole("button", { name: "Crear" }).click();
  await closeDetail(page, /MEZ · Mezclado/);
  await expect(page.getByRole("cell", { name: "MEZ", exact: true })).toBeVisible();

  // Línea
  await goTo(page, "Líneas de producción");
  dialog = await openPanel(page, /Nueva línea de producción/, "Nueva línea de producción");
  await dialog.getByLabel(/^Área/).selectOption({ label: "Producción › MEZ · Mezclado" });
  await dialog.getByLabel(/^Código/).fill("L-01");
  await dialog.getByLabel(/^Nombre/).fill("Línea E2E");
  await dialog.getByLabel(/^Capacidad nominal/).fill("1500");
  await dialog.getByLabel(/^Unidad de capacidad/).fill("unid/h");
  await dialog.getByRole("button", { name: "Crear" }).click();
  await closeDetail(page, /L-01 · Línea E2E/);
  await expect(page.getByRole("cell", { name: "L-01", exact: true })).toBeVisible();

  // Turnos: diurno, nocturno y solapado
  await goTo(page, "Turnos");
  const shift = async (code: string, start: string, end: string) => {
    const form = await openPanel(page, /Nuevo turno/, "Nuevo turno");
    await form.getByLabel(/^Código/).fill(code);
    await form.getByLabel(/^Nombre/).fill(`Turno ${code}`);
    await form.getByLabel(/^Hora de inicio/).fill(start);
    await form.getByLabel(/^Hora de finalización/).fill(end);
    await form.getByLabel(/^Vigente desde/).fill("2027-01-01");
    await form.getByRole("button", { name: "Crear" }).click();
    return form;
  };
  await shift("T1", "06:00", "18:00");
  await closeDetail(page, /T1 · Turno T1/);
  await shift("T2", "18:00", "06:00");
  await closeDetail(page, /T2 · Turno T2/);
  await page.getByLabel("Estado").selectOption("todos");
  await expect(page.getByText("Cruza medianoche").first()).toBeVisible();
  const overlap = await shift("T3", "05:00", "08:00");
  await expect(overlap.getByText(/Se solapa con turnos vigentes/).first()).toBeVisible();
  await overlap.getByRole("button", { name: "Cancelar" }).click();

  // Vista jerárquica
  await goTo(page, "Vista jerárquica");
  const tree = page.getByRole("tree", { name: "Estructura organizacional" });
  for (const text of [CODE, "S1", "P1", "PROD", "MEZ", "L-01"]) {
    await expect(tree.getByText(text, { exact: true })).toBeVisible();
  }

  // Sin ciclos: tras 2 s de inactividad no hay solicitudes nuevas, ninguna consulta idéntica
  // se repite de forma descontrolada y el total del flujo es acotado.
  const settled = [...calls.values()].reduce((sum, value) => sum + value, 0);
  await page.waitForTimeout(2000);
  const total = [...calls.values()].reduce((sum, value) => sum + value, 0);
  const [busiest, most] = [...calls.entries()].sort((x, y) => y[1] - x[1])[0];
  console.log(`[e2e] Solicitudes a la API: ${total}; la más repetida (${most}×): ${busiest}`);
  expect(total, "solicitudes nuevas con la página en reposo").toBe(settled);
  expect(most, `consulta repetida: ${busiest}`).toBeLessThanOrEqual(MAX_SAME_REQUEST);
  expect(total, "total de solicitudes a la API en el flujo").toBeLessThanOrEqual(MAX_API_REQUESTS);
});
