import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ConnectionState } from "./system/BackendStatusProvider";

const status = vi.hoisted(() => ({ state: "connected" as ConnectionState }));
vi.mock("./system/BackendStatusProvider", () => ({ useBackendStatus: () => status }));
vi.mock("./org/OrgContext", () => ({
  useOrgContext: () => ({ status: "ready", company: null, plant: null, companies: [], plants: [], select: vi.fn(), saving: false }),
}));
vi.mock("./auth/AuthProvider", () => ({
  useAuth: () => ({ user: { initials: "UD", display_name: "Usuario Demo", roles: [] }, logout: vi.fn() }),
}));

import { ConnectionStatus } from "./components/ConnectionStatus";
import { Sidebar } from "./components/Sidebar";
import { useRoute } from "./router";

function CurrentRoute() {
  return <span data-testid="route">{useRoute().route}</span>;
}

afterEach(() => {
  cleanup();
  window.location.hash = "";
});

describe("Navegación a Estado del sistema", () => {
  it("el menú lateral enlaza a #/sistema y lo marca como página actual", () => {
    render(<Sidebar open={false} close={() => {}} route="/sistema" />);
    const link = screen.getByRole("link", { name: "Estado del sistema" });
    expect(link.getAttribute("href")).toBe("#/sistema");
    expect(link.getAttribute("aria-current")).toBe("page");
  });

  it("el enrutador reconoce la ruta /sistema", () => {
    vi.spyOn(window, "scrollTo").mockImplementation(() => {});
    render(<CurrentRoute />);
    act(() => {
      window.location.hash = "#/sistema";
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });
    expect(screen.getByTestId("route").textContent).toBe("/sistema");
  });

  it.each([
    ["checking", "Verificando servidor"],
    ["connected", "Servidor conectado"],
    ["disconnected", "Sin conexión"],
    ["error", "Error del servidor"],
  ] as const)("el indicador del encabezado muestra %s con texto y enlace", (state, label) => {
    status.state = state;
    render(<ConnectionStatus />);
    const indicator = screen.getByRole("status");
    expect(indicator.textContent).toContain(label);
    expect(indicator.getAttribute("href")).toBe("#/sistema");
  });
});
