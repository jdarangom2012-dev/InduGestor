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
  useAuth: () => ({ user: { id: "me", username: "corp", display_name: "Corporativo", initials: "CO", roles: [], capabilities: auth.caps }, logout: vi.fn(), setUser: vi.fn() }),
}));
const company = { id: "c1", code: "A", name: "Empresa A" };
const plant = { id: "p1", code: "P1", name: "Planta Uno", company: "c1", timezone: "America/Bogota" };
vi.mock("../../org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company, plant, companies: [company], plants: [plant], version: 1, can: () => false, select: vi.fn(), saving: false }),
}));

import { helpFor } from "../../help/moduleHelp";
import { NO_CAPS } from "../security/common";
import { KnownIssuesPage, PilotPage, PilotRunPage } from "./Pilot";
import { FRONTEND_VERSION, ReleaseVersionPage } from "./Version";

const user = { id: "u1", display_name: "Supervisor Uno" };
const scenario = (code: string, role: string) => ({
  id: `s-${code}`, code, role, component: "execution", component_label: "Ejecución", title: `Escenario ${code}`,
  steps: ["Paso uno", "Paso dos"], expected: "Todo queda registrado.",
});
const summary = (extra: Record<string, unknown> = {}) => ({
  scenarios: 2, passed: 1, failed: 0, blocked: 0, pending: 1, open_incidents: { S1: 0, S2: 1, S3: 0, S4: 0 },
  blocking_incidents: 1, known_issues_open: 0,
  by_role: { Supervisor: { passed: 1, failed: 0, blocked: 0, pending: 0 }, Calidad: { passed: 0, failed: 0, blocked: 0, pending: 1 } }, ...extra,
});
const runDetail = (extra: Record<string, unknown> = {}) => ({
  id: "r1", name: "Piloto enero", version: "1.0.0-rc.1", segment: "Lácteos", status: "open", status_label: "En curso",
  company: { id: "c1", code: "A", name: "Empresa A" }, plant: { id: "p1", code: "P1", name: "Planta Uno" }, created_by: user, created_at: "2027-01-10T15:00:00Z",
  summary: summary(), go_blockers: ["1 escenario(s) sin ejecutar", "1 incidencia(s) S1/S2 abierta(s)"], can_record: true, can_approve: true,
  scenarios: [
    { ...scenario("EXE-01", "Supervisor"), result: { id: "x", scenario: "s-EXE-01", status: "passed", status_label: "Aprobado", evidence: "Captura 1", notes: "", incident: null, recorded_by: user, created_at: "2027-01-10T16:00:00Z" } },
    { ...scenario("QUA-01", "Calidad"), result: null },
  ],
  ...extra,
});

function route(map: Record<string, unknown>) {
  api.fn.mockImplementation((path: string) => {
    const key = Object.keys(map).find((k) => path.startsWith(k));
    return key ? Promise.resolve(map[key]) : Promise.reject(new Error(`sin simulación: ${path}`));
  });
}

beforeEach(() => {
  api.fn.mockReset();
  download.fn.mockReset();
  auth.caps = { ...NO_CAPS, view_pilot: true, record_pilot: true, approve_pilot: true, view_release: true, view_system_diagnostics: true, manage_release: true };
  window.location.hash = "#/piloto";
});
afterEach(cleanup);

describe("Piloto", () => {
  it("lista las rondas y sin permiso no muestra nada", async () => {
    route({ "/pilot/runs/": { count: 1, page: 1, page_size: 50, total_pages: 1, results: [runDetail()] } });
    render(<PilotPage />);
    expect(await screen.findByText("Piloto enero")).toBeTruthy();
    expect(screen.getByText(/Lácteos/)).toBeTruthy();
    cleanup();
    auth.caps = { ...NO_CAPS };
    render(<PilotPage />);
    expect(screen.queryByText("Nueva ronda")).toBeNull();
  });

  it("registra un resultado fallido exigiendo evidencia y observaciones", async () => {
    route({ "/pilot/runs/r1/incidents/": { count: 0, results: [] }, "/pilot/runs/r1/": runDetail(), "/pilot/scenarios/": { items: [], components: [], severities: [] } });
    render(<PilotRunPage params={new URLSearchParams("id=r1")} />);
    expect(await screen.findByText("Escenario QUA-01")).toBeTruthy();
    expect(screen.getByText("Pendiente")).toBeTruthy();
    fireEvent.click(screen.getAllByRole("button", { name: /Registrar/ })[1]);
    expect(screen.getByText("Paso uno")).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Fallido"));
    const submit = screen.getAllByRole("button", { name: "Registrar" }).at(-1)!;
    fireEvent.change(screen.getByLabelText("Evidencia"), { target: { value: "Captura 7" } });
    expect((submit as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Qué falló o qué lo bloqueó"), { target: { value: "No guarda la medición" } });
    api.fn.mockResolvedValueOnce({ id: "new" });
    fireEvent.click(submit);
    await waitFor(() => expect(api.fn.mock.calls.some(([p, o]) => p === "/pilot/results/" && (o as { method: string }).method === "POST")).toBe(true));
    const [, options] = api.fn.mock.calls.find(([p]) => p === "/pilot/results/")!;
    expect((options as { body: Record<string, string> }).body).toMatchObject({ run: "r1", scenario: "s-QUA-01", status: "failed", evidence: "Captura 7", notes: "No guarda la medición" });
    expect((options as { headers: Record<string, string> }).headers["Idempotency-Key"]).toBeTruthy();
  });

  it("muestra la matriz go/no-go y no deja elegir go con bloqueos", async () => {
    route({
      "/pilot/runs/r1/acceptance/": { items: [{ id: "a1", decision: "postpone", decision_label: "Aplazar", reason: "Faltan escenarios", conditions: "", summary: summary(), version: "1.0.0-rc.1", manifest: null, approved_by: user, created_at: "2027-01-11T15:00:00Z" }] },
      "/pilot/runs/r1/incidents/": { count: 0, results: [] }, "/pilot/runs/r1/": runDetail(), "/pilot/scenarios/": { items: [], components: [], severities: [] },
    });
    render(<PilotRunPage params={new URLSearchParams("id=r1&tab=aceptacion")} />);
    expect(await screen.findByText("Matriz go/no-go")).toBeTruthy();
    expect(screen.getAllByText("No cumple").length).toBeGreaterThan(0);
    expect(screen.getByText(/Para un go falta/)).toBeTruthy();
    const go = screen.getByRole("option", { name: "Go (liberar)" }) as HTMLOptionElement;
    expect(go.disabled).toBe(true);
    expect(await screen.findByText("Faltan escenarios")).toBeTruthy();
  });

  it("problemas conocidos: solo quien gestiona ve el botón", async () => {
    route({
      "/pilot/known-issues/": { count: 1, page: 1, page_size: 100, total_pages: 1, can_manage: false, results: [{ id: "k1", code: "PC-001", title: "Excel lento", description: "100.000 filas", workaround: "Usar CSV", severity: "S3", severity_label: "S3", component: "reporting", component_label: "Tableros y reportes", status: "open", status_label: "Vigente", fixed_in: "", incident: null, created_by: user, created_at: "2027-01-10T15:00:00Z", updated_at: "2027-01-10T15:00:00Z" }] },
      "/pilot/scenarios/": { items: [], components: [], severities: [] },
    });
    render(<KnownIssuesPage />);
    expect(await screen.findByText("Excel lento")).toBeTruthy();
    expect(screen.getByText("Alternativa: Usar CSV")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Nuevo/ })).toBeNull();
  });
});

describe("Versión y diagnóstico", () => {
  const manifest = {
    id: "m1", version: FRONTEND_VERSION, build: "abc123", api_version: "v1", sha256: "f".repeat(64), created_at: "2027-01-10T15:00:00Z",
    migrations: { count: 200, sha256: "a", applied_count: 200, applied_sha256: "a", pending: 0 },
    frontend: { version: FRONTEND_VERSION, digest: "d", files: 33 }, components: { python: "3.14.11", django: "6.1.4", postgresql: "18.7" },
    compatibility: { api_versions: ["v1"], postgresql: { required_major: 18, found: "18.7" }, postgresql_ok: true, hmi_lite_min: "0.3.0", frontend_version: FRONTEND_VERSION },
  };
  const health = { status: "ok", as_of: "2027-01-10T15:00:00Z", database: { status: "ok", latency_ms: 2, size_bytes: 1 } };
  it("muestra versión, compatibilidad, respaldo verificado y diagnóstico sin secretos", async () => {
    route({
      "/meta/release/": { running: { version: FRONTEND_VERSION, build: "abc123" }, manifest, matches: true, pending_migrations: 0, history: [] },
      "/meta/compatibility/": { ...manifest.compatibility, edge_nodes: [{ version: "0.2.0", count: 1, supported: false }] },
      "/operations/backups/": { count: 0, page: 1, page_size: 10, total_pages: 1, results: [], stale: true, last_verified: null },
      "/operations/diagnostics/": { generated_at: "2027-01-10T15:00:00Z", version: {}, migrations: { count: 200, applied: 200, pending: [] }, config: { debug_off: true, restore_server: false }, health, backups: {}, errors: [{ source: "integration", code: "ERP-1:invalid_payload", at: "2027-01-10T14:00:00Z", plant: "P1" }] },
    });
    render(<ReleaseVersionPage />);
    expect(await screen.findByText(`InduGestor MES ${FRONTEND_VERSION}`)).toBeTruthy();
    expect(screen.getByText("Manifiesto al día")).toBeTruthy();
    expect(await screen.findByText("PostgreSQL 18.7 (se requiere 18)")).toBeTruthy();
    expect(screen.getByText("1 nodo(s) edge con HMI Lite 0.2.0")).toBeTruthy();
    expect(await screen.findByText(/Aún no hay un respaldo con restauración verificada/)).toBeTruthy();
    expect(await screen.findByText("ERP-1:invalid_payload")).toBeTruthy();
    expect(screen.getByText("Servidor alterno para restaurar")).toBeTruthy();
    download.fn.mockResolvedValue("indugestor-diagnostico.json");
    fireEvent.click(screen.getByRole("button", { name: /Descargar diagnóstico/ }));
    await waitFor(() => expect(download.fn).toHaveBeenCalledWith("/operations/diagnostics/?download=true", "indugestor-diagnostico.json"));
    expect(await screen.findByText(/No contiene contraseñas/)).toBeTruthy();
  });
});

describe("Ayuda por módulo", () => {
  it("tiene ayuda para las pantallas principales", () => {
    for (const r of ["/", "/produccion", "/ordenes/cola", "/calidad/inspecciones", "/piloto/ronda", "/version", "/operacion"] as const) {
      expect(helpFor(r)?.points.length).toBeGreaterThan(0);
    }
  });
});
