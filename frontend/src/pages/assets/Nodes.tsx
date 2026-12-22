import { useState } from "react";
import { Eye, Pencil, Plus } from "lucide-react";
import { api } from "../../api/client";
import { NODE_STATUS, type EdgeNode, type Page } from "../../api/assets";
import { formatDateTime } from "../../api/security";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { HistoryList, fieldError, useCaps } from "../catalog/common";
import { FilterBar, FilterSelect, ListSection, NoAccess, SearchField, buildQuery, listParams, rowButton } from "../security/common";
import { AssetsLayout, Facts, LifecycleActions, LifecycleBadge, PlantSelect, RecordForm, useNotice, usePlant } from "./common";

const ENDPOINT = "/assets/edge-nodes/";

/** Nodos edge lógicos: registro administrativo, sin dirección de red ni credenciales. */
export function Nodes({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<EdgeNode | "new" | null>(null);
  const filters = { search: params.get("buscar") ?? "", lifecycle_status: params.get("estado") ?? "" };
  const paging = listParams(params, "code");
  const viewId = params.get("ver");
  const list = useApi<Page<EdgeNode>>(caps.view_resources && plant.id ? buildQuery(ENDPOINT, { plant: plant.id, ...filters }, paging) : null, plant.version + tick);
  const layout = { route: "/recursos/nodos", title: "Nodos edge", params } as const;
  if (!caps.view_resources) return <AssetsLayout {...layout} description="Recursos industriales."><NoAccess /></AssetsLayout>;
  const columns: Column<EdgeNode>[] = [
    { key: "code", label: "Código", sort: "code", render: (n) => <span className="font-technical">{n.code}</span> },
    { key: "name", label: "Nombre", sort: "name", render: (n) => n.name },
    { key: "place", label: "Ubicación física", render: (n) => n.location_description || "—" },
    { key: "status", label: "Estado administrativo", sort: "lifecycle_status", render: (n) => <LifecycleBadge status={n.lifecycle_status} /> },
  ];
  const filtered = Object.values(filters).some(Boolean);
  return (
    <AssetsLayout
      {...layout}
      description="Puntos previstos para conectar la planta. Aquí no se registra ni se comprueba ninguna conexión."
      context={plant.label}
      actions={caps.manage_devices && plant.id && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nuevo nodo</Button>}
    >
      {notice}
      <FilterBar label="Filtrar nodos edge">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <SearchField value={filters.search} placeholder="Código o nombre" />
        <FilterSelect label="Estado" param="estado" value={filters.lifecycle_status} options={NODE_STATUS} />
        {filtered && <Button type="button" variant="ghost" onClick={() => updateParams({ buscar: null, estado: null, pagina: null })}>Limpiar filtros</Button>}
      </FilterBar>
      {!plant.id ? plant.ready && <StateView state="empty" description="No tienes plantas en tu alcance." /> : (
        <ListSection
          label="Nodos edge"
          state={list}
          columns={columns}
          ordering={paging.ordering}
          defaultOrdering="code"
          rowKey={(n) => n.id}
          filtered={filtered}
          emptyText="Aún no hay nodos edge en esta planta."
          actions={(n) => (
            <span className="flex justify-end gap-1">
              <button type="button" className={rowButton} onClick={() => updateParams({ ver: n.id })} aria-label={`Ver ${n.code}`}><Eye size={15} aria-hidden="true" />Ver</button>
              {n.capabilities.change && n.lifecycle_status !== "retired" && <button type="button" className={rowButton} onClick={() => setEditing(n)} aria-label={`Editar ${n.code}`}><Pencil size={15} aria-hidden="true" />Editar</button>}
              {n.capabilities.change && <LifecycleActions kind="node" endpoint={ENDPOINT} item={n} onDone={done} />}
            </span>
          )}
        />
      )}
      {viewId && <NodeDetail key={viewId} id={viewId} version={tick} onClose={() => updateParams({ ver: null })} />}
      {editing && <NodeForm plant={plant.id} item={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={(n) => { setEditing(null); done(`Nodo ${n.code} guardado.`); }} />}
    </AssetsLayout>
  );
}

function NodeDetail({ id, version, onClose }: { id: string; version: number; onClose: () => void }) {
  const detail = useApi<EdgeNode>(`${ENDPOINT}${id}/`, version);
  const n = detail.data;
  return (
    <Modal title={n ? `${n.code} · ${n.name}` : "Nodo edge"} description={n?.plant_detail.name} onClose={onClose}>
      <div className="space-y-5 px-5 py-5 sm:px-6">
        {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} compact />}
        {!n && !detail.error && <StateView state="loading" compact />}
        {n && (
          <>
            {n.description && <p className="text-sm">{n.description}</p>}
            <Facts
              rows={[
                ["Estado administrativo", <LifecycleBadge key="s" status={n.lifecycle_status} />],
                ["Ubicación física", n.location_description],
                ["Identificador de instalación", <span key="k" className="font-technical break-all">{n.installation_key}</span>],
                ["Modificado", `${formatDateTime(n.updated_at)} · ${n.updated_by || "—"}`],
              ]}
            />
            <a className={rowButton} href={href("/recursos/dispositivos", { planta: n.plant, nodo: n.id })}>Ver dispositivos de este nodo</a>
            {n.capabilities.view_history && <HistoryList path={`${ENDPOINT}${n.id}/history/`} />}
          </>
        )}
      </div>
    </Modal>
  );
}

function NodeForm({ plant, item, onClose, onSaved }: { plant: string; item: EdgeNode | null; onClose: () => void; onSaved: (n: EdgeNode) => void }) {
  const [form, setForm] = useState({ code: item?.code ?? "", name: item?.name ?? "", description: item?.description ?? "", location_description: item?.location_description ?? "" });
  const set = (key: keyof typeof form) => (event: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: event.target.value }));
  return (
    <RecordForm
      title={item ? `Editar ${item.code}` : "Nuevo nodo edge"}
      onClose={onClose}
      onSubmit={async () => {
        const { code, ...body } = form;
        onSaved(item
          ? await api<EdgeNode>(`${ENDPOINT}${item.id}/`, { method: "PATCH", body })
          : await api<EdgeNode>(ENDPOINT, { method: "POST", body: { ...body, code, plant } }));
      }}
    >
      {(f) => (
        <FormSection title="Nodo" description="No incluyas direcciones de red, puertos ni credenciales: se rechazan.">
          <Field label="Código" required error={fieldError(f, "code")}>{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus value={form.code} onChange={set("code")} invalid={invalid} disabled={Boolean(item)} maxLength={50} aria-describedby={describedBy} />}</Field>
          <Field label="Nombre" required error={fieldError(f, "name")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.name} onChange={set("name")} invalid={invalid} maxLength={150} aria-describedby={describedBy} />}</Field>
          <Field label="Ubicación física" span={6} error={fieldError(f, "location_description")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.location_description} onChange={set("location_description")} invalid={invalid} maxLength={250} placeholder="Gabinete, sala, columna…" aria-describedby={describedBy} />}</Field>
          <Field label="Descripción" span={6} error={fieldError(f, "description")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.description} onChange={set("description")} invalid={invalid} maxLength={2000} aria-describedby={describedBy} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}
