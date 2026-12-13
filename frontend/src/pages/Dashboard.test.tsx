import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ConnectionState } from "../system/BackendStatusProvider";

const status = vi.hoisted(() => ({ current: { state: "connected" as ConnectionState, lastOkAt: null as Date | null, checking: false, check: vi.fn() } }));
vi.mock("../system/BackendStatusProvider", () => ({ useBackendStatus: () => status.current }));
vi.mock("../org/PlantContextCard", () => ({ PlantContextCard: () => null }));

import { Dashboard } from "./Dashboard";

beforeEach(() => {
  status.current = { state: "connected", lastOkAt: null, checking: false, check: vi.fn() };
});
afterEach(cleanup);

const banner = () => screen.queryByText(/La información puede estar desactualizada/);

describe("Dashboard: datos obsoletos", () => {
  it("no muestra el aviso con el servidor conectado", () => {
    render(<Dashboard />);
    expect(banner()).toBeNull();
    expect(screen.getByText(/Datos de demostración/)).toBeTruthy();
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
