import { expect, test, type Page } from "@playwright/test";

/**
 * Sprint 05 en navegador real: la demostración de aceptación de recetas.
 * Requiere `seed_organization_demo`, `seed_catalog_demo` y `seed_recipes_demo`; contraseñas fuera de Git.
 *
 * Cada ejecución crea su propia receta, así la versión 1 y la 2 son siempre las primeras.
 * - formulador.a: crea, edita, envía y clona (no aprueba).
 * - aprobador.a: devuelve, rechaza, aprueba y compara (no creó ni editó: control dual).
 */
const PASSWORD = process.env.E2E_DEMO_PASSWORD ?? "";
const RUN = Date.now().toString(36).slice(-5).toUpperCase();
const CODE = `REC-E2E-${RUN}`;
const REASON = "Falta ajustar la proporción de azúcar";

const state = { recipe: "", v1: "", v2: "" };

async function login(page: Page, username: string) {
  // Recarga completa: con solo cambiar el hash la aplicación conserva la sesión anterior.
  await page.goto("about:blank");
  await page.goto("/#/login");
  await page.getByLabel("Usuario o correo").fill(username);
  await page.getByLabel("Contraseña", { exact: true }).fill(PASSWORD);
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

/** Reemplaza los componentes desde el editor: una línea por material, en kg. */
async function editComponents(page: Page, lines: [string, string, boolean][]) {
  await page.getByRole("button", { name: "Editar componentes" }).click();
  const dialog = page.getByRole("dialog", { name: /^Componentes de v/ });
  while ((await dialog.getByRole("button", { name: /^Quitar la línea/ }).count()) > lines.length) {
    await dialog.getByRole("button", { name: /^Quitar la línea/ }).last().click();
  }
  while ((await dialog.getByRole("button", { name: /^Quitar la línea/ }).count()) < lines.length) {
    await dialog.getByRole("button", { name: "Agregar línea" }).click();
  }
  for (const [index, [material, quantity, balance]] of lines.entries()) {
    const n = index + 1;
    // Con más de 100 materiales (otras pruebas importan cientos) el selector ofrece búsqueda.
    const search = dialog.getByLabel(`Buscar material de la línea ${n}`, { exact: true });
    if (await search.count()) await search.fill(material.split(" · ")[0]);
    await dialog.getByLabel(`Material de la línea ${n}`, { exact: true }).selectOption({ label: material });
    await dialog.getByLabel(`Cantidad de la línea ${n}`).fill(quantity);
    await dialog.getByLabel(`Unidad de la línea ${n}`).selectOption({ label: "kg" });
    await dialog.getByLabel(`Tolerancia superior de la línea ${n}`).fill("1");
    await dialog.getByLabel(`Tolerancia inferior de la línea ${n}`).fill("1");
    const box = dialog.locator("fieldset").nth(index).getByLabel("Balance");
    if ((await box.isChecked()) !== balance) await box.click();
  }
  await dialog.getByRole("button", { name: "Guardar componentes" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("Componentes guardados.")).toBeVisible();
}

async function confirm(page: Page, button: RegExp, dialogName: RegExp, action: string, reason?: string) {
  await page.getByRole("button", { name: button }).click();
  const dialog = page.getByRole("dialog", { name: dialogName });
  if (reason) await dialog.getByLabel(/Motivo/).fill(reason);
  await dialog.getByRole("button", { name: action, exact: true }).click();
  await expect(dialog).toHaveCount(0);
}

const openVersion = (page: Page, id: string) => page.goto(`/#/recetas/version?id=${id}`);

test.describe.configure({ mode: "serial" });

test("formulación: receta, versión de 1.000 kg y envío a revisión", async ({ page }) => {
  await login(page, "formulador.a");
  await page.goto("/#/recetas");
  await page.getByRole("button", { name: "Nueva receta" }).click();
  const dialog = page.getByRole("dialog", { name: "Nueva receta" });
  await dialog.getByLabel(/^Código/).fill(CODE);
  await dialog.getByLabel(/^Nombre/).fill(`Masa E2E ${RUN}`);
  await dialog.getByLabel(/^Producto/).selectOption({ label: "MASA-001 · Masa para galletas (granel)" });
  await dialog.getByLabel(/^Tipo de receta/).selectOption({ label: "MEZCLA · Mezcla" });
  await dialog.getByRole("button", { name: "Guardar", exact: true }).click();
  await expect(page.getByText(`Receta ${CODE} guardada.`)).toBeVisible();

  await page.getByRole("button", { name: `Nueva versión de ${CODE}` }).click();
  const version = page.getByRole("dialog", { name: `Nueva versión de ${CODE}` });
  await version.getByLabel(/^Cantidad base/).fill("1000");
  await version.getByLabel(/^Unidad base/).selectOption({ label: "kg · kilogramo" });
  await version.getByRole("button", { name: "Crear borrador" }).click();
  await expect(page.getByRole("heading", { name: `${CODE} · v1` })).toBeVisible();
  state.v1 = new URL(page.url().replace("#/", "")).searchParams.get("id") ?? "";
  expect(state.v1).not.toBe("");

  // La suma no iguala la base: el envío lo impide y dice por qué.
  await editComponents(page, [["HAR-001 · Harina de trigo", "600", false], ["AZU-001 · Azúcar refinada", "300", false]]);
  await expect(page.getByText("Pendiente para enviar a revisión")).toBeVisible();
  await editComponents(page, [["HAR-001 · Harina de trigo", "600", false], ["AZU-001 · Azúcar refinada", "400", false]]);
  await expect(page.getByText("Pendiente para enviar a revisión")).toHaveCount(0);
  await expect(page.getByRole("cell", { name: /^60(,0+)?$/ })).toBeVisible();
  await confirm(page, /Enviar a revisión/, /^Enviar a revisión/, "Enviar");
  await expect(page.getByText("v1 enviada a revisión.")).toBeVisible();

  // El formulador no aprueba.
  expect((await call(page, "POST", `/recipe-versions/${state.v1}/approve/`, {})).status).toBe(403);
});

test("aprobación: devolución a borrador, rechazo con motivo y corrección por clonación", async ({ page }) => {
  // Devolver no es final: vuelve a borrador con el mismo número y se reenvía.
  await login(page, "aprobador.a");
  await openVersion(page, state.v1);
  await confirm(page, /Devolver a borrador/, /^Devolver a borrador/, "Devolver", "Revisar la tolerancia de la harina");
  await expect(page.getByText("v1 devuelta a borrador.")).toBeVisible();
  await expect(page.getByText("Revisar la tolerancia de la harina")).toBeVisible();
  await page.context().clearCookies();
  await login(page, "formulador.a");
  await openVersion(page, state.v1);
  await confirm(page, /Enviar a revisión/, /^Enviar a revisión/, "Enviar");
  await expect(page.getByText("v1 enviada a revisión.")).toBeVisible();

  // Rechazar sí es final: se corrige clonando.
  await page.context().clearCookies();
  await login(page, "aprobador.a");
  await openVersion(page, state.v1);
  await confirm(page, /Rechazar/, /^Rechazar versión/, "Rechazar", REASON);
  await expect(page.getByText("v1 rechazada.")).toBeVisible();
  await expect(page.getByText(REASON)).toBeVisible();

  await page.context().clearCookies();
  await login(page, "formulador.a");
  await openVersion(page, state.v1);
  await page.getByRole("button", { name: /Clonar/ }).click();
  const clone = page.getByRole("dialog", { name: "Clonar v1" });
  await clone.getByLabel(/^Resumen del cambio/).fill("Ajuste de azúcar y línea de balance.");
  await clone.getByRole("button", { name: "Clonar", exact: true }).click();
  await expect(page.getByRole("heading", { name: `${CODE} · v2` })).toBeVisible();
  state.v2 = new URL(page.url().replace("#/", "")).searchParams.get("id") ?? "";
  await editComponents(page, [["HAR-001 · Harina de trigo", "550", false], ["AZU-001 · Azúcar refinada", "450", true]]);
  await confirm(page, /Enviar a revisión/, /^Enviar a revisión/, "Enviar");
});

test("aprobación con hash, inmutabilidad, escalado, comparación y elegibles", async ({ page }) => {
  await login(page, "aprobador.a");
  await openVersion(page, state.v2);
  await confirm(page, /Aprobar/, /^Aprobar versión/, "Aprobar");
  await expect(page.getByText("v2 aprobada.")).toBeVisible();
  await expect(page.getByText(/su contenido y su vigencia no cambian/)).toBeVisible();
  const detail = await call(page, "GET", `/recipe-versions/${state.v2}/`);
  expect(detail.body.content_hash).toMatch(/^[0-9a-f]{64}$/);
  await expect(page.getByText(detail.body.content_hash).first()).toBeVisible();

  // Aprobada: no se edita por la API (y PostgreSQL lo impide aunque se intente directo).
  const edit = await call(page, "PATCH", `/recipe-versions/${state.v2}/`, { change_summary: "x" });
  expect([403, 409]).toContain(edit.status);
  await expect(page.getByRole("button", { name: "Editar componentes" })).toHaveCount(0);

  // Escalado 1.000 → 4.000 kg.
  await page.getByLabel("Cantidad a producir").fill("4000");
  await page.getByRole("button", { name: "Escalar" }).click();
  await expect(page.getByRole("cell", { name: /^2\.200(,0+)? kg$/ })).toBeVisible();
  await expect(page.getByRole("cell", { name: /^1\.800(,0+)? kg$/ })).toBeVisible();

  // Comparar v2 con v1.
  await page.getByRole("button", { name: /Comparar/ }).click();
  const chooser = page.getByRole("dialog", { name: "Comparar v2" });
  await chooser.getByLabel(/^Otra versión/).selectOption({ label: "v1 · Rechazada" });
  await chooser.getByRole("button", { name: "Comparar", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Comparar versiones" })).toBeVisible();
  await expect(page.getByText(/Diferencias: cabecera 0, líneas 2/)).toBeVisible();

  // Elegibles por fecha.
  const eligible = await call(page, "GET", `/catalog/products/${detail.body.product.id}/eligible-recipe-versions/`);
  expect(eligible.body.results.map((v: { id: string }) => v.id)).toContain(state.v2);
  const before = await call(page, "GET", `/catalog/products/${detail.body.product.id}/eligible-recipe-versions/?date=2000-01-01`);
  expect(before.body.results.map((v: { id: string }) => v.id)).not.toContain(state.v2);
});
