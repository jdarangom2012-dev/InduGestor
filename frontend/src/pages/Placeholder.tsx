import { Construction } from "lucide-react";
import { href } from "../router";

export function Placeholder({ title }: { title: string }) {
  return (
    <div className="grid place-items-center rounded-2xl border border-dashed border-line-strong bg-card px-6 py-16 text-center">
      <Construction size={32} className="text-accent-text" aria-hidden="true" />
      <h1 className="mt-4 text-xl font-bold text-heading">{title}</h1>
      <p className="mt-2 max-w-md text-sm text-muted">Este módulo está planificado en el cronograma 2027 y todavía no tiene pantallas.</p>
      <a href={href("/")} className="mt-6 inline-flex min-h-11 items-center rounded-xl bg-accent px-4 text-sm font-semibold text-on-accent hover:bg-accent-hover">Volver al resumen</a>
    </div>
  );
}
