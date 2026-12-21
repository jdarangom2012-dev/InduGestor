import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { AdminUser, Assignment, AuditEvent, Page, Role } from "../../api/security";
import type { Capabilities } from "../../auth/AuthProvider";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));

const auth = vi.hoisted(() => ({ caps: {} as Capabilities }));
vi.mock("../../auth/AuthProvider", () => ({
  useAuth: () => ({
    user: { id: "me", username: "admin", display_name: "Admin", initials: "AD", roles: [], capabilities: auth.caps },
    logout: vi.fn(),
    setUser: vi.fn(),
  }),
}));

const company = { id: "c1", code: "A", name: "Empresa A", country: "CO", timezone: "America/Bogota" };
const plant = { id: "p1", code: "PN", name: "Planta Norte", timezone: "America/Bogota", company: "c1", site: "s1", site_name: "Sede" };
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company, plant, companies: [company], plants: [plant], version: 1, can: () => false, select: vi.fn(), saving: false }),
}));

import { Sidebar } from "../../components/Sidebar";
import { Audit, changePair, exportRangeError } from "./Audit";
import { draftToInput, validateDraft } from "./AssignmentFields";
import { Assignments } from "./Assignments";
import { Roles } from "./Roles";
import { firstMessage, Users } from "./Users";
import { NO_CAPS } from "./common";

const NONE: Capabilities = { ...NO_CAPS, view_organization: true };
const page = <T,>(results: T[]): Page<T> => ({ count: results.length, page: 1, page_size: 25, total_pages: 1, results });

function user(username: string, extra: Partial<AdminUser> = {}): AdminUser {
  return {
    id: `u-${username}`, username, email: `${username}@x.test`, first_name: "", last_name: "", display_name: `Nombre ${username}`,
    preferred_language: "es", timezone: "America/Bogota", status: "active", roles: ["Operador"], invited_at: null, invited_by: null,
    activated_at: null, blocked_at: null, blocked_by: null, block_reason: "", last_login: null, date_joined: "2027-01-01T00:00:00Z",
    capabilities: { change: true, block: true, unblock: false, resend_invitation: false, revoke_sessions: true }, ...extra,
  };
}

const lastPath = (prefix: string) => api.fn.mock.calls.map(([path]) => path as string).filter((path) => path.startsWith(prefix)).at(-1) ?? "";

beforeEach(() => {
  api.fn.mockReset();
  auth.caps = { ...NONE };
  window.location.hash = "";
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(cleanup);

describe("Reglas de cliente", () => {
  it("la exportación exige rango de fechas de máximo 31 días", () => {
    expect(exportRangeError("", "2027-01-10")).toMatch(/indica la fecha/);
    expect(exportRangeError("2027-01-10", "2027-01-01")).toMatch(/anterior/);
    expect(exportRangeError("2027-01-01", "2027-02-01")).toMatch(/31 días/);
    expect(exportRangeError("2027-01-01", "2027-01-31")).toBeNull();
  });

  it("interpreta cambios en los dos formatos de auditoría", () => {
    expect(changePair({ before: 1, after: 2 })).toEqual([1, 2]);
    expect(changePair(["a", "b"])).toEqual(["a", "b"]);
  });

  it("aplana errores anidados de asignaciones", () => {
    expect(firstMessage([{}, { role: ["El rol no existe."] }])).toBe("El rol no existe.");
    expect(firstMessage(["Texto"])).toBe("Texto");
  });

  it("convierte el alcance del formulario en empresa o planta y valida la vigencia", () => {
    expect(draftToInput({ role: "r", scope: "plant:p1", valid_from: "", valid_until: "" })).toMatchObject({ role: "r", company: null, plant: "p1", valid_until: null });
    expect(draftToInput({ role: "r", scope: "company:c1", valid_from: "", valid_until: "" })).toMatchObject({ company: "c1", plant: null });
    expect(validateDraft({ role: "", scope: "", valid_from: "2027-01-02T00:00", valid_until: "2027-01-01T00:00" })).toEqual({
      role: "Elige un rol.", scope: "Elige el alcance.", valid_until: "El fin debe ser posterior al inicio.",
    });
  });
});

describe("Menú de Seguridad por capacidades", () => {
  it("un usuario sin capacidades no ve Seguridad", () => {
    render(<Sidebar open={false} close={() => {}} route="/" />);
    expect(screen.queryByRole("button", { name: /Seguridad/ })).toBeNull();
    expect(screen.getByRole("link", { name: "Mi perfil" }).getAttribute("href")).toBe("#/perfil");
  });

  it("un administrador de planta ve solo sus pantallas", () => {
    auth.caps = { ...NONE, manage_users: true, view_audit: true, revoke_sessions: true };
    render(<Sidebar open={false} close={() => {}} route="/seguridad/usuarios" />);
    for (const label of ["Usuarios", "Roles y permisos", "Asignaciones", "Sesiones", "Auditoría"]) expect(screen.getByRole("link", { name: label })).toBeTruthy();
  });
});

describe("Usuarios", () => {
  it("sin permiso muestra el estado 403 sin consultar la API", () => {
    render(<Users params={new URLSearchParams()} />);
    expect(screen.getByText("Sin permiso")).toBeTruthy();
    expect(api.fn).not.toHaveBeenCalled();
  });

  it("consulta con los filtros de la URL y oculta acciones sin capacidad", async () => {
    auth.caps = { ...NONE, manage_users: true };
    api.fn.mockImplementation((path: string) =>
      Promise.resolve(path.startsWith("/security/users/") ? page([user("ana"), user("beto", { capabilities: { change: false, block: false, unblock: false, resend_invitation: false, revoke_sessions: false } })]) : page<Role>([])),
    );
    render(<Users params={new URLSearchParams("buscar=an&estado=active&alcance=plant:p1&orden=-status")} />);
    const row = (await screen.findByText("ana")).closest("tr")!;
    expect(Object.fromEntries(new URLSearchParams(lastPath("/security/users/").split("?")[1]))).toEqual({
      search: "an", status: "active", plant: "p1", ordering: "-status", page: "1", page_size: "25",
    });
    expect(within(row).getByRole("button", { name: "Bloquear ana" })).toBeTruthy();
    const other = screen.getByText("beto").closest("tr")!;
    expect(within(other).queryByRole("button", { name: /Bloquear|Editar/ })).toBeNull();
  });

  it("bloquear exige motivo y llama a la API", async () => {
    auth.caps = { ...NONE, manage_users: true };
    api.fn.mockImplementation((path: string) => Promise.resolve(path.startsWith("/security/users/?") ? page([user("ana")]) : path.startsWith("/security/roles") ? page<Role>([]) : {}));
    render(<Users params={new URLSearchParams()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Bloquear ana" }));
    const dialog = screen.getByRole("dialog", { name: "Bloquear a ana" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Bloquear" }));
    expect(await within(dialog).findByText(/Indica el motivo/)).toBeTruthy();
    fireEvent.change(within(dialog).getByLabelText(/Motivo/), { target: { value: "Retiro de la empresa" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Bloquear" }));
    await waitFor(() => expect(api.fn).toHaveBeenCalledWith("/security/users/u-ana/block/", { method: "POST", body: { reason: "Retiro de la empresa" } }));
    expect(await screen.findByText(/quedó bloqueado/)).toBeTruthy();
  });

  it("un 403 del servidor se muestra como estado sin permiso", async () => {
    auth.caps = { ...NONE, manage_users: true };
    api.fn.mockImplementation((path: string) => (path.startsWith("/security/users/") ? Promise.reject(new ApiError(403, "No", "permission_denied")) : Promise.resolve(page<Role>([]))));
    render(<Users params={new URLSearchParams()} />);
    expect(await screen.findByText("Sin permiso")).toBeTruthy();
  });

  it("sin conexión muestra el estado offline", async () => {
    auth.caps = { ...NONE, manage_users: true };
    api.fn.mockImplementation((path: string) => (path.startsWith("/security/users/") ? Promise.reject(new ApiError(0, "Sin red", "network")) : Promise.resolve(page<Role>([]))));
    render(<Users params={new URLSearchParams()} />);
    expect(await screen.findByText("Sin conexión con el servidor")).toBeTruthy();
  });
});

describe("Cambiar el rol de una asignación", () => {
  const role = (id: string, name: string, extra: Partial<Role> = {}): Role => ({
    id, code: id, name, description: "", system_role: true, is_active: true, permissions: [], assignments_count: 0, created_at: "", updated_at: "",
    capabilities: { change: false, change_permissions: false, delete: false }, ...extra,
  });
  const assignment = (change_role: boolean): Assignment => ({
    id: "a1", user: { id: "u1", username: "ana", display_name: "Ana" }, role: { id: "op", code: "op", name: "Operario" }, scope_type: "plant", company: "c1", company_name: "Empresa A",
    plant: "p1", plant_name: "Planta Norte", scope_label: "Empresa A · Planta Norte", valid_from: "2027-01-01T00:00:00Z", valid_until: null, status: "active", effective: true,
    revoked_at: null, revoked_by: null, revoke_reason: "", created_at: "2027-01-01T00:00:00Z", created_by: null, updated_at: "2027-01-01T00:00:00Z", capabilities: { change_role },
  });
  const show = async (change_role: boolean, reply?: () => Promise<unknown>) => {
    auth.caps = { ...NONE, manage_users: true };
    api.fn.mockImplementation((path: string, options?: { method?: string }) =>
      options?.method === "POST" && reply ? reply() : Promise.resolve(path.startsWith("/security/roles/") ? page([role("op", "Operario"), role("sup", "Supervisor"), role("old", "Antiguo", { is_active: false })]) : page([assignment(change_role)])));
    render(<Assignments params={new URLSearchParams()} />);
    await screen.findAllByRole("button", { name: "Retirar Operario de ana" });
  };

  it("solo aparece si el servidor lo permite", async () => {
    await show(false);
    expect(screen.queryByRole("button", { name: /^Cambiar rol/ })).toBeNull();
  });

  it("pide rol y motivo, y envía el cambio", async () => {
    await show(true, () => Promise.resolve({ ...assignment(true), id: "a2", role: { id: "sup", code: "sup", name: "Supervisor" } }));
    fireEvent.click(screen.getAllByRole("button", { name: "Cambiar rol Operario de ana" })[0]);
    const dialog = screen.getByRole("dialog", { name: "Cambiar el rol de ana" });
    const select = within(dialog).getByLabelText(/^Rol nuevo/);
    expect([...select.querySelectorAll("option")].map((o) => o.textContent)).toEqual(["Selecciona…", "Supervisor"]);
    fireEvent.click(within(dialog).getByRole("button", { name: "Cambiar rol" }));
    expect(within(dialog).getByText("Elige el rol nuevo.")).toBeTruthy();
    expect(api.fn.mock.calls.some(([, options]) => (options as { method?: string } | undefined)?.method === "POST")).toBe(false);
    fireEvent.change(select, { target: { value: "sup" } });
    fireEvent.change(within(dialog).getByLabelText(/^Motivo/), { target: { value: "Ascenso" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cambiar rol" }));
    expect(await screen.findByText("ana ahora tiene el rol Supervisor (Empresa A · Planta Norte).")).toBeTruthy();
    expect(api.fn).toHaveBeenCalledWith("/security/assignments/a1/change-role/", { method: "POST", body: { role: "sup", reason: "Ascenso" } });
  });

  it("muestra el conflicto y conserva lo escrito", async () => {
    await show(true, () => Promise.reject(new ApiError(409, "El usuario ya tiene ese rol en el mismo alcance.", "duplicate_assignment")));
    fireEvent.click(screen.getAllByRole("button", { name: "Cambiar rol Operario de ana" })[0]);
    const dialog = screen.getByRole("dialog", { name: "Cambiar el rol de ana" });
    fireEvent.change(within(dialog).getByLabelText(/^Rol nuevo/), { target: { value: "sup" } });
    fireEvent.change(within(dialog).getByLabelText(/^Motivo/), { target: { value: "Ascenso" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cambiar rol" }));
    expect(await within(dialog).findByText("El usuario ya tiene ese rol en el mismo alcance.")).toBeTruthy();
    expect((within(dialog).getByLabelText(/^Motivo/) as HTMLTextAreaElement).value).toBe("Ascenso");
  });
});

describe("Roles y auditoría", () => {
  it("la matriz marca los permisos de cada rol", async () => {
    auth.caps = { ...NONE, manage_roles: true };
    const role: Role = {
      id: "r1", code: "op", name: "Operador", description: "", system_role: true, is_active: true, permissions: ["organization.view_plant"], assignments_count: 1,
      created_at: "", updated_at: "", capabilities: { change: false, change_permissions: false, delete: false },
    };
    api.fn.mockImplementation((path: string) =>
      Promise.resolve(path.startsWith("/security/permissions/")
        ? { results: [{ code: "organization.view_plant", app: "organization", name: "Ver planta", scope_level: "plant" }, { code: "security.export_audit", app: "security", name: "Exportar", scope_level: "company" }] }
        : page([role])),
    );
    render(<Roles params={new URLSearchParams("vista=matriz")} />);
    const row = (await screen.findByText("Ver planta")).closest("tr")!;
    expect(within(row).getByLabelText("Sí")).toBeTruthy();
    expect(within(screen.getByText("Exportar").closest("tr")!).getByLabelText("No")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Nuevo rol/ })).toBeTruthy();
  });

  it("la auditoría solo muestra Exportar con la capacidad y valida el rango antes de pedir", async () => {
    auth.caps = { ...NONE, view_audit: true };
    const event: AuditEvent = {
      id: "e1", created_at: "2027-01-01T10:00:00Z", action: "security.user_blocked", action_label: "Usuario bloqueado", outcome: "success",
      actor: null, username: "admin", entity_type: "accounts.user", entity_id: "x", company_id: null, plant_id: null, correlation_id: "abc",
      ip_address: null, user_agent: "", details: {}, changes: {},
    };
    api.fn.mockResolvedValue(page([event]));
    const { unmount } = render(<Audit params={new URLSearchParams("accion=security.user_blocked")} />);
    expect(await screen.findByText("Usuario bloqueado")).toBeTruthy();
    expect(lastPath("/audit/events/")).toContain("action=security.user_blocked");
    expect(screen.queryByRole("button", { name: /Exportar CSV/ })).toBeNull();
    unmount();

    auth.caps = { ...NONE, view_audit: true, export_audit: true };
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    render(<Audit params={new URLSearchParams()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Exportar CSV/ }));
    expect(await screen.findByText(/indica la fecha inicial/)).toBeTruthy();
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
