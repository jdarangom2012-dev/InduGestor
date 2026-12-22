import { expect, test, type Page } from "@playwright/test";

/**
 * Sprint 02 en navegador real con los tres perfiles del seed de demostración
 * (`seed_organization_demo` con DEMO_USER_PASSWORD = E2E_DEMO_PASSWORD; nunca en Git):
 * - corporativo.a: administrador corporativo de Demo Andina (invita, bloquea, audita y exporta).
 * - planta.a: administrador de Planta Norte (no puede escalar a toda la empresa ni exportar).
 * - consulta: supervisor sin permisos de seguridad (no ve el menú y recibe «Sin permiso»).
 */
const PASSWORD = process.env.E2E_DEMO_PASSWORD ?? "";
const RUN = Date.now().toString(36).slice(-5);
const INVITED = `e2e.inv.${RUN}`;

async function login(page: Page, username: string) {
  await page.goto("/#/login");
  await page.getByLabel("Usuario o correo").fill(username);
  await page.getByLabel("Contraseña", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Ingresar" }).click();
  await expect(page.getByRole("heading", { name: "Resumen de planta" })).toBeVisible();
}

test.describe.configure({ mode: "serial" });
test.beforeEach(() => test.skip(!PASSWORD, "Define E2E_DEMO_PASSWORD y ejecuta el seed de demostración."));

test("administrador corporativo: invita, bloquea y consulta la auditoría", async ({ page }) => {
  await login(page, "corporativo.a");
  await page.getByRole("button", { name: /Seguridad/ }).click();
  await page.getByRole("link", { name: "Usuarios", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Usuarios" })).toBeVisible();

  await page.getByRole("button", { name: "Invitar usuario" }).click();
  const dialog = page.getByRole("dialog", { name: "Invitar usuario" });
  await dialog.getByRole("button", { name: "Enviar invitación" }).click();
  await expect(dialog.getByText("Indica el usuario.")).toBeVisible();
  await dialog.getByLabel(/^Usuario/).fill(INVITED);
  await dialog.getByLabel(/^Correo/).fill(`${INVITED}@indugestor.test`);
  await dialog.getByLabel(/^Nombres/).fill("Persona");
  await dialog.getByLabel(/^Apellidos/).fill("Invitada");
  await dialog.getByLabel(/^Rol/).selectOption({ label: "Operario" });
  await dialog.getByLabel(/^Alcance/).selectOption({ label: "Planta Norte" });
  await dialog.getByRole("button", { name: "Enviar invitación" }).click();
  await expect(page.getByText(`Se invitó a ${INVITED}`)).toBeVisible();

  // La búsqueda vive en la URL; el usuario aparece como invitado.
  await page.getByRole("search", { name: "Filtrar usuarios" }).getByRole("searchbox").fill(INVITED);
  await expect(page).toHaveURL(new RegExp(`buscar=${INVITED.replace(/\./g, "\\.")}`));
  const row = page.getByRole("row", { name: new RegExp(INVITED) });
  await expect(row.getByText("Invitado")).toBeVisible();

  await row.getByRole("button", { name: `Bloquear ${INVITED}` }).click();
  const confirm = page.getByRole("dialog", { name: `Bloquear a ${INVITED}` });
  await confirm.getByLabel(/Motivo/).fill("Prueba E2E de bloqueo");
  await confirm.getByRole("button", { name: "Bloquear" }).click();
  await expect(page.getByText(`${INVITED} quedó bloqueado`)).toBeVisible();
  await expect(row.getByText("Bloqueado")).toBeVisible();

  await page.getByRole("navigation", { name: "Secciones de seguridad" }).getByRole("link", { name: "Auditoría" }).click();
  await page.goto("/#/seguridad/auditoria?accion=security.user_blocked");
  await expect(page.getByRole("row", { name: /Usuario bloqueado/ }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: /Exportar CSV/ })).toBeVisible();
  await page.getByRole("button", { name: /Exportar CSV/ }).click();
  await expect(page.getByText(/indica la fecha inicial/)).toBeVisible();
});

test("administrador corporativo: cambia el rol de un usuario en un paso", async ({ page }) => {
  await login(page, "corporativo.a");
  await page.goto(`/#/seguridad/asignaciones?buscar=${INVITED}`);
  await page.getByRole("button", { name: `Cambiar rol Operario de ${INVITED}` }).click();
  const dialog = page.getByRole("dialog", { name: `Cambiar el rol de ${INVITED}` });
  await dialog.getByLabel(/^Rol nuevo/).selectOption({ label: "Supervisor" });
  await dialog.getByLabel(/^Motivo/).fill("Prueba E2E de cambio de rol");
  await dialog.getByRole("button", { name: "Cambiar rol", exact: true }).click();
  await expect(page.getByText(`${INVITED} ahora tiene el rol Supervisor`)).toBeVisible();
  // El rol anterior queda como historial y el nuevo conserva el alcance.
  await expect(page.getByRole("row", { name: new RegExp(`${INVITED}.*Operario.*Planta Norte.*Retirada`) })).toBeVisible();
  await expect(page.getByRole("button", { name: `Retirar Supervisor de ${INVITED}` })).toBeVisible();
  // Nadie cambia su propio rol.
  await page.goto("/#/seguridad/asignaciones?buscar=corporativo.a");
  await expect(page.getByRole("button", { name: "Retirar Administrador corporativo de corporativo.a" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Cambiar rol .* de corporativo\.a$/ })).toHaveCount(0);
});

test("administrador de planta: no puede asignar a toda la empresa ni exportar", async ({ page }) => {
  await login(page, "planta.a");
  await page.goto("/#/seguridad/asignaciones");
  await expect(page.getByRole("heading", { level: 1, name: "Asignaciones" })).toBeVisible();
  // Ve y retira asignaciones de su planta, pero cambiar el rol es solo corporativo.
  await expect(page.getByRole("button", { name: `Retirar Supervisor de ${INVITED}` })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Cambiar rol/ })).toHaveCount(0);
  await page.getByRole("button", { name: "Asignar rol" }).click();
  const dialog = page.getByRole("dialog", { name: "Asignar rol" });
  await dialog.getByLabel("Buscar usuario").fill(INVITED);
  const userSelect = dialog.getByLabel(/^Usuario/);
  await expect(userSelect.locator("option", { hasText: INVITED })).toHaveCount(1);
  await expect(userSelect.locator("option", { hasText: "planta.a" })).toHaveCount(0);
  await userSelect.selectOption({ label: `${INVITED} · Persona Invitada` });
  await dialog.getByLabel(/^Rol/).selectOption({ label: "Supervisor" });
  await dialog.getByLabel(/^Alcance/).selectOption({ label: "Demo Andina (toda la empresa)" });
  await dialog.getByRole("button", { name: "Asignar" }).click();
  await expect(dialog.getByRole("alert")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.goto("/#/seguridad/auditoria");
  await expect(page.getByRole("heading", { level: 1, name: "Auditoría" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Exportar CSV/ })).toHaveCount(0);
});

test("usuario sin privilegios: no ve Seguridad y recibe «Sin permiso»", async ({ page }) => {
  await login(page, "consulta");
  await expect(page.getByRole("button", { name: /Seguridad/ })).toHaveCount(0);
  await page.goto("/#/seguridad/usuarios");
  await expect(page.getByText("Sin permiso")).toBeVisible();
  await page.goto("/#/perfil");
  await expect(page.getByRole("heading", { level: 1, name: "Mi perfil" })).toBeVisible();
  await expect(page.getByRole("row", { name: /Esta sesión/ })).toBeVisible();
});
