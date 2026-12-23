import { useState } from "react";
import { Copy, Pencil, Plus, Power, Rocket } from "lucide-react";
import { api } from "../../api/client";
import { CONFLICT_LABEL, SEQUENCE_STATUS_LABEL, type Conflict, type Order, type Page, type Ref, type Sequence, type SequenceStatus } from "../../api/orders";
import { formatDateTime } from "../../api/security";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, Select, TextInput } from "../../components/form/Form";
import { StatusBadge } from "../../components/StatusBadge";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { PlantSelect, RecordForm, usePlant, useNotice } from "../assets/common";
import { CompanySelect, fieldError, useCaps, useCompany } from "../catalog/common";
import { formatQty } from "../recipes/common";
import { FilterBar, FilterSelect, ListSection, NoAccess, buildQuery, listParams, rowButton } from "../security/common";
import { IntegrationBadge, OrderNo, OrderStatusBadge, OrdersLayout, formatRange } from "./common";
import { dayToIso } from "./Orders";

type LineRef = { id: string; code: string; name: string };

/** Cola de una línea: órdenes liberadas o en proceso por prioridad e inicio planeado. */
export function Queue({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const lineId = params.get("linea") ?? "";
  const lines = useApi<Page<LineRef>>(caps.view_orders && plant.id ? `/lines/?plant=${plant.id}&page_size=100&ordering=code` : null, plant.version);
  const line = lineId || lines.data?.results[0]?.id || "";
  const paging = listParams(params, "");
  const queue = useApi<Page<Order>>(caps.view_orders && line ? buildQuery(`/production-lines/${line}/queue/`, {}, paging) : null, plant.version);
  const layout = { route: "/ordenes/cola", title: "Cola por línea" } as const;
  if (!caps.view_orders) return <OrdersLayout {...layout} description="Cola de ejecución."><NoAccess /></OrdersLayout>;
  const columns: Column<Order>[] = [
    { key: "pos", label: "Turno", render: (o) => String((queue.data?.results.indexOf(o) ?? 0) + 1 + (paging.page - 1) * paging.pageSize) },
    { key: "order", label: "Orden", render: (o) => <a className="hover:underline" href={href("/ordenes/detalle", { id: o.id })}><OrderNo orderNo={o.order_no} plant={o.plant} /></a> },
    { key: "product", label: "Producto", render: (o) => `${o.product.code} · ${o.product.name}` },
    { key: "qty", label: "Cantidad", render: (o) => `${formatQty(o.planned_quantity)} ${o.uom.symbol}` },
    { key: "priority", label: "Prioridad", render: (o) => String(o.priority) },
    { key: "when", label: "Programación", render: (o) => formatRange(o.planned_start, o.planned_end) },
    { key: "status", label: "Estado", render: (o) => <OrderStatusBadge status={o.status} /> },
    { key: "integration", label: "Integración", render: (o) => <IntegrationBadge integration={o.integration} /> },
    { key: "sequence", label: "Secuencia", render: (o) => <SequenceWarning order={o} /> },
  ];
  return (
    <OrdersLayout {...layout} description="Órdenes liberadas o en proceso de la línea, en el orden en que se ejecutarían. Es informativa: no envía nada a la línea.">
      <FilterBar label="Planta y línea de la cola">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <FilterSelect label="Línea" param="linea" value={line} options={(lines.data?.results ?? []).map((l) => [l.id, l.name])} all="Elige una línea" />
      </FilterBar>
      {lines.data && lines.data.count === 0 ? <StateView state="empty" description="La planta no tiene líneas." /> : (
        <ListSection label="Cola" state={queue} columns={columns} rowKey={(o) => o.id} filtered={false} emptyText="No hay órdenes liberadas en esta línea." />
      )}
    </OrdersLayout>
  );
}

/** Sprint 09 (ADR-0005): reglas de secuencia que hoy impedirían iniciar la orden en la línea. */
function SequenceWarning({ order }: { order: Order }) {
  const items = order.sequence_warnings ?? [];
  if (items.length === 0) return <span className="text-muted">—</span>;
  const blocked = items.some((w) => w.action === "block");
  return (
    <span className={`text-sm font-semibold ${blocked ? "text-danger" : "text-warning"}`}>
      {blocked ? "Bloqueada por secuencia" : "Exige limpieza"} ({items.map((w) => w.code).join(", ")})
    </span>
  );
}

const today = () => new Date().toISOString().slice(0, 10);
const plusDays = (day: string, days: number) => {
  const d = new Date(`${day}T00:00:00`);
  d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

/** Conflictos de capacidad y disponibilidad lógica de la planta en un rango. */
export function Conflicts({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const from = params.get("desde") ?? today();
  const to = params.get("hasta") ?? plusDays(from, 14);
  const line = params.get("linea") ?? "";
  const lines = useApi<Page<LineRef>>(caps.view_orders && plant.id ? `/lines/?plant=${plant.id}&page_size=100&ordering=code` : null, plant.version);
  const query = new URLSearchParams({ plant: plant.id, from: dayToIso(from), to: dayToIso(to, true) });
  if (line) query.set("line", line);
  const state = useApi<{ count: number; results: Conflict[] }>(caps.view_orders && plant.id ? `/planning/conflicts/?${query.toString()}` : null, plant.version);
  const layout = { route: "/ordenes/conflictos", title: "Conflictos de planeación" } as const;
  if (!caps.view_orders) return <OrdersLayout {...layout} description="Conflictos."><NoAccess /></OrdersLayout>;
  const lineName = (id: string) => lines.data?.results.find((l) => l.id === id)?.name ?? "Línea";
  return (
    <OrdersLayout {...layout} description="Solapes entre órdenes de una línea, ventanas no disponibles y capacidad excedida. Un solape solo informa; una restricción marcada como bloqueante impide liberar.">
      <FilterBar label="Rango">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <FilterSelect label="Línea" param="linea" value={line} options={(lines.data?.results ?? []).map((l) => [l.id, l.name])} all="Todas" />
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Desde</span><input type="date" value={from} onChange={(e) => updateParams({ desde: e.target.value })} className="ig-control min-h-11 w-full rounded-lg border border-line-strong bg-card px-3 text-sm" /></label>
        <label className="block"><span className="mb-1.5 block text-sm font-medium text-fg">Hasta</span><input type="date" value={to} onChange={(e) => updateParams({ hasta: e.target.value })} className="ig-control min-h-11 w-full rounded-lg border border-line-strong bg-card px-3 text-sm" /></label>
      </FilterBar>
      {state.error && <ApiErrorView error={state.error} onRetry={state.reload} />}
      {!state.data && !state.error && <StateView state="loading" />}
      {state.data && state.data.count === 0 && <StateView state="empty" title="Sin conflictos" description="No hay solapes ni restricciones afectadas en el rango." />}
      {state.data && state.data.count > 0 && (
        <ul className="space-y-2" aria-label="Conflictos">
          {state.data.results.map((c, i) => (
            <li key={`${c.order}-${c.kind}-${i}`} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-card px-4 py-3 text-sm">
              <span className="flex flex-wrap items-center gap-2">
                <StatusBadge tone={c.blocking ? "danger" : "warning"}>{`${CONFLICT_LABEL[c.kind]}${c.blocking ? " · bloquea liberar" : ""}`}</StatusBadge>
                <a className="font-technical font-semibold hover:underline" href={href("/ordenes/detalle", { id: c.order })}>{c.order_no}</a>
                {c.message}
              </span>
              <span className="text-muted">{lineName(c.line)}</span>
            </li>
          ))}
        </ul>
      )}
    </OrdersLayout>
  );
}

const SEQ_STATUS_TONE: Record<SequenceStatus, "info" | "success" | "neutral"> = { draft: "info", active: "success", retired: "neutral" };

/** Secuencias de numeración: borrador → activa → retirada. Una secuencia usada no cambia: se clona. */
export function Sequences({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<Sequence | "new" | null>(null);
  const [cloning, setCloning] = useState<Sequence | null>(null);
  const [acting, setActing] = useState<{ seq: Sequence; op: "activate" | "retire" } | null>(null);
  const status = params.get("estado") ?? "";
  const paging = listParams(params, "");
  const list = useApi<Page<Sequence>>(caps.view_orders && company.id ? buildQuery("/order-number-sequences/", { company: company.id, status }, paging) : null, company.version + tick);
  const layout = { route: "/ordenes/secuencias", title: "Secuencias de numeración" } as const;
  if (!caps.view_orders) return <OrdersLayout {...layout} description="Numeración."><NoAccess /></OrdersLayout>;
  const columns: Column<Sequence>[] = [
    { key: "scope", label: "Alcance", render: (s) => (s.scope === "company" ? `Empresa · ${s.company.name}` : `Planta · ${s.plant?.name ?? ""}`) },
    { key: "format", label: "Siguiente número", render: (s) => <span className="font-technical">{s.next_number}</span> },
    { key: "reset", label: "Reinicio", render: (s) => (s.reset === "yearly" ? `Anual${s.period_year ? ` (${s.period_year})` : ""}` : "Nunca") },
    { key: "issued", label: "Emitidos", render: (s) => String(s.issued_count) },
    { key: "status", label: "Estado", render: (s) => <StatusBadge tone={SEQ_STATUS_TONE[s.status]}>{SEQUENCE_STATUS_LABEL[s.status]}</StatusBadge> },
    { key: "dates", label: "Activada / retirada", render: (s) => `${formatDateTime(s.activated_at)}${s.retired_at ? ` → ${formatDateTime(s.retired_at)}` : ""}` },
  ];
  return (
    <OrdersLayout
      {...layout}
      description="La secuencia de la planta tiene prioridad sobre la de la empresa. Cambiar de secuencia no puede repetir números ya emitidos (409). Los números históricos no cambian."
      actions={caps.manage_order_sequences && company.id && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nueva secuencia</Button>}
    >
      {notice}
      <FilterBar label="Filtrar secuencias">
        <CompanySelect value={company.id} companies={company.companies} />
        <FilterSelect label="Estado" param="estado" value={status} options={Object.entries(SEQUENCE_STATUS_LABEL)} />
      </FilterBar>
      <ListSection
        label="Secuencias"
        state={list}
        columns={columns}
        rowKey={(s) => s.id}
        filtered={Boolean(status)}
        emptyText="Sin secuencias: no se pueden crear órdenes manuales hasta activar una."
        actions={(s) => (
          <span className="flex justify-end gap-1">
            {s.capabilities.edit && <button type="button" className={rowButton} onClick={() => setEditing(s)} aria-label={`Modificar ${s.prefix}`}><Pencil size={15} aria-hidden="true" />Modificar</button>}
            {s.capabilities.activate && <button type="button" className={rowButton} onClick={() => setActing({ seq: s, op: "activate" })} aria-label={`Activar ${s.prefix}`}><Rocket size={15} aria-hidden="true" />Activar</button>}
            {s.capabilities.retire && <button type="button" className={rowButton} onClick={() => setActing({ seq: s, op: "retire" })} aria-label={`Retirar ${s.prefix}`}><Power size={15} aria-hidden="true" />Retirar</button>}
            {s.capabilities.clone && <button type="button" className={rowButton} onClick={() => setCloning(s)} aria-label={`Clonar ${s.prefix}`}><Copy size={15} aria-hidden="true" />Clonar</button>}
          </span>
        )}
      />
      {editing && <SequenceForm item={editing === "new" ? null : editing} company={company.id} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); done("Secuencia guardada."); }} />}
      {cloning && <SequenceForm item={cloning} clone company={company.id} onClose={() => setCloning(null)} onSaved={() => { setCloning(null); done("Secuencia clonada como borrador."); }} />}
      {acting && (
        <ConfirmDialog
          title={`${acting.op === "activate" ? "Activar" : "Retirar"} ${acting.seq.prefix}`}
          message={acting.op === "activate"
            ? "Pasa a ser la secuencia efectiva de su alcance; la activa anterior del mismo alcance se retira. Si el nuevo espacio de números repite uno emitido, la operación se rechaza."
            : "Deja de emitir números. Si el alcance queda sin secuencia, no se podrán crear órdenes manuales hasta activar otra."}
          confirmLabel={acting.op === "activate" ? "Activar" : "Retirar"}
          requireReason
          minReason={10}
          destructive={acting.op === "retire"}
          onClose={() => setActing(null)}
          onConfirm={async (reason) => {
            await api(`/order-number-sequences/${acting.seq.id}/${acting.op}/`, { method: "POST", body: { reason } });
            setActing(null);
            done(`Secuencia ${acting.seq.prefix} ${acting.op === "activate" ? "activada" : "retirada"}.`);
          }}
        />
      )}
    </OrdersLayout>
  );
}

function SequenceForm({ item, clone, company, onClose, onSaved }: { item: Sequence | null; clone?: boolean; company: string; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState({
    scope: item?.scope ?? "plant", plant: item?.plant?.id ?? "", prefix: item?.prefix ?? "", padding: String(item?.padding ?? 5),
    next_value: String(item?.next_value ?? 1), reset: item?.reset ?? "never",
  });
  const set = (c: Partial<typeof form>) => setForm((v) => ({ ...v, ...c }));
  const plants = useApi<Page<Ref>>(`/plants/?company=${company}&page_size=100&is_active=true&ordering=code`);
  const creating = !item || clone;
  return (
    <RecordForm
      title={clone ? `Clonar ${item?.prefix}` : item ? `Modificar ${item.prefix}` : "Nueva secuencia"}
      description="Se crea como borrador. Solo un borrador se modifica; una secuencia usada se clona."
      onClose={onClose}
      onSubmit={async () => {
        const values = { prefix: form.prefix, padding: Number(form.padding), next_value: Number(form.next_value), reset: form.reset };
        if (clone && item) await api(`/order-number-sequences/${item.id}/clone/`, { method: "POST", body: values });
        else if (item) await api(`/order-number-sequences/${item.id}/`, { method: "PATCH", body: values });
        else await api("/order-number-sequences/", { method: "POST", body: { ...values, ...(form.scope === "plant" ? { plant: form.plant } : { company }) } });
        onSaved();
      }}
    >
      {(errors) => (
        <FormSection title="Formato">
          {!item && (
            <Field label="Alcance" error={fieldError(errors, "scope")}>{({ id }) => (
              <Select id={id} value={form.scope} onChange={(e) => set({ scope: e.target.value as "plant" | "company" })}><option value="plant">Planta</option><option value="company">Empresa (sin repetidos entre plantas)</option></Select>
            )}</Field>
          )}
          {!item && form.scope === "plant" && (
            <Field label="Planta" required error={fieldError(errors, "plant")}>{({ id, invalid }) => (
              <Select id={id} value={form.plant} onChange={(e) => set({ plant: e.target.value })} invalid={invalid}><option value="">Elige una planta</option>{plants.data?.results.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select>
            )}</Field>
          )}
          <Field label="Prefijo" required error={fieldError(errors, "prefix")}>{({ id, invalid }) => <TextInput id={id} value={form.prefix} onChange={(e) => set({ prefix: e.target.value.toUpperCase() })} invalid={invalid} maxLength={20} />}</Field>
          <Field label="Dígitos" error={fieldError(errors, "padding")}>{({ id, invalid }) => <TextInput id={id} inputMode="numeric" value={form.padding} onChange={(e) => set({ padding: e.target.value })} invalid={invalid} />}</Field>
          <Field label="Siguiente valor" error={fieldError(errors, "next_value")}>{({ id, invalid }) => <TextInput id={id} inputMode="numeric" value={form.next_value} onChange={(e) => set({ next_value: e.target.value })} invalid={invalid} />}</Field>
          <Field label="Reinicio" error={fieldError(errors, "reset")}>{({ id }) => (
            <Select id={id} value={form.reset} onChange={(e) => set({ reset: e.target.value as "never" | "yearly" })}><option value="never">Nunca</option><option value="yearly">Cada año</option></Select>
          )}</Field>
          {creating && <p className="text-sm text-muted sm:col-span-6">Vista previa: <span className="font-technical">{form.prefix}{"0".repeat(Math.max(0, Number(form.padding) - form.next_value.length))}{form.next_value}</span></p>}
        </FormSection>
      )}
    </RecordForm>
  );
}
