import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { HelpPanel } from "./HelpPanel";
import { helpElement, helpInside, helpOf, type Help } from "./target";
import { HelpTips } from "./HelpTips";

export type OpenHelp = { current: Help | null; fields: Help[]; actions: Help[]; form: string | null };

const HelpContext = createContext<() => void>(() => undefined);
/** Abre la ayuda de la pantalla actual. */
export const useOpenHelp = () => useContext(HelpContext);

/**
 * Ayuda en línea: textos al pasar el mouse o llegar con el teclado, y F1 para la ayuda de donde
 * está el usuario (la pantalla, el formulario abierto y el campo con el foco).
 */
export function HelpProvider({ route, children }: { route: string; children: ReactNode }) {
  const [help, setHelp] = useState<OpenHelp | null>(null);

  const open = useCallback(() => {
    // El diálogo superior es el último del documento.
    const dialogs = document.querySelectorAll<HTMLElement>('[role="dialog"]');
    const dialog = dialogs[dialogs.length - 1] ?? null;
    const focused = document.activeElement as HTMLElement | null;
    const inField = focused?.matches("input, select, textarea");
    setHelp({
      current: inField ? helpOf(helpElement(focused), route) : null,
      form: dialog?.querySelector("h2")?.textContent ?? null,
      ...helpInside(dialog ?? document.getElementById("main") ?? document.querySelector("main"), route),
    });
  }, [route]);
  const close = useCallback(() => setHelp(null), []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "F1" || event.ctrlKey || event.altKey || event.metaKey) return;
      // Sin esto el navegador abre su propia ayuda.
      event.preventDefault();
      if (event.repeat) return;
      if (help) close();
      else open();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [help, open, close]);

  // Cambiar de pantalla (p. ej. con un resultado de la búsqueda) cierra la ayuda.
  useEffect(() => setHelp(null), [route]);

  return (
    <HelpContext.Provider value={open}>
      {children}
      <HelpTips route={route} />
      {help && <HelpPanel route={route} help={help} onClose={close} />}
    </HelpContext.Provider>
  );
}
