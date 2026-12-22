import type { Eligible, Ref } from "../../api/recipes";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { TextInput } from "../../components/form/Form";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { Picker } from "../assets/common";
import { CompanySelect, useCaps, useCompany } from "../catalog/common";
import { FilterBar, NoAccess } from "../security/common";
import { HashText, RecipesLayout, VersionBadge, formatDay, formatQty } from "./common";

const ROUTE = "/recetas/elegibles";

/** Versiones aprobadas y vigentes de un producto en una fecha: las que podrá usar una orden (Sprint 06). */
export function EligibleVersions({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const product = params.get("producto") ?? "";
  const day = params.get("fecha") ?? "";
  const result = useApi<Eligible>(caps.view_recipes && product ? `/catalog/products/${product}/eligible-recipe-versions/${day ? `?date=${encodeURIComponent(day)}` : ""}` : null);
  const layout = { route: ROUTE, title: "Versiones elegibles" } as const;
  if (!caps.view_recipes) return <RecipesLayout {...layout} description="Recetas y fórmulas."><NoAccess /></RecipesLayout>;
  const data = result.data;
  return (
    <RecipesLayout {...layout} description="Versiones aprobadas de un producto cuya vigencia incluye la fecha. Sin fecha se usa la fecha actual de la empresa.">
      <FilterBar label="Consultar versiones elegibles">
        <CompanySelect value={company.id} companies={company.companies} />
        <div className="block min-w-64">
          <span className="mb-1.5 block text-sm font-medium text-fg">Producto</span>
          <Picker<Ref>
            id="eligible-product"
            path={company.id ? `/catalog/products/?company=${company.id}&ordering=code` : null}
            value={product}
            current={data ? `${data.product.code} · ${data.product.name}` : undefined}
            onChange={(value) => updateParams({ producto: value })}
            empty="Elige un producto"
            searchLabel="Buscar producto"
          />
        </div>
        <label className="block">
          <span className="mb-1.5 block text-sm font-medium text-fg">Fecha</span>
          <TextInput type="date" value={day} onChange={(e) => updateParams({ fecha: e.target.value })} />
        </label>
      </FilterBar>
      {!product && <StateView state="empty" description="Elige un producto para ver sus versiones elegibles." />}
      {product && result.error && <ApiErrorView error={result.error} onRetry={result.reload} />}
      {product && !data && !result.error && <StateView state="loading" />}
      {data && (
        <section aria-label="Versiones elegibles" className="space-y-3">
          <p className="text-sm text-muted">{data.product.code} · {data.product.name} · {formatDay(data.date)}</p>
          {data.results.length === 0 ? <StateView state="empty" description="No hay versiones aprobadas vigentes en esa fecha." /> : (
            <ul className="space-y-2">
              {data.results.map((v) => (
                <li key={v.id}>
                  <a href={href("/recetas/version", { id: v.id })} className="block rounded-xl border border-line bg-card px-4 py-3 text-sm shadow-sm hover:border-accent">
                    <span className="flex flex-wrap items-center gap-2 font-semibold">{v.recipe.code} · v{v.version_no} <VersionBadge status={v.status} /> <span className="font-normal text-muted">{v.recipe.recipe_type.name}</span></span>
                    <span className="mt-1 block text-muted">{formatQty(v.base_quantity)} {v.base_uom.symbol} · {formatDay(v.effective_from)} → {formatDay(v.effective_to)}</span>
                    <span className="mt-1 block text-xs"><HashText hash={v.content_hash} /></span>
                  </a>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </RecipesLayout>
  );
}
