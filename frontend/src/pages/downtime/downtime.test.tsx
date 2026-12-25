import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Capabilities } from "../../auth/AuthProvider";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));

const auth = vi.hoisted(() => ({ caps: {} as Capabilities }));
vi.mock("../../auth/AuthProvider", () => ({
  useAuth: () => ({ user: { id: "me", username: "sup", display_name: "Sup", initials: "SU", roles: [], capabilities: auth.caps }, logout: vi.fn(), setUser: vi.fn() }),
}));
vi.mock("../../system/BackendStatusProvider", () => ({ useBackendStatus: () => ({ state: "connected" }) }));

const company = { id: "c1", code: "A", name: "Empresa A" };
const plant = { id: "p1", code: "P1", name: "Planta 1", company: "c1" };
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company, plant, companies: [company], plants: [plant], version: 1, can: () => false, select: vi.fn(), saving: false }),
}));

import { duration, pct } from "../../api/downtime";
import { NO_CAPS } from "../security/common";
import { EventsPage } from "./Events";
import { OeePage } from "./Oee";
import { ReasonsPage, asTree } from "./Reasons";

const page = <T,>(results: T[]) => ({ count: results.length, next: null, previous: null, results });
const reason = { id: "r3", code: "MEC-MOT-ROD", name: "Rodamiento", planned: false, category: "breakdown" };
const event = (extra: Record<string, unknown> = {}) => ({
  id: "e1", plant: "p1", line: { id: "l1", code: "L1", name: "Línea 1" }, equipment: null, run: null, source: "manual",
  reason: null, status: "unclassified", started_at: "2027-03-01T14:00:00Z", ended_at: "2027-03-01T14:30:00Z", duration_seconds: 1800,
  comment: "", corrects: null, correction_reason: "", superseded_by: null, conflict: false, classified_by: null, classified_at: null,
  created_by: null, created_at: "2027-03-01T14:00:00Z", ...extra,
});
const figures = {
  planned_seconds: 25200, run_seconds: 21600, unplanned_seconds: 3600, planned_stop_seconds: 1800, scheduled_seconds: 27000,
  ideal_seconds: "18000.000", total_qty: "500.000000", good_qty: "450.000000", rejected_qty: "50.000000", rework_qty: "0.000000",
  availability: "0.857143", performance: "0.833333", performance_over_100: false, quality: "0.900000", oee: "0.642857",
  provisional: false, missing_rates: [],
};

beforeEach(() => {
  api.fn.mockReset();
  auth.caps = { ...NO_CAPS, view_downtime: true, classify_downtime: true, correct_downtime: true, view_oee: true };
  vi.spyOn(window, "scrollTo").mockImplementation(() => {});
});
afterEach(cleanup);

describe("Paros y OEE", () => {
  it("formatea porcentajes, N/A y duraciones", () => {
    expect(pct("0.642857")).toBe("64,3 %");
    expect(pct(null)).toBe("N/A");
    expect(duration(3900)).toBe("1 h 05 min");
    expect(duration(null)).toBe("En curso");
  });

  it("ordena el catálogo como árbol", () => {
    const base = { company: "c1", equipment_types: [], is_active: true, active_children: 0, created_at: "", planned: false, category: "breakdown" as const };
    const tree = asTree([
      { ...base, id: "c", parent: "b", level: 3, code: "MEC-MOT-ROD", name: "Rod" },
      { ...base, id: "a", parent: null, level: 1, code: "MEC", name: "Mec" },
      { ...base, id: "b", parent: "a", level: 2, code: "MEC-MOT", name: "Motor" },
    ]);
    expect(tree.map((r) => r.code)).toEqual(["MEC", "MEC-MOT", "MEC-MOT-ROD"]);
  });

  it("la bandeja muestra paros sin clasificar y permite clasificar", async () => {
    api.fn.mockImplementation((path: string) => Promise.resolve(path.startsWith("/downtime-events/") ? page([event({ conflict: true })]) : page([])));
    render(<EventsPage params={new URLSearchParams("bandeja=1")} />);
    expect(await screen.findByText("Sin clasificar")).toBeTruthy();
    expect(screen.getByText("Se cruza con otra fuente")).toBeTruthy();
    expect(api.fn.mock.calls.some(([path]) => String(path).includes("/downtime-events/?") && String(path).includes("status=unclassified"))).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Clasificar" }));
    expect(await screen.findByText(/Elige la causa más específica/)).toBeTruthy();
  });

  it("un paro corregido ofrece antes y después", async () => {
    api.fn.mockImplementation((path: string) => {
      if (path === "/downtime-events/e2/") return Promise.resolve({ ...event({ id: "e2", corrects: "e1", reason }), history: [event({ superseded_by: "e2" }), event({ id: "e2", corrects: "e1", reason, correction_reason: "Era rodamiento" })] });
      return Promise.resolve(path.startsWith("/downtime-events/") ? page([event({ id: "e2", corrects: "e1", reason, status: "classified" })]) : page([]));
    });
    render(<EventsPage params={new URLSearchParams("dia=2027-03-01")} />);
    fireEvent.click(await screen.findByRole("button", { name: "Antes y después" }));
    expect(await screen.findByText("Original (reemplazado)")).toBeTruthy();
    expect(screen.getByText("Corrección 1 (vigente)")).toBeTruthy();
    expect(screen.getByText("Era rodamiento")).toBeTruthy();
  });

  it("el tablero OEE muestra la fórmula, las fuentes y N/A", async () => {
    api.fn.mockImplementation((path: string) => path.startsWith("/oee/?")
      ? Promise.resolve({
        scope: "plant", plant: { id: "p1", code: "P1" }, line: null, from: "", to: "", granularity: "day",
        formula: { version: "oee-v1", oee: "disponibilidad × rendimiento × calidad" }, calendar_version: 2, timezone: "America/Bogota",
        totals: figures, periods: [{ ...figures, key: "2027-03-01", start: "", end: "", lines: [] }, { ...figures, performance: null, oee: null, key: "2027-03-02", start: "", end: "", lines: [] }],
        sources: { quantities: "Declaraciones de producción de las ejecuciones" }, capabilities: {},
      })
      : Promise.resolve(page([])));
    render(<OeePage params={new URLSearchParams()} />);
    expect((await screen.findAllByText("64,3 %")).length).toBeGreaterThan(0);
    expect(screen.getByText("Fórmula oee-v1 y fuentes")).toBeTruthy();
    expect(screen.getByText("Declaraciones de producción de las ejecuciones")).toBeTruthy();
    expect(screen.getAllByText("N/A").length).toBe(2);
    expect(screen.queryByRole("button", { name: /Guardar snapshot/ })).toBeNull();
  });

  it("sin permiso no consulta nada", async () => {
    auth.caps = { ...NO_CAPS };
    render(<OeePage params={new URLSearchParams()} />);
    render(<ReasonsPage params={new URLSearchParams()} />);
    await waitFor(() => expect(screen.getAllByText("Sin permiso").length).toBe(2));
    expect(api.fn).not.toHaveBeenCalled();
  });
});
