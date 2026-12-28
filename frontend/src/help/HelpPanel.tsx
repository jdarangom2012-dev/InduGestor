import { useId, useState } from "react";
import { ArrowRight, CircleHelp } from "lucide-react";
import { TextInput } from "../components/form/Form";
import { Modal } from "../components/Modal";
import { href, isRoute } from "../router";
import type { OpenHelp } from "./HelpProvider";
import { screenHelp, searchHelp } from "./lookup";
import type { Help } from "./target";

function Entries({ title, items }: { title: string; items: Help[] }) {
  if (items.length === 0) return null;
  return (
    <section>
      <h3 className="text-sm font-semibold text-heading">{title}</h3>
      <dl className="mt-2 divide-y divide-line rounded-xl border border-line">
        {items.map(({ label, text }) => (
          <div key={label} className="px-4 py-3 text-sm">
            <dt className="font-medium text-fg">{label}</dt>
            <dd className="mt-0.5 text-muted">{text}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function Results({ query }: { query: string }) {
  const results = searchHelp(query);
  if (results.length === 0) return <p role="status" className="text-sm text-muted">Sin resultados. Prueba con otra palabra.</p>;
  return (
    <ul className="space-y-5">
      {results.map(({ route, screen, matches }) => (
        <li key={route}>
          <h3 className="flex flex-wrap items-center justify-between gap-2 text-sm font-semibold text-heading">
            {screen.titulo}
            {/* Las rutas de grupo, como /catalogos, no son una pantalla. */}
            {isRoute(route) && (
              <a href={href(route)} className="inline-flex items-center gap-1 text-accent-text hover:underline">Ir a la pantalla<ArrowRight size={14} aria-hidden="true" /></a>
            )}
          </h3>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-muted">{screen.puntos.map((p) => <li key={p}>{p}</li>)}</ul>
          {matches.length > 0 && (
            <dl className="mt-2 space-y-1 text-sm">
              {matches.map(([label, text]) => <div key={label + text}><dt className="inline font-medium text-fg">{label}: </dt><dd className="inline text-muted">{text}</dd></div>)}
            </dl>
          )}
        </li>
      ))}
    </ul>
  );
}

/** Ayuda de donde está el usuario, con búsqueda en toda la ayuda. */
export function HelpPanel({ route, help, onClose }: { route: string; help: OpenHelp; onClose: () => void }) {
  const [query, setQuery] = useState("");
  const searchId = useId();
  const screen = screenHelp(route);
  const { current } = help;
  return (
    <Modal title={`Ayuda · ${screen?.titulo ?? "InduGestor"}`} description={help.form ? `Formulario abierto: ${help.form}` : "F1 abre esta ayuda desde cualquier pantalla."} onClose={onClose}>
      <div className="space-y-6 px-5 py-5 sm:px-6">
        <div>
          <label htmlFor={searchId} className="mb-1.5 block text-sm font-medium text-fg">Buscar en toda la ayuda</label>
          <TextInput id={searchId} type="search" data-autofocus value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Por ejemplo: lote, turno, receta" />
        </div>
        {query.trim() ? <Results query={query} /> : (
          <>
            {current && (
              <section className="rounded-xl border border-accent bg-accent-soft px-4 py-3">
                <h3 className="flex items-center gap-2 text-sm font-semibold text-heading"><CircleHelp size={16} aria-hidden="true" />Estás en «{current.label}»</h3>
                <p className="mt-1 text-sm text-fg">{current.text}</p>
              </section>
            )}
            {screen && (
              <section>
                <h3 className="text-sm font-semibold text-heading">Para qué sirve esta pantalla</h3>
                <ul className="mt-2 list-disc space-y-2 pl-5 text-sm text-fg">{screen.puntos.map((p) => <li key={p}>{p}</li>)}</ul>
              </section>
            )}
            <Entries title={help.form ? "Campos del formulario" : "Campos y filtros"} items={help.fields} />
            <Entries title="Botones" items={help.actions} />
          </>
        )}
      </div>
    </Modal>
  );
}
