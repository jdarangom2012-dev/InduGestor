import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { Master, Page, Shift } from "../../api/organization";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));

const ctx = vi.hoisted(() => ({
  value: {} as Record<string, unknown>,
}));
vi.mock("../../org/OrgContext", () => ({ useOrgContext: () => ctx.value }));

import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ContextSelector } from "../../components/ContextSelector";
import { currentShift, plantClock } from "../../org/PlantContextCard";
import { ENTITIES } from "./entities";
import { MasterList } from "./MasterList";
import { validate } from "./MasterForm";
import { OrgTree, buildTree } from "./OrgTree";

const company = { id: "c1", code: "EMP-A", name: "Empresa A", timezone: "America/Bogota" };
const plant = { id: "p1", code: "P1", name: "Planta Uno", timezone: "America/Bogota", company: "c1", site: "s1", site_name: "Sede" };
const caps = { change: true, change_status: true, delete: false };

function line(code: string, extra: Partial<Master> = {}): Master {
  return {
    id: `id-${code}`, code, name: `Línea ${code}`, area: "a1", area_name: "Producción", plant: "p1", plant_name: "Planta Uno",
    company: "c1", description: "", nominal_capacity: "1200.0000", capacity_unit: "unid/h", sort_order: 1, is_active: true,
    created_at: "2027-01-01T00:00:00Z", updated_at: "2027-01-01T00:00:00Z", created_by: "raiz", updated_by: "raiz",
    deactivated_at: null, deactivated_by: null, deactivation_reason: "", capabilities: caps, ...extra,
  } as Master;
}

const page = (results: Master[]): Page<Master> => ({ count: results.length, page: 1, page_size: 25, total_pages: 1, results });

beforeEach(() => {
  api.fn.mockReset();
  ctx.value = {
    status: "ready", error: null, version: 1, saving: false, company, plant, companies: [company], plants: [plant],
    permissions: ["organization.manage_plant"], can: (perm: string) => perm === "organization.manage_plant",
    select: vi.fn().mockResolvedValue(undefined), refresh: vi.fn(),
  };
  window.location.hash = "";
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(cleanup);

const lastPath = (prefix: string) => api.fn.mock.calls.map(([path]) => path as string).filter((path) => path.startsWith(prefix)).at(-1) ?? "";

describe("Listado de maestros", () => {
  it("consulta al servidor con el contexto y los filtros de la URL y muestra las filas", async () => {
    api.fn.mockImplementation((path: string) => Promise.resolve(path.startsWith("/lines/") ? page([line("L-01"), line("L-02")]) : page([])));
    const params = new URLSearchParams("buscar=mez&estado=todos&orden=-code&pagina=2&area=a1");
    render(<MasterList entity="lines" params={params} />);
    expect(await screen.findByText("L-01")).toBeTruthy();
    const query = new URLSearchParams(lastPath("/lines/").split("?")[1]);
    expect(Object.fromEntries(query)).toEqual({ plant: "p1", search: "mez", area: "a1", ordering: "-code", page: "2", page_size: "25" });
    expect(screen.getAllByText("1.200 unid/h", { exact: false })).toHaveLength(2);
    expect(screen.getByRole("button", { name: /Nueva línea de producción/ })).toBeTruthy();
  });

  it("ordenar desde el encabezado actualiza la URL y marca aria-sort", async () => {
    api.fn.mockResolvedValue(page([line("L-01")]));
    window.location.hash = "#/maestros/organizacion/lineas";
    render(<MasterList entity="lines" params={new URLSearchParams()} />);
    await screen.findByText("L-01");
    const header = screen.getByRole("columnheader", { name: /Código/ });
    expect(header.getAttribute("aria-sort")).toBe("none");
    fireEvent.click(within(header).getByRole("button"));
    expect(window.location.hash).toBe("#/maestros/organizacion/lineas?orden=code");
  });

  it("la búsqueda se guarda en la URL sin perder el foco", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.fn.mockResolvedValue(page([line("L-01")]));
    window.location.hash = "#/maestros/organizacion/lineas";
    render(<MasterList entity="lines" params={new URLSearchParams()} />);
    const input = screen.getByRole("searchbox");
    input.focus();
    fireEvent.change(input, { target: { value: "mezcla" } });
    await act(async () => vi.advanceTimersByTime(400));
    expect(window.location.hash).toBe("#/maestros/organizacion/lineas?buscar=mezcla");
    expect(document.activeElement).toBe(input);
    vi.useRealTimers();
  });

  it.each([
    [new ApiError(0, "red", "network"), "Sin conexión con el servidor"],
    [new ApiError(403, "No tienes permiso", "permission_denied"), "Sin permiso"],
    [new ApiError(500, "Error", "server_error", {}, "corr-123"), "Ocurrió un error inesperado"],
  ])("muestra el estado de error %#", async (error, title) => {
    api.fn.mockRejectedValue(error);
    render(<MasterList entity="lines" params={new URLSearchParams()} />);
    expect(await screen.findByText(title)).toBeTruthy();
  });

  it("muestra vacío y pide elegir planta cuando no hay contexto", async () => {
    api.fn.mockResolvedValue(page([]));
    render(<MasterList entity="lines" params={new URLSearchParams()} />);
    expect(await screen.findByText("Sin registros")).toBeTruthy();
    cleanup();
    ctx.value = { ...ctx.value, plant: null };
    render(<MasterList entity="shifts" params={new URLSearchParams()} />);
    expect(screen.getByText("Selecciona una planta")).toBeTruthy();
  });

  it("sin permiso de gestión no ofrece crear ni editar", async () => {
    ctx.value = { ...ctx.value, can: () => false };
    api.fn.mockResolvedValue(page([line("L-01", { capabilities: { change: false, change_status: false, delete: false } })]));
    render(<MasterList entity="lines" params={new URLSearchParams()} />);
    await screen.findByText("L-01");
    expect(screen.queryByRole("button", { name: /Nueva/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Editar/ })).toBeNull();
  });
});

describe("Formulario de maestros", () => {
  const fields = ENTITIES.shifts.fields;

  it("valida en línea obligatorios, código, horas y vigencias", () => {
    const errors = validate(fields, { code: "con espacio", name: "", start_time: "08:00", end_time: "08:00", effective_from: "2027-05-01", effective_to: "2027-04-01", plant: "p1" }, null);
    expect(errors.code).toMatch(/letras sin tildes/);
    expect(errors.name).toBe("Este campo es obligatorio.");
    expect(errors.end_time).toMatch(/distinta/);
    expect(errors.effective_to).toMatch(/anterior/);
    expect(validate(ENTITIES.lines.fields, { area: "a", code: "L1", name: "X", nominal_capacity: "10", capacity_unit: "" }, null).capacity_unit).toBeTruthy();
    expect(validate(ENTITIES.companies.fields, { code: "A", trade_name: "A", legal_name: "A", tax_id: "1", country: "CO", timezone: "Marte/Base" }, { countries: ["CO"], timezones: ["UTC"] }).timezone).toBeTruthy();
  });

  it("muestra los errores del servidor junto a cada campo y enfoca el primero", async () => {
    window.location.hash = "#/maestros/organizacion/lineas?editar=nuevo";
    api.fn.mockImplementation((path: string, options?: { method?: string }) => {
      if (options?.method === "POST") return Promise.reject(new ApiError(400, "Revisa los datos enviados.", "validation_error", { code: ["Ya existe una línea con este código en la planta."] }));
      if (path.startsWith("/areas/")) return Promise.resolve({ ...page([]), results: [{ id: "a1", code: "PROD", name: "Producción", parent_name: null }] });
      return Promise.resolve(page([]));
    });
    render(<MasterList entity="lines" params={new URLSearchParams("editar=nuevo&area=a1")} />);
    const dialog = await screen.findByRole("dialog", { name: "Nueva línea de producción" });
    await waitFor(() => expect(within(dialog).getByRole("option", { name: /PROD · Producción/ })).toBeTruthy());
    fireEvent.change(within(dialog).getByLabelText(/Código/), { target: { value: "L-01" } });
    fireEvent.change(within(dialog).getByLabelText(/^Nombre/), { target: { value: "Mezcla" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Crear" }));
    const message = await within(dialog).findByText("Ya existe una línea con este código en la planta.");
    const input = within(dialog).getByLabelText(/Código/);
    expect(input.getAttribute("aria-invalid")).toBe("true");
    expect(input.getAttribute("aria-describedby")).toContain(message.id);
    const body = api.fn.mock.calls.find(([, options]) => options?.method === "POST")![1].body;
    expect(body).toMatchObject({ area: "a1", code: "L-01", name: "Mezcla", nominal_capacity: null, sort_order: "0" });
  });
});

describe("Confirmación con motivo", () => {
  it("exige motivo para desactivar y lo envía", async () => {
    const confirm = vi.fn().mockResolvedValue(undefined);
    render(<ConfirmDialog title="Desactivar área" message="Seguro" confirmLabel="Desactivar" requireReason onConfirm={confirm} onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Desactivar" }));
    expect(await screen.findByText(/mínimo 5 caracteres/)).toBeTruthy();
    expect(confirm).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText(/Motivo/), { target: { value: "Remodelación" } });
    fireEvent.click(screen.getByRole("button", { name: "Desactivar" }));
    await waitFor(() => expect(confirm).toHaveBeenCalledWith("Remodelación"));
  });

  it("Escape cierra el diálogo", () => {
    const close = vi.fn();
    render(<ConfirmDialog title="Eliminar" message="x" confirmLabel="Eliminar" onConfirm={vi.fn()} onClose={close} />);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(close).toHaveBeenCalledOnce();
  });
});

describe("Vista jerárquica", () => {
  const tree = {
    companies: [
      {
        id: "c1", code: "EMP-A", name: "Empresa A", is_active: true,
        sites: [{ id: "s1", code: "S1", name: "Sede", is_active: true, plants: [{ id: "p1", code: "P1", name: "Planta", is_active: true, timezone: "America/Bogota",
          areas: [{ id: "a1", code: "PROD", name: "Producción", is_active: true, children: [{ id: "a2", code: "MEZ", name: "Mezcla", is_active: false, children: [], lines: [] }],
            lines: [{ id: "l1", code: "L1", name: "Línea", is_active: true }] }] }] }],
      },
    ],
  };

  it("construye Empresa > Sede > Planta > Área > Línea con áreas anidadas", () => {
    const [root] = buildTree(tree.companies);
    const area = root.children[0].children[0].children[0];
    expect(area.kind).toBe("area");
    expect(area.children.map((item) => `${item.kind}:${item.node.code}`)).toEqual(["area:MEZ", "line:L1"]);
  });

  it("se recorre con el teclado", async () => {
    api.fn.mockResolvedValue(tree);
    render(<OrgTree params={new URLSearchParams()} />);
    const items = await screen.findAllByRole("treeitem");
    expect(items).toHaveLength(6);
    expect(screen.getByText("Inactivo")).toBeTruthy();
    const first = items[0];
    first.focus();
    fireEvent.keyDown(first, { key: "ArrowDown" });
    expect(document.activeElement).toBe(items[1]);
    fireEvent.keyDown(items[1], { key: "End" });
    expect(document.activeElement?.textContent).toContain("L1");
    fireEvent.keyDown(document.activeElement!, { key: "ArrowLeft" });
    expect(document.activeElement?.getAttribute("aria-level")).toBe("4");
    fireEvent.keyDown(document.activeElement!, { key: "ArrowLeft" });
    expect(screen.getAllByRole("treeitem")).toHaveLength(4);
    expect(lastPath("/organization/tree/")).toBe("/organization/tree/?company=c1&include_inactive=false");
  });
});

describe("Selector de contexto", () => {
  it("al cambiar de empresa elige su primera planta", async () => {
    const other = { id: "c2", code: "EMP-B", name: "Empresa B", timezone: "America/Lima" };
    const plantB = { ...plant, id: "p9", company: "c2", name: "Planta B" };
    ctx.value = { ...ctx.value, companies: [company, other], plants: [plant, plantB] };
    render(<ContextSelector />);
    fireEvent.change(screen.getByLabelText("Empresa activa"), { target: { value: "c2" } });
    await waitFor(() => expect(ctx.value.select).toHaveBeenCalledWith("c2", "p9"));
  });
});

describe("Reloj y turno de la planta", () => {
  const shift = (code: string, start: string, end: string) => ({ code, start_time: start, end_time: end, crosses_midnight: end <= start }) as Shift;

  it("calcula fecha y hora en la zona de la planta", () => {
    expect(plantClock(new Date("2027-01-01T03:30:00Z"), "America/Bogota")).toEqual({ date: "2026-12-31", minutes: 22 * 60 + 30 });
  });

  it("identifica el turno que cruza medianoche", () => {
    const shifts = [shift("T1", "06:00", "14:00"), shift("T3", "22:00", "06:00")];
    expect(currentShift(shifts, 23 * 60)?.code).toBe("T3");
    expect(currentShift(shifts, 2 * 60)?.code).toBe("T3");
    expect(currentShift(shifts, 6 * 60)?.code).toBe("T1");
    expect(currentShift(shifts, 15 * 60)).toBeNull();
  });
});
