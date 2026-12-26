import { useEffect, useState } from "react";
import { QUALITY, REASONS, api, formatValue, type Device, type Page, type Quality, type Value } from "../api";
import { Badge, Button, Card, PageHeader, Pager, Sparkline, StateView, Table, inputClass, useParams, useQuery } from "../ui";

export function Values() {
  const [params, setParams] = useParams();
  const page = Number(params.get("page") ?? "1");
  const devices = useQuery<Page<Device>>("/devices?page_size=200");
  const query = new URLSearchParams({ page: String(page), page_size: "50" });
  for (const key of ["device", "quality", "q"]) if (params.get(key)) query.set(key, params.get(key)!);
  const { data, error, loading } = useQuery<Page<Value>>(`/values/latest?${query}`, 1000);
  const selected = params.get("tag");

  return (
    <>
      <PageHeader title="Valores en vivo" subtitle="Valores del nodo. Siguen actualizándose aunque el MES esté desconectado." />
      <div className="grid gap-4">
        {selected && <Trend tagId={selected} onClose={() => setParams({ tag: null })} />}
        <Card>
          <div className="mb-3 flex flex-wrap gap-2">
            <input aria-label="Buscar tag" placeholder="Buscar tag" className={`${inputClass} max-w-xs`}
              defaultValue={params.get("q") ?? ""} onChange={(e) => setParams({ q: e.target.value })} />
            <select aria-label="Filtrar por dispositivo" className={`${inputClass} max-w-56`} value={params.get("device") ?? ""}
              onChange={(e) => setParams({ device: e.target.value })}>
              <option value="">Todos los dispositivos</option>
              {devices.data?.results.map((d) => <option key={d.id} value={d.id}>{d.code}</option>)}
            </select>
            <select aria-label="Filtrar por calidad" className={`${inputClass} max-w-48`} value={params.get("quality") ?? ""}
              onChange={(e) => setParams({ quality: e.target.value })}>
              <option value="">Todas las calidades</option>
              {(Object.keys(QUALITY) as Quality[]).map((q) => <option key={q} value={q}>{QUALITY[q].label}</option>)}
            </select>
          </div>
          <StateView loading={loading} error={error} empty={!data || data.results.length === 0} emptyText="No hay tags con estos filtros.">
            {data && (
              <>
                <Table head={["Tag", "Dispositivo", "Valor", "Calidad", "Motivo", "Antigüedad", ""]}>
                  {data.results.map((v) => (
                    <tr key={v.tag_id}>
                      <td className="px-3 py-2"><span className="font-medium">{v.tag_code}</span><br /><span className="text-xs text-muted">{v.tag_name}</span></td>
                      <td className="px-3 py-2">{v.device_code}</td>
                      <td className="px-3 py-2 font-technical">{formatValue(v.value, v.unit)}</td>
                      <td className="px-3 py-2"><Badge tone={QUALITY[v.quality].tone}>{QUALITY[v.quality].label}</Badge></td>
                      <td className="px-3 py-2 text-muted">{v.reason ? (REASONS[v.reason] ?? v.reason) : "—"}</td>
                      <td className="px-3 py-2 text-muted">{v.age_ms === null ? "—" : `${(v.age_ms / 1000).toFixed(1)} s`}</td>
                      <td className="px-3 py-2"><Button variant="ghost" onClick={() => setParams({ tag: v.tag_id })}>Tendencia</Button></td>
                    </tr>
                  ))}
                </Table>
                <Pager count={data.count} page={page} size={50} onPage={(p) => setParams({ page: String(p) })} />
              </>
            )}
          </StateView>
        </Card>
      </div>
    </>
  );
}

/** Tendencia: muestras guardadas y luego el flujo local (Server-Sent Events). */
function Trend({ tagId, onClose }: { tagId: string; onClose: () => void }) {
  const [points, setPoints] = useState<number[]>([]);
  const [last, setLast] = useState<Value | null>(null);
  useEffect(() => {
    let alive = true;
    api<{ results: { value: unknown }[] }>(`/samples?tag=${encodeURIComponent(tagId)}&limit=300`).then((data) => {
      if (alive) setPoints(data.results.map((s) => Number(s.value)).filter((n) => Number.isFinite(n)));
    }).catch(() => undefined);
    const source = new EventSource(`/api/local/v1/values/stream?tags=${encodeURIComponent(tagId)}`);
    source.addEventListener("values", (event) => {
      const items = JSON.parse((event as MessageEvent).data) as Value[];
      for (const item of items) {
        setLast(item);
        const n = typeof item.value === "boolean" ? Number(item.value) : Number(item.value);
        if (Number.isFinite(n)) setPoints((prev) => [...prev.slice(-299), n]);
      }
    });
    return () => {
      alive = false;
      source.close();
    };
  }, [tagId]);
  return (
    <Card title={last ? `Tendencia de ${last.tag_code}` : "Tendencia"} actions={<Button onClick={onClose}>Cerrar</Button>}>
      {last && (
        <p className="mb-2 text-sm">
          Último valor: <strong className="font-technical">{formatValue(last.value, last.unit)}</strong>{" "}
          <Badge tone={QUALITY[last.quality].tone}>{QUALITY[last.quality].label}</Badge>
        </p>
      )}
      <Sparkline points={points} label="Tendencia del tag seleccionado" />
    </Card>
  );
}
