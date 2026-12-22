import { useState } from "react";
import { ClipboardCheck, Eye, Pencil, Plus } from "lucide-react";
import { api } from "../../api/client";
import { DEVICE_STATUS, DRIVERS, labelOf, type Device, type EdgeNode, type Issue, type Page } from "../../api/assets";
import { orNull } from "../../api/catalog";
import { formatDateTime } from "../../api/security";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, Select, Switch, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { href, updateParams } from "../../router";
import { HistoryList, fieldError, useCaps } from "../catalog/common";
import { FilterBar, FilterSelect, ListSection, NoAccess, SearchField, buildQuery, listParams, rowButton } from "../security/common";
import { AssetsLayout, ErrorAlert, Facts, LifecycleActions, LifecycleBadge, Picker, PlantSelect, RecordForm, toApiError, useNotice, usePlant } from "./common";
import { IssueList } from "./Issues";

const ENDPOINT = "/assets/device-definitions/";

/** Dispositivos lógicos. El perfil de conexión siempre se muestra redactado. */
export function Devices({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const plant = usePlant(params);
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<Device | "new" | null>(null);
  const filters = {
    search: params.get("buscar") ?? "",
    lifecycle_status: params.get("estado") ?? "",
    planned_driver: params.get("driver") ?? "",
    edge_node: params.get("nodo") ?? "",
  };
  const paging = listParams(params, "code");
  const viewId = params.get("ver");
  const ready = caps.view_resources && plant.id !== "";
  const list = useApi<Page<Device>>(ready ? buildQuery(ENDPOINT, { plant: plant.id, ...filters }, paging) : null, plant.version + tick);
  const nodes = useApi<Page<EdgeNode>>(ready ? `/assets/edge-nodes/?plant=${plant.id}&page_size=100&ordering=code` : null, plant.version);
  const layout = { route: "/recursos/dispositivos", title: "Dispositivos lógicos", params } as const;
  if (!caps.view_resources) return <AssetsLayout {...layout} description="Recursos industriales."><NoAccess /></AssetsLayout>;
  const columns: Column<Device>[] = [
    { key: "code", label: "Código", sort: "code", render: (d) => <span className="font-technical">{d.code}</span> },
    { key: "name", label: "Nombre", sort: "name", render: (d) => d.name },
    { key: "node", label: "Nodo edge", render: (d) => d.edge_node_detail?.code ?? "—" },
    { key: "driver", label: "Driver previsto", sort: "planned_driver", render: (d) => labelOf(DRIVERS, d.planned_driver) },
    { key: "profile", label: "Perfil", render: (d) => (d.connection_profile.configured ? <span className="font-technical">{d.connection_profile.reference}</span> : "Sin perfil") },
    { key: "status", label: "Estado administrativo", sort: "lifecycle_status", render: (d) => <LifecycleBadge status={d.lifecycle_status} /> },
  ];
  const filtered = Object.values(filters).some(Boolean);
  return (
    <AssetsLayout
      {...layout}
      description="Controladores previstos en la configuración. El estado es administrativo: no indica si hay comunicación."
      context={plant.label}
      actions={caps.manage_devices && plant.id && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nuevo dispositivo</Button>}
    >
      {notice}
      <FilterBar label="Filtrar dispositivos">
        <PlantSelect value={plant.id} plants={plant.plants} />
        <SearchField value={filters.search} placeholder="Código o nombre" />
        <FilterSelect label="Estado" param="estado" value={filters.lifecycle_status} options={DEVICE_STATUS} />
        <FilterSelect label="Driver previsto" param="driver" value={filters.planned_driver} options={DRIVERS} />
        <FilterSelect label="Nodo edge" param="nodo" value={filters.edge_node} options={(nodes.data?.results ?? []).map((n) => [n.id, n.code])} />
        {filtered && <Button type="button" variant="ghost" onClick={() => updateParams({ buscar: null, estado: null, driver: null, nodo: null, pagina: null })}>Limpiar filtros</Button>}
      </FilterBar>
      {!plant.id ? plant.ready && <StateView state="empty" description="No tienes plantas en tu alcance." /> : (
        <ListSection
          label="Dispositivos lógicos"
          state={list}
          columns={columns}
          ordering={paging.ordering}
          defaultOrdering="code"
          rowKey={(d) => d.id}
          filtered={filtered}
          emptyText="Aún no hay dispositivos en esta planta."
          actions={(d) => (
            <span className="flex justify-end gap-1">
              <button type="button" className={rowButton} onClick={() => updateParams({ ver: d.id })} aria-label={`Ver ${d.code}`}><Eye size={15} aria-hidden="true" />Ver</button>
              {d.capabilities.change && d.lifecycle_status !== "retired" && <button type="button" className={rowButton} onClick={() => setEditing(d)} aria-label={`Editar ${d.code}`}><Pencil size={15} aria-hidden="true" />Editar</button>}
              {d.capabilities.change && <LifecycleActions kind="device" endpoint={ENDPOINT} item={d} onDone={done} />}
            </span>
          )}
        />
      )}
      {viewId && <DeviceDetail key={viewId} id={viewId} version={tick} canValidate={caps.validate_configuration} onClose={() => updateParams({ ver: null })} />}
      {editing && <DeviceForm plant={plant.id} item={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={(d) => { setEditing(null); done(`Dispositivo ${d.code} guardado.`); }} />}
    </AssetsLayout>
  );
}

type Check = { device: string; valid: boolean; errors: Issue[]; warnings: Issue[]; connection_tested: false };

function DeviceDetail({ id, version, canValidate, onClose }: { id: string; version: number; canValidate: boolean; onClose: () => void }) {
  const detail = useApi<Device>(`${ENDPOINT}${id}/`, version);
  const [check, setCheck] = useState<Check | null>(null);
  const [error, setError] = useState<ReturnType<typeof toApiError> | null>(null);
  const [busy, setBusy] = useState(false);
  const d = detail.data;
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setCheck(await api<Check>(`${ENDPOINT}${id}/validate-config/`, { method: "POST", body: {} }));
    } catch (reason) {
      setError(toApiError(reason));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={d ? `${d.code} · ${d.name}` : "Dispositivo"} description={d?.plant_detail.name} onClose={onClose}>
      <div className="space-y-5 px-5 py-5 sm:px-6">
        {detail.error && <ApiErrorView error={detail.error} onRetry={detail.reload} compact />}
        {!d && !detail.error && <StateView state="loading" compact />}
        {d && (
          <>
            {d.description && <p className="text-sm">{d.description}</p>}
            <Facts
              rows={[
                ["Estado administrativo", <LifecycleBadge key="s" status={d.lifecycle_status} />],
                ["Nodo edge", d.edge_node_detail && `${d.edge_node_detail.code} · ${d.edge_node_detail.name}`],
                ["Driver previsto", labelOf(DRIVERS, d.planned_driver)],
                ["Referencia de perfil", d.connection_profile.configured ? `${d.connection_profile.reference} (revisión ${d.connection_profile.revision})` : "Sin perfil"],
                ["Habilitación solicitada", d.enabled_requested ? "Sí. Solo es una solicitud: no activa ninguna conexión." : "No"],
                ["Modificado", `${formatDateTime(d.updated_at)} · ${d.updated_by || "—"}`],
              ]}
            />
            <div className="flex flex-wrap gap-2">
              {canValidate && <Button type="button" variant="secondary" onClick={() => void run()} disabled={busy}><ClipboardCheck size={16} aria-hidden="true" />{busy ? "Revisando…" : "Revisar configuración"}</Button>}
              <a className={`${rowButton} min-h-11`} href={href("/recursos/senales", { planta: d.plant, dispositivo: d.id })}>Ver señales de este dispositivo</a>
            </div>
            {error && <ErrorAlert error={error} />}
            {check && (
              <section aria-label="Resultado de la revisión" role="status" className="space-y-2">
                <p className="text-sm font-medium">{check.valid ? "La configuración del dispositivo no tiene errores." : "La configuración del dispositivo tiene errores."} No se probó ninguna conexión.</p>
                <IssueList title="Errores" tone="danger" issues={check.errors} />
                <IssueList title="Advertencias" tone="warning" issues={check.warnings} />
              </section>
            )}
            {d.capabilities.view_history && <HistoryList path={`${ENDPOINT}${d.id}/history/`} />}
          </>
        )}
      </div>
    </Modal>
  );
}

function DeviceForm({ plant, item, onClose, onSaved }: { plant: string; item: Device | null; onClose: () => void; onSaved: (d: Device) => void }) {
  const [form, setForm] = useState({
    code: item?.code ?? "",
    name: item?.name ?? "",
    description: item?.description ?? "",
    edge_node: item?.edge_node ?? "",
    planned_driver: item?.planned_driver ?? "unassigned",
    enabled_requested: item?.enabled_requested ?? false,
  });
  // La referencia guardada nunca se lee: se conserva, se cambia por otra o se quita.
  const [profile, setProfile] = useState("");
  const [clear, setClear] = useState(false);
  const configured = item?.connection_profile.configured ?? false;
  const set = (key: keyof typeof form) => (event: { target: { value: string } }) => setForm((f) => ({ ...f, [key]: event.target.value }));
  return (
    <RecordForm
      title={item ? `Editar ${item.code}` : "Nuevo dispositivo lógico"}
      description={item ? undefined : "Se crea en borrador. No se conecta a ningún equipo."}
      onClose={onClose}
      onSubmit={async () => {
        const { code, ...rest } = form;
        const body: Record<string, unknown> = { ...rest, edge_node: orNull(form.edge_node) };
        if (clear) body.connection_profile_ref = "";
        else if (profile.trim()) body.connection_profile_ref = profile.trim();
        onSaved(item
          ? await api<Device>(`${ENDPOINT}${item.id}/`, { method: "PATCH", body })
          : await api<Device>(ENDPOINT, { method: "POST", body: { ...body, code, plant } }));
      }}
    >
      {(f) => (
        <FormSection title="Dispositivo" description="No incluyas direcciones de red, puertos, registros ni credenciales: se rechazan.">
          <Field label="Código" required error={fieldError(f, "code")}>{({ id, invalid, describedBy }) => <TextInput id={id} data-autofocus value={form.code} onChange={set("code")} invalid={invalid} disabled={Boolean(item)} maxLength={50} aria-describedby={describedBy} />}</Field>
          <Field label="Nombre" required error={fieldError(f, "name")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.name} onChange={set("name")} invalid={invalid} maxLength={150} aria-describedby={describedBy} />}</Field>
          <Field label="Nodo edge" error={fieldError(f, "edge_node")}>{({ id, invalid }) => (
            <Picker<EdgeNode> id={id} invalid={invalid} path={`/assets/edge-nodes/?plant=${plant}&ordering=code`} value={form.edge_node} onChange={(v) => setForm((s) => ({ ...s, edge_node: v }))} filter={(n) => n.lifecycle_status !== "retired"} current={item?.edge_node_detail ? `${item.edge_node_detail.code} · ${item.edge_node_detail.name}` : undefined} empty="Sin asignar" searchLabel="Buscar nodo edge" />
          )}</Field>
          <Field label="Driver previsto" required error={fieldError(f, "planned_driver")}>{({ id, invalid }) => <Select id={id} value={form.planned_driver} onChange={set("planned_driver")} invalid={invalid}>{DRIVERS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>}</Field>
          <Field label="Referencia de perfil" span={6} error={fieldError(f, "connection_profile_ref")} hint={configured ? "Hay una referencia guardada y no se muestra. Escribe otra para reemplazarla." : "Nombre del perfil que guarda el nodo edge. No es una dirección ni una clave."}>{({ id, invalid, describedBy }) => <TextInput id={id} value={profile} onChange={(event) => setProfile(event.target.value)} invalid={invalid} disabled={clear} maxLength={100} autoComplete="off" aria-describedby={describedBy} />}</Field>
          {configured && <Switch label="Quitar la referencia guardada" checked={clear} onChange={setClear} />}
          <Switch label="Solicitar habilitación" description="Solo registra la intención. No activa ninguna conexión." checked={form.enabled_requested} onChange={(v) => setForm((s) => ({ ...s, enabled_requested: v }))} />
          <Field label="Descripción" span={6} error={fieldError(f, "description")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.description} onChange={set("description")} invalid={invalid} maxLength={2000} aria-describedby={describedBy} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}
