import { useState, type FormEvent } from "react";
import { Link2, Plus } from "lucide-react";
import { api, type ApiError } from "../../api/client";
import { CATEGORY_LABEL, type DowntimeReason, type LossCategory, type Page, type PauseLink } from "../../api/downtime";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, FormActions, Select, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { ErrorAlert, Picker, toApiError, useNotice } from "../assets/common";
import { CompanySelect, fieldError, useCaps, useCompany } from "../catalog/common";
import { ActionDialog, F } from "../execution/common";
import { Table, cell } from "../inventory/common";
import { NoAccess } from "../security/common";
import { DowntimeLayout } from "./common";

/** Ordena el catálogo como árbol: cada causa debajo de su grupo. */
export function asTree(reasons: DowntimeReason[]) {
  const children = new Map<string | null, DowntimeReason[]>();
  for (const r of reasons) children.set(r.parent, [...(children.get(r.parent) ?? []), r]);
  const known = new Set(reasons.map((r) => r.id));
  const out: DowntimeReason[] = [];
  const walk = (parent: string | null) => {
    for (const r of (children.get(parent) ?? []).sort((a, b) => a.code.localeCompare(b.code))) {
      out.push(r);
      walk(r.id);
    }
  };
  walk(null);
  // Causas cuyo padre no llegó en esta página: al final, sin perderlas.
  for (const r of reasons) if (r.parent && !known.has(r.parent) && !out.includes(r)) out.push(r);
  return out;
}

export function ReasonsPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const { tick, done, view: notice } = useNotice();
  const [creating, setCreating] = useState<DowntimeReason | "root" | null>(null);
  const [editing, setEditing] = useState<DowntimeReason | null>(null);
  const [linking, setLinking] = useState<PauseLink | null>(null);
  const list = useApi<Page<DowntimeReason>>(caps.view_downtime && company.id ? `/downtime-reasons/?company=${company.id}&page_size=500` : null, tick);
  const links = useApi<Page<PauseLink>>(caps.view_downtime && company.id ? `/pause-reason-links/?company=${company.id}&page_size=200` : null, tick);
  const layout = { route: "/paros/causas" as const, title: "Causas de paro", description: "Catálogo de la empresa en hasta 3 niveles: grupo, causa y subcausa. Cada causa es planificada o no planificada." };
  if (!caps.view_downtime) return <DowntimeLayout {...layout}><NoAccess /></DowntimeLayout>;
  const manage = caps.manage_downtime_reasons;
  return (
    <DowntimeLayout {...layout} actions={manage && <Button type="button" onClick={() => setCreating("root")}><Plus size={16} aria-hidden="true" />Nuevo grupo</Button>}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2"><CompanySelect value={company.id} companies={company.companies} /></div>
      {list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data ? <StateView state="loading" title="Cargando causas" /> : list.data.results.length === 0 ? (
        <StateView state="empty" title="Sin causas" description="Crea los grupos de causas de la empresa (por ejemplo, Mecánicas o Cambios)." />
      ) : (
        <Table caption="Causas de paro" head={["Código", "Nombre", "Tipo", "Categoría", "Estado", ""]} min="52rem">
          {asTree(list.data.results).map((r) => (
            <tr key={r.id} className="border-t border-line">
              <td className={cell}><span className="font-technical font-semibold" style={{ paddingLeft: `${(r.level - 1) * 1.25}rem` }}>{r.code}</span></td>
              <td className={cell}>{r.name}{r.equipment_types.length > 0 && <div className="text-xs text-muted">Aplica a: {r.equipment_types.map((t) => t.code).join(", ")}</div>}</td>
              <td className={cell}><StatusBadge tone={r.planned ? "info" : "neutral"}>{r.planned ? "Planificado" : "No planificado"}</StatusBadge></td>
              <td className={cell}>{CATEGORY_LABEL[r.category]}</td>
              <td className={cell}>{r.is_active ? "Activa" : "Inactiva"}</td>
              <td className={`${cell} text-right`}>
                {manage && (
                  <div className="flex flex-wrap justify-end gap-2">
                    {r.is_active && r.level < 3 && <Button type="button" variant="secondary" onClick={() => setCreating(r)}>Agregar subcausa</Button>}
                    <Button type="button" variant="secondary" onClick={() => setEditing(r)}>Editar</Button>
                  </div>
                )}
              </td>
            </tr>
          ))}
        </Table>
      )}
      <h2 className="mt-8 text-lg font-semibold text-heading">Causas de pausa de la terminal</h2>
      <p className="mt-1 text-sm text-muted">Una pausa de ejecución con una causa enlazada llega ya clasificada; sin enlace, el paro queda en la bandeja.</p>
      <div className="mt-3">
        {links.error ? <ApiErrorView error={links.error} onRetry={links.reload} /> : !links.data ? <StateView state="loading" title="Cargando causas de pausa" /> : links.data.results.length === 0 ? (
          <StateView state="empty" title="Sin causas de pausa" description="Las causas de pausa se crean en Producción › Causas." />
        ) : (
          <Table caption="Causas de pausa enlazadas" head={["Causa de pausa", "Causa de paro", ""]} min="40rem">
            {links.data.results.map((l) => (
              <tr key={l.execution_reason.id} className="border-t border-line">
                <td className={cell}><span className="font-technical font-semibold">{l.execution_reason.code}</span> {l.execution_reason.name}</td>
                <td className={cell}>{l.reason ? `${l.reason.code} · ${l.reason.name}` : <StatusBadge tone="warning">Sin enlazar</StatusBadge>}</td>
                <td className={`${cell} text-right`}>{manage && <Button type="button" variant="secondary" onClick={() => setLinking(l)}><Link2 size={16} aria-hidden="true" />Enlazar</Button>}</td>
              </tr>
            ))}
          </Table>
        )}
      </div>
      {creating && <ReasonDialog company={company.id} parent={creating === "root" ? null : creating} onClose={() => setCreating(null)} onDone={(r) => { setCreating(null); done(`Causa ${r.code} creada.`); }} />}
      {editing && <EditReasonDialog reason={editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); done("Causa actualizada."); }} />}
      {linking && <LinkDialog link={linking} company={company.id} onClose={() => setLinking(null)} onDone={() => { setLinking(null); done("Enlace guardado."); }} />}
    </DowntimeLayout>
  );
}

function ReasonDialog({ company, parent, onClose, onDone }: { company: string; parent: DowntimeReason | null; onClose: () => void; onDone: (r: DowntimeReason) => void }) {
  const [code, setCode] = useState(parent ? `${parent.code}-` : "");
  const [name, setName] = useState("");
  const [planned, setPlanned] = useState(parent?.planned ?? false);
  const [category, setCategory] = useState<LossCategory>(parent?.category ?? "breakdown");
  return (
    <ActionDialog<DowntimeReason>
      title={parent ? `Nueva subcausa de ${parent.code}` : "Nuevo grupo de causas"}
      submitLabel="Crear"
      path="/downtime-reasons/"
      body={() => ({ company, ...(parent ? { parent: parent.id } : {}), code: code.trim(), name: name.trim(), planned, category })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <>
          <F label="Código" error={fieldError(fields, "code")} span={2} required><TextInput value={code} maxLength={40} onChange={(e) => setCode(e.target.value)} /></F>
          <F label="Nombre" error={fieldError(fields, "name")} span={4} required><TextInput value={name} maxLength={150} onChange={(e) => setName(e.target.value)} /></F>
          <F label="Tipo" span={3}><Select value={planned ? "1" : ""} onChange={(e) => setPlanned(e.target.value === "1")}><option value="">No planificado (resta disponibilidad)</option><option value="1">Planificado (resta tiempo planificado)</option></Select></F>
          <F label="Categoría" error={fieldError(fields, "category")} span={3}><Select value={category} onChange={(e) => setCategory(e.target.value as LossCategory)}>{(Object.keys(CATEGORY_LABEL) as LossCategory[]).map((c) => <option key={c} value={c}>{CATEGORY_LABEL[c]}</option>)}</Select></F>
        </>
      )}
    </ActionDialog>
  );
}

function EditReasonDialog({ reason, onClose, onDone }: { reason: DowntimeReason; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState(reason.name);
  const [planned, setPlanned] = useState(reason.planned);
  const [category, setCategory] = useState<LossCategory>(reason.category);
  const [active, setActive] = useState(reason.is_active);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api<DowntimeReason>(`/downtime-reasons/${reason.id}/`, { method: "PATCH", body: { name: name.trim(), planned, category, is_active: active } });
      onDone();
    } catch (failure) {
      setError(toApiError(failure));
      setBusy(false);
    }
  };
  const fields = error?.fields ?? {};
  return (
    <Modal title={`Editar ${reason.code}`} description="El código y el padre no cambian. Para retirar una causa, desactívala: los paros ya clasificados la conservan." onClose={onClose}>
      <form onSubmit={(event) => void submit(event)} noValidate>
        <div className="space-y-4 px-5 py-5 sm:px-6">
          {error && <ErrorAlert error={error} />}
          <F label="Nombre" error={fieldError(fields, "name")} span={6} required><TextInput value={name} maxLength={150} onChange={(e) => setName(e.target.value)} /></F>
          <F label="Tipo" span={3}><Select value={planned ? "1" : ""} onChange={(e) => setPlanned(e.target.value === "1")}><option value="">No planificado</option><option value="1">Planificado</option></Select></F>
          <F label="Categoría" span={3}><Select value={category} onChange={(e) => setCategory(e.target.value as LossCategory)}>{(Object.keys(CATEGORY_LABEL) as LossCategory[]).map((c) => <option key={c} value={c}>{CATEGORY_LABEL[c]}</option>)}</Select></F>
          <F label="Estado" span={3}><Select value={active ? "1" : ""} onChange={(e) => setActive(e.target.value === "1")}><option value="1">Activa</option><option value="">Inactiva</option></Select></F>
        </div>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}>{busy ? "Guardando…" : "Guardar"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}

function LinkDialog({ link, company, onClose, onDone }: { link: PauseLink; company: string; onClose: () => void; onDone: () => void }) {
  const [reason, setReason] = useState(link.reason?.id ?? "");
  return (
    <ActionDialog<unknown>
      title={`Enlazar la pausa ${link.execution_reason.code}`}
      description="Las pausas nuevas con esta causa llegan clasificadas. Vacío quita el enlace."
      submitLabel="Guardar"
      path="/pause-reason-links/"
      body={() => ({ execution_reason: link.execution_reason.id, reason: reason || null })}
      onClose={onClose}
      onDone={onDone}
    >
      {(fields) => (
        <F label="Causa de paro" error={fieldError(fields, "reason")} span={6}>
          <Picker<DowntimeReason> id="link-reason" path={company ? `/downtime-reasons/?company=${company}&active=true&leaf=true` : null} value={reason} onChange={(id) => setReason(id)} empty="Sin enlace" searchLabel="Buscar causa" current={link.reason ? `${link.reason.code} · ${link.reason.name}` : undefined} />
        </F>
      )}
    </ActionDialog>
  );
}
