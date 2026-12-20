import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * Sprint 04 en navegador real: los 20 pasos de la demostración de aceptación (SPRINT-04 §16).
 * Requiere `seed_organization_demo`, `seed_catalog_demo` y `seed_assets_demo`; contraseñas fuera de Git.
 *
 * Cada ejecución crea su propia planta en Demo Andina. Así las versiones 1 y 2 son siempre las
 * primeras de la planta y la prueba se puede repetir sobre la misma base.
 * - corporativo.a: crea la planta y los tipos, y asigna el rol de ingeniería (pasos 1 y 3-4).
 * - ingenieria.a: configura, valida, publica y compara (pasos 2 y 5-16, 18-20).
 * - operario.a: solo consulta (paso 17).
 */
const PASSWORD = process.env.E2E_DEMO_PASSWORD ?? "";
const RUN = Date.now().toString(36).slice(-5).toUpperCase();
const PLANT = `Planta E2E ${RUN}`;
const MIXER = `MEZCLADOR-${RUN}`;
const REASON = "Cambio de la prueba E2E";

const state = { plant: "", otherPlant: "", mixerType: "" };

async function login(page: Page, username: string) {
  await page.goto("/#/login");
  await page.getByLabel("Usuario o correo").fill(username);
  await page.getByLabel("Contraseña", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Ingresar" }).click();
  await expect(page.getByRole("heading", { name: "Resumen de planta" })).toBeVisible();
}

type Reply = { status: number; body: any };
/** Llamada directa a la API con la sesión de la página, para comprobar respuestas que la interfaz no ofrece. */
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

const open = (page: Page, section: string, extra = "") => page.goto(`/#/recursos/${section}?planta=${state.plant}${extra}`);
const save = (dialog: Locator) => dialog.getByRole("button", { name: "Guardar", exact: true }).click();

async function confirmReason(page: Page, button: string, dialogName: string | RegExp, confirm: string, reason = REASON) {
  await page.getByRole("button", { name: button, exact: true }).click();
  const dialog = page.getByRole("dialog", { name: dialogName });
  await dialog.getByLabel(/Motivo/).fill(reason);
  await dialog.getByRole("button", { name: confirm, exact: true }).click();
  await expect(dialog).toHaveCount(0);
}

/** Activa un equipo en borrador desde su ficha y la cierra cuando el diálogo de confirmación ya no está. */
async function activateEquipment(page: Page, code: string) {
  await page.getByRole("button", { name: `Ver ${code}` }).click();
  await page.getByRole("button", { name: `Activar ${code}`, exact: true }).click();
  const dialog = page.getByRole("dialog", { name: `Activar: ${code}` });
  await dialog.getByRole("button", { name: "Activar", exact: true }).click();
  await expect(page.getByText(`${code}: ahora está en estado activo.`)).toBeAttached();
  await expect(dialog).toHaveCount(0);
  await closeRecord(page);
}

async function closeRecord(page: Page) {
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
}

async function createEquipment(page: Page, code: string, name: string, type: string, parent?: string) {
  await page.getByRole("button", { name: "Nuevo equipo" }).click();
  const dialog = page.getByRole("dialog", { name: "Nuevo equipo" });
  await dialog.getByLabel(/^Código \*/).fill(code);
  await dialog.getByLabel(/^Nombre/).fill(name);
  await dialog.getByLabel(/^Tipo de equipo/).selectOption({ label: type });
  await dialog.getByLabel(/^Área/).selectOption({ label: "PROD · Producción" });
  await dialog.getByLabel(/^Línea/).selectOption({ label: "L1 · Línea 1" });
  if (parent) await dialog.getByLabel(/^Pertenece al equipo/).selectOption({ label: parent });
  await save(dialog);
  await expect(page.getByText(`Equipo ${code} guardado.`)).toBeVisible();
}

test.describe.configure({ mode: "serial" });
test.beforeEach(() => test.skip(!PASSWORD, "Define E2E_DEMO_PASSWORD y ejecuta los seeds de demostración."));

test("pasos 1, 3 y 4: rol de ingeniería, tipos de equipo y capacidades", async ({ page }) => {
  await login(page, "corporativo.a");
  const site = (await call(page, "GET", "/sites/")).body.results[0];
  const plant = await call(page, "POST", "/plants/", { site: site.id, code: `E${RUN}`, name: PLANT, timezone: "America/Bogota" });
  expect(plant.status).toBe(201);
  state.plant = plant.body.id;
  const area = await call(page, "POST", "/areas/", { plant: state.plant, code: "PROD", name: "Producción" });
  expect(area.status).toBe(201);
  expect((await call(page, "POST", "/lines/", { area: area.body.id, code: "L1", name: "Línea 1" })).status).toBe(201);
  state.otherPlant = (await call(page, "GET", "/plants/?search=Planta%20Sur")).body.results[0].id;

  // Paso 1: el rol se asigna con el flujo existente de Seguridad, limitado a la planta.
  await page.goto("/#/seguridad/asignaciones");
  await page.reload(); // el contexto incluye la planta nueva
  for (const [username, role] of [["ingenieria.a", "Ingeniero de automatización"], ["operario.a", "Operario"]]) {
    await page.getByRole("button", { name: "Asignar rol" }).click();
    const dialog = page.getByRole("dialog", { name: "Asignar rol" });
    await dialog.getByLabel("Buscar usuario").fill(username);
    const option = dialog.getByLabel(/^Usuario/).locator("option", { hasText: username });
    await expect(option).toHaveCount(1);
    await dialog.getByLabel(/^Usuario/).selectOption((await option.getAttribute("value")) as string);
    await dialog.getByLabel(/^Rol/).selectOption({ label: role });
    await dialog.getByLabel(/^Alcance/).selectOption({ label: PLANT });
    await dialog.getByRole("button", { name: "Asignar", exact: true }).click();
    await expect(dialog).toHaveCount(0);
  }

  // Paso 3: los cuatro tipos (los administra quien tiene alcance de empresa).
  await page.getByRole("button", { name: "Recursos industriales" }).click();
  await page.locator("#nav-assets").getByRole("link", { name: "Tipos de equipo" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Tipos de equipo" })).toBeVisible();
  for (const name of ["MEZCLADOR", "TRANSPORTADOR", "TANQUE", "EMPACADORA"]) {
    await page.getByRole("button", { name: "Nuevo tipo" }).click();
    const dialog = page.getByRole("dialog", { name: "Nuevo tipo de equipo" });
    await dialog.getByLabel(/^Código/).fill(`${name}-${RUN}`);
    await dialog.getByLabel(/^Nombre/).fill(`${name[0]}${name.slice(1).toLowerCase()} ${RUN}`);
    await save(dialog);
    await expect(page.getByText(`Tipo ${name}-${RUN} guardado.`)).toBeVisible();
  }

  // Paso 4: volumen, masa por lote y velocidad de rotación, cada una con su dimensión.
  await page.goto(`/#/recursos/tipos?buscar=${MIXER}`);
  await page.getByRole("button", { name: `Ver ${MIXER}` }).click();
  state.mixerType = new URL(page.url().replace("/#/", "/")).searchParams.get("ver") as string;
  await closeRecord(page);
  await page.getByRole("button", { name: `Modificar ${MIXER}` }).click();
  const detail = page.getByRole("dialog", { name: `Modificar ${MIXER}` });
  for (const [code, name, dimension, required] of [
    ["VOLUMEN", "Volumen útil", "volume", true], ["MASA", "Masa por lote", "mass", true], ["VELOCIDAD", "Velocidad de agitación", "rotational_speed", false],
  ] as const) {
    await detail.getByRole("button", { name: "Nueva capacidad" }).click();
    const form = page.getByRole("dialog", { name: "Nueva capacidad" });
    await form.getByLabel(/^Código/).fill(code);
    await form.getByLabel(/^Nombre/).fill(name);
    await form.getByLabel(/^Dimensión/).selectOption(dimension);
    await form.getByLabel(/^Mínimo/).fill("1");
    if (required) await form.getByRole("switch", { name: "Obligatoria" }).check();
    await save(form);
    await expect(detail.getByText(`Capacidad ${code} guardada.`)).toBeVisible();
  }
});

test("pasos 2 y 5 a 16: configurar, validar, publicar y comparar", async ({ page }) => {
  test.setTimeout(240_000); // recorre doce pasos en una sola sesión
  // Paso 2: ingeniería entra con alcance de planta; no administra los tipos de la empresa.
  await login(page, "ingenieria.a");
  await open(page, "tipos");
  await expect(page.getByRole("heading", { level: 1, name: "Tipos de equipo" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Nuevo tipo" })).toHaveCount(0);
  expect((await call(page, "POST", `/assets/equipment-types/${state.mixerType}/capabilities/`, { code: "X", name: "X", data_type: "text" })).status).toBe(403);

  // Paso 5: árbol de equipos dentro de la línea.
  await open(page, "equipos");
  await expect(page.getByTestId("assets-context")).toContainText(PLANT);
  const type = (name: string) => `${name.toUpperCase()}-${RUN} · ${name} ${RUN}`;
  await createEquipment(page, "MZ-1", "Mezclador principal", type("Mezclador"));
  await createEquipment(page, "TQ-1", "Tanque de alimentación", type("Tanque"), "MZ-1 · Mezclador principal");
  await createEquipment(page, "TR-1", "Transportador de salida", type("Transportador"));
  await createEquipment(page, "EM-1", "Empacadora", type("Empacadora"));
  await page.getByRole("button", { name: "Árbol" }).click();
  await expect(page).toHaveURL(/vista=arbol/);
  const root = page.getByRole("treeitem", { name: "MZ-1 Mezclador principal" });
  await root.focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("treeitem", { name: "TQ-1 Tanque de alimentación" })).toBeFocused();
  await expect(page.getByRole("treeitem", { name: "TQ-1 Tanque de alimentación" })).toHaveAttribute("aria-level", "2");
  await page.getByRole("button", { name: "Lista" }).click();

  // Paso 6: un ciclo se rechaza con 409.
  await page.getByRole("button", { name: "Editar MZ-1" }).click();
  let dialog = page.getByRole("dialog", { name: "Editar MZ-1" });
  await dialog.getByLabel(/^Pertenece al equipo/).selectOption({ label: "TQ-1 · Tanque de alimentación" });
  const rejected = page.waitForResponse((r) => r.request().method() === "PATCH");
  await save(dialog);
  expect((await rejected).status()).toBe(409);
  await expect(dialog.getByRole("alert")).toContainText("Conflicto.");
  await closeRecord(page);

  // Paso 7: una unidad de otra dimensión se rechaza; con las correctas se guarda.
  await page.getByRole("button", { name: "Ver MZ-1" }).click();
  dialog = page.getByRole("dialog", { name: "MZ-1 · Mezclador principal" });
  await dialog.getByRole("button", { name: "Capacidades", exact: true }).click();
  await dialog.getByRole("button", { name: "Editar capacidades" }).click();
  const values = dialog.getByRole("form", { name: "Editar capacidades" });
  await values.getByLabel(/^Volumen útil/).fill("1200");
  await values.getByLabel("Unidad de Volumen útil").selectOption({ label: "kilogramo (kg)" });
  await values.getByLabel(/^Masa por lote/).fill("800");
  await values.getByLabel("Unidad de Masa por lote").selectOption({ label: "kilogramo (kg)" });
  await values.getByLabel(/^Velocidad de agitación/).fill("60");
  await values.getByLabel("Unidad de Velocidad de agitación").selectOption({ label: "revolución por minuto (rpm)" });
  await values.getByRole("button", { name: "Guardar capacidades" }).click();
  await expect(values.getByText(/no corresponde a la capacidad «Volumen útil»/i)).toBeVisible();
  await values.getByLabel("Unidad de Volumen útil").selectOption({ label: "litro (L)" });
  await values.getByRole("button", { name: "Guardar capacidades" }).click();
  await expect(dialog.getByText("Capacidades guardadas.")).toBeVisible();
  await expect(dialog.getByText("1200 L")).toBeVisible();
  await expect(dialog.getByText("60 rpm")).toBeVisible();
  await closeRecord(page);

  // Un borrador creado por error se retira con motivo, y no vuelve a activarse.
  await createEquipment(page, "ERR-1", "Creado por error", type("Tanque"));
  await page.getByRole("button", { name: "Ver ERR-1" }).click();
  await confirmReason(page, "Retirar ERR-1", "Retirar: ERR-1", "Retirar");
  await expect(page.getByText("ERR-1: ahora está en estado retirado.")).toBeAttached();
  await expect(page.getByRole("button", { name: "Activar ERR-1" })).toHaveCount(0);
  await closeRecord(page);

  // Paso 8: nodo edge lógico. Una dirección IP se rechaza aunque vaya en un texto.
  await open(page, "nodos");
  await page.getByRole("button", { name: "Nuevo nodo" }).click();
  dialog = page.getByRole("dialog", { name: "Nuevo nodo edge" });
  await dialog.getByLabel(/^Código/).fill("EDGE-1");
  await dialog.getByLabel(/^Nombre/).fill("Nodo de la línea 1");
  await dialog.getByLabel(/^Ubicación/).fill("Tablero 192.0.2.10");
  await save(dialog);
  await expect(dialog.getByRole("alert")).toBeVisible();
  await dialog.getByLabel(/^Ubicación/).fill("Tablero principal");
  await save(dialog);
  await expect(page.getByText("Nodo EDGE-1 guardado.")).toBeVisible();

  // Paso 9: dispositivo previsto; la referencia de perfil solo se ve redactada.
  await open(page, "dispositivos");
  await page.getByRole("button", { name: "Nuevo dispositivo" }).click();
  dialog = page.getByRole("dialog", { name: "Nuevo dispositivo lógico" });
  await dialog.getByLabel(/^Código/).fill("CTRL-1");
  await dialog.getByLabel(/^Nombre/).fill("Control del mezclador");
  await dialog.getByLabel(/^Nodo edge/).selectOption({ label: "EDGE-1 · Nodo de la línea 1" });
  await dialog.getByLabel(/^Driver previsto/).selectOption("opcua");
  await dialog.getByLabel(/^Referencia de perfil/).fill("perfil/demo-mezclador");
  const created = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/device-definitions/"));
  await save(dialog);
  expect(await (await created).text()).not.toContain("demo-mezclador");
  const device = page.getByRole("row", { name: /CTRL-1/ });
  await expect(device).toContainText("••••••");
  await expect(page.getByRole("columnheader", { name: "Estado administrativo" })).toBeVisible();
  await expect(page.getByText("Conectado", { exact: true })).toHaveCount(0);
  await confirmReason(page, "Activar CTRL-1", "Activar: CTRL-1", "Activar");

  // Paso 10: asociar el dispositivo al equipo, desde la ficha.
  await open(page, "equipos");
  await page.getByRole("button", { name: "Ver MZ-1" }).click();
  dialog = page.getByRole("dialog", { name: "MZ-1 · Mezclador principal" });
  await dialog.getByRole("button", { name: "Dispositivos", exact: true }).click();
  await dialog.getByRole("button", { name: "Asociar dispositivo" }).click();
  const association = page.getByRole("dialog", { name: "Asociar dispositivo" });
  await association.getByLabel(/^Dispositivo/).selectOption({ label: "CTRL-1 · Control del mezclador" });
  await save(association);
  await expect(dialog.getByText("Dispositivo CTRL-1 asociado.")).toBeVisible();
  await closeRecord(page);
  await open(page, "asociaciones");
  await expect(page.getByRole("row", { name: /MZ-1.*Principal.*CTRL-1.*EDGE-1/ })).toBeVisible();

  // Pasos 11 y 12: medición, estado y solicitud de comando, sin dirección PLC ni escritura real.
  await open(page, "senales");
  for (const [code, name, purpose, dataType] of [
    ["TEMP", "Temperatura de mezcla", "measurement", "decimal"], ["ESTADO", "Estado del mezclador", "state", "integer"], ["ARRANQUE", "Solicitud de arranque", "command_request", "boolean"],
  ]) {
    await page.getByRole("button", { name: "Nueva señal" }).click();
    dialog = page.getByRole("dialog", { name: "Nueva señal lógica" });
    await dialog.getByLabel(/^Equipo/).selectOption({ label: "MZ-1 · Mezclador principal" });
    await dialog.getByLabel(/^Código/).fill(code);
    await dialog.getByLabel(/^Nombre/).fill(name);
    await dialog.getByLabel(/^Propósito/).selectOption(purpose);
    await dialog.getByLabel(/^Tipo de dato/).selectOption(dataType);
    await dialog.getByLabel(/^Dispositivo previsto/).selectOption({ label: "CTRL-1 · Control del mezclador" });
    if (purpose === "measurement") await dialog.getByLabel(/^Unidad/).selectOption({ label: "grado Celsius (°C)" });
    if (purpose === "command_request") await dialog.getByRole("switch", { name: "Escritura solicitada" }).check();
    await save(dialog);
    await expect(page.getByText(`Señal ${code} guardada.`)).toBeVisible();
  }
  await expect(page.getByRole("row", { name: /ARRANQUE/ })).toContainText("No habilita escritura PLC.");
  const signals = (await call(page, "GET", `/assets/logical-signals/?plant=${state.plant}`)).body.results;
  const start = signals.find((s: { code: string }) => s.code === "ARRANQUE");
  expect(start).toMatchObject({ writable_requested: true, effective_writable: false });
  expect((await call(page, "PATCH", `/assets/logical-signals/${start.id}/`, { effective_writable: true })).status).toBe(400);
  for (const field of ["plc_address", "node_id", "register"]) expect((await call(page, "PATCH", `/assets/logical-signals/${start.id}/`, { [field]: "x" })).status).toBe(400);

  // Paso 13: un equipo incompleto no se activa; se corrige y se valida la planta con error y sin él.
  await open(page, "equipos");
  await page.getByRole("button", { name: "Ver MZ-1" }).click();
  await page.getByRole("button", { name: "Activar MZ-1", exact: true }).click();
  const activation = page.getByRole("dialog", { name: "Activar: MZ-1" });
  await activation.getByRole("button", { name: "Activar", exact: true }).click();
  await expect(activation.getByRole("alert")).toContainText("La señal de estado «ESTADO» no tiene mapeos activos.");
  await open(page, "senales");
  await page.getByRole("button", { name: "Ver ESTADO" }).click();
  dialog = page.getByRole("dialog", { name: "ESTADO · Estado del mezclador" });
  for (const [raw, label] of [["0", "Detenido"], ["1", "En marcha"]]) {
    await dialog.getByRole("button", { name: "Nuevo mapeo" }).click();
    const mapping = page.getByRole("dialog", { name: "Nuevo mapeo" });
    await mapping.getByLabel(/^Valor/).fill(raw);
    await expect(mapping.getByLabel(/^Estado del equipo/).locator("option").nth(2)).toBeAttached();
    await mapping.getByLabel(/^Estado del equipo/).selectOption({ index: Number(raw) + 1 });
    await mapping.getByLabel(/^Etiqueta/).fill(label);
    await save(mapping);
    await expect(dialog.getByText(`Mapeo ${raw} guardado.`)).toBeVisible();
  }
  await closeRecord(page);
  await open(page, "equipos");
  for (const code of ["MZ-1", "TQ-1", "EM-1"]) await activateEquipment(page, code);
  await open(page, "configuracion");
  const publish = page.getByRole("button", { name: "Publicar versión 1" });
  await expect(publish).toBeDisabled();
  await page.getByRole("button", { name: "Validar", exact: true }).click();
  const errors = page.getByRole("region", { name: "Errores" });
  await expect(errors).toContainText("El dispositivo «CTRL-1» no tiene un nodo edge instalado.");
  await expect(errors.getByRole("link", { name: "Abrir CTRL-1" })).toBeVisible();
  await expect(publish).toBeDisabled();
  expect((await call(page, "POST", `/assets/plants/${state.plant}/configuration/publish/`, { change_summary: "Intento con errores" })).status).toBe(409);
  await open(page, "nodos");
  await confirmReason(page, "Marcar instalado EDGE-1", "Marcar instalado: EDGE-1", "Marcar instalado");
  await open(page, "configuracion");
  await page.getByRole("button", { name: "Validar", exact: true }).click();
  await expect(page.getByText(/La configuración no tiene errores/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Advertencias" })).toContainText("No habilita escritura PLC.");

  // Paso 14: publicar la versión 1 con resumen y consultar el snapshot.
  await publish.click();
  dialog = page.getByRole("dialog", { name: "Publicar versión 1" });
  await dialog.getByLabel(/^Resumen de cambios/).fill("Primera configuración de la línea 1");
  await dialog.getByRole("button", { name: "Publicar", exact: true }).click();
  await expect(page.getByText(/Versión 1 publicada\. No se envió nada a los equipos\./)).toBeVisible();
  await page.getByRole("button", { name: "Ver versión 1" }).click();
  dialog = page.getByRole("dialog", { name: "Versión 1" });
  await expect(dialog.getByTestId("snapshot")).toContainText("Mezclador principal");
  const firstId = new URL(page.url().replace("/#/", "/")).searchParams.get("version") as string;
  await closeRecord(page);
  const first = (await call(page, "GET", `/assets/configuration-versions/${firstId}/`)).body;
  expect(first.sha256).toMatch(/^[0-9a-f]{64}$/);
  expect(JSON.stringify(first.snapshot)).not.toContain("demo-mezclador");

  // Paso 15: editar el borrador no cambia la versión 1.
  await open(page, "equipos");
  await page.getByRole("button", { name: "Editar MZ-1" }).click();
  dialog = page.getByRole("dialog", { name: "Editar MZ-1" });
  await dialog.getByLabel(/^Nombre/).fill("Mezclador renovado");
  await save(dialog);
  await expect(page.getByText("Equipo MZ-1 guardado.")).toBeVisible();
  await page.getByRole("button", { name: "Ver EM-1" }).click();
  await confirmReason(page, "Retirar EM-1", "Retirar: EM-1", "Retirar");
  await closeRecord(page);
  await activateEquipment(page, "TR-1");
  const unchanged = (await call(page, "GET", `/assets/configuration-versions/${firstId}/`)).body;
  expect(unchanged.snapshot).toEqual(first.snapshot);
  expect(unchanged.sha256).toBe(first.sha256);

  // Paso 16: publicar la versión 2 y comparar altas, cambios y bajas.
  await open(page, "configuracion");
  await expect(page.getByText("Con cambios sin publicar")).toBeVisible();
  await page.getByRole("button", { name: "Validar", exact: true }).click();
  await page.getByRole("button", { name: "Publicar versión 2" }).click();
  dialog = page.getByRole("dialog", { name: "Publicar versión 2" });
  await dialog.getByLabel(/^Resumen de cambios/).fill("Renueva el mezclador y retira la empacadora");
  await dialog.getByRole("button", { name: "Publicar", exact: true }).click();
  await expect(page.getByText(/Versión 2 publicada/)).toBeVisible();
  await page.getByRole("button", { name: "Comparar versión 2" }).click();
  await page.getByRole("button", { name: "Comparar la versión 2 con la 1" }).click();
  const difference = page.getByRole("dialog", { name: "Versión 1 → 2" }).getByTestId("difference");
  await expect(difference.getByRole("listitem").filter({ hasText: /^Alta TR-1/ })).toBeVisible();
  await expect(difference.getByRole("listitem").filter({ hasText: /^Cambio MZ-1/ })).toContainText("Mezclador principal → Mezclador renovado");
  await expect(difference.getByRole("listitem").filter({ hasText: /^Baja EM-1/ })).toBeVisible();
  expect((await call(page, "POST", `/assets/plants/${state.plant}/configuration/publish/`, { change_summary: "Sin cambios nuevos" })).status).toBe(409);
});

test("paso 17: el operario consulta y no modifica", async ({ page }) => {
  await login(page, "operario.a");
  await open(page, "equipos");
  await expect(page.getByRole("row", { name: /^MZ-1/ })).toContainText("Mezclador renovado");
  await expect(page.getByRole("button", { name: "Nuevo equipo" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Editar / })).toHaveCount(0);
  await page.getByRole("button", { name: "Ver MZ-1" }).click();
  const dialog = page.getByRole("dialog", { name: /^MZ-1/ });
  await expect(dialog.getByRole("button", { name: /Editar|Retirar|Fuera de servicio/ })).toHaveCount(0);
  await expect(dialog.getByRole("button", { name: "Historial" })).toHaveCount(0);
  const id = new URL(page.url().replace("/#/", "/")).searchParams.get("ver") as string;
  await closeRecord(page);
  await open(page, "configuracion");
  await expect(page.getByRole("heading", { level: 2, name: "Borrador" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^(Validar|Publicar)/ })).toHaveCount(0);
  await open(page, "diagnostico");
  await expect(page.getByText("Sin permiso")).toBeVisible();
  // El servidor rechaza aunque la interfaz se salte.
  expect((await call(page, "PATCH", `/assets/equipment/${id}/`, { name: "Otro" })).status).toBe(403);
  expect((await call(page, "POST", `/assets/plants/${state.plant}/configuration/validate/`, {})).status).toBe(403);
});

test("pasos 18 a 20: otra planta, auditoría y ausencia de conexión", async ({ page }) => {
  await login(page, "ingenieria.a");

  // Paso 18: una planta fuera del alcance no existe para este usuario.
  for (const path of ["configuration/draft/", "configuration/versions/", "diagnostics/"]) {
    expect((await call(page, "GET", `/assets/plants/${state.otherPlant}/${path}`)).status).toBe(404);
  }
  expect((await call(page, "GET", `/assets/equipment/tree/?plant=${state.otherPlant}`)).status).toBe(404);
  await page.goto(`/#/recursos/equipos?planta=${state.otherPlant}`);
  await expect(page.getByTestId("assets-context")).not.toContainText("Planta Sur");

  // Paso 20: diagnóstico estático, sin consultas repetidas ni datos en vivo.
  await open(page, "diagnostico");
  await expect(page.getByText(/No contiene datos en vivo ni comprueba conexiones/)).toBeVisible();
  await expect(page.getByText("El borrador coincide con la versión 2.")).toBeVisible();
  const requests: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/")) requests.push(request.url());
  });
  await page.waitForTimeout(3_000);
  await open(page, "configuracion");
  await expect(page.getByText("Sin cambios por publicar")).toBeVisible();
  await expect(page.getByRole("button", { name: "Ver versión 1" })).toBeVisible(); // termina la carga inicial
  await page.waitForTimeout(1_000);
  expect(requests.filter((url) => url.includes("/diagnostics/"))).toHaveLength(0);
  requests.length = 0;
  await page.waitForTimeout(3_000);
  expect(requests).toEqual([]);
  const diagnostics = (await call(page, "GET", `/assets/plants/${state.plant}/diagnostics/`)).body;
  expect(diagnostics).toMatchObject({ kind: "static", live_data: false });
  const last = (await call(page, "GET", `/assets/plants/${state.plant}/configuration/versions/`)).body.results[0];
  const snapshot = JSON.stringify((await call(page, "GET", `/assets/configuration-versions/${last.id}/`)).body.snapshot);
  expect(snapshot).not.toMatch(/"(host|ip|port|url|endpoint|node_id|register|address|username|password|token|certificate)"/i);

  // Paso 19: la auditoría conserva actor, planta, cambios y código de seguimiento.
  await open(page, "equipos");
  await page.getByRole("button", { name: "Ver MZ-1" }).click();
  const dialog = page.getByRole("dialog", { name: /^MZ-1/ });
  await dialog.getByRole("button", { name: "Historial" }).click();
  const change = dialog.getByRole("listitem").filter({ hasText: "Equipo modificado" }).first();
  await expect(change).toContainText("ingenieria.a");
  await expect(change).toContainText("Mezclador principal → Mezclador renovado");
});

test("paso 19: auditoría central de la publicación y de los rechazos", async ({ page }) => {
  await login(page, "corporativo.a");
  const events = (await call(page, "GET", "/audit/events/?action=assets.configuration_published&page_size=5")).body.results;
  expect(events[0]).toMatchObject({ username: "ingenieria.a", outcome: "success" });
  expect(events[0].correlation_id).toBeTruthy();
  expect(JSON.stringify(events[0])).toContain(state.plant);
  await page.goto("/#/seguridad/auditoria?accion=assets.denied");
  await expect(page.getByRole("row", { name: /Operación de recursos rechazada/ }).first()).toBeVisible();
});

test("tipos de equipo: modificar, eliminar sin uso, 409 con referencias y reactivar", async ({ page }) => {
  await login(page, "corporativo.a");
  const code = `TEMPORAL-${RUN}`;
  await page.goto(`/#/recursos/tipos?buscar=${RUN}`);
  await page.getByRole("button", { name: "Nuevo tipo" }).click();
  let dialog = page.getByRole("dialog", { name: "Nuevo tipo de equipo" });
  await dialog.getByLabel(/^Código/).fill(code);
  await dialog.getByLabel(/^Nombre/).fill("Temporal");
  await save(dialog);
  await expect(page.getByText(`Tipo ${code} guardado.`)).toBeVisible();

  await page.getByRole("button", { name: `Modificar ${code}` }).click();
  dialog = page.getByRole("dialog", { name: `Modificar ${code}` });
  await expect(dialog.getByLabel(/^Código/)).toBeDisabled();
  await dialog.getByLabel(/^Nombre/).fill(`Temporal modificado ${RUN}`);
  await save(dialog);
  await expect(page.getByRole("cell", { name: `Temporal modificado ${RUN}` })).toBeVisible();

  // Nunca se usó: se elimina con sus capacidades, y la auditoría registra cada registro.
  const found = (await call(page, "GET", `/assets/equipment-types/?search=${code}`)).body.results[0];
  const capability = `CAP-${RUN}`;
  expect((await call(page, "POST", `/assets/equipment-types/${found.id}/capabilities/`, { code: capability, name: "Sin uso", data_type: "decimal" })).status).toBe(201);
  await page.getByRole("button", { name: `Eliminar ${code}` }).click();
  await page.getByRole("dialog", { name: `Eliminar ${code}` }).getByRole("button", { name: "Eliminar", exact: true }).click();
  await expect(page.getByText(`Tipo ${code} eliminado.`)).toBeVisible();
  await expect(page.getByRole("button", { name: `Ver ${code}` })).toHaveCount(0);
  const events = await call(page, "GET", "/audit/events/?action=assets.equipment_type_deleted");
  expect(events.status).toBe(200);
  expect(JSON.stringify(events.body.results)).toContain(code);
  const removed = await call(page, "GET", "/audit/events/?action=assets.type_capability_deleted");
  expect(JSON.stringify(removed.body.results)).toContain(capability);
  expect((await call(page, "GET", `/assets/equipment-types/${found.id}/`)).status).toBe(404);

  // Con equipos, valores y versiones publicadas: 409, y se ofrece desactivar.
  await page.getByRole("button", { name: `Eliminar ${MIXER}` }).click();
  await page.getByRole("dialog", { name: `Eliminar ${MIXER}` }).getByRole("button", { name: "Eliminar", exact: true }).click();
  const blocked = page.getByRole("dialog", { name: `${MIXER} no se puede eliminar` });
  await expect(blocked.getByText(/equipo.*valor(es)? de capacidad.*versiones publicadas/)).toBeVisible();
  // El motivo se lee completo: el texto no se sale del diálogo.
  expect(await blocked.evaluate((el) => [...el.querySelectorAll("*")].every((n) => n.scrollWidth <= n.clientWidth + 1 || n.clientWidth === 0))).toBe(true);
  await blocked.getByRole("button", { name: "Desactivar" }).click();
  dialog = page.getByRole("dialog", { name: `Desactivar ${MIXER}` });
  await dialog.getByLabel(/Motivo/).fill(REASON);
  await dialog.getByRole("button", { name: "Desactivar", exact: true }).click();
  await expect(dialog.getByText(/equipos activos/)).toBeVisible();
  await dialog.getByRole("button", { name: "Cancelar" }).click();
  expect((await call(page, "GET", `/assets/equipment-types/${state.mixerType}/`)).body.is_active).toBe(true);

  // Un tipo sin equipos activos se desactiva y se reactiva.
  const packer = `EMPACADORA-${RUN}`;
  await confirmReason(page, `Desactivar ${packer}`, `Desactivar ${packer}`, "Desactivar");
  await expect(page.getByText(`${packer} desactivado.`)).toBeVisible();
  await confirmReason(page, `Reactivar ${packer}`, `Reactivar ${packer}`, "Reactivar");
  await expect(page.getByText(`${packer} reactivado.`)).toBeVisible();
});

test("tipos de equipo: la planta solo consulta", async ({ page }) => {
  await login(page, "ingenieria.a");
  await page.goto(`/#/recursos/tipos?buscar=${MIXER}`);
  await expect(page.getByRole("button", { name: `Ver ${MIXER}` })).toBeVisible();
  await expect(page.getByRole("note")).toContainText("es corporativa");
  await expect(page.getByRole("button", { name: /^(Nuevo tipo|Modificar|Desactivar|Reactivar|Eliminar)/ })).toHaveCount(0);
  expect((await call(page, "DELETE", `/assets/equipment-types/${state.mixerType}/`)).status).toBe(403);
});
