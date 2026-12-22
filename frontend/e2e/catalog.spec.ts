import { expect, test, type Page } from "@playwright/test";

/**
 * Sprint 03 en navegador real (`seed_organization_demo` + `seed_catalog_demo`; contraseñas fuera de Git):
 * - corporativo.a administra el catálogo de Demo Andina: conversiones, árboles, ciclo rechazado,
 *   material con vencimiento, producto con presentación y código alterno, importación CSV
 *   (validar con errores sin escribir, corregir, ejecutar) y desactivación con historial.
 * - planta.a consulta pero no modifica.
 * Los códigos llevan un sufijo por ejecución para poder repetir la prueba sobre la misma base.
 */
const PASSWORD = process.env.E2E_DEMO_PASSWORD ?? "";
const RUN = Date.now().toString(36).slice(-5).toUpperCase();

async function login(page: Page, username: string) {
  await page.goto("/#/login");
  await page.getByLabel("Usuario o correo").fill(username);
  await page.getByLabel("Contraseña", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Ingresar" }).click();
  await expect(page.getByRole("heading", { name: "Resumen de planta" })).toBeVisible();
}

function csv(withErrors: boolean) {
  const lines = ["code,name,base_uom,material_type,lot_control,expiry_control,shelf_life_days"];
  for (let i = 1; i <= 100; i += 1) {
    const code = `I${RUN}-${String(i).padStart(3, "0")}`;
    const bad = withErrors && i % 20 === 0; // 5 filas: 20, 40, 60, 80, 100
    lines.push(`${code},Material importado ${i},${bad ? "zz" : "kg"},raw_material,true,false,`);
  }
  return Buffer.from(new TextEncoder().encode(`${lines.join("\n")}\n`)) as never;
}

test.describe.configure({ mode: "serial" });
test.beforeEach(() => test.skip(!PASSWORD, "Define E2E_DEMO_PASSWORD y ejecuta los seeds de demostración."));

test("administrador corporativo: unidades, árboles, materiales, productos, importación e historial", async ({ page }) => {
  test.setTimeout(240_000); // recorre los 14 pasos del sprint en una sola sesión
  await login(page, "corporativo.a");
  await page.getByRole("button", { name: /Catálogos/ }).click();
  await page.getByRole("link", { name: "Unidades y conversor" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Unidades y conversor" })).toBeVisible();

  // Conversiones de masa, volumen y temperatura (las calcula el servidor con decimales exactos).
  const converter = page.getByRole("region", { name: "Conversor" });
  for (const [value, from, to, expected] of [["1", "kg", "g", "1000.000"], ["2.5", "L", "mL", "2500.000"], ["32", "degF", "degC", "0.00"]]) {
    await converter.getByRole("textbox").fill(value);
    await converter.getByRole("combobox").nth(0).selectOption(from);
    await converter.getByRole("combobox").nth(1).selectOption(to);
    await converter.getByRole("button", { name: "Convertir" }).click();
    await expect(page.getByTestId("conversion-result")).toContainText(expected);
  }
  await converter.getByRole("combobox").nth(0).selectOption("kg");
  await converter.getByRole("combobox").nth(1).selectOption("L");
  await converter.getByRole("button", { name: "Convertir" }).click();
  await expect(converter.getByText(/dimensi/i)).toBeVisible();

  // Árbol de categorías de materiales; el ciclo se rechaza.
  await page.getByRole("navigation", { name: "Secciones del catálogo" }).getByRole("link", { name: "Categorías de materiales" }).click();
  await page.getByRole("button", { name: "Nueva categoría" }).click();
  let dialog = page.getByRole("dialog", { name: "Nueva categoría" });
  await dialog.getByLabel(/^Código/).fill(`R${RUN}`);
  await dialog.getByLabel(/^Nombre/).fill(`Raíz ${RUN}`);
  await dialog.getByRole("button", { name: "Guardar" }).click();
  await expect(page.getByText(`Categoría R${RUN} guardada.`)).toBeVisible();
  await page.getByRole("button", { name: "Subcategoría" }).click();
  dialog = page.getByRole("dialog", { name: "Nueva categoría" });
  await dialog.getByLabel(/^Código/).fill(`H${RUN}`);
  await dialog.getByLabel(/^Nombre/).fill(`Hija ${RUN}`);
  await dialog.getByRole("button", { name: "Guardar" }).click();
  await expect(page.getByText(`Categoría H${RUN} guardada.`)).toBeVisible();
  await page.getByRole("treeitem", { name: new RegExp(`R${RUN}`) }).getByRole("button", { name: new RegExp(`R${RUN}`) }).click();
  await page.getByRole("complementary", { name: "Detalle de la categoría" }).getByRole("button", { name: "Editar" }).click();
  dialog = page.getByRole("dialog", { name: `Editar R${RUN}` });
  await dialog.getByLabel(/^Categoría padre/).selectOption({ label: `— H${RUN} · Hija ${RUN}` });
  await dialog.getByRole("button", { name: "Guardar" }).click();
  await expect(dialog.getByRole("alert")).toContainText(/rama|ciclo/i);
  await page.keyboard.press("Escape");

  // Árbol de categorías de productos, creado desde la interfaz: raíz e hija anidada.
  await page.getByRole("navigation", { name: "Secciones del catálogo" }).getByRole("link", { name: "Categorías de productos" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Categorías de productos" })).toBeVisible();
  await page.getByRole("button", { name: "Nueva categoría" }).click();
  dialog = page.getByRole("dialog", { name: "Nueva categoría" });
  await dialog.getByLabel(/^Código/).fill(`PR${RUN}`);
  await dialog.getByLabel(/^Nombre/).fill(`Línea ${RUN}`);
  await dialog.getByRole("button", { name: "Guardar" }).click();
  await expect(page.getByText(`Categoría PR${RUN} guardada.`)).toBeVisible();
  await page.getByRole("button", { name: "Subcategoría" }).click();
  dialog = page.getByRole("dialog", { name: "Nueva categoría" });
  await expect(dialog.getByLabel(/^Categoría padre/)).toHaveValue(/.+/);
  await dialog.getByLabel(/^Código/).fill(`PH${RUN}`);
  await dialog.getByLabel(/^Nombre/).fill(`Sublínea ${RUN}`);
  await dialog.getByRole("button", { name: "Guardar" }).click();
  await expect(page.getByText(`Categoría PH${RUN} guardada.`)).toBeVisible();
  await expect(
    page.getByRole("treeitem", { name: new RegExp(`PR${RUN}`) }).getByRole("treeitem", { name: new RegExp(`PH${RUN}`) }),
  ).toBeVisible();

  // Material con vencimiento.
  await page.goto("/#/catalogos/materiales");
  await page.getByRole("button", { name: "Nuevo material" }).click();
  dialog = page.getByRole("dialog", { name: "Nuevo material" });
  await dialog.getByLabel(/^Código/).fill(`M${RUN}`);
  await dialog.getByLabel(/^Nombre/).fill(`Leche en polvo ${RUN}`);
  await dialog.getByLabel(/^Categoría/).selectOption({ label: `R${RUN} · Raíz ${RUN}` });
  await dialog.getByLabel(/^Unidad base/).selectOption({ label: "kilogramo (kg)" });
  await dialog.getByRole("switch", { name: "Control de vencimiento" }).check();
  await dialog.getByRole("button", { name: "Guardar" }).click();
  await expect(dialog.getByRole("alert").first()).toBeVisible();
  await dialog.getByLabel(/^Vida útil/).fill("120");
  await dialog.getByRole("button", { name: "Guardar" }).click();
  await expect(page.getByText(`Material M${RUN} guardado.`)).toBeVisible();
  await page.getByRole("search", { name: "Filtrar materiales" }).getByRole("searchbox").fill(`M${RUN}`);
  await expect(page).toHaveURL(new RegExp(`buscar=M${RUN}`));
  await expect(page.getByRole("row", { name: new RegExp(`M${RUN}`) }).getByText("Vence (120 d)")).toBeVisible();
  const exported = page.waitForEvent("download");
  await page.getByRole("button", { name: "Exportar CSV" }).click();
  expect((await exported).suggestedFilename()).toMatch(/^materials-.*\.csv$/);
  await expect(page.getByText(/La exportación quedó registrada/)).toBeVisible();

  // Producto con presentación y código alterno; la búsqueda lo encuentra por el código alterno.
  await page.goto("/#/catalogos/productos");
  await page.getByRole("button", { name: "Nuevo producto" }).click();
  dialog = page.getByRole("dialog", { name: "Nuevo producto" });
  await dialog.getByLabel(/^Código/).fill(`P${RUN}`);
  await dialog.getByLabel(/^Nombre/).fill(`Galletas avena ${RUN}`);
  await dialog.getByLabel(/^Categoría/).selectOption({ label: `— PH${RUN} · Sublínea ${RUN}` });
  await dialog.getByLabel(/^Unidad base/).selectOption({ label: "unidad (ud)" });
  await dialog.getByLabel(/^Descripción de la presentación/).fill("Caja");
  await dialog.getByLabel("Cantidad (opcional)").fill("24");
  await dialog.getByLabel("Unidad (opcional)", { exact: true }).selectOption({ label: "unidad (ud)" });
  await dialog.getByRole("button", { name: "Guardar" }).click();
  await expect(page.getByText(`Producto P${RUN} guardado.`)).toBeVisible();
  await page.getByRole("search", { name: "Filtrar productos" }).getByRole("searchbox").fill(`P${RUN}`);
  await page.getByRole("button", { name: `Ver P${RUN}` }).click();
  const detail = page.getByRole("dialog", { name: new RegExp(`P${RUN}`) });
  await expect(detail.getByText("Caja: 24 ud")).toBeVisible();
  await detail.getByLabel("Sistema").fill("EAN");
  await detail.getByLabel("Código", { exact: true }).fill(`77${RUN}0001`);
  await detail.getByRole("button", { name: "Agregar código" }).click();
  await expect(detail.getByRole("cell", { name: `77${RUN}0001`, exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.goto(`/#/catalogos/busqueda?q=77${RUN}`);
  await expect(page.getByRole("link", { name: new RegExp(`P${RUN}`) })).toContainText("Coincide en código alterno");
  // Aislamiento: el material de Demo Pacífico no aparece.
  await page.goto("/#/catalogos/busqueda?q=SECRETO-B");
  await expect(page.getByText("Sin coincidencias en esta empresa.")).toBeVisible();

  // Importación: 100 filas con 5 errores no escriben nada; corregidas se ejecutan todas.
  await page.goto("/#/catalogos/importaciones");
  await page.getByLabel(/Archivo CSV/).setInputFiles({ name: "materiales.csv", mimeType: "text/csv", buffer: csv(true) });
  await page.getByRole("button", { name: "Validar" }).click();
  await expect(page.getByText("Hay 5 filas con errores")).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Descargar errores" }).click();
  expect((await download).suggestedFilename()).toMatch(/^errores-importacion-.*\.csv$/);
  await page.goto(`/#/catalogos/materiales?buscar=I${RUN}`);
  await expect(page.getByText("No hay registros con los filtros actuales.")).toBeVisible();
  await page.goto("/#/catalogos/importaciones");
  await page.getByLabel(/Archivo CSV/).setInputFiles({ name: "materiales.csv", mimeType: "text/csv", buffer: csv(false) });
  await page.getByRole("button", { name: "Validar" }).click();
  await page.getByRole("button", { name: "Ejecutar 100 filas" }).click();
  await expect(page.getByText(/Importación ejecutada/)).toBeVisible();
  await expect(page.getByTestId("import-summary")).toContainText("Creadas100");
  await page.goto(`/#/catalogos/materiales?buscar=I${RUN}`);
  await expect(page.getByText(/Mostrando/)).toContainText("de 100");

  // Desactivar producto con motivo; el historial lo conserva.
  await page.goto(`/#/catalogos/productos?buscar=P${RUN}`);
  await page.getByRole("button", { name: `Desactivar P${RUN}` }).click();
  const confirm = page.getByRole("dialog", { name: `Desactivar P${RUN}` });
  await confirm.getByLabel(/Motivo/).fill("Corto");
  await confirm.getByRole("button", { name: "Desactivar" }).click();
  await expect(confirm.getByText(/mínimo 10 caracteres/)).toBeVisible();
  await confirm.getByLabel(/Motivo/).fill("Producto descontinuado en la prueba E2E");
  await confirm.getByRole("button", { name: "Desactivar" }).click();
  await expect(page.getByText(`P${RUN} desactivado.`)).toBeVisible();
  await page.getByRole("button", { name: `Ver P${RUN}` }).click();
  const history = page.getByRole("dialog", { name: new RegExp(`P${RUN}`) }).getByRole("region", { name: "Historial" });
  await expect(history.getByText("Producto desactivado")).toBeVisible();
  await expect(history.getByText("Motivo: Producto descontinuado en la prueba E2E")).toBeVisible();
  await page.keyboard.press("Escape");

  // Auditoría con actor, cambios y correlación.
  await page.goto("/#/seguridad/auditoria?accion=catalog.product_deactivated");
  await expect(page.getByRole("row", { name: /Producto desactivado/ }).first()).toBeVisible();
});

test("administrador de planta: consulta el catálogo pero no lo modifica", async ({ page }) => {
  await login(page, "planta.a");
  await page.goto("/#/catalogos/materiales");
  await expect(page.getByRole("heading", { level: 1, name: "Materiales" })).toBeVisible();
  await expect(page.getByRole("row", { name: /HAR-001/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Nuevo material" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Exportar CSV" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Editar / })).toHaveCount(0);
  await expect(page.getByRole("navigation", { name: "Secciones del catálogo" }).getByRole("link", { name: "Importaciones" })).toHaveCount(0);
  await page.goto("/#/catalogos/importaciones");
  await expect(page.getByText("Sin permiso")).toBeVisible();
});
