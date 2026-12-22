import { useEffect, useId, useRef, type ReactNode } from "react";
import { X } from "lucide-react";

type Props = {
  title: string;
  description?: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  /** panel: lateral a la derecha (formularios); dialog: centrado (confirmaciones). */
  variant?: "panel" | "dialog";
};

/** Diálogos abiertos: solo el superior responde al teclado (un diálogo puede abrir otro). */
const stack: object[] = [];

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Diálogo modal accesible: foco atrapado, Escape cierra y el foco vuelve al control que lo abrió. */
export function Modal({ title, description, onClose, children, footer, variant = "panel" }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const descriptionId = useId();
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const node = ref.current;
    const token = {};
    stack.push(token);
    const first = node?.querySelector<HTMLElement>("[data-autofocus]") ?? node?.querySelector<HTMLElement>(FOCUSABLE);
    first?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (stack[stack.length - 1] !== token) return;
      if (event.key === "Escape") {
        closeRef.current();
        return;
      }
      if (event.key !== "Tab" || !node) return;
      const items = Array.from(node.querySelectorAll<HTMLElement>(FOCUSABLE));
      if (items.length === 0) return;
      const [head, tail] = [items[0], items[items.length - 1]];
      if (event.shiftKey && document.activeElement === head) {
        event.preventDefault();
        tail.focus();
      } else if (!event.shiftKey && document.activeElement === tail) {
        event.preventDefault();
        head.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      stack.splice(stack.indexOf(token), 1);
      opener?.focus?.();
    };
  }, []);

  // Un diálogo abierto desde una fila no hereda la alineación ni el «sin salto de línea» de la celda.
  const shell =
    variant === "panel"
      ? "fixed inset-y-0 right-0 flex w-full max-w-2xl flex-col bg-card text-left whitespace-normal shadow-2xl"
      : "relative mx-4 flex max-h-[90vh] w-full max-w-lg flex-col rounded-2xl bg-card text-left whitespace-normal shadow-2xl";
  return (
    <div className={`fixed inset-0 z-50 ${variant === "dialog" ? "grid place-items-center" : ""}`}>
      <div className="absolute inset-0 bg-backdrop" onClick={() => closeRef.current()} aria-hidden="true" />
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={titleId} aria-describedby={description ? descriptionId : undefined} className={shell}>
        <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4 sm:px-6">
          <div className="min-w-0">
            <h2 id={titleId} className="text-lg font-bold text-heading">{title}</h2>
            {description && <p id={descriptionId} className="mt-1 text-sm text-muted">{description}</p>}
          </div>
          <button type="button" onClick={() => closeRef.current()} className="ig-touch grid h-10 w-10 shrink-0 place-items-center rounded-lg text-muted hover:bg-subtle" aria-label="Cerrar">
            <X size={20} aria-hidden="true" />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
        {footer}
      </div>
    </div>
  );
}
