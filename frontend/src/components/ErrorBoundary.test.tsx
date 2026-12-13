import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ErrorBoundary } from "./ErrorBoundary";

function Broken({ fail }: { fail: boolean }) {
  if (fail) throw new Error("fallo de prueba");
  return <p>Contenido correcto</p>;
}

afterEach(cleanup);

describe("ErrorBoundary", () => {
  it("muestra el estado de error inesperado en lugar de una pantalla en blanco", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    render(<ErrorBoundary resetKey="/"><Broken fail /></ErrorBoundary>);
    expect(screen.getByRole("alert")).toHaveProperty("textContent", expect.stringContaining("Ocurrió un error inesperado"));
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeTruthy();
  });

  it("se restablece al cambiar de pantalla", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { rerender } = render(<ErrorBoundary resetKey="/"><Broken fail /></ErrorBoundary>);
    rerender(<ErrorBoundary resetKey="/sistema"><Broken fail={false} /></ErrorBoundary>);
    expect(screen.getByText("Contenido correcto")).toBeTruthy();
  });
});
