import {
  CheckCircle2,
  Clock3,
  Info,
  Loader2,
  OctagonAlert,
  ShieldOff,
  TriangleAlert,
  WifiOff,
  X,
  type LucideIcon,
} from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ApiError, api, type Tone } from "./api";

/* Navegación por URL ----------------------------------------------------------------------- */

export function navigate(to: string) {
  window.history.pushState({}, "", to);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

export function useLocation() {
  const [location, setLocation] = useState(() => ({
    path: window.location.pathname,
    search: window.location.search,
  }));
  useEffect(() => {
    const update = () => setLocation({ path: window.location.pathname, search: window.location.search });
    window.addEventListener("popstate", update);
    return () => window.removeEventListener("popstate", update);
  }, []);
  return location;
}

/** Filtros en la URL: se pueden compartir y sobreviven a recargar la página. */
export function useParams(): [URLSearchParams, (changes: Record<string, string | null>) => void] {
  const { search } = useLocation();
  const params = new URLSearchParams(search);
  const set = useCallback((changes: Record<string, string | null>) => {
    const next = new URLSearchParams(window.location.search);
    for (const [key, value] of Object.entries(changes)) {
      if (value === null || value === "") next.delete(key);
      else next.set(key, value);
    }
    if (!("page" in changes)) next.delete("page");
    const query = next.toString();
    window.history.replaceState({}, "", `${window.location.pathname}${query ? `?${query}` : ""}`);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, []);
  return [params, set];
}

/* Datos ------------------------------------------------------------------------------------- */

export function useQuery<T>(path: string | null, refreshMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path) return;
    let alive = true;
    setLoading(true);
    api<T>(path)
      .then((result) => {
        if (alive) {
          setData(result);
          setError(null);
        }
      })
      .catch((exc: ApiError) => alive && setError(exc))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [path, tick]);
  useEffect(() => {
    if (!refreshMs) return;
    const timer = window.setInterval(() => setTick((t) => t + 1), refreshMs);
    return () => window.clearInterval(timer);
  }, [refreshMs]);
  return { data, error, loading, reload: () => setTick((t) => t + 1) };
}

/* Componentes ------------------------------------------------------------------------------- */

const toneText: Record<Tone, string> = {
  success: "text-success", warning: "text-warning", danger: "text-danger", info: "text-info",
  accent: "text-accent-text", neutral: "text-muted",
};
const toneSoft: Record<Tone, string> = {
  success: "bg-success-soft", warning: "bg-warning-soft", danger: "bg-danger-soft", info: "bg-info-soft",
  accent: "bg-accent-soft", neutral: "bg-subtle",
};
const toneIcon: Record<Tone, LucideIcon> = {
  success: CheckCircle2, warning: TriangleAlert, danger: OctagonAlert, info: Info,
  accent: Info, neutral: Clock3,
};

/** Estado = texto + icono + color (nunca solo color). */
export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  const Icon = toneIcon[tone];
  return (
    <span
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold ${toneSoft[tone]} ${toneText[tone]}`}
    >
      <Icon size={13} aria-hidden="true" />
      {children}
    </span>
  );
}

type ButtonProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "danger" | "ghost";
  icon?: LucideIcon;
};

export function Button({ variant = "secondary", icon: Icon, className = "", children, ...rest }: ButtonProps) {
  const styles = {
    primary: "bg-accent text-on-accent hover:bg-accent-hover",
    secondary: "border border-line bg-card text-fg hover:bg-subtle",
    danger: "bg-danger text-white hover:opacity-90",
    ghost: "text-accent-text hover:bg-accent-soft",
  }[variant];
  return (
    <button
      type="button"
      className={`ig-touch inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 text-sm font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-60 ${styles} ${className}`}
      {...rest}
    >
      {Icon && <Icon size={16} aria-hidden="true" />}
      {children}
    </button>
  );
}

export function Card({ title, actions, children }: { title?: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="rounded-xl border border-line bg-card p-4 shadow-sm">
      {(title || actions) && (
        <header className="mb-3 flex flex-wrap items-center justify-between gap-2">
          {title && <h2 className="text-base font-semibold text-heading">{title}</h2>}
          {actions}
        </header>
      )}
      {children}
    </section>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-bold text-heading">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </header>
  );
}

export function StateView({
  loading, error, empty, emptyText = "No hay registros.", children,
}: {
  loading?: boolean;
  error?: ApiError | null;
  empty?: boolean;
  emptyText?: string;
  children?: ReactNode;
}) {
  if (error) {
    const offline = error.code === "offline";
    const forbidden = error.status === 403;
    const Icon = offline ? WifiOff : forbidden ? ShieldOff : OctagonAlert;
    const text = offline
      ? "Sin conexión con el nodo HMI Lite. Los datos se actualizan cuando vuelva."
      : forbidden
        ? "Sin permiso para ver esta información."
        : error.message;
    return (
      <div role="alert" className="flex items-center gap-2 rounded-lg bg-danger-soft p-4 text-sm text-danger">
        <Icon size={18} aria-hidden="true" /> {text}
      </div>
    );
  }
  if (loading && empty) {
    return (
      <div role="status" className="flex items-center gap-2 p-4 text-sm text-muted">
        <Loader2 size={16} className="animate-spin" aria-hidden="true" /> Cargando…
      </div>
    );
  }
  if (empty) return <p className="p-4 text-sm text-muted">{emptyText}</p>;
  return <>{children}</>;
}

export function Pager({ count, page, size, onPage }: { count: number; page: number; size: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(count / size));
  return (
    <nav aria-label="Paginación" className="mt-3 flex items-center justify-between text-sm text-muted">
      <span>{count} registros</span>
      <span className="flex items-center gap-2">
        <Button disabled={page <= 1} onClick={() => onPage(page - 1)}>Anterior</Button>
        Página {page} de {pages}
        <Button disabled={page >= pages} onClick={() => onPage(page + 1)}>Siguiente</Button>
      </span>
    </nav>
  );
}

export function Modal({ title, onClose, children, footer }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const id = useId();
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    ref.current?.querySelector<HTMLElement>("input, select, textarea, button")?.focus();
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      previous?.focus();
    };
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-backdrop p-0 sm:items-center sm:p-4">
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby={id}
        className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-t-2xl bg-card p-5 shadow-xl sm:rounded-2xl">
        <header className="mb-4 flex items-center justify-between">
          <h2 id={id} className="text-lg font-semibold text-heading">{title}</h2>
          <button type="button" aria-label="Cerrar" onClick={onClose} className="ig-touch rounded-lg p-2 text-muted hover:bg-subtle">
            <X size={18} aria-hidden="true" />
          </button>
        </header>
        {children}
        {footer && <footer className="mt-5 flex flex-wrap justify-end gap-2">{footer}</footer>}
      </div>
    </div>
  );
}

export function Confirm({ title, text, confirm, danger, onConfirm, onClose }: {
  title: string; text: string; confirm: string; danger?: boolean; onConfirm: () => Promise<void>; onClose: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <Modal title={title} onClose={onClose} footer={
      <>
        <Button onClick={onClose}>Cancelar</Button>
        <Button variant={danger ? "danger" : "primary"} disabled={busy} onClick={async () => {
          setBusy(true);
          try {
            await onConfirm();
            onClose();
          } catch (exc) {
            setError((exc as ApiError).message);
            setBusy(false);
          }
        }}>{confirm}</Button>
      </>
    }>
      <p className="text-sm text-fg">{text}</p>
      {error && <p role="alert" className="mt-3 text-sm text-danger">{error}</p>}
    </Modal>
  );
}

export function Field({ label, error, hint, children }: { label: string; error?: string[]; hint?: string; children: (id: string) => ReactNode }) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-sm font-medium text-heading">{label}</label>
      {children(id)}
      {hint && <p className="text-xs text-muted">{hint}</p>}
      {error?.map((message) => <p key={message} className="text-xs text-danger">{message}</p>)}
    </div>
  );
}

export const inputClass =
  "ig-control w-full rounded-lg border border-line-strong bg-card px-3 text-fg focus:border-accent";

export function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-line text-xs uppercase tracking-wide text-muted">
          <tr>{head.map((h) => <th key={h} scope="col" className="px-3 py-2 font-semibold">{h}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-line">{children}</tbody>
      </table>
    </div>
  );
}

/** Tendencia simple en SVG, sin librerías: los valores numéricos de una serie. */
export function Sparkline({ points, label }: { points: number[]; label: string }) {
  if (points.length < 2) return <p className="text-sm text-muted">Aún no hay suficientes muestras para la tendencia.</p>;
  const width = 600;
  const height = 140;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const path = points
    .map((p, i) => `${i === 0 ? "M" : "L"}${((i / (points.length - 1)) * width).toFixed(1)},${(height - ((p - min) / span) * (height - 10) - 5).toFixed(1)}`)
    .join(" ");
  return (
    <figure>
      <svg viewBox={`0 0 ${width} ${height}`} className="h-36 w-full" preserveAspectRatio="none" role="img" aria-label={label}>
        <path d={path} fill="none" stroke="var(--ig-accent)" strokeWidth="2" />
      </svg>
      <figcaption className="flex justify-between text-xs text-muted">
        <span>Mín. {min.toLocaleString("es-CO", { maximumFractionDigits: 3 })}</span>
        <span>{points.length} muestras</span>
        <span>Máx. {max.toLocaleString("es-CO", { maximumFractionDigits: 3 })}</span>
      </figcaption>
    </figure>
  );
}
