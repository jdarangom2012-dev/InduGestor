import type { ReactNode } from "react";
import { Factory, ShieldCheck, Workflow } from "lucide-react";
import { ThemeSwitcher } from "../components/ThemeSwitcher";

/** Diseño de las pantallas de acceso: panel de marca (desde 1024 px) + formulario. */
export function AuthLayout({ title, subtitle, children }: { title: string; subtitle?: string; children: ReactNode }) {
  return (
    <div className="grid min-h-screen bg-canvas lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
      <aside className="relative hidden overflow-hidden bg-nav px-12 py-12 text-white lg:flex lg:flex-col">
        <img src="/brand/indugestor-logo-inverse.svg" alt="InduGestor MES" className="h-14 w-auto self-start" />
        <div className="my-auto max-w-md">
          <h2 className="text-3xl font-bold leading-tight">Tu planta, en tiempo real y bajo control.</h2>
          <p className="mt-4 text-base text-slate-300">Órdenes, batches, calidad y paros en un solo lugar, para todas tus plantas.</p>
          <ul className="mt-10 space-y-5 text-sm text-slate-200">
            <li className="flex items-center gap-3"><Factory size={20} className="text-teal-300" aria-hidden="true" />Multiempresa y multisede</li>
            <li className="flex items-center gap-3"><Workflow size={20} className="text-teal-300" aria-hidden="true" />Conectado a tus PLC mediante HMI Lite</li>
            <li className="flex items-center gap-3"><ShieldCheck size={20} className="text-teal-300" aria-hidden="true" />Accesos por rol y auditoría de cada acción</li>
          </ul>
        </div>
        <p className="text-xs text-slate-400">© {new Date().getFullYear()} InduGestor MES</p>
        {/* Detalle geométrico de la marca */}
        <div className="pointer-events-none absolute -bottom-24 -right-24 h-80 w-80 rotate-12 rounded-[3rem] border-[28px] border-white/5" aria-hidden="true" />
      </aside>

      <main id="main" tabIndex={-1} className="flex min-h-screen flex-col px-5 py-6 focus:outline-none sm:px-10">
        <div className="flex items-center justify-between">
          <img src="/brand/indugestor-logo.svg" alt="InduGestor MES" className="h-9 w-auto lg:invisible dark:hidden" />
          <img src="/brand/indugestor-logo-inverse.svg" alt="InduGestor MES" className="hidden h-9 w-auto lg:invisible dark:block" />
          <ThemeSwitcher compact />
        </div>
        <div className="mx-auto my-auto w-full max-w-md py-10">
          <h1 className="text-2xl font-bold tracking-tight text-heading sm:text-3xl">{title}</h1>
          {subtitle && <p className="mt-2 text-sm text-muted">{subtitle}</p>}
          <div className="mt-8">{children}</div>
        </div>
      </main>
    </div>
  );
}
