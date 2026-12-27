import { BellRing, Maximize2, WifiOff } from "lucide-react";
import { useMemo, useState } from "react";
import type { Scalar, Screen, ScreenVersion, WritableTag } from "../api";
import { useSession } from "../App";
import { CommandDialog } from "../hmi/CommandDialog";
import { useLive } from "../hmi/live";
import { GridCanvas, WidgetView, cellStyle, isVisible, layoutTags } from "../hmi/widgets";
import { Badge, Button, Card, PageHeader, StateView, inputClass, navigate, useParams, useQuery } from "../ui";

interface Published {
  id: string;
  code: string;
  name: string;
  version: ScreenVersion;
}

/** Modo operador: solo lee la versión publicada y la anima con el canal en vivo. */
export function Operate() {
  const [params, setParams] = useParams();
  const screens = useQuery<{ results: Screen[] }>("/screens");
  const screenId = params.get("pantalla") ?? screens.data?.results.find((s) => s.published)?.id ?? null;
  const published = useQuery<Published>(screenId ? `/screens/${screenId}/published` : null, 30_000);
  const widgets = published.data?.version.layout?.widgets ?? [];
  const live = useLive(layoutTags(widgets));
  const options = (screens.data?.results ?? []).filter((s) => s.published);
  const summary = live.alarms?.summary;
  const me = useSession();
  // Sprint 14: tags con política publicada; el widget sin política queda en solo lectura.
  const policies = useQuery<{ results: WritableTag[] }>(me.can_command ? "/writable-tags" : null, 5000);
  const writable = useMemo(() => Object.fromEntries((policies.data?.results ?? []).map((t) => [t.tag_id, t])), [policies.data]);
  const [dialog, setDialog] = useState<{ tag: WritableTag; value?: Scalar } | null>(null);

  return (
    <>
      <PageHeader
        title={published.data ? published.data.name : "Operación"}
        subtitle={published.data ? `${published.data.code} · versión ${published.data.version.number}` : "Pantallas publicadas del nodo."}
        actions={
          <>
            {options.length > 1 && (
              <select aria-label="Elegir pantalla" className={`${inputClass} max-w-64`} value={screenId ?? ""} onChange={(e) => setParams({ pantalla: e.target.value })}>
                {options.map((s) => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}
              </select>
            )}
            {summary && (
              <Button icon={BellRing} onClick={() => navigate("/alarmas")}>
                {summary.active} activas · {summary.unacknowledged} sin reconocer
              </Button>
            )}
            <Button icon={Maximize2} onClick={() => document.documentElement.requestFullscreen?.().catch(() => undefined)}>Pantalla completa</Button>
          </>
        }
      />
      {!live.connected && (
        <p role="alert" className="mb-3 flex items-center gap-2 rounded-lg bg-danger-soft p-3 text-sm font-semibold text-danger">
          <WifiOff size={18} aria-hidden="true" /> Desconectado del nodo. Reintentando; los valores mostrados pueden estar viejos.
        </p>
      )}
      <StateView loading={screens.loading || published.loading} error={published.error ?? screens.error}
        empty={!screenId || !published.data} emptyText="No hay pantallas publicadas todavía.">
        {published.data && (
          <div className="overflow-x-auto rounded-xl border border-line bg-canvas p-1">
            <GridCanvas rows={published.data.version.layout!.rows} className="min-w-[720px]">
              {[...widgets].sort((a, b) => (a.z ?? 0) - (b.z ?? 0)).map((widget) => {
                const ctx = {
                  values: live.values, alarms: live.alarms, stale: !live.connected, writable,
                  onCommand: (tag: WritableTag, value?: Scalar) => setDialog({ tag, value }),
                };
                if (!isVisible(widget, ctx)) return null;
                return <div key={widget.id} style={cellStyle(widget)} className="min-w-0"><WidgetView widget={widget} ctx={ctx} /></div>;
              })}
            </GridCanvas>
          </div>
        )}
      </StateView>
      {dialog && <CommandDialog key={dialog.tag.tag_id} tag={dialog.tag} initial={dialog.value} onClose={() => { setDialog(null); policies.reload(); }} />}
      {live.alarms && live.alarms.summary.not_evaluable > 0 && (
        <Card><Badge tone="neutral">{live.alarms.summary.not_evaluable} alarmas sin dato confiable</Badge></Card>
      )}
    </>
  );
}

