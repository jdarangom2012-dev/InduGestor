import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Field, Switch, TextInput } from "../components/form/Form";
import { Modal } from "../components/Modal";
import { HelpProvider, useOpenHelp } from "./HelpProvider";
import { actionText, helpText, searchHelp } from "./lookup";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function Screen({ modal = false }: { modal?: boolean }) {
  const open = useOpenHelp();
  return (
    <>
      <button type="button" onClick={open}>?</button>
      <main id="main">
        <label>
          <span>Estado</span>
          <select><option>Todas</option></select>
        </label>
        <button type="button">Liberar</button>
      </main>
      {modal && (
        <Modal title="Nueva orden" onClose={() => undefined}>
          <Field label="Cantidad planeada" required hint="Mayor que cero">{({ id }) => <TextInput id={id} />}</Field>
          <Field label="Cantidad de la parte 2 (kg)">{({ id }) => <TextInput id={id} />}</Field>
          <Switch label="Dato sin ayuda" checked={false} onChange={() => undefined} />
        </Modal>
      )}
    </>
  );
}
const show = (modal = false) => render(<HelpProvider route="/ordenes/detalle"><Screen modal={modal} /></HelpProvider>);
const hover = (element: Element) => {
  fireEvent.pointerOver(element, { pointerType: "mouse" });
  act(() => vi.advanceTimersByTime(500));
};

describe("búsqueda de textos", () => {
  it("usa el texto de la pantalla y, si no hay, el general", () => {
    expect(helpText("/paros/causas", "Tipo")).toContain("OEE");
    expect(helpText("/paros/causas", "Descripción")).toBe(helpText("/", "Descripción"));
    expect(actionText("/ordenes/detalle", "Liberar")).toContain("producción");
    expect(actionText("/calidad/lote", "Liberar")).toContain("lote");
    expect(helpText("/ordenes", "Etiqueta inventada")).toBeNull();
  });

  it("ignora asteriscos, paréntesis y números finales", () => {
    const text = helpText("/ordenes", "Cantidad de la parte");
    expect(text).toBeTruthy();
    expect(helpText("/ordenes", "Cantidad de la parte 3 (kg) *")).toBe(text);
    expect(helpText("/materiales", "Cantidad (receta: 10 kg)")).toBe(helpText("/materiales", "Cantidad"));
  });

  it("busca sin tildes en toda la ayuda", () => {
    const routes = searchHelp("rotacion trazabilidad").map((r) => r.route);
    expect(routes).toEqual([]);
    expect(searchHelp("vencimiento lote").map((r) => r.route)).toContain("/materiales/lotes");
    expect(searchHelp("PRESENTACION").map((r) => r.route)).toContain("/catalogos");
  });
});

describe("texto al pasar el mouse", () => {
  beforeEach(() => void vi.useFakeTimers());

  it("aparece en el campo y en su etiqueta, y se describe al control", () => {
    show(true);
    const input = screen.getByLabelText(/Cantidad planeada/);
    hover(screen.getByText("Cantidad planeada"));
    expect(screen.getByRole("tooltip").textContent).toBe(helpText("/ordenes", "Cantidad planeada"));
    expect(input.getAttribute("aria-describedby")).toBe("help-tip");
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(screen.queryByRole("tooltip")).toBeNull();
    expect(input.hasAttribute("aria-describedby")).toBe(false);
  });

  it("cubre filtros y botones, y no aparece con el dedo ni sin texto", () => {
    show(true);
    hover(screen.getByText("Liberar"));
    expect(screen.getByRole("tooltip").textContent).toContain("Autoriza la producción");
    hover(screen.getByLabelText("Estado"));
    expect(screen.getByRole("tooltip").textContent).toContain("órdenes");
    hover(screen.getByText("Dato sin ayuda"));
    expect(screen.queryByRole("tooltip")).toBeNull();
    fireEvent.pointerOver(screen.getByText("Liberar"), { pointerType: "touch" });
    act(() => vi.advanceTimersByTime(500));
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
});

describe("F1", () => {
  it("abre la ayuda de la pantalla, evita la del navegador y se cierra igual", () => {
    show();
    expect(fireEvent.keyDown(document.body, { key: "F1" })).toBe(false);
    const dialog = screen.getByRole("dialog", { name: "Ayuda · Detalle de la orden" });
    expect(within(dialog).getByText("Estado")).toBeTruthy();
    expect(within(dialog).getByText("Liberar")).toBeTruthy();
    fireEvent.keyDown(document.body, { key: "F1" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("explica el formulario abierto y el campo con el foco", () => {
    show(true);
    screen.getByLabelText(/Cantidad planeada/).focus();
    fireEvent.keyDown(document.body, { key: "F1" });
    const dialog = screen.getByRole("dialog", { name: /^Ayuda/ });
    expect(within(dialog).getByText("Estás en «Cantidad planeada»")).toBeTruthy();
    expect(within(dialog).getByText("Formulario abierto: Nueva orden")).toBeTruthy();
    // Solo los campos del formulario, no los filtros de la pantalla de atrás.
    expect(within(dialog).queryByText("Estado")).toBeNull();
  });

  it("busca en toda la ayuda y enlaza a la pantalla", () => {
    show();
    fireEvent.click(screen.getByText("?"));
    fireEvent.change(screen.getByLabelText("Buscar en toda la ayuda"), { target: { value: "trazabilidad" } });
    const links = screen.getAllByRole("link", { name: "Ir a la pantalla" }).map((a) => a.getAttribute("href"));
    expect(links).toContain("#/materiales/trazabilidad");
  });
});
