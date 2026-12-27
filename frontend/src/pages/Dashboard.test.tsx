import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ConnectionState } from "../system/BackendStatusProvider";

const status = vi.hoisted(() => ({ current: { state: "connected" as ConnectionState, lastOkAt: null as Date | null, checking: false, check: vi.fn() } }));
vi.mock("../system/BackendStatusProvider", () => ({ useBackendStatus: () => status.current }));
vi.mock("../org/PlantContextCard", () => ({ PlantContextCard: () => null }));
const auth = vi.hoisted(() => ({ caps: {} as Record<string, boolean> }));
vi.mock("../auth/AuthProvider", () => ({ useAuth: () => ({ user: { capabilities: auth.caps } }) }));
const org = vi.hoisted(() => ({ plant: null as { id: string } | null }));
vi.mock("../org/OrgContext", () => ({ useOrgContext: () => ({ plant: org.plant, plants: [], companies: [] }) }));
vi.mock("./reporting/Boards", () => ({ DashboardView: ({ fixed }: { fixed: { plant: string; period: string } }) => <p>Tablero de planta {fixed.plant} ({fixed.period})</p> }));

import { Dashboard } from "./Dashboard";

beforeEach(() => {
  status.current = { state: "connected", lastOkAt: null, checking: false, check: vi.fn() };
  auth.caps = { view_dashboards: true, run_reports: true };
  org.plant = { id: "p1" };
});
afterEach(cleanup);

const banner = () => screen.queryByText(/La información puede estar desactualizada/);

describe("Dashboard: datos obsoletos", () => {
  it("no muestra el aviso con el servidor conectado", () => {
    render(<Dashboard />);
    expect(banner()).toBeNull();
    expect(screen.queryByText(/Datos de demostración/)).toBeNull();
  });

  it("sin conexión avisa que los datos pueden estar desactualizados y permite reintentar", () => {
    status.current = { ...status.current, state: "disconnected", lastOkAt: new Date("2026-12-13T11:35:00Z") };
    render(<Dashboard />);
    expect(screen.getByText("Sin conexión con el servidor.")).toBeTruthy();
    expect(banner()?.textContent).toContain("6:35");
    screen.getByRole("button", { name: "Reintentar" }).click();
    expect(status.current.check).toHaveBeenCalledOnce();
  });

  it("con error del servidor muestra el aviso de servicio incompleto", () => {
    status.current = { ...status.current, state: "error" };
    render(<Dashboard />);
    expect(screen.getByText("El servidor no está disponible por completo.")).toBeTruthy();
  });
});

describe("Dashboard: datos reales", () => {
  it("muestra el tablero de la planta activa para hoy", () => {
    render(<Dashboard />);
    expect(screen.getByText("Tablero de planta p1 (today)")).toBeTruthy();
  });

  it("sin planta activa pide elegir una", () => {
    org.plant = null;
    render(<Dashboard />);
    expect(screen.getByText("Elige una planta")).toBeTruthy();
  });

  it("sin permiso de tableros no consulta indicadores", () => {
    auth.caps = {};
    render(<Dashboard />);
    expect(screen.getByText("Sin indicadores")).toBeTruthy();
  });
});
