import { actionText, helpText } from "./lookup";

export type Help = { label: string; text: string };

const CONTROL = "input, select, textarea";
const clean = (text: string | null | undefined) => (text ?? "").replace(/\s+/g, " ").trim();

/** Texto propio de una etiqueta: sin el control que envuelve ni sus opciones. */
function labelText(label: Element): string {
  const own = label.querySelector(":scope > span");
  // Etiqueta que envuelve al control: el nombre es su primer texto visible.
  if (own && label.querySelector(CONTROL)) return clean(own.textContent) || clean(label.textContent);
  return clean(label.textContent);
}

/** Nombres posibles de un control, del más preciso al más general. */
function namesOf(control: HTMLInputElement): string[] {
  const marked = control.closest<HTMLElement>("[data-help]")?.dataset.help;
  return [...Array.from(control.labels ?? []).map(labelText), marked, control.getAttribute("aria-label")].filter((name): name is string => Boolean(name));
}

/** Elemento con ayuda que contiene a `node`: un control, su etiqueta o un botón. */
export function helpElement(node: Element | null): HTMLElement | null {
  const hit = node?.closest<HTMLElement>(`${CONTROL}, label, button, a[href], [data-help]`) ?? null;
  if (!hit) return null;
  if (hit.matches(`${CONTROL}, button, a[href]`)) return hit;
  // Etiqueta, pista o error de un campo: la ayuda es la de su control.
  return (hit instanceof HTMLLabelElement ? hit.control : null) ?? hit.querySelector<HTMLElement>(CONTROL) ?? hit;
}

/** Ayuda de un elemento en la pantalla `route`, o null si no tiene texto. */
export function helpOf(element: HTMLElement | null, route: string): Help | null {
  if (!element) return null;
  if (element.matches("button, a[href]")) {
    const label = clean(element.textContent);
    const text = label && actionText(route, label);
    return text ? { label, text } : null;
  }
  const names = element.matches(CONTROL) ? namesOf(element as HTMLInputElement) : [element.dataset.help ?? labelText(element)];
  for (const label of names) {
    const text = helpText(route, label);
    if (text) return { label: label.replace(/[\s*]+$/, "").replace(/\s*\(opcional\)$/, ""), text };
  }
  return null;
}

/** Ayuda de los campos y botones visibles dentro de `root`, sin repetir. */
export function helpInside(root: Element | null, route: string): { fields: Help[]; actions: Help[] } {
  const collect = (selector: string) => {
    const found = new Map<string, Help>();
    root?.querySelectorAll<HTMLElement>(selector).forEach((element) => {
      const help = helpOf(element, route);
      if (help && !found.has(help.label)) found.set(help.label, help);
    });
    return [...found.values()];
  };
  return { fields: collect(CONTROL), actions: collect("button, a[href]") };
}
