import { Trash2 } from "lucide-react";
import type { TrendResult } from "../api";
import { TagPicker, useTagNames } from "../hmi/TagPicker";
import { TrendChart } from "../hmi/widgets";
import { Button, Card, Field, PageHeader, StateView, inputClass, useParams, useQuery } from "../ui";

const RANGES = [
  { key: "15m", label: "15 minutos", ms: 15 * 60_000 },
  { key: "1h", label: "1 hora", ms: 3_600_000 },
  { key: "8h", label: "8 horas", ms: 8 * 3_600_000 },
  { key: "24h", label: "24 horas", ms: 24 * 3_600_000 },
  { key: "7d", label: "7 días", ms: 7 * 24 * 3_600_000 },
];

/** Tendencias históricas: hasta 8 tags numéricos y hasta la retención del nodo (7 días). */
export function Trends() {
  const [params, setParams] = useParams();
  const tags = (params.get("tags") ?? "").split(",").filter(Boolean);
  const range = RANGES.find((r) => r.key === params.get("rango")) ?? RANGES[1];
  const [names, remember] = useTagNames(tags);
  // La consulta se redondea al minuto para no pedir al nodo en cada render.
  const minute = Math.floor(Date.now() / 60_000) * 60_000;
  const query = tags.length
    ? `/trends?${new URLSearchParams({ tags: tags.join(","), from: new Date(minute - range.ms).toISOString(), to: new Date(minute + 60_000).toISOString() })}`
    : null;
  const { data, error, loading } = useQuery<TrendResult>(query, 60_000);
  return (
    <>
      <PageHeader title="Tendencias" subtitle="Historia de los tags guardada en el nodo. Cada punto resume un tramo con su mínimo, máximo y promedio." />
      <div className="grid gap-4 lg:grid-cols-[300px_minmax(0,1fr)]">
        <Card title="Tags y rango">
          <div className="grid gap-3">
            <Field label="Rango">
              {(id) => (
                <select id={id} className={inputClass} value={range.key} onChange={(e) => setParams({ rango: e.target.value })}>
                  {RANGES.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
                </select>
              )}
            </Field>
            <ul className="grid gap-1">
              {tags.map((t) => (
                <li key={t} className="flex items-center justify-between rounded bg-subtle px-2 py-1 text-sm">
                  {names[t]?.code ?? t}
                  <Button variant="ghost" aria-label="Quitar tag" icon={Trash2} onClick={() => setParams({ tags: tags.filter((x) => x !== t).join(",") })} />
                </li>
              ))}
            </ul>
            {tags.length < 8 && (
              <Field label="Agregar tag" hint={`${tags.length} de 8 tags numéricos.`}>
                {(id) => <TagPicker id={id} value={undefined} types={["int", "float"]} names={names} onRemember={remember} allowEmpty
                  onChange={(t) => t && !tags.includes(t) && setParams({ tags: [...tags, t].join(",") })} />}
              </Field>
            )}
          </div>
        </Card>
        <Card title={data ? `Tramos de ${data.bucket_s} s` : "Tendencia"}>
          <StateView loading={loading && !!query} error={error} empty={!query || !data} emptyText="Elige al menos un tag numérico.">
            {data && <TrendChart data={data} height={320} />}
          </StateView>
        </Card>
      </div>
    </>
  );
}

