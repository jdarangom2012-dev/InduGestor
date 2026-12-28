import { useId, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import { AlertCircle } from "lucide-react";

/**
 * Sistema de formularios responsive.
 * - Móvil: una columna, controles de ancho completo y botones apilados.
 * - Desde 640 px: rejilla de 6 columnas; cada campo indica cuántas ocupa con `span`.
 * - Los campos con error usan aria-invalid y aria-describedby.
 */
type Span = 2 | 3 | 4 | 6;
const spanClass: Record<Span, string> = {
  2: "sm:col-span-3 lg:col-span-2",
  3: "sm:col-span-3",
  4: "sm:col-span-6 lg:col-span-4",
  6: "sm:col-span-6",
};

export function FormSection({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <section className="grid gap-x-8 gap-y-5 border-b border-line px-5 py-6 last:border-b-0 sm:px-6 lg:grid-cols-[minmax(0,15rem)_minmax(0,1fr)]">
      <div>
        <h2 className="text-base font-semibold text-heading">{title}</h2>
        {description && <p className="mt-1 text-sm text-muted">{description}</p>}
      </div>
      <div className="grid grid-cols-1 gap-x-4 gap-y-5 sm:grid-cols-6">{children}</div>
    </section>
  );
}

type FieldProps = {
  label: string;
  span?: Span;
  hint?: string;
  error?: string;
  required?: boolean;
  children: (ids: { id: string; describedBy?: string; invalid: boolean }) => ReactNode;
};

export function Field({ label, span = 3, hint, error, required, children }: FieldProps) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;
  return (
    <div data-help={label} className={`col-span-1 min-w-0 ${spanClass[span]}`}>
      <label htmlFor={id} className="mb-1.5 block text-sm font-medium text-fg">
        {label}
        {required ? <span className="text-danger" aria-hidden="true"> *</span> : <span className="font-normal text-muted"> (opcional)</span>}
      </label>
      {children({ id, describedBy, invalid: Boolean(error) })}
      {hint && !error && <p id={hintId} className="mt-1.5 text-xs text-muted">{hint}</p>}
      {error && (
        <p id={errorId} className="mt-1.5 flex items-start gap-1.5 text-xs font-medium text-danger">
          <AlertCircle size={14} className="mt-px shrink-0" aria-hidden="true" />
          {error}
        </p>
      )}
    </div>
  );
}

const controlBase =
  "ig-control block w-full min-w-0 rounded-lg border bg-card px-3 text-fg placeholder:text-muted/80 transition-colors focus:outline-none focus-visible:outline-none focus:ring-3 focus:ring-accent/30 disabled:cursor-not-allowed disabled:bg-subtle disabled:text-muted";
const controlState = (invalid: boolean) => (invalid ? "border-danger focus:border-danger" : "border-line-strong focus:border-accent");

type ControlExtras = { invalid?: boolean };

export function TextInput({ invalid = false, className = "", ...props }: InputHTMLAttributes<HTMLInputElement> & ControlExtras) {
  return <input {...props} aria-invalid={invalid || undefined} className={`${controlBase} ${controlState(invalid)} ${className}`} />;
}

export function Select({ invalid = false, className = "", children, ...props }: SelectHTMLAttributes<HTMLSelectElement> & ControlExtras) {
  return (
    <select {...props} aria-invalid={invalid || undefined} className={`${controlBase} ${controlState(invalid)} pr-8 ${className}`}>
      {children}
    </select>
  );
}

export function TextArea({ invalid = false, className = "", ...props }: TextareaHTMLAttributes<HTMLTextAreaElement> & ControlExtras) {
  return <textarea {...props} aria-invalid={invalid || undefined} className={`${controlBase} ${controlState(invalid)} min-h-28 py-2.5 ${className}`} />;
}

/** Interruptor accesible (checkbox con role="switch"). */
export function Switch({ label, description, checked, onChange }: { label: string; description?: string; checked: boolean; onChange: (value: boolean) => void }) {
  const id = useId();
  return (
    <div data-help={label} className="col-span-1 flex items-start justify-between gap-4 sm:col-span-6">
      <label htmlFor={id} className="min-w-0 cursor-pointer">
        <span className="block text-sm font-medium text-fg">{label}</span>
        {description && <span className="mt-0.5 block text-xs text-muted">{description}</span>}
      </label>
      <input
        id={id}
        type="checkbox"
        role="switch"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        className="ig-touch relative h-6 w-11 shrink-0 cursor-pointer appearance-none rounded-full bg-line-strong transition-colors before:absolute before:left-0.5 before:top-0.5 before:h-5 before:w-5 before:rounded-full before:bg-white before:shadow before:transition-transform checked:bg-accent checked:before:translate-x-5 [@media(pointer:coarse)]:min-h-6"
      />
    </div>
  );
}

/** Botones del formulario: apilados y a todo el ancho en móvil, alineados a la derecha desde 640 px. */
export function FormActions({ children }: { children: ReactNode }) {
  return <div className="flex flex-col-reverse gap-3 border-t border-line bg-subtle/60 px-5 py-4 sm:flex-row sm:justify-end sm:px-6">{children}</div>;
}

type ButtonProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "ghost" };
export function Button({ variant = "primary", className = "", ...props }: ButtonProps) {
  const styles = {
    primary: "bg-accent text-on-accent hover:bg-accent-hover",
    secondary: "border border-line-strong bg-card text-fg hover:bg-subtle",
    ghost: "text-accent-text hover:bg-accent-soft",
  }[variant];
  return (
    <button
      {...props}
      className={`ig-touch inline-flex min-h-11 items-center justify-center gap-2 rounded-lg px-4 text-sm font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-60 ${styles} ${className}`}
    />
  );
}
