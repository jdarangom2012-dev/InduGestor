import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Capabilities } from "../../auth/AuthProvider";

const api = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/client")>()),
  api: (path: string, options?: unknown) => api.fn(path, options),
}));
const download = vi.hoisted(() => ({ fn: vi.fn() }));
vi.mock("../../api/catalog", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/catalog")>()),
  downloadFile: (path: string, name: string) => download.fn(path, name),
}));

const auth = vi.hoisted(() => ({ caps: {} as Capabilities }));
vi.mock("../../auth/AuthProvider", () => ({
  useAuth: () => ({ user: { id: "me", username: "ger", display_name: "Gerente", initials: "GE", roles: [], capabilities: auth.caps }, logout: vi.fn(), setUser: vi.fn() }),
}));
const company = { id: "c1", code: "A", name: "Empresa A" };
const plant = { id: "p1", code: "P1", name: "Planta Uno", company: "c1", timezone: "America/Bogota" };
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company, plant, companies: [company], plants: [plant], version: 1, can: () => false, select: vi.fn(), saving: false }),
}));

import { NO_CAPS } from "../security/common";
import { BoardsPage } from "./Boards";
import { NotificationsPage } from "./Notifications";
import { OperationsPage } from "./Operations";
import { ReportsPage } from "./Reports";
import { kpiText } from "./common";

const kpi = (code: string, label: string, value: string | null, unit: string) => ({
  code, label, value, unit, formula: `Fórmula de ${label}`, period: { from: "2027-03-01", to: "2027-03-01" }, timezones: ["America/Bogota"], detail: {},
});

const board = (asOf: string, extra: Record<string, unknown> = {}) => ({
  type: "executive",
  label: "Ejecutivo",
  scope: { period: "30d", label: "Últimos 30 días", date_from: "2027-02-01", date_to: "2027-03-02", timezones: ["America/Bogota"], windows: [], filters: {} },
  sources: { as_of: asOf, refresh_seconds: 60, stale_after_seconds: 120, status: "ok", edge_nodes: [], integrations: [], warnings: [], ...extra },
  blocks: [
    { code: "kpis", title: "Indicadores del periodo", kpis: [kpi("production_good", "Producción buena", "450.000", "kg"), kpi("reject_rate", "Rechazo", "0.100000", "ratio"), kpi("oee", "OEE", null, "ratio")] },
    { code: "downtime", title: "Paros principales", by_reason: [{ name: "Cambio", minutes: "30.0", count: 1 }] },
  ],
  generated_at: asOf,
  cached: false,
});

beforeEach(() => {
  api.fn.mockReset();
  download.fn.mockReset();
  auth.caps = { ...NO_CAPS, view_dashboards: true, run_reports: true, export_reports: true };
  window.location.hash = "#/tableros";
});
afterEach(cleanup);

describe("KPIs", () => {
  it("muestra razones en porcentaje, kg sin decimales y N/A sin dato", () => {
    expect(kpiText({ value: "0.100000", unit: "ratio" })).toEqual({ value: "10", unit: "%" });
    expect(kpiText({ value: "1450.000", unit: "kg" }).unit).toBe("kg");
    expect(kpiText({ value: null, unit: "ratio" })).toEqual({ value: "N/A", unit: "" });
  });
});

describe("Tableros", () => {
  it("presenta los KPIs con su fórmula y el estado de fuentes al día", async () => {
    api.fn.mockResolvedValue(board(new Date().toISOString()));
    render(<BoardsPage params={new URLSearchParams()} />);
    expect(await screen.findByText("Producción buena")).toBeTruthy();
    expect(screen.getByText("10")).toBeTruthy();
    expect(screen.getByLabelText("Fórmula: Fórmula de Rechazo")).toBeTruthy();
    expect(screen.getByText("Fuentes al día")).toBeTruthy();
    expect(screen.getByText("Cambio")).toBeTruthy();
    expect(api.fn.mock.calls[0][0]).toBe("/dashboards/executive/");
  });

  it("marca obsoleto lo que tiene más del doble del refresco y avisa nodos desconectados", async () => {
    const old = new Date(Date.now() - 10 * 60_000).toISOString();
    api.fn.mockResolvedValue(
      board(old, { status: "partial", edge_nodes: [{ id: "n1", code: "EDGE-1", name: "Nodo", plant: "P1", status: "disconnected", last_seen: old, pending_ack: 0 }] }),
    );
    render(<BoardsPage params={new URLSearchParams()} />);
    expect(await screen.findByText("Datos obsoletos")).toBeTruthy();
    expect(screen.getByText(/Nodo edge desconectado: EDGE-1/)).toBeTruthy();
  });

  it("el tablero de planta pide elegir planta y el de operación solo aparece con permiso", async () => {
    render(<BoardsPage params={new URLSearchParams("tablero=plant")} />);
    expect(screen.getByRole("heading", { name: "Elige una planta" })).toBeTruthy();
    expect(screen.queryByText("Operación")).toBeNull();
    expect(api.fn).not.toHaveBeenCalled();
  });

  it("sin permisos muestra el estado sin acceso", () => {
    auth.caps = NO_CAPS;
    render(<BoardsPage params={new URLSearchParams()} />);
    expect(screen.getByText("Sin permiso")).toBeTruthy();
  });
});

const job = (status: string, extra: Record<string, unknown> = {}) => ({
  id: "j1", report: { code: "downtime", version: 1, name: "Paros" }, format: "xlsx", status, status_label: status === "succeeded" ? "Listo" : "En cola",
  filters: {}, period: { date_from: "2027-03-01", date_to: "2027-03-01", label: "Personalizado", timezones: ["America/Bogota"] }, plants: ["P1"],
  row_count: 3, output_name: "downtime-20270301-1200.xlsx", output_size: 2048, error: null, created_at: "2027-03-01T17:00:00Z",
  started_at: null, finished_at: null, expires_at: "2027-03-08T17:00:00Z", downloads: 0, ...extra,
});

describe("Reportes", () => {
  const catalog = {
    reports: [
      {
        code: "downtime", version: 1, name: "Paros", description: "Paros por motivo", snapshot: false,
        params: [{ name: "plant", type: "uuid", label: "Planta" }, { name: "period", type: "choice", label: "Periodo" }, { name: "date_from", type: "date", label: "Desde" }],
        columns: [{ key: "reason", label: "Motivo" }],
      },
    ],
  };

  it("pide un reporte con idempotencia y lo descarga desde el centro de trabajos", async () => {
    api.fn.mockImplementation((path: string, options?: { method?: string }) => {
      if (path === "/reports/") return Promise.resolve(catalog);
      if (options?.method === "POST") return Promise.resolve(job("queued"));
      return Promise.resolve({ count: 1, next: null, previous: null, results: [job("succeeded")] });
    });
    render(<ReportsPage params={new URLSearchParams()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Generar" }));
    fireEvent.change(screen.getByLabelText("Planta"), { target: { value: "p1" } });
    fireEvent.click(screen.getByRole("button", { name: /Generar reporte/ }));
    await waitFor(() => expect(screen.getByText(/quedó en cola/)).toBeTruthy());
    const [path, options] = api.fn.mock.calls.find(([, o]) => (o as { method?: string } | undefined)?.method === "POST")!;
    expect(path).toBe("/reports/downtime/jobs/");
    expect((options as { body: { params: Record<string, string>; format: string } }).body).toEqual({ format: "xlsx", params: { plant: "p1", period: "30d" } });
    expect((options as { headers: Record<string, string> }).headers["Idempotency-Key"]).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: /Descargar/ }));
    await waitFor(() => expect(download.fn).toHaveBeenCalledWith("/report-jobs/j1/download/", "downtime-20270301-1200.xlsx"));
  });

  it("sin reports.export no ofrece la descarga", async () => {
    auth.caps = { ...auth.caps, export_reports: false };
    api.fn.mockImplementation((path: string) =>
      path === "/reports/" ? Promise.resolve(catalog) : Promise.resolve({ count: 1, next: null, previous: null, results: [job("succeeded")] }),
    );
    render(<ReportsPage params={new URLSearchParams()} />);
    expect(await screen.findByText("Listo")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Descargar/ })).toBeNull();
  });
});

describe("Operación", () => {
  const health = {
    status: "degraded", as_of: "2027-03-01T17:00:00Z",
    database: { status: "ok", latency_ms: 3, size_bytes: 1024 }, migrations: { status: "ok", pending: 0 },
    storage: { status: "ok", files: 2, bytes: 2048, due_for_purge: 1, by_use: [{ use: "reports", label: "Reportes", files: 1, bytes: 1024 }] },
    queues: { status: "degraded", integrations: { pending: 0, retrying: 0, dead_letter: 2 }, reports: { queued: 0, running: 0, failed_24h: 0, oldest_wait_seconds: 0 }, imports: { open_previews: 0 }, emails: { pending: 0 } },
    jobs: { status: "ok", commands: [{ name: "run_report_jobs", label: "Reportes asíncronos", expected_every_seconds: 60, last_finished_at: null, last_duration_ms: null, state: "never" }] },
    edge: { status: "ok", nodes: [] }, version: { app: "0.16.0", build: "dev", environment: "development", time_zone: "America/Bogota" },
  };
  const maint = { can_manage: true, actions: [{ code: "purge_report_files", label: "Purgar reportes vencidos", description: "…", params: [], system_wide: true }], recent: [] };

  it("muestra salud y exige vista previa, motivo y código para ejecutar", async () => {
    auth.caps = { ...NO_CAPS, view_operations: true, manage_operations: true };
    api.fn.mockImplementation((path: string, options?: { method?: string }) => {
      if (path === "/operations/health/") return Promise.resolve(health);
      if (path === "/operations/maintenance/") return Promise.resolve(maint);
      if (path.endsWith("/preview/")) return Promise.resolve({ action: "purge_report_files", label: "Purgar", params: {}, preview: { report_files: 4 }, confirm_with: "purge_report_files", system_wide: true });
      if (options?.method === "POST") return Promise.resolve({ id: "x", code: "purge_report_files", label: "Purgar reportes vencidos", actor: null, reason: "Limpieza", params: {}, preview: {}, result: { report_files: 4 }, status: "succeeded", created_at: "2027-03-01T17:00:00Z" });
      return Promise.resolve({});
    });
    render(<OperationsPage />);
    expect(await screen.findByText("Dead-letter abiertos")).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: "Preparar" }));
    fireEvent.click(screen.getByRole("button", { name: "Ver vista previa" }));
    expect(await screen.findByText(/Vista previa: esto es lo que se va a hacer/)).toBeTruthy();
    const run = screen.getByRole("button", { name: "Ejecutar" }) as HTMLButtonElement;
    expect(run.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Motivo"), { target: { value: "Limpieza mensual" } });
    fireEvent.change(screen.getByLabelText(/para confirmar/), { target: { value: "purge_report_files" } });
    expect(run.disabled).toBe(false);
    fireEvent.click(run);
    await waitFor(() => expect(screen.getByText(/Reportes vencidos 4/)).toBeTruthy());
  });

  it("sin operations.view no consulta", () => {
    render(<OperationsPage />);
    expect(screen.getByText("Sin permiso")).toBeTruthy();
    expect(api.fn).not.toHaveBeenCalled();
  });
});

describe("Notificaciones", () => {
  it("guarda la elección de correo por tipo", async () => {
    const items = [{ kind: "report_ready", label: "Reporte listo", in_app: true, email: false }];
    api.fn.mockImplementation((_path: string, options?: { method?: string; body?: { items: unknown[] } }) =>
      Promise.resolve({ has_email: true, items: options?.method === "PUT" ? options.body!.items.map((i) => ({ ...(i as object), label: "Reporte listo" })) : items }),
    );
    render(<NotificationsPage />);
    fireEvent.click(await screen.findByLabelText("Reporte listo por correo"));
    fireEvent.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(screen.getByText("Preferencias guardadas.")).toBeTruthy());
    const put = api.fn.mock.calls.find(([, o]) => (o as { method?: string } | undefined)?.method === "PUT")!;
    expect((put[1] as { body: unknown }).body).toEqual({ items: [{ kind: "report_ready", in_app: true, email: true }] });
  });
});
