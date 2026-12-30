import { useState, type ReactNode } from "react";
import { ArrowLeftRight, Ban, ChevronRight, Download, Eye, FileUp, KeyRound, ListChecks, Pencil, Plug, Plus, Power, RotateCcw, Route as RouteIcon, ShieldOff, Skull, Stethoscope, Upload } from "lucide-react";
import { api } from "../../api/client";
import type { Page } from "../../api/assets";
import { downloadFile } from "../../api/catalog";
import {
  DIRECTION_LABEL, FILE_TYPES, INBOUND_TYPES, MESSAGE_TYPE_LABEL, OUTBOUND_TYPES, STATUS_LABEL, STATUS_TONE, SQL_STATUS, TYPE_LABEL, previewFile,
  type Direction, type Integration, type IntegrationFile, type IntegrationType, type MappingProfile, type Message, type MessageDetail,
  type MessageStatus, type MessageType, type Trace,
} from "../../api/integrations";
import { formatDateTime } from "../../api/security";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import type { Column } from "../../components/data/DataTable";
import { Button, Field, FormSection, Select, TextArea, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { useOrgContext } from "../../org/OrgContext";
import { href, updateParams } from "../../router";
import { ErrorAlert, Facts, RecordForm, toApiError, useNotice } from "../assets/common";
import { CompanySelect, fieldError, useCaps, useCompany } from "../catalog/common";
import { FilterBar, FilterSelect, ListSection, NoAccess, SearchField, buildQuery, listParams, rowButton } from "../security/common";

type View = "catalogo" | "monitor" | "dead-letter" | "traza";
const VIEWS: { id: View; label: string; icon: typeof Plug }[] = [
  { id: "catalogo", label: "Catálogo", icon: Plug },
  { id: "monitor", label: "Monitor de mensajes", icon: ListChecks },
  { id: "dead-letter", label: "Dead-letter", icon: Skull },
  { id: "traza", label: "Traza por correlación", icon: RouteIcon },
];

function Layout({ view, title, description, actions, children }: { view: View | null; title: string; description: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <>
      <nav aria-label="Ruta de navegación" className="text-sm text-muted">
        <ol className="flex flex-wrap items-center gap-1">
          <li><a className="hover:text-fg hover:underline" href={href("/integraciones")}>Integraciones</a></li>
          {title !== "Integraciones" && <li className="flex items-center gap-1"><ChevronRight size={14} aria-hidden="true" /><span aria-current="page" className="font-medium text-fg">{title}</span></li>}
        </ol>
      </nav>
      <div className="mt-2 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold tracking-tight text-heading sm:text-3xl">{title}</h1>
          <p className="mt-1 text-sm text-muted">{description}</p>
        </div>
        {actions && <div className="flex shrink-0 flex-wrap gap-2">{actions}</div>}
      </div>
      <nav aria-label="Secciones de integraciones" className="mt-5 overflow-x-auto border-b border-line">
        <ul className="flex min-w-max gap-1">
          {VIEWS.map(({ id, label, icon: Icon }) => (
            <li key={id}>
              <a
                href={href("/integraciones", { vista: id === "catalogo" ? null : id })}
                aria-current={id === view ? "page" : undefined}
                className={`ig-touch -mb-px inline-flex min-h-11 items-center gap-2 border-b-2 px-3 text-sm font-medium ${id === view ? "border-accent text-accent-text" : "border-transparent text-muted hover:text-fg"}`}
              >
                <Icon size={16} aria-hidden="true" />{label}
              </a>
            </li>
          ))}
        </ul>
      </nav>
      <div className="mt-5">{children}</div>
    </>
  );
}

export function StatusPill({ status }: { status: MessageStatus }) {
  return <StatusBadge tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</StatusBadge>;
}

/** Integraciones ERP, SCADA y archivos: catálogo, configuración, monitor, dead-letter y traza. */
export function IntegrationsPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  if (!caps.view_integrations) {
    return <Layout view={null} title="Integraciones" description="Intercambio con ERP, SCADA y archivos."><NoAccess /></Layout>;
  }
  const id = params.get("id");
  if (id) return <IntegrationDetail key={id} id={id} />;
  const view = (VIEWS.some((v) => v.id === params.get("vista")) ? params.get("vista") : "catalogo") as View;
  if (view === "monitor") return <Monitor params={params} />;
  if (view === "dead-letter") return <Monitor params={params} deadLetter />;
  if (view === "traza") return <TraceView params={params} />;
  return <Catalog params={params} />;
}

// --- Catálogo ----------------------------------------------------------------------------------

function Catalog({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const { tick, done, view: notice } = useNotice();
  const [creating, setCreating] = useState(false);
  const paging = listParams(params, "code");
  const list = useApi<Page<Integration>>(
    company.id ? buildQuery("/integrations/", { company: company.id, type: params.get("tipo") }, { page: paging.page, pageSize: paging.pageSize }) : null,
    company.version + tick,
  );
  const columns: Column<Integration>[] = [
    { key: "code", label: "Integración", render: (i) => <a className="hover:underline" href={href("/integraciones", { id: i.id })}><span className="font-technical font-semibold">{i.code}</span><span className="block text-xs text-muted">{i.name}</span></a> },
    { key: "type", label: "Tipo", render: (i) => <span>{TYPE_LABEL[i.type]}<span className="block text-xs text-muted">{DIRECTION_LABEL[i.direction]} · {i.system}</span></span> },
    { key: "state", label: "Estado", render: (i) => <IntegrationState item={i} /> },
    { key: "last", label: "Últimas 24 h", render: (i) => <Last24 counts={i.last_24h} /> },
    { key: "dead", label: "Dead-letter", render: (i) => (i.open_dead_letters ? <StatusBadge tone="danger">{i.open_dead_letters === 1 ? "1 abierto" : `${i.open_dead_letters} abiertos`}</StatusBadge> : <span className="text-muted">—</span>) },
  ];
  return (
    <Layout
      view="catalogo"
      title="Integraciones"
      description="Sistemas externos que intercambian datos con el MES por contratos versionados. Nadie externo accede a las tablas internas."
      actions={caps.manage_integrations && company.id ? <Button type="button" onClick={() => setCreating(true)}><Plus size={16} aria-hidden="true" />Nueva integración</Button> : undefined}
    >
      {notice}
      <FilterBar label="Filtros de integraciones">
        <CompanySelect value={company.id} companies={company.companies} />
        <FilterSelect label="Tipo" param="tipo" value={params.get("tipo") ?? ""} options={Object.entries(TYPE_LABEL) as [string, string][]} />
      </FilterBar>
      {!company.id ? company.ready && <StateView state="empty" description="No tienes empresas en tu alcance." /> : (
        <ListSection label="Integraciones" state={list} columns={columns} rowKey={(i) => i.id} filtered={!!params.get("tipo")} emptyText="Aún no hay integraciones. Crea la primera con «Nueva integración»." />
      )}
      {creating && <IntegrationForm company={company.id} onClose={() => setCreating(false)} onSaved={(item) => { setCreating(false); done(`Integración ${item.code} creada. Actívala cuando el secreto esté en el servidor.`); }} />}
    </Layout>
  );
}

function IntegrationState({ item }: { item: Integration }) {
  if (item.auth_ref && !item.secret_available) return <StatusBadge tone="warning">Falta el secreto</StatusBadge>;
  return <StatusBadge tone={item.is_active ? "success" : "neutral"}>{item.is_active ? "Activa" : "Inactiva"}</StatusBadge>;
}

function sqlFacts(item: Integration): [string, ReactNode][] {
  const reads = item.sql_reads;
  if (!reads) return [];
  return [
    ["Se lee cada", `${reads.interval_minutes} min`],
    ["Última lectura", reads.last_run_at ? `${formatDateTime(reads.last_run_at)} · ${SQL_STATUS[reads.last_status] ?? reads.last_status}` : "Todavía no"],
    ...(reads.last_error ? [["Último error", reads.last_error] as [string, ReactNode]] : []),
    ["Próxima lectura", reads.next_run_at ? formatDateTime(reads.next_run_at) : "Inactiva: no se lee"],
  ];
}

function Last24({ counts }: { counts: Integration["last_24h"] }) {
  const entries = Object.entries(counts) as [MessageStatus, number][];
  if (!entries.length) return <span className="text-muted">Sin mensajes</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {entries.map(([status, n]) => <StatusBadge key={status} tone={STATUS_TONE[status]}>{`${n} ${STATUS_LABEL[status].toLowerCase()}`}</StatusBadge>)}
    </span>
  );
}

type FormState = {
  code: string; name: string; type: IntegrationType; direction: Direction; system: string; endpoint_url: string;
  auth_ref: string; outbound_types: MessageType[]; notes: string; plant: string;
};

function IntegrationForm({ company, item, onClose, onSaved }: { company: string; item?: Integration; onClose: () => void; onSaved: (item: Integration) => void }) {
  const [form, setForm] = useState<FormState>({
    code: item?.code ?? "", name: item?.name ?? "", type: item?.type ?? "erp", direction: item?.direction ?? "both",
    system: item?.system ?? "", endpoint_url: item?.endpoint_url ?? "", auth_ref: item?.auth_ref ?? "env:",
    outbound_types: item?.outbound_types ?? [], notes: item?.notes ?? "", plant: item?.plant?.id ?? "",
  });
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setForm((s) => ({ ...s, [key]: value }));
  const plants = useOrgContext().plants.filter((p) => p.company === company);
  const bi = form.type === "bi";
  const hasOutbound = !bi && form.direction !== "inbound";
  return (
    <RecordForm
      title={item ? `Editar ${item.code}` : "Nueva integración"}
      description="El secreto nunca se escribe aquí: indica el nombre de la variable de entorno del servidor que lo contiene."
      submitLabel={item ? "Guardar cambios" : "Crear integración"}
      onClose={onClose}
      onSubmit={async () => {
        // BI (Sprint 16): solo lectura con llave; sin secreto, URL ni datos de salida.
        const common = bi
          ? { name: form.name, notes: form.notes, plant: form.plant || null }
          : { name: form.name, endpoint_url: form.endpoint_url, auth_ref: form.auth_ref, outbound_types: hasOutbound ? form.outbound_types : [], notes: form.notes, plant: form.plant || null };
        const saved = item
          ? await api<Integration>(`/integrations/${item.id}/`, { method: "PATCH", body: common })
          : await api<Integration>("/integrations/", { method: "POST", body: { ...common, company, code: form.code, type: form.type, direction: bi ? "outbound" : form.direction, system: form.system } });
        onSaved(saved);
      }}
    >
      {(f) => (
        <FormSection title="Datos de la integración">
          <Field label="Código" required error={fieldError(f, "code")} hint="Mayúsculas, números, - y _.">{({ id, invalid, describedBy }) => <TextInput id={id} value={form.code} disabled={!!item} onChange={(e) => set("code", e.target.value.toUpperCase())} invalid={invalid} aria-describedby={describedBy} maxLength={40} />}</Field>
          <Field label="Nombre" required error={fieldError(f, "name")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={form.name} onChange={(e) => set("name", e.target.value)} invalid={invalid} aria-describedby={describedBy} maxLength={200} />}</Field>
          <Field label="Tipo" required error={fieldError(f, "type")}>{({ id }) => (
            <Select id={id} value={form.type} disabled={!!item} onChange={(e) => set("type", e.target.value as IntegrationType)}>
              {/* SQL Server se crea en Jazzmin: ahí van el servidor y su contraseña. */}
              {Object.entries(TYPE_LABEL).filter(([value]) => value !== "sqlserver").map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </Select>
          )}</Field>
          {!bi && <Field label="Dirección" required error={fieldError(f, "direction")}>{({ id }) => (
            <Select id={id} value={form.direction} disabled={!!item} onChange={(e) => set("direction", e.target.value as Direction)}>
              {Object.entries(DIRECTION_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </Select>
          )}</Field>}
          <Field label="Sistema externo" required error={fieldError(f, "system")} hint="Identificador del ERP o SCADA; el mismo de las equivalencias de códigos.">{({ id, invalid, describedBy }) => <TextInput id={id} value={form.system} disabled={!!item} onChange={(e) => set("system", e.target.value.toUpperCase())} invalid={invalid} aria-describedby={describedBy} maxLength={50} />}</Field>
          <Field label="Planta (opcional)" error={fieldError(f, "plant")}>{({ id }) => (
            <Select id={id} value={form.plant} onChange={(e) => set("plant", e.target.value)}>
              <option value="">Toda la empresa</option>
              {plants.map((p) => <option key={p.id} value={p.id}>{p.code} · {p.name}</option>)}
            </Select>
          )}</Field>
          {bi && <p className="sm:col-span-6 text-sm text-muted">La herramienta de BI lee los 8 conjuntos de datos de esta empresa con la llave que generes (GET /api/v1/bi/v1/…). No envía datos al MES ni recibe webhooks.</p>}
          {!bi && <Field label="Referencia del secreto" required span={6} error={fieldError(f, "auth_ref")} hint="Formato env:NOMBRE. El valor vive solo en el servidor (mínimo 32 caracteres).">{({ id, invalid, describedBy }) => <TextInput id={id} value={form.auth_ref} onChange={(e) => set("auth_ref", e.target.value)} invalid={invalid} aria-describedby={describedBy} maxLength={70} className="font-technical" />}</Field>}
          {hasOutbound && (
            <>
              <Field label="URL del webhook (opcional)" span={6} error={fieldError(f, "endpoint_url")} hint="https. Sin URL, el ERP consulta los resultados con el cursor de salida.">{({ id, invalid, describedBy }) => <TextInput id={id} value={form.endpoint_url} onChange={(e) => set("endpoint_url", e.target.value)} invalid={invalid} aria-describedby={describedBy} placeholder="https://erp.ejemplo/webhooks/mes" />}</Field>
              <fieldset className="sm:col-span-6">
                <legend className="mb-1.5 text-sm font-medium text-fg">Datos que salen hacia el sistema externo</legend>
                {OUTBOUND_TYPES.map((t) => (
                  <label key={t} className="mr-4 inline-flex min-h-11 items-center gap-2 text-sm">
                    <input type="checkbox" checked={form.outbound_types.includes(t)} onChange={(e) => set("outbound_types", e.target.checked ? [...form.outbound_types, t] : form.outbound_types.filter((x) => x !== t))} />
                    {MESSAGE_TYPE_LABEL[t]}
                  </label>
                ))}
                {fieldError(f, "outbound_types") && <p className="text-sm text-danger">{fieldError(f, "outbound_types")}</p>}
              </fieldset>
            </>
          )}
          <Field label="Notas" span={6} error={fieldError(f, "notes")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={form.notes} onChange={(e) => set("notes", e.target.value)} invalid={invalid} aria-describedby={describedBy} maxLength={500} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}

// --- Detalle: configuración, llave, prueba, mapeos y archivos ------------------------------------

function IntegrationDetail({ id }: { id: string }) {
  const { tick, done, view: notice } = useNotice();
  const state = useApi<Integration>(`/integrations/${id}/`, tick);
  const [editing, setEditing] = useState(false);
  const [disabling, setDisabling] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [issued, setIssued] = useState<string | null>(null);
  const [test, setTest] = useState<{ ok: boolean; checks: { check: string; ok: boolean; detail: string }[] } | null>(null);
  const [error, setError] = useState<ReturnType<typeof toApiError> | null>(null);
  const item = state.data;
  const run = async (action: () => Promise<void>) => {
    setError(null);
    try { await action(); } catch (reason) { setError(toApiError(reason)); }
  };
  if (state.error) return <Layout view="catalogo" title="Integración" description=""><ApiErrorView error={state.error} onRetry={state.reload} /></Layout>;
  if (!item) return <Layout view="catalogo" title="Integración" description=""><StateView state="loading" /></Layout>;
  const can = item.capabilities;
  const sql = item.type === "sqlserver";
  return (
    <Layout
      view="catalogo"
      title={item.code}
      description={`${item.name} · ${TYPE_LABEL[item.type]} · ${DIRECTION_LABEL[item.direction]} · contrato ${item.contract_version}`}
      actions={
        <>
          {can.test && <Button type="button" variant="secondary" onClick={() => void run(async () => setTest(await api(`/integrations/${item.id}/test/`, { method: "POST" })))}><Stethoscope size={16} aria-hidden="true" />Probar</Button>}
          {can.manage && !sql && <Button type="button" variant="secondary" onClick={() => setEditing(true)}><Pencil size={16} aria-hidden="true" />Editar</Button>}
          {can.manage && (item.is_active
            ? <Button type="button" variant="secondary" onClick={() => setDisabling(true)}><Power size={16} aria-hidden="true" />Desactivar</Button>
            : <Button type="button" onClick={() => void run(async () => { await api(`/integrations/${item.id}/enable/`, { method: "POST", body: {} }); done("Integración activada."); })}><Power size={16} aria-hidden="true" />Activar</Button>)}
        </>
      }
    >
      {notice}
      {error && <div className="mb-4"><ErrorAlert error={error} /></div>}
      {test && (
        <section aria-label="Resultado de la prueba" className="mb-4 rounded-2xl border border-line bg-card p-4">
          <h2 className="font-semibold text-heading">{test.ok ? "Prueba correcta" : "La prueba encontró problemas"}</h2>
          <ul className="mt-2 space-y-1 text-sm">{test.checks.map((c) => <li key={c.check}><StatusBadge tone={c.ok ? "success" : "danger"}>{c.ok ? "Bien" : "Revisar"}</StatusBadge> {c.detail}</li>)}</ul>
        </section>
      )}
      <div className="space-y-6">
        <Facts rows={[
          ["Empresa", item.company.name],
          ["Planta", item.plant?.code ?? "Toda la empresa"],
          ["Sistema externo", <span className="font-technical">{item.system}</span>],
          ["Estado", <IntegrationState item={item} />],
          ...(sql ? sqlFacts(item) : ([
            ["Referencia del secreto", <span className="font-technical">{item.auth_ref} {item.secret_available ? "(disponible en el servidor)" : "(no está en el servidor)"}</span>],
            ["Webhook de salida", item.endpoint_url || (item.direction === "inbound" ? "No aplica" : "Sin URL: el ERP consulta con cursor")],
            ["Datos de salida", item.outbound_types.map((t) => MESSAGE_TYPE_LABEL[t]).join(", ") || "Ninguno"],
          ] as [string, ReactNode][])),
          ["Últimas 24 h", <Last24 counts={item.last_24h} />],
        ]} />
        {sql && <p className="rounded-2xl border border-line bg-card p-5 text-sm">Esta integración solo lee el SQL Server de la empresa. El servidor, las vistas y las columnas se configuran en la administración (Jazzmin), en Integraciones › Conexiones SQL Server.</p>}
        {!sql && <section aria-label="Llave de acceso" className="rounded-2xl border border-line bg-card p-5 shadow-sm">
          <h2 className="text-lg font-semibold text-heading">Llave de acceso</h2>
          <p className="mt-1 text-sm text-muted">El sistema externo envía la llave (Bearer) y firma cada mensaje con HMAC-SHA256 usando el secreto. El MES solo guarda la huella de la llave.</p>
          <p className="mt-3 text-sm">{item.key ? <>Llave <span className="font-technical">{item.key.prefix}…</span> creada {formatDateTime(item.key.created_at)} · {item.key.last_used_at ? `usada ${formatDateTime(item.key.last_used_at)}` : "sin usar"}</> : "Sin llave activa."}</p>
          {can.manage && (
            <div className="mt-3 flex flex-wrap gap-2">
              <button type="button" className={rowButton} onClick={() => void run(async () => { const body = await api<{ key: string }>(`/integrations/${item.id}/key/`, { method: "POST" }); setIssued(body.key); done("Llave generada."); })}><KeyRound size={15} aria-hidden="true" />{item.key ? "Rotar llave" : "Generar llave"}</button>
              {item.key && <button type="button" className={rowButton} onClick={() => setRevoking(true)}><ShieldOff size={15} aria-hidden="true" />Revocar</button>}
            </div>
          )}
        </section>}
        {!sql && item.direction !== "outbound" && <Mappings item={item} />}
        {!sql && item.direction !== "outbound" && item.is_active && <Files item={item} onImported={(m) => done(m)} />}
        {item.direction !== "inbound" && <Export item={item} />}
        <section aria-label="Mensajes recientes">
          <a className={rowButton} href={href("/integraciones", { vista: "monitor", integracion: item.id })}><ArrowLeftRight size={15} aria-hidden="true" />Ver mensajes de esta integración</a>
        </section>
      </div>
      {editing && <IntegrationForm company={item.company.id} item={item} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); done("Cambios guardados."); }} />}
      {disabling && (
        <ConfirmDialog title={`Desactivar ${item.code}`} message={sql ? "Se deja de leer el SQL Server hasta reactivarla. Lo ya recibido se conserva." : "Los mensajes que lleguen se rechazan hasta reactivarla. Lo ya recibido se conserva."} confirmLabel="Desactivar" requireReason destructive
          onConfirm={async (reason) => { await api(`/integrations/${item.id}/disable/`, { method: "POST", body: { reason } }); setDisabling(false); done("Integración desactivada."); }}
          onClose={() => setDisabling(false)} />
      )}
      {revoking && (
        <ConfirmDialog title="Revocar la llave" message="El sistema externo deja de enviar y consultar hasta que configures una llave nueva." confirmLabel="Revocar llave" destructive
          onConfirm={async () => { await api(`/integrations/${item.id}/key/revoke/`, { method: "POST" }); setRevoking(false); done("Llave revocada."); }}
          onClose={() => setRevoking(false)} />
      )}
      {issued && (
        <Modal title={`Llave de ${item.code}`} description="Se muestra una sola vez." onClose={() => setIssued(null)}>
          <div className="space-y-4 px-5 py-5 sm:px-6">
            <p className="rounded-xl border border-line bg-surface px-4 py-3 text-sm font-semibold">Cópiala ahora y entrégala por un canal seguro a quien administra el sistema externo. No la envíes por chat ni la guardes en archivos del proyecto.</p>
            <p className="select-all break-all rounded-xl border border-line bg-surface px-4 py-3 font-technical text-sm" data-testid="integration-key">{issued}</p>
            <div className="flex justify-end"><Button type="button" onClick={() => setIssued(null)}>Listo</Button></div>
          </div>
        </Modal>
      )}
    </Layout>
  );
}

const MAPPING_STATUS: Record<MappingProfile["status"], [string, "success" | "info" | "neutral"]> = {
  draft: ["Borrador", "info"], published: ["Publicado", "success"], retired: ["Retirado", "neutral"],
};

function Mappings({ item }: { item: Integration }) {
  const { tick, done, view: notice } = useNotice();
  const list = useApi<Page<MappingProfile>>(`/integrations/${item.id}/mappings/?page_size=100`, tick);
  const [editing, setEditing] = useState<MessageType | null>(null);
  const [error, setError] = useState<ReturnType<typeof toApiError> | null>(null);
  const act = async (profile: MappingProfile, action: "publish" | "retire" | "discard", message: string) => {
    setError(null);
    try { await api(`/mapping-profiles/${profile.id}/${action}/`, { method: "POST" }); done(message); } catch (reason) { setError(toApiError(reason)); }
  };
  return (
    <section aria-label="Mapeos" className="rounded-2xl border border-line bg-card p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold text-heading">Mapeos declarativos</h2>
          <p className="mt-1 text-sm text-muted">Sin mapeo publicado, el mensaje usa el contrato v1 del MES tal cual. Un mapeo publicado no se edita: se publica una versión nueva y cada mensaje guarda la versión con que se procesó.</p>
        </div>
        {item.capabilities.manage && (
          <Select aria-label="Nuevo borrador de mapeo" value="" onChange={(e) => e.target.value && setEditing(e.target.value as MessageType)} className="max-w-xs">
            <option value="">Nuevo borrador…</option>
            {INBOUND_TYPES.map((t) => <option key={t} value={t}>{MESSAGE_TYPE_LABEL[t]}</option>)}
          </Select>
        )}
      </div>
      {notice}
      {error && <div className="mt-3"><ErrorAlert error={error} /></div>}
      {list.error && <ApiErrorView error={list.error} onRetry={list.reload} compact />}
      {list.data && list.data.count === 0 && <p className="mt-3 text-sm text-muted">Sin mapeos: se aplica el contrato v1.</p>}
      <ul className="mt-3 divide-y divide-line">
        {list.data?.results.map((m) => (
          <li key={m.id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
            <span>
              <span className="font-medium">{MESSAGE_TYPE_LABEL[m.message_type]} · v{m.version_no}</span> <StatusBadge tone={MAPPING_STATUS[m.status][1]}>{MAPPING_STATUS[m.status][0]}</StatusBadge>
              <span className="block text-xs text-muted">{m.change_summary || "Sin resumen"} · {m.published_at ? `publicado ${formatDateTime(m.published_at)}` : `creado ${formatDateTime(m.created_at)}`}</span>
            </span>
            {item.capabilities.manage && (
              <span className="flex gap-1">
                {m.status === "draft" && <button type="button" className={rowButton} onClick={() => void act(m, "publish", `Mapeo v${m.version_no} publicado.`)}>Publicar</button>}
                {m.status === "draft" && <button type="button" className={rowButton} onClick={() => void act(m, "discard", "Borrador descartado.")}>Descartar</button>}
                {m.status === "published" && <button type="button" className={rowButton} onClick={() => void act(m, "retire", "Mapeo retirado: vuelve el contrato v1.")}>Retirar</button>}
              </span>
            )}
          </li>
        ))}
      </ul>
      {editing && (
        <MappingForm item={item} type={editing} base={list.data?.results.find((m) => m.message_type === editing && m.status !== "retired")} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); done("Borrador guardado. Publícalo para usarlo."); }} />
      )}
    </section>
  );
}

const MAPPING_HELP = `{
  "fields": {
    "external_no": {"source": "AUFNR", "transforms": ["trim"]},
    "quantity": {"source": "GAMNG", "transforms": [{"decimal": ","}]},
    "uom": {"source": "MEINS", "transforms": [{"code_map": "unit"}]},
    "planned_start": {"source": "GSTRP", "transforms": [{"date": "%d/%m/%Y %H:%M", "tz": "America/Bogota"}]}
  }
}`;

function MappingForm({ item, type, base, onClose, onSaved }: { item: Integration; type: MessageType; base?: MappingProfile; onClose: () => void; onSaved: () => void }) {
  const [text, setText] = useState(base ? JSON.stringify(base.definition, null, 2) : MAPPING_HELP);
  const [summary, setSummary] = useState("");
  const [parseError, setParseError] = useState("");
  return (
    <RecordForm
      title={`Borrador de mapeo: ${MESSAGE_TYPE_LABEL[type]}`}
      description="Transformaciones permitidas: trim, upper, lower, decimal, date, code_map (equivalencias), map (tabla de valores). No se ejecuta código."
      submitLabel="Guardar borrador"
      onClose={onClose}
      onSubmit={async () => {
        let definition: unknown;
        try { definition = JSON.parse(text); setParseError(""); } catch { setParseError("El mapeo no es JSON válido."); throw new Error("El mapeo no es JSON válido."); }
        await api(`/integrations/${item.id}/mappings/`, { method: "POST", body: { message_type: type, definition, change_summary: summary } });
        onSaved();
      }}
    >
      {(f) => (
        <FormSection title="Definición">
          <Field label="Definición (JSON)" required span={6} error={parseError || fieldError(f, "definition")}>{({ id, invalid, describedBy }) => <TextArea id={id} value={text} onChange={(e) => setText(e.target.value)} invalid={invalid} aria-describedby={describedBy} rows={14} className="font-technical text-xs" />}</Field>
          <Field label="Resumen del cambio" span={6} error={fieldError(f, "change_summary")}>{({ id, invalid, describedBy }) => <TextInput id={id} value={summary} onChange={(e) => setSummary(e.target.value)} invalid={invalid} aria-describedby={describedBy} maxLength={500} />}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}

function Files({ item, onImported }: { item: Integration; onImported: (message: string) => void }) {
  const [type, setType] = useState<MessageType>("order");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<IntegrationFile | null>(null);
  const [error, setError] = useState<ReturnType<typeof toApiError> | null>(null);
  if (!item.capabilities.manage) return null;
  const upload = async () => {
    if (!file) return;
    setBusy(true); setError(null);
    try { setPreview(await previewFile(item.id, type, file)); } catch (reason) { setError(toApiError(reason)); } finally { setBusy(false); }
  };
  const confirm = async () => {
    if (!preview) return;
    setBusy(true); setError(null);
    try {
      const result = await api<IntegrationFile>(`/integration-files/${preview.id}/import/`, { method: "POST" });
      setPreview(result);
      onImported(`Archivo ${result.file_name} importado. Correlación ${result.correlation_id}.`);
    } catch (reason) { setError(toApiError(reason)); } finally { setBusy(false); }
  };
  const counts = preview?.counts as { rows?: number; messages?: number; valid?: number; invalid?: number } | undefined;
  return (
    <section aria-label="Importar archivo" className="rounded-2xl border border-line bg-card p-5 shadow-sm">
      <h2 className="flex items-center gap-2 text-lg font-semibold text-heading"><FileUp size={18} aria-hidden="true" />Importar JSON o CSV</h2>
      <p className="mt-1 text-sm text-muted">Hasta 10 MB y 10.000 filas. Primero se muestra la vista previa: nada se escribe hasta confirmar. Las columnas que el contrato no usa se avisan y se ignoran; las celdas que empiezan con = + - @ se neutralizan.</p>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        <label className="block"><span className="mb-1.5 block text-sm font-medium">Tipo</span>
          <Select value={type} onChange={(e) => setType(e.target.value as MessageType)}>{FILE_TYPES.map((t) => <option key={t} value={t}>{MESSAGE_TYPE_LABEL[t]}</option>)}</Select>
        </label>
        <label className="block"><span className="mb-1.5 block text-sm font-medium">Archivo</span>
          <input type="file" accept=".csv,.json,text/csv,application/json" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setPreview(null); }} className="block min-h-11 text-sm" />
        </label>
        <Button type="button" disabled={!file || busy} onClick={() => void upload()}><Upload size={16} aria-hidden="true" />{busy ? "Analizando…" : "Vista previa"}</Button>
      </div>
      {error && <div className="mt-3"><ErrorAlert error={error} /></div>}
      {preview && counts && (
        <div className="mt-4 space-y-3" data-testid="file-preview">
          <p className="text-sm"><b>{preview.file_name}</b>: {counts.rows} filas → {counts.messages} mensajes · <span className="text-success-text">{counts.valid} válidos</span> · <span className="text-danger">{counts.invalid} con errores</span></p>
          {preview.warnings.length > 0 && (
            <ul className="max-h-48 overflow-auto rounded-xl border border-line bg-surface p-3 text-xs">
              {preview.warnings.slice(0, 100).map((w, i) => <li key={i}>{w.row ? `Fila ${w.row} · ` : ""}{w.field}: {w.message}</li>)}
            </ul>
          )}
          {preview.status === "preview"
            ? <Button type="button" disabled={busy || !counts.valid} onClick={() => void confirm()}>Importar {counts.valid} válidos</Button>
            : <p className="text-sm"><StatusBadge tone="success">Importado</StatusBadge> <a className="hover:underline" href={href("/integraciones", { vista: "traza", correlacion: preview.correlation_id })}>Ver la traza</a></p>}
        </div>
      )}
    </section>
  );
}

function Export({ item }: { item: Integration }) {
  const [error, setError] = useState<ReturnType<typeof toApiError> | null>(null);
  if (!item.outbound_types.length) return null;
  return (
    <section aria-label="Conciliación" className="rounded-2xl border border-line bg-card p-5 shadow-sm">
      <h2 className="text-lg font-semibold text-heading">Conciliación con el ERP</h2>
      <p className="mt-1 text-sm text-muted">Exporta lo enviado y su estado (entregado, confirmado por el ERP, pendiente) a partir del resumen, sin descifrar contenido.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {item.outbound_types.map((t) => (
          <button key={t} type="button" className={rowButton} onClick={() => void downloadFile(`/integrations/${item.id}/export/?type=${t}&format=csv`, `${item.code}-${t}.csv`).catch((reason) => setError(toApiError(reason)))}>
            <Download size={15} aria-hidden="true" />{MESSAGE_TYPE_LABEL[t]} (CSV)
          </button>
        ))}
      </div>
      {error && <div className="mt-3"><ErrorAlert error={error} /></div>}
    </section>
  );
}

// --- Monitor y dead-letter -------------------------------------------------------------------------

function Monitor({ params, deadLetter = false }: { params: URLSearchParams; deadLetter?: boolean }) {
  const { tick, done, view: notice } = useNotice();
  const [open, setOpen] = useState<string | null>(null);
  const paging = listParams(params, "-seq");
  const values = {
    integration: params.get("integracion"),
    status: deadLetter ? "dead_letter" : params.get("estado"),
    direction: params.get("direccion"),
    message_type: params.get("tipo"),
    q: params.get("q"),
  };
  const list = useApi<Page<Message>>(buildQuery("/integration-messages/", values, { page: paging.page, pageSize: paging.pageSize }), tick);
  const filtered = Object.entries(values).some(([k, v]) => v && !(deadLetter && k === "status"));
  const columns: Column<Message>[] = [
    { key: "seq", label: "#", render: (m) => <span className="font-technical">{m.seq}</span> },
    { key: "msg", label: "Mensaje", render: (m) => <button type="button" className="text-left hover:underline" onClick={() => setOpen(m.id)}><span className="font-technical">{m.external_id}</span><span className="block text-xs text-muted">{m.integration.code} · {m.direction === "inbound" ? "Entrada" : "Salida"} · {MESSAGE_TYPE_LABEL[m.message_type]}</span></button> },
    { key: "status", label: "Estado", render: (m) => <span><StatusPill status={m.status} />{m.errors[0] && <span className="mt-1 block max-w-xs truncate text-xs text-danger">{m.errors[0].message}</span>}</span> },
    { key: "attempts", label: "Intentos", render: (m) => <span>{m.attempts}{m.next_attempt_at && <span className="block text-xs text-muted">Próximo {formatDateTime(m.next_attempt_at)}</span>}</span> },
    { key: "at", label: "Recibido", render: (m) => formatDateTime(m.received_at) },
  ];
  return (
    <Layout
      view={deadLetter ? "dead-letter" : "monitor"}
      title={deadLetter ? "Dead-letter" : "Monitor de mensajes"}
      description={deadLetter
        ? "Mensajes de salida que agotaron reintentos o tuvieron un error permanente. Reintentar o cancelar pide motivo y queda auditado."
        : "Cada mensaje de entrada y salida con su estado, intentos y correlación. El resumen está redactado; el contenido completo pide permiso especial."}
    >
      {notice}
      <FilterBar label="Filtros de mensajes">
        <SearchField value={params.get("q") ?? ""} label="Identificador externo" />
        {!deadLetter && <FilterSelect label="Estado" param="estado" value={params.get("estado") ?? ""} options={Object.entries(STATUS_LABEL) as [string, string][]} />}
        <FilterSelect label="Dirección" param="direccion" value={params.get("direccion") ?? ""} options={[["inbound", "Entrada"], ["outbound", "Salida"]]} />
        <FilterSelect label="Tipo" param="tipo" value={params.get("tipo") ?? ""} options={Object.entries(MESSAGE_TYPE_LABEL) as [string, string][]} />
        {params.get("integracion") && <Button type="button" variant="secondary" onClick={() => updateParams({ integracion: null, pagina: null })}>Todas las integraciones</Button>}
      </FilterBar>
      <ListSection label={deadLetter ? "Dead-letter" : "Mensajes"} state={list} columns={columns} rowKey={(m) => m.id} filtered={filtered}
        emptyText={deadLetter ? "No hay mensajes en dead-letter." : "Todavía no hay mensajes."}
        actions={(m) => <button type="button" className={rowButton} onClick={() => setOpen(m.id)} aria-label={`Ver mensaje ${m.external_id}`}><Eye size={15} aria-hidden="true" />Ver</button>} />
      {open && <MessageModal id={open} onClose={() => setOpen(null)} onChanged={(text) => { setOpen(null); done(text); }} />}
    </Layout>
  );
}

const RETRYABLE: MessageStatus[] = ["rejected", "dead_letter"];
const CANCELLABLE: MessageStatus[] = ["rejected", "dead_letter", "pending", "retrying", "available"];

function MessageModal({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: (text: string) => void }) {
  const caps = useCaps();
  const state = useApi<MessageDetail>(`/integration-messages/${id}/`);
  const [asking, setAsking] = useState<"retry" | "cancel" | "payload" | null>(null);
  const [payload, setPayload] = useState<unknown>(null);
  const m = state.data;
  return (
    <Modal title={m ? `Mensaje ${m.external_id}` : "Mensaje"} description={m ? `${m.integration.code} · ${MESSAGE_TYPE_LABEL[m.message_type]}` : undefined} onClose={onClose}>
      <div className="space-y-4 px-5 py-5 sm:px-6">
        {state.error && <ApiErrorView error={state.error} onRetry={state.reload} compact />}
        {!m && !state.error && <StateView state="loading" />}
        {m && (
          <>
            <Facts rows={[
              ["Estado", <StatusPill status={m.status} />],
              ["Correlación", <a className="font-technical hover:underline" href={href("/integraciones", { vista: "traza", correlacion: m.correlation_id })}>{m.correlation_id}</a>],
              ["Origen", `${m.source} · ${m.system}`],
              ["Revisión", m.revision ?? "—"],
              ["Versión de mapeo", m.mapping_version ? `v${m.mapping_version}` : "Contrato v1"],
              ["Resultado", m.entity ? `${m.entity.type} ${m.entity.id.slice(0, 8)}…` : "—"],
            ]} />
            {m.errors.length > 0 && (
              <div><h3 className="mb-1 text-sm font-semibold">Errores</h3>
                <ul className="space-y-1 text-sm">{m.errors.map((e, i) => <li key={i}><span className="font-technical">{e.field}</span>: {e.message}</li>)}</ul>
              </div>
            )}
            <div><h3 className="mb-1 text-sm font-semibold">Resumen (redactado)</h3><pre className="max-h-48 overflow-auto rounded-xl border border-line bg-surface p-3 text-xs">{JSON.stringify(m.summary, null, 2)}</pre></div>
            {m.attempts_detail.length > 0 && (
              <div><h3 className="mb-1 text-sm font-semibold">Intentos</h3>
                <ul className="divide-y divide-line text-sm">
                  {m.attempts_detail.map((a) => (
                    <li key={a.number} className="py-1.5">#{a.number} · {a.outcome}{a.http_status ? ` · HTTP ${a.http_status}` : ""}{a.error_message && a.error_message !== `HTTP ${a.http_status}` ? ` · ${a.error_message}` : ""} <span className="text-xs text-muted">{formatDateTime(a.started_at)}{a.actor?.display_name ? ` · ${a.actor.display_name}` : ""}</span></li>
                  ))}
                </ul>
              </div>
            )}
            {m.dead_letters.length > 0 && (
              <div><h3 className="mb-1 text-sm font-semibold">Dead-letter</h3>
                <ul className="text-sm">{m.dead_letters.map((d, i) => <li key={i}>{d.reason} ({formatDateTime(d.created_at)}){d.resolution ? ` · ${d.resolution}: ${d.resolution_reason}` : " · abierto"}</li>)}</ul>
              </div>
            )}
            {payload !== null && <div><h3 className="mb-1 text-sm font-semibold">Contenido completo</h3><pre className="max-h-64 overflow-auto rounded-xl border border-line bg-surface p-3 text-xs">{JSON.stringify(payload, null, 2)}</pre></div>}
            <div className="flex flex-wrap gap-2">
              {caps.retry_integration_messages && RETRYABLE.includes(m.status) && <button type="button" className={rowButton} onClick={() => setAsking("retry")}><RotateCcw size={15} aria-hidden="true" />Reintentar</button>}
              {caps.retry_integration_messages && CANCELLABLE.includes(m.status) && <button type="button" className={rowButton} onClick={() => setAsking("cancel")}><Ban size={15} aria-hidden="true" />Cancelar</button>}
              {caps.view_integration_payload && m.payload_available && payload === null && <button type="button" className={rowButton} onClick={() => setAsking("payload")}><Eye size={15} aria-hidden="true" />Ver contenido completo</button>}
            </div>
          </>
        )}
      </div>
      {asking && m && (
        <ConfirmDialog
          title={asking === "retry" ? "Reintentar el mensaje" : asking === "cancel" ? "Cancelar el mensaje" : "Ver el contenido completo"}
          message={asking === "retry"
            ? (m.direction === "inbound" ? "Se vuelve a procesar con el mapeo publicado hoy; el contenido original se conserva." : "Vuelve a la cola de envío.")
            : asking === "cancel" ? "No se volverá a procesar ni enviar. Queda auditado." : "Puede contener datos sensibles del sistema externo. El acceso queda auditado con tu motivo."}
          confirmLabel={asking === "retry" ? "Reintentar" : asking === "cancel" ? "Cancelar mensaje" : "Ver contenido"}
          requireReason
          destructive={asking === "cancel"}
          onConfirm={async (reason) => {
            if (asking === "payload") {
              const body = await api<{ payload: unknown }>(`/integration-messages/${m.id}/payload/`, { method: "POST", body: { reason } });
              setPayload(body.payload);
              setAsking(null);
              return;
            }
            const result = await api<Message>(`/integration-messages/${m.id}/${asking}/`, { method: "POST", body: { reason } });
            setAsking(null);
            onChanged(`Mensaje ${m.external_id}: ${STATUS_LABEL[result.status].toLowerCase()}.`);
          }}
          onClose={() => setAsking(null)}
        />
      )}
    </Modal>
  );
}

// --- Traza -----------------------------------------------------------------------------------------

function TraceView({ params }: { params: URLSearchParams }) {
  const correlation = params.get("correlacion") ?? "";
  const [text, setText] = useState(correlation);
  const trace = useApi<Trace>(correlation ? `/integration-trace/?correlation_id=${encodeURIComponent(correlation)}` : null);
  return (
    <Layout view="traza" title="Traza por correlación" description="Sigue un dato desde que entra (ERP, SCADA o archivo) hasta la orden, la ejecución y el resultado que sale.">
      <form className="mb-4 flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); updateParams({ correlacion: text.trim() || null }); }}>
        <label className="block min-w-64 flex-1"><span className="mb-1.5 block text-sm font-medium">correlation_id</span>
          <TextInput value={text} onChange={(e) => setText(e.target.value)} className="font-technical" maxLength={64} />
        </label>
        <Button type="submit">Buscar</Button>
      </form>
      {!correlation && <StateView state="empty" description="Escribe un correlation_id (está en cada mensaje, en el historial de la orden y en la cabecera X-Correlation-ID)." />}
      {trace.error && <ApiErrorView error={trace.error} onRetry={trace.reload} />}
      {trace.data && (trace.data.steps.length === 0
        ? <StateView state="empty" description="No hay mensajes ni órdenes con esa correlación." />
        : (
          <div className="space-y-4">
            {trace.data.orders.length > 0 && (
              <ul className="flex flex-wrap gap-2">
                {trace.data.orders.map((o) => <li key={o.id}><a className={rowButton} href={href("/ordenes/detalle", { id: o.id })}>Orden {o.order_no} · ERP {o.external_no} · {o.product}</a></li>)}
              </ul>
            )}
            <ol className="relative space-y-3 border-l border-line pl-5" aria-label="Pasos de la traza">
              {trace.data.steps.map((s, i) => (
                <li key={i}>
                  <span className="text-xs text-muted">{formatDateTime(s.at)}</span>
                  <p className="text-sm font-medium">{s.label}</p>
                  <p className="text-xs">{s.message ? <><StatusPill status={s.message.status} /> <span className="font-technical">{s.message.external_id}</span></> : <StatusBadge tone="info">{s.status}</StatusBadge>}</p>
                </li>
              ))}
            </ol>
          </div>
        ))}
    </Layout>
  );
}
