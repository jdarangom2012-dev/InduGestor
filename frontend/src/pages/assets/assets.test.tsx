import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { Device, Draft, Equipment, EquipmentNode, EquipmentType, Page, Signal, ValidationReport } from "../../api/assets";
import type { Capabilities } from "../../auth/AuthProvider";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));

const auth = vi.hoisted(() => ({ caps: {} as Capabilities }));
vi.mock("../../auth/AuthProvider", () => ({
  useAuth: () => ({
    user: { id: "me", username: "ing", display_name: "Ing", initials: "IN", roles: [], capabilities: auth.caps },
    logout: vi.fn(),
    setUser: vi.fn(),
  }),
}));

const company = { id: "c1", code: "A", name: "Empresa A" };
const plant = { id: "p1", code: "P1", name: "Planta Norte", company: "c1", site_name: "Sede" };
const south = { ...plant, id: "p2", code: "P2", name: "Planta Sur" };
const org = vi.hoisted(() => ({ active: "p1", plants: 1, select: vi.fn() }));
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => {
    const plants = [plant, south].slice(0, org.plants);
    return { status: "ready", company, plant: plants.find((p) => p.id === org.active), companies: [company], plants, version: 1, can: () => false, select: org.select, saving: false };
  },
}));

import { Sidebar } from "../../components/Sidebar";
import { NO_CAPS } from "../security/common";
import { Configuration } from "./Configuration";
import { LifecycleActions } from "./common";
import { Devices } from "./Devices";
import { EquipmentPage } from "./Equipment";
import { EquipmentTypes } from "./EquipmentTypes";
import { Signals } from "./Signals";

const VIEW: Capabilities = { ...NO_CAPS, view_resources: true };
const ENGINEER: Capabilities = {
  ...VIEW, manage_equipment: true, manage_devices: true, manage_signals: true, validate_configuration: true, publish_configuration: true,
  view_configuration_history: true, view_diagnostics: true,
};
const page = <T,>(results: T[]): Page<T> => ({ count: results.length, page: 1, page_size: 25, total_pages: 1, results });
const ref = (id: string, name = id) => ({ id, code: id.toUpperCase(), name, is_active: true });
const common = { description: "", created_at: "2027-01-01T00:00:00Z", updated_at: "2027-01-01T00:00:00Z", created_by: "ing", updated_by: "ing" };

const equipment = (code: string, extra: Partial<Equipment> = {}): Equipment => ({
  ...common, id: `e-${code}`, code, name: `Equipo ${code}`, plant: "p1", plant_detail: ref("p1", "Planta Norte"), area: "a1", area_detail: ref("a1", "Mezclas"),
  line: null, line_detail: null, parent: null, parent_detail: null, equipment_type: "t1", equipment_type_detail: ref("t1", "Mezclador"), criticality: "high",
  lifecycle_status: "active", replaced_by: null, replaced_by_detail: null, manufacturer: "", model: "", serial_number: "", asset_tag: "", installation_date: null,
  capabilities: { change: true, view_history: true, manage_devices: true, manage_signals: true }, ...extra,
});
const device: Device = {
  ...common, id: "d1", code: "CTRL-1", name: "Control", plant: "p1", plant_detail: ref("p1"), edge_node: null, edge_node_detail: null, planned_driver: "opcua",
  connection_profile: { configured: true, reference: "••••••", revision: 2 }, enabled_requested: false, lifecycle_status: "active", capabilities: { change: true, view_history: false },
};
const equipmentType = (change: boolean, extra: Partial<EquipmentType> = {}): EquipmentType => ({
  ...common, id: "t1", code: "MEZ", name: "Mezclador", company: "c1", company_detail: ref("c1", "Empresa A"), is_active: true, capabilities: { change, view_history: false }, ...extra,
});
const signal: Signal = {
  ...common, id: "s1", code: "ARRANQUE", name: "Arranque", plant: "p1", equipment: "e-MZ", equipment_detail: { id: "e-MZ", code: "MZ", name: "MZ", lifecycle_status: "active" },
  purpose: "command_request", data_type: "boolean", uom: null, uom_detail: null, dimensionless_reason: "", device_definition: null, device_detail: null,
  writable_requested: true, effective_writable: false, is_required_for_operation: false, is_active: true, capabilities: { change: true, view_history: false },
};
const node = (code: string, children: EquipmentNode[] = []): EquipmentNode => ({
  id: `e-${code}`, code, name: `Equipo ${code}`, lifecycle_status: "active", area: ref("a1", "Mezclas"), line: null, criticality: "high", equipment_type: "MEZCLADOR", parent_id: null, children,
});
const noChanges = { added: [], removed: [], changed: [] };
const draft: Draft = {
  plant: { id: "p1", code: "P1", name: "Planta Norte", is_active: true }, draft_revision: 4, dirty: true, has_changes: true, updated_at: null, updated_by: "",
  last_published_version: null, next_version: 1,
  changes: { totals: { added: 1, removed: 0, changed: 0 }, sections: { equipment_types: noChanges, equipment: { ...noChanges, added: [{ id: "e-MZ", code: "MZ", name: "Equipo MZ" }] }, edge_nodes: noChanges, devices: noChanges, associations: noChanges, signals: noChanges, states: noChanges } },
  capabilities: { validate: true, publish: true, view_history: false, view_diagnostics: true },
};
const summary = { equipment: 1, draft_equipment: 0, edge_nodes: 0, devices: 0, associations: 0, signals: 0, errors: 0, warnings: 0 };
const valid: ValidationReport = { valid: true, errors: [], warnings: [], summary, draft_revision: 4, compared_to_version: null };

function respond(path: string): Promise<unknown> {
  if (path.startsWith("/assets/equipment/tree/")) return Promise.resolve({ plant: "p1", count: 3, results: [node("MZ", [node("MOTOR")]), node("TQ")] });
  if (path.startsWith("/assets/equipment/?")) return Promise.resolve(page([equipment("MZ")]));
  if (path.startsWith("/assets/device-definitions/?")) return Promise.resolve(page([device]));
  if (path.startsWith("/assets/device-definitions/d1/")) return Promise.resolve(device);
  if (path.startsWith("/assets/logical-signals/?")) return Promise.resolve(page([signal]));
  if (path.endsWith("/draft/")) return Promise.resolve(draft);
  if (path.endsWith("/validate/")) return Promise.resolve(valid);
  return Promise.resolve(page([]));
}
const calls = (method: string) => api.fn.mock.calls.filter(([, options]) => (options as { method?: string } | undefined)?.method === method);
const params = (query = "") => new URLSearchParams(query);

beforeEach(() => {
  api.fn.mockReset();
  api.fn.mockImplementation((path: string) => respond(path));
  auth.caps = { ...ENGINEER };
  Object.assign(org, { active: "p1", plants: 1 });
  org.select.mockReset();
  window.location.hash = "";
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(cleanup);

describe("Recursos industriales", () => {
  it("el menú muestra las secciones según las capacidades", () => {
    auth.caps = { ...NO_CAPS };
    const { unmount } = render(<Sidebar open close={() => {}} route="/recursos/equipos" />);
    expect(screen.queryByRole("button", { name: "Recursos industriales" })).toBeNull();
    unmount();
    auth.caps = { ...VIEW };
    render(<Sidebar open close={() => {}} route="/recursos/equipos" />);
    const list = document.getElementById("nav-assets") as HTMLElement;
    expect(within(list).getByRole("link", { name: "Equipos" }).getAttribute("aria-current")).toBe("page");
    expect(within(list).queryByRole("link", { name: "Diagnóstico" })).toBeNull();
  });

  it("sin view_resources no consulta la API y muestra Sin permiso", () => {
    auth.caps = { ...NO_CAPS };
    render(<EquipmentPage params={params()} />);
    expect(screen.getByText("Sin permiso")).toBeTruthy();
    expect(api.fn).not.toHaveBeenCalled();
  });

  it("envía al servidor los filtros de la URL y muestra empresa y planta", async () => {
    render(<EquipmentPage params={params("buscar=MZ&estado=active&orden=-name&pagina=2")} />);
    expect(await screen.findByText("Equipo MZ")).toBeTruthy();
    expect(screen.getByTestId("assets-context").textContent).toBe("Empresa A · Planta Norte");
    const list = api.fn.mock.calls.map(([path]) => path as string).find((path) => path.startsWith("/assets/equipment/?")) as string;
    const query = new URLSearchParams(list.split("?")[1]);
    expect(Object.fromEntries(query)).toMatchObject({ plant: "p1", search: "MZ", lifecycle_status: "active", ordering: "-name", page: "2" });
  });

  it("sin permiso de gestión no ofrece crear, editar ni cambiar estados", async () => {
    auth.caps = { ...VIEW };
    api.fn.mockImplementation((path: string) => path.startsWith("/assets/equipment/?")
      ? Promise.resolve(page([equipment("MZ", { capabilities: { change: false, view_history: false, manage_devices: false, manage_signals: false } })])) : respond(path));
    render(<EquipmentPage params={params()} />);
    expect(await screen.findByRole("button", { name: "Ver MZ" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Nuevo|Editar/ })).toBeNull();
  });

  it("el árbol se recorre con el teclado y tiene una sola parada de tabulación", async () => {
    render(<EquipmentPage params={params("vista=arbol")} />);
    const root = await screen.findByRole("treeitem", { name: "MZ Equipo MZ" });
    expect(screen.getAllByRole("treeitem").filter((item) => item.tabIndex === 0)).toHaveLength(1);
    root.focus();
    fireEvent.keyDown(root, { key: "ArrowDown" });
    const child = screen.getByRole("treeitem", { name: "MOTOR Equipo MOTOR" });
    expect(document.activeElement).toBe(child);
    expect(child.getAttribute("aria-level")).toBe("2");
    fireEvent.keyDown(child, { key: "ArrowLeft" });
    expect(document.activeElement).toBe(root);
    fireEvent.keyDown(root, { key: "ArrowLeft" });
    expect(root.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("treeitem", { name: "MOTOR Equipo MOTOR" })).toBeNull();
    fireEvent.keyDown(root, { key: "End" });
    expect(document.activeElement).toBe(screen.getByRole("treeitem", { name: "TQ Equipo TQ" }));
    fireEvent.keyDown(document.activeElement as HTMLElement, { key: "Enter" });
    expect(window.location.hash).toContain("ver=e-TQ");
  });

  it("muestra el conflicto del servidor y conserva lo escrito", async () => {
    api.fn.mockImplementation((path: string, options?: { method?: string }) => options?.method === "PATCH"
      ? Promise.reject(new ApiError(409, "Un equipo no puede contenerse a sí mismo.", "cycle")) : respond(path));
    render(<EquipmentPage params={params()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Editar MZ" }));
    fireEvent.change(screen.getByLabelText(/^Nombre/), { target: { value: "Mezclador 100" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Conflicto. Un equipo no puede contenerse a sí mismo.");
    expect((screen.getByLabelText(/^Nombre/) as HTMLInputElement).value).toBe("Mezclador 100");
  });

  it("el perfil aparece redactado y editar sin tocarlo no lo envía", async () => {
    render(<Devices params={params()} />);
    expect(await screen.findByText("••••••")).toBeTruthy();
    expect(screen.queryByText("Conectado")).toBeNull();
    expect(screen.getByRole("columnheader", { name: "Estado administrativo" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Editar CTRL-1" }));
    expect((screen.getByLabelText(/^Referencia de perfil/) as HTMLInputElement).value).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(calls("PATCH")).toHaveLength(1));
    expect(calls("PATCH")[0][1].body).not.toHaveProperty("connection_profile_ref");
  });

  it("un equipo en borrador se activa o se retira; uno retirado no cambia", () => {
    const item = { id: "e9", code: "EQ-9", lifecycle_status: "draft" as const };
    const { rerender } = render(<LifecycleActions kind="equipment" endpoint="/assets/equipment/" item={item} onDone={vi.fn()} />);
    expect(screen.getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual(["Activar EQ-9", "Retirar EQ-9"]);
    fireEvent.click(screen.getByRole("button", { name: "Retirar EQ-9" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Retirar" }));
    expect(calls("POST")).toHaveLength(0);
    rerender(<LifecycleActions kind="equipment" endpoint="/assets/equipment/" item={{ ...item, lifecycle_status: "retired" }} onDone={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /EQ-9/ })).toBeNull();
  });

  it("retirar exige un motivo de 10 caracteres", async () => {
    render(<Devices params={params()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Retirar CTRL-1" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "corto" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Retirar" }));
    expect(calls("POST")).toHaveLength(0);
    fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "Se reemplaza el tablero" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Retirar" }));
    await waitFor(() => expect(calls("POST")).toHaveLength(1));
    expect(calls("POST")[0]).toEqual(["/assets/device-definitions/d1/transition/", { method: "POST", body: { target_status: "retired", reason: "Se reemplaza el tablero" } }]);
  });

  it("la escritura solicitada siempre avisa que no habilita escritura PLC", async () => {
    render(<Signals params={params()} />);
    expect(await screen.findByText("Solicitada")).toBeTruthy();
    expect(screen.getByText("No habilita escritura PLC.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Nueva señal" }));
    expect(within(screen.getByRole("dialog")).getByText(/^No habilita escritura PLC\./)).toBeTruthy();
  });

  it("publicar exige validar antes y confirma con la versión y el resumen", async () => {
    render(<Configuration params={params()} />);
    const publish = (await screen.findByRole("button", { name: "Publicar versión 1" })) as HTMLButtonElement;
    expect(publish.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Validar" }));
    expect(await screen.findByText("La configuración no tiene errores.")).toBeTruthy();
    expect(publish.disabled).toBe(false);
    fireEvent.click(publish);
    const dialog = screen.getByRole("dialog", { name: "Publicar versión 1" });
    expect(dialog.textContent).toContain("1 altas, 0 cambios y 0 bajas");
    const confirm = within(dialog).getByRole("button", { name: "Publicar" }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "Primera versión" } });
    expect(confirm.disabled).toBe(false);
  });

  it("una validación con errores bloquea la publicación y enlaza el registro", async () => {
    const issue = { code: "capability_missing", entity_type: "equipment", entity_id: "e-MZ", entity_code: "MZ", field: "VOLUMEN", message: "Falta el volumen." };
    api.fn.mockImplementation((path: string) => path.endsWith("/validate/")
      ? Promise.resolve({ ...valid, valid: false, errors: [issue], summary: { ...summary, errors: 1 } }) : respond(path));
    render(<Configuration params={params()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Validar" }));
    expect(await screen.findByText("Falta el volumen.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Publicar versión 1" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByRole("link", { name: "Abrir MZ" }).getAttribute("href")).toBe("#/recursos/equipos?planta=p1&ver=e-MZ");
  });

  it("la planta elegida en la pantalla pasa a ser la activa y el menú manda sobre la URL", async () => {
    org.plants = 2;
    window.location.hash = "#/recursos/equipos?planta=p1&ver=x";
    const { rerender } = render(<EquipmentPage params={params("planta=p1")} />);
    fireEvent.change(await screen.findByLabelText("Planta"), { target: { value: "p2" } });
    expect(org.select).toHaveBeenCalledWith("c1", "p2");
    expect(window.location.hash).toBe("#/recursos/equipos?planta=p2");
    org.active = "p2";
    rerender(<EquipmentPage params={params("planta=p2")} />);
    expect(window.location.hash).toContain("planta=p2");
    org.active = "p1";
    rerender(<EquipmentPage params={params("planta=p2")} />);
    expect(window.location.hash).toBe("#/recursos/equipos");
  });

  it("en reposo no repite consultas", async () => {
    render(<Configuration params={params()} />);
    await screen.findByRole("button", { name: "Validar" });
    const before = api.fn.mock.calls.length;
    await new Promise((resolve) => setTimeout(resolve, 600));
    expect(api.fn.mock.calls.length).toBe(before);
  });
});

describe("Administración de tipos de equipo", () => {
  const CORPORATE: Capabilities = { ...VIEW, manage_equipment_types: true };
  const show = async (item: EquipmentType, reply?: (path: string, method?: string) => Promise<unknown> | undefined) => {
    api.fn.mockImplementation((path: string, options?: { method?: string }) =>
      reply?.(path, options?.method) ?? (path.startsWith("/assets/equipment-types/?") ? Promise.resolve(page([item])) : respond(path)));
    render(<EquipmentTypes params={params()} />);
    await screen.findAllByRole("button", { name: "Ver MEZ" });
  };
  const click = (name: string) => fireEvent.click(screen.getAllByRole("button", { name })[0]);

  it("el administrador corporativo ve Modificar, Desactivar o Reactivar y Eliminar", async () => {
    auth.caps = { ...CORPORATE };
    await show(equipmentType(true));
    for (const name of ["Modificar MEZ", "Desactivar MEZ", "Eliminar MEZ"]) expect(screen.getAllByRole("button", { name }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("note")).toBeNull();
    cleanup();
    await show(equipmentType(true, { is_active: false }));
    expect(screen.getAllByRole("button", { name: "Reactivar MEZ" }).length).toBeGreaterThan(0);
  });

  it("la planta solo consulta y ve que la administración es corporativa", async () => {
    auth.caps = { ...ENGINEER };
    await show(equipmentType(false));
    expect(screen.queryByRole("button", { name: /^(Modificar|Desactivar|Reactivar|Eliminar|Nuevo)/ })).toBeNull();
    expect(screen.getByRole("note").textContent).toContain("La administración de los tipos de equipo es corporativa");
  });

  it("Modificar guarda nombre y descripción y permite administrar las capacidades", async () => {
    auth.caps = { ...CORPORATE };
    await show(equipmentType(true), (_path, method) => (method === "PATCH" ? Promise.resolve(equipmentType(true)) : undefined));
    click("Modificar MEZ");
    const dialog = screen.getByRole("dialog", { name: "Modificar MEZ" });
    expect((within(dialog).getByLabelText(/^Código/) as HTMLInputElement).disabled).toBe(true);
    expect(within(dialog).getByRole("button", { name: "Nueva capacidad" })).toBeTruthy();
    fireEvent.change(within(dialog).getByLabelText(/^Nombre/), { target: { value: "Mezclador industrial" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Guardar" }));
    expect(await screen.findByText("Tipo MEZ guardado.")).toBeTruthy();
    expect(calls("PATCH")).toEqual([["/assets/equipment-types/t1/", { method: "PATCH", body: { name: "Mezclador industrial", description: "" } }]]);
  });

  it("Eliminar pide confirmación y borra un tipo sin uso", async () => {
    auth.caps = { ...CORPORATE };
    await show(equipmentType(true), (_path, method) => (method === "DELETE" ? Promise.resolve(undefined) : undefined));
    click("Eliminar MEZ");
    const dialog = screen.getByRole("dialog", { name: "Eliminar MEZ" });
    expect(within(dialog).getByText(/junto con sus capacidades/)).toBeTruthy();
    expect(calls("DELETE")).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: "Eliminar" }));
    expect(await screen.findByText("Tipo MEZ eliminado.")).toBeTruthy();
    expect(calls("DELETE").map(([path]) => path)).toEqual(["/assets/equipment-types/t1/"]);
  });

  it("con referencias explica el motivo y ofrece desactivar", async () => {
    auth.caps = { ...CORPORATE };
    const message = "No se puede eliminar «MEZ» porque tiene 1 equipo.";
    await show(equipmentType(true), (_path, method) =>
      method === "DELETE" ? Promise.reject(new ApiError(409, message, "has_dependents")) : method === "POST" ? Promise.resolve(equipmentType(true)) : undefined);
    click("Eliminar MEZ");
    fireEvent.click(within(screen.getByRole("dialog", { name: "Eliminar MEZ" })).getByRole("button", { name: "Eliminar" }));
    const blocked = await screen.findByRole("dialog", { name: "MEZ no se puede eliminar" });
    expect(within(blocked).getByText(message)).toBeTruthy();
    fireEvent.click(within(blocked).getByRole("button", { name: "Desactivar" }));
    const confirm = screen.getByRole("dialog", { name: "Desactivar MEZ" });
    fireEvent.change(within(confirm).getByLabelText(/^Motivo/), { target: { value: "Ya no se compra" } });
    fireEvent.click(within(confirm).getByRole("button", { name: "Desactivar" }));
    expect(await screen.findByText("MEZ desactivado.")).toBeTruthy();
    expect(calls("POST").map(([path]) => path)).toEqual(["/assets/equipment-types/t1/deactivate/"]);
  });
});
