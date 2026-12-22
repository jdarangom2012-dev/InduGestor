import { FIELD_LABEL, type Comparison, type DiffRow } from "../../api/recipes";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { StatusBadge } from "../../components/StatusBadge";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href } from "../../router";
import { useCaps } from "../catalog/common";
import { NoAccess } from "../security/common";
import { HashText, RecipesLayout, VersionBadge, formatDay, formatQty } from "./common";

const ROUTE = "/recetas/comparar";
const CHANGE = {
  added: { label: "Agregado", tone: "success" },
  removed: { label: "Quitado", tone: "danger" },
  changed: { label: "Cambiado", tone: "warning" },
  unchanged: { label: "Igual", tone: "neutral" },
} as const;

const show = (value: unknown) => {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Sí" : "No";
  if (typeof value === "string" && /^-?\d+\.\d+$/.test(value)) return formatQty(value);
  return String(value);
};

/** Comparador de dos versiones de la misma receta. Muestra diferencias; no decide nada. */
export function Compare({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const base = params.get("base") ?? "";
  const other = params.get("otra") ?? "";
  const result = useApi<Comparison>(caps.view_recipes && base && other ? `/recipe-versions/${base}/compare/?other=${encodeURIComponent(other)}` : null);
  const c = result.data;
  const layout = { route: ROUTE, title: "Comparar versiones" } as const;
  if (!caps.view_recipes) return <RecipesLayout {...layout} description="Recetas y fórmulas."><NoAccess /></RecipesLayout>;
  if (!base || !other) return <RecipesLayout {...layout} description="Elige dos versiones desde el detalle de una versión."><StateView state="empty" description="Abre una versión y usa «Comparar»." /></RecipesLayout>;
  const crumbs = c ? [{ label: c.base.recipe.code, route: "/recetas" as const, params: { ver: c.base.recipe.id } }] : [];
  return (
    <RecipesLayout {...layout} crumbs={crumbs} description={c ? `${c.base.recipe.code} · ${c.base.recipe.name}` : "Cargando la comparación…"}>
      {result.error && <ApiErrorView error={result.error} onRetry={result.reload} />}
      {!c && !result.error && <StateView state="loading" />}
      {c && (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-2">
            {[c.base, c.other].map((v, index) => (
              <a key={v.id} href={href("/recetas/version", { id: v.id })} className="rounded-2xl border border-line bg-card px-5 py-4 shadow-sm hover:border-accent">
                <p className="text-xs font-medium text-muted">{index === 0 ? "Versión base" : "Versión comparada"}</p>
                <p className="mt-1 flex items-center gap-2 text-lg font-semibold">v{v.version_no} <VersionBadge status={v.status} /></p>
                <p className="mt-1 text-sm text-muted">{formatDay(v.effective_from)} → {formatDay(v.effective_to)}</p>
                <p className="mt-1 text-xs"><HashText hash={v.content_hash} /></p>
              </a>
            ))}
          </div>
          <p role="status" className="rounded-xl border border-line bg-subtle/60 px-4 py-3 text-sm">
            {c.same_content
              ? "Mismo contenido productivo: los hashes coinciden."
              : `Diferencias: cabecera ${c.summary.header}, líneas ${c.summary.lines}, materiales ${c.summary.materials}, parámetros ${c.summary.parameters}, adjuntos ${c.summary.attachments}.`}
          </p>
          <Section title="Cabecera" empty="Sin diferencias en la cabecera.">
            {c.header.length > 0 && (
              <Table head={["Campo", "Base", "Comparada"]}>
                {c.header.map((h) => (
                  <tr key={h.field} className="border-t border-line">
                    <td className="px-4 py-2">{FIELD_LABEL[h.field] ?? h.field}</td>
                    <td className="px-4 py-2">{show(h.before)}</td>
                    <td className="px-4 py-2 font-semibold">{show(h.after)}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Section>
          <DiffSection title="Líneas por número" rows={c.lines} keyName="line_no" keyLabel="Línea" />
          <DiffSection title="Totales por material" rows={c.materials} keyName="material" keyLabel="Material" />
          <DiffSection title="Parámetros" rows={c.parameters} keyName="code" keyLabel="Código" />
          <DiffSection title="Adjuntos" rows={c.attachments} keyName="sha256" keyLabel="SHA-256" />
        </div>
      )}
    </RecipesLayout>
  );
}

function Section({ title, empty, children }: { title: string; empty: string; children: React.ReactNode }) {
  return (
    <section aria-label={title} className="rounded-2xl border border-line bg-card px-5 py-5 shadow-sm sm:px-6">
      <h2 className="text-lg font-semibold text-heading">{title}</h2>
      {children || <p className="mt-2 text-sm text-muted">{empty}</p>}
    </section>
  );
}

function Table({ head, children }: { head: string[]; children: React.ReactNode }) {
  return (
    <div className="mt-3 overflow-x-auto rounded-xl border border-line">
      <table className="w-full min-w-[40rem] text-left text-sm">
        <thead className="bg-subtle/60 text-xs uppercase tracking-wide text-muted">
          <tr>{head.map((h) => <th key={h} scope="col" className="px-4 py-2">{h}</th>)}</tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

const describe = (data: Record<string, unknown> | null, fields: string[]) => {
  if (!data) return "—";
  const keys = fields.length ? fields : Object.keys(data).filter((k) => ["material", "quantity", "uom", "name", "target", "file_name"].includes(k));
  return keys.map((k) => `${FIELD_LABEL[k] ?? k}: ${show(data[k])}`).join(" · ");
};

function DiffSection<K extends string>({ title, rows, keyName, keyLabel }: { title: string; rows: DiffRow<K>[]; keyName: K; keyLabel: string }) {
  const changed = rows.filter((r) => r.change !== "unchanged");
  return (
    <Section title={title} empty={rows.length ? "Sin diferencias." : "Sin registros en ninguna de las dos versiones."}>
      {changed.length > 0 && (
        <Table head={[keyLabel, "Cambio", "Base", "Comparada"]}>
          {changed.map((r) => (
            <tr key={String(r[keyName])} className="border-t border-line align-top">
              <td className="px-4 py-2 font-technical break-all">{keyName === "sha256" ? `${String(r[keyName]).slice(0, 12)}…` : String(r[keyName])}</td>
              <td className="px-4 py-2"><StatusBadge tone={CHANGE[r.change].tone}>{CHANGE[r.change].label}</StatusBadge></td>
              <td className="px-4 py-2">{describe(r.before, r.change === "changed" ? r.fields : [])}</td>
              <td className="px-4 py-2 font-medium">{describe(r.after, r.change === "changed" ? r.fields : [])}</td>
            </tr>
          ))}
        </Table>
      )}
    </Section>
  );
}
