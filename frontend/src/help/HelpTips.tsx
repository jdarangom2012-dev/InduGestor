import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { helpElement, helpOf, type Help } from "./target";

const DELAY_MS = 450;
const GAP = 8;

type Tip = Help & { anchor: HTMLElement };

/**
 * Un solo texto emergente para toda la aplicación. Escucha en el documento en lugar de envolver
 * cada control: así cubre los formularios, los filtros y los botones sin cambiarlos.
 */
export function HelpTips({ route }: { route: string }) {
  const [tip, setTip] = useState<Tip | null>(null);
  const bubble = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let timer = 0;
    let anchor: HTMLElement | null = null;
    const hide = () => {
      window.clearTimeout(timer);
      anchor = null;
      setTip(null);
    };
    const show = (target: EventTarget | null) => {
      const element = target instanceof Element ? helpElement(target) : null;
      if (element === anchor) return;
      hide();
      const help = helpOf(element, route);
      if (!element || !help) return;
      anchor = element;
      timer = window.setTimeout(() => element.isConnected && setTip({ ...help, anchor: element }), DELAY_MS);
    };
    const onOver = (event: PointerEvent) => {
      // En pantallas táctiles no hay mouse: allí la ayuda se abre con el botón «?».
      if (event.pointerType === "touch") return;
      show(event.target);
    };
    const onFocus = (event: FocusEvent) => {
      if (event.target instanceof Element && event.target.matches(":focus-visible")) show(event.target);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" || event.key === "F1") hide();
    };
    document.addEventListener("pointerover", onOver);
    document.addEventListener("pointerdown", hide);
    document.addEventListener("focusin", onFocus);
    document.addEventListener("focusout", hide);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", hide, true);
    return () => {
      hide();
      document.removeEventListener("pointerover", onOver);
      document.removeEventListener("pointerdown", hide);
      document.removeEventListener("focusin", onFocus);
      document.removeEventListener("focusout", hide);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", hide, true);
    };
  }, [route]);

  // Encima del campo, sin tapar su etiqueta; si no cabe, debajo. Nunca fuera de la ventana.
  useLayoutEffect(() => {
    const node = bubble.current;
    if (!tip || !node) return;
    const box = (tip.anchor.closest("[data-help], label") ?? tip.anchor).getBoundingClientRect();
    const top = box.top - node.offsetHeight - GAP;
    node.style.top = `${top >= GAP ? top : box.bottom + GAP}px`;
    node.style.left = `${Math.max(GAP, Math.min(box.left, window.innerWidth - node.offsetWidth - GAP))}px`;
    // Los lectores de pantalla lo anuncian como descripción del control.
    const previous = tip.anchor.getAttribute("aria-describedby");
    tip.anchor.setAttribute("aria-describedby", previous ? `${previous} help-tip` : "help-tip");
    return () => {
      if (previous) tip.anchor.setAttribute("aria-describedby", previous);
      else tip.anchor.removeAttribute("aria-describedby");
    };
  }, [tip]);

  if (!tip) return null;
  // Sin eventos de puntero: nunca estorba un clic en lo que queda debajo.
  return (
    <div ref={bubble} id="help-tip" role="tooltip" className="pointer-events-none fixed z-[60] w-max max-w-[min(20rem,calc(100vw-1rem))] rounded-lg bg-nav px-3 py-2 text-xs leading-relaxed text-white shadow-lg ring-1 ring-white/15">
      {tip.text}
    </div>
  );
}
