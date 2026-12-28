import { useState } from "react";
import { Pencil, Plus } from "lucide-react";
import { api } from "../../api/client";
import { REASON_CATEGORY_LABEL, type Reason, type ReasonCategory } from "../../api/execution";
import type { Page } from "../../api/catalog";
import type { Column } from "../../components/data/DataTable";
import { Button, FormSection, Select, TextInput } from "../../components/form/Form";
import { StatusBadge } from "../../components/StatusBadge";
import { useApi } from "../../hooks/useApi";
import { RecordForm, useNotice } from "../assets/common";
import { CompanySelect, fieldError, useCaps, useCompany } from "../catalog/common";
import { FilterBar, FilterSelect, ListSection, NoAccess, buildQuery, listParams, rowButton } from "../security/common";
import { ExecutionLayout, F } from "./common";

const CATEGORIES = Object.entries(REASON_CATEGORY_LABEL) as [ReasonCategory, string][];

/** Causas que la terminal ofrece al pausar, declarar rechazo o reproceso, abortar y corregir. */
export function ExecutionReasonsPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const { tick, done, view: notice } = useNotice();
  const [editing, setEditing] = useState<Reason | "new" | null>(null);
  const category = params.get("categoria") ?? "";
  const manage = caps.manage_execution_reasons;
  const canView = manage || caps.view_execution;
  const path = canView && company.id ? buildQuery("/execution-reasons/", { company: company.id, category }, listParams(params, "")) : null;
  const list = useApi<Page<Reason>>(path, company.version + tick);
  const layout = {
    route: "/produccion/causas" as const, title: "Causas de producción", crumbs: [{ label: "Causas" }],
    description: "Razones de la empresa que se eligen en la terminal al pausar, rechazar, reprocesar, abortar o corregir.",
  };
  if (!canView) return <ExecutionLayout {...layout}><NoAccess /></ExecutionLayout>;
  const columns: Column<Reason>[] = [
    { key: "category", label: "Categoría", render: (r) => REASON_CATEGORY_LABEL[r.category] },
    { key: "code", label: "Código", render: (r) => <span className="font-technical font-semibold">{r.code}</span> },
    { key: "name", label: "Nombre", render: (r) => r.name },
    { key: "comment", label: "Comentario", render: (r) => (r.requires_comment ? "Obligatorio" : "Opcional") },
    { key: "status", label: "Estado", render: (r) => <StatusBadge tone={r.is_active ? "success" : "neutral"}>{r.is_active ? "Activa" : "Inactiva"}</StatusBadge> },
  ];
  return (
    <ExecutionLayout {...layout} actions={manage && company.id && <Button type="button" onClick={() => setEditing("new")}><Plus size={17} aria-hidden="true" />Nueva causa</Button>}>
      {notice}
      <FilterBar label="Filtrar causas">
        <CompanySelect value={company.id} companies={company.companies} />
        <FilterSelect label="Categoría" param="categoria" value={category} options={CATEGORIES} all="Todas" />
      </FilterBar>
      <ListSection
        label="Causas de producción"
        state={list}
        columns={columns}
        rowKey={(r) => r.id}
        filtered={Boolean(category)}
        emptyText="Sin causas: la terminal no puede pausar, abortar ni corregir hasta crear al menos una de cada categoría."
        actions={manage ? (r) => <button type="button" className={rowButton} onClick={() => setEditing(r)} aria-label={`Editar ${r.code}`}><Pencil size={15} aria-hidden="true" />Editar</button> : undefined}
      />
      {editing && (
        <ReasonForm
          item={editing === "new" ? null : editing}
          company={company.id}
          category={(category || "pause") as ReasonCategory}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); done("Causa guardada."); }}
        />
      )}
    </ExecutionLayout>
  );
}

function ReasonForm({ item, company, category, onClose, onSaved }: { item: Reason | null; company: string; category: ReasonCategory; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState({
    category: item?.category ?? category, code: item?.code ?? "", name: item?.name ?? "",
    requires_comment: item?.requires_comment ?? false, is_active: item?.is_active ?? true,
  });
  const set = (c: Partial<typeof form>) => setForm((v) => ({ ...v, ...c }));
  return (
    <RecordForm
      title={item ? `Editar ${item.code}` : "Nueva causa"}
      description={item ? "La categoría y el código no cambian. Para retirar una causa, desactívala: los registros anteriores la conservan." : "Queda disponible en la terminal al guardarla."}
      onClose={onClose}
      onSubmit={async () => {
        const values = { name: form.name.trim(), requires_comment: form.requires_comment };
        if (item) await api(`/execution-reasons/${item.id}/`, { method: "PATCH", body: { ...values, is_active: form.is_active } });
        else await api("/execution-reasons/", { method: "POST", body: { ...values, company, category: form.category, code: form.code.trim() } });
        onSaved();
      }}
    >
      {(errors) => (
        <FormSection title="Causa">
          {!item && <F label="Categoría" required error={fieldError(errors, "category")} span={3}><Select value={form.category} onChange={(e) => set({ category: e.target.value as ReasonCategory })}>{CATEGORIES.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</Select></F>}
          {!item && <F label="Código" required error={fieldError(errors, "code")} span={3}><TextInput value={form.code} maxLength={40} onChange={(e) => set({ code: e.target.value })} /></F>}
          <F label="Nombre" required error={fieldError(errors, "name")} span={6}><TextInput value={form.name} maxLength={150} onChange={(e) => set({ name: e.target.value })} /></F>
          <F label="Comentario" error={fieldError(errors, "requires_comment")} span={3}><Select value={form.requires_comment ? "1" : ""} onChange={(e) => set({ requires_comment: e.target.value === "1" })}><option value="">Opcional</option><option value="1">Obligatorio</option></Select></F>
          {item && <F label="Estado" error={fieldError(errors, "is_active")} span={3}><Select value={form.is_active ? "1" : ""} onChange={(e) => set({ is_active: e.target.value === "1" })}><option value="1">Activa</option><option value="">Inactiva</option></Select></F>}
        </FormSection>
      )}
    </RecordForm>
  );
}
