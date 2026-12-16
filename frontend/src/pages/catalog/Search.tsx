import { useEffect, useState, type FormEvent } from "react";
import { Search as SearchIcon } from "lucide-react";
import type { SearchResult } from "../../api/catalog";
import { ActiveBadge } from "../../components/data/ActiveBadge";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, Select, TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { NoAccess } from "../security/common";
import { CatalogLayout, CompanySelect, useCaps, useCompany } from "./common";

const ROUTE = "/catalogos/busqueda" as const;
const MATCH = { code: "Código", name: "Nombre", alternate_code: "Código alterno" } as const;

/** Búsqueda unificada por código, nombre o código alterno vigente (hasta 50 resultados). */
export function Search({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const q = params.get("q") ?? "";
  const type = params.get("tipo") ?? "all";
  const inactive = params.get("inactivos") === "1";
  const [text, setText] = useState(q);
  useEffect(() => setText(q), [q]);
  const valid = q.trim().length >= 2;
  const query = new URLSearchParams({ company: company.id, q, type });
  if (inactive) query.set("include_inactive", "true");
  const result = useApi<SearchResult>(caps.view_catalog && company.id && valid ? `/catalog/search/?${query.toString()}` : null, company.version);
  if (!caps.view_catalog) return <CatalogLayout route={ROUTE} title="Búsqueda" description="Búsqueda unificada."><NoAccess /></CatalogLayout>;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    updateParams({ q: text.trim() });
  };
  return (
    <CatalogLayout route={ROUTE} title="Búsqueda" description="Encuentra materiales y productos por código, nombre o código alterno vigente.">
      <form role="search" aria-label="Buscar en el catálogo" onSubmit={submit} className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:flex lg:flex-wrap lg:items-end">
        <CompanySelect value={company.id} companies={company.companies} />
        <label className="block lg:w-80">
          <span className="mb-1.5 block text-sm font-medium text-fg">Texto (2 a 100 caracteres)</span>
          <TextInput type="search" value={text} maxLength={100} onChange={(event) => setText(event.target.value)} placeholder="Código, nombre o EAN" />
        </label>
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium text-fg">Tipo</span>
          <Select value={type} onChange={(event) => updateParams({ tipo: event.target.value === "all" ? null : event.target.value })}>
            <option value="all">Todos</option>
            <option value="material">Materiales</option>
            <option value="product">Productos</option>
          </Select>
        </label>
        <label className="flex min-h-11 items-center gap-2 text-sm">
          <input type="checkbox" checked={inactive} onChange={(event) => updateParams({ inactivos: event.target.checked ? "1" : null })} className="h-5 w-5" />
          Incluir inactivos
        </label>
        <Button type="submit" disabled={text.trim().length < 2}><SearchIcon size={17} aria-hidden="true" />Buscar</Button>
      </form>
      <section aria-label="Resultados" aria-busy={result.loading} className="rounded-2xl border border-line bg-card shadow-sm">
        {!valid && <StateView state="empty" title="Escribe al menos 2 caracteres" description="Busca por código, nombre o código alterno." />}
        {valid && result.error && <ApiErrorView error={result.error} onRetry={result.reload} />}
        {valid && !result.error && result.loading && !result.data && <StateView state="loading" />}
        {valid && !result.error && result.data && result.data.results.length === 0 && <StateView state="empty" description="Sin coincidencias en esta empresa." />}
        {valid && !result.error && result.data && result.data.results.length > 0 && (
          <>
            <ul className="divide-y divide-line">
              {result.data.results.map((item) => (
                <li key={`${item.type}-${item.id}`}>
                  <a href={href(item.type === "material" ? "/catalogos/materiales" : "/catalogos/productos", { empresa: company.id, ver: item.id })} className="flex flex-wrap items-center gap-3 px-5 py-3 hover:bg-subtle">
                    <span className="rounded-md bg-subtle px-2 py-0.5 text-xs font-semibold text-muted">{item.type === "material" ? "Material" : "Producto"}</span>
                    <span className="min-w-0 flex-1"><span className="font-technical">{item.code}</span> · {item.name}<small className="block text-muted">Coincide en {MATCH[item.match.field].toLowerCase()}: <span className="font-technical">{item.match.value}</span></small></span>
                    {!item.is_active && <ActiveBadge active={false} />}
                  </a>
                </li>
              ))}
            </ul>
            {result.data.truncated && <p className="border-t border-line px-5 py-3 text-sm text-muted">Se muestran los primeros {result.data.limit} resultados. Precisa la búsqueda para ver otros.</p>}
          </>
        )}
      </section>
    </CatalogLayout>
  );
}
