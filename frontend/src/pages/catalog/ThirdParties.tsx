import { useState, type FormEvent } from "react";
import { Plus } from "lucide-react";
import { ApiError, api } from "../../api/client";
import type { Page } from "../../api/catalog";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button, FormActions, Select, TextInput } from "../../components/form/Form";
import { Modal } from "../../components/Modal";
import { StateView } from "../../components/StateView";
import { useApi } from "../../hooks/useApi";
import { ErrorAlert, toApiError, useNotice } from "../assets/common";
import { F } from "../execution/common";
import { Table, cell } from "../inventory/common";
import { CatalogLayout, CompanySelect, fieldError, useCaps, useCompany } from "./common";

type PersonType = "natural" | "legal";
type ThirdParty = { id: string; company: string; code: string; name: string; person_type: PersonType; tax_id: string; country: string; is_active: boolean };
const PERSON_LABEL: Record<PersonType, string> = { natural: "Persona natural", legal: "Persona jurídica" };

/** Terceros (clientes de maquila y propietarios de lotes, Sprint 08). Datos maestros: sin credenciales ni contactos. */
export function ThirdPartiesPage({ params }: { params: URLSearchParams }) {
  const caps = useCaps();
  const company = useCompany(params);
  const { tick, done, view: notice } = useNotice();
  const [creating, setCreating] = useState(false);
  const list = useApi<Page<ThirdParty>>(caps.view_catalog && company.id ? `/catalog/third-parties/?company=${company.id}&page_size=100` : null, company.version + tick);
  return (
    <CatalogLayout route="/catalogos/terceros" title="Terceros" description="Propietarios de lotes en maquila y otros terceros de la empresa."
      actions={caps.manage_third_parties && <Button type="button" onClick={() => setCreating(true)}><Plus size={16} aria-hidden="true" />Nuevo tercero</Button>}>
      {notice}
      <div className="mb-4 grid gap-3 sm:grid-cols-2"><CompanySelect value={company.id} companies={company.companies} /></div>
      {list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data ? <StateView state="loading" title="Cargando terceros" /> : list.data.results.length === 0 ? (
        <StateView state="empty" title="Sin terceros" description="Crea un tercero para registrar lotes de su propiedad." />
      ) : (
        <Table caption="Terceros" head={["Código", "Nombre", "Tipo", "Identificación", "País", "Estado"]} min="40rem">
          {list.data.results.map((t) => (
            <tr key={t.id} className="border-t border-line">
              <td className={`${cell} font-technical font-semibold`}>{t.code}</td>
              <td className={cell}>{t.name}</td>
              <td className={cell}>{PERSON_LABEL[t.person_type]}</td>
              <td className={cell}>{t.tax_id || "—"}</td>
              <td className={cell}>{t.country || "—"}</td>
              <td className={cell}>{t.is_active ? "Activo" : "Inactivo"}</td>
            </tr>
          ))}
        </Table>
      )}
      {creating && <ThirdPartyDialog company={company.id} onClose={() => setCreating(false)} onDone={(t) => { setCreating(false); done(`Tercero ${t.code} creado.`); }} />}
    </CatalogLayout>
  );
}

function ThirdPartyDialog({ company, onClose, onDone }: { company: string; onClose: () => void; onDone: (t: ThirdParty) => void }) {
  const [form, setForm] = useState({ code: "", name: "", person_type: "legal" as PersonType, tax_id: "", country: "" });
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (changes: Partial<typeof form>) => setForm((f) => ({ ...f, ...changes }));
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onDone(await api<ThirdParty>("/catalog/third-parties/", { method: "POST", body: { company, ...form, code: form.code.trim(), name: form.name.trim(), country: form.country.trim().toUpperCase() } }));
    } catch (reason) {
      setError(toApiError(reason));
      setBusy(false);
    }
  };
  const fields = error?.fields ?? {};
  return (
    <Modal title="Nuevo tercero" onClose={onClose}>
      <form onSubmit={(event) => void submit(event)} noValidate>
        <div className="space-y-4 px-5 py-5 sm:px-6">
          {error && <ErrorAlert error={error} />}
          <F label="Código" error={fieldError(fields, "code")} span={3} required><TextInput value={form.code} maxLength={40} onChange={(e) => set({ code: e.target.value })} /></F>
          <F label="Nombre" error={fieldError(fields, "name")} span={3} required><TextInput value={form.name} maxLength={150} onChange={(e) => set({ name: e.target.value })} /></F>
          <F label="Tipo de persona" error={fieldError(fields, "person_type")} span={6} required>
            <Select value={form.person_type} onChange={(e) => set({ person_type: e.target.value as PersonType })}>
              {(Object.keys(PERSON_LABEL) as PersonType[]).map((k) => <option key={k} value={k}>{PERSON_LABEL[k]}</option>)}
            </Select>
          </F>
          <F label="Identificación tributaria" error={fieldError(fields, "tax_id")} span={3}><TextInput value={form.tax_id} maxLength={30} onChange={(e) => set({ tax_id: e.target.value })} /></F>
          <F label="País (ISO)" error={fieldError(fields, "country")} span={3}><TextInput value={form.country} maxLength={2} onChange={(e) => set({ country: e.target.value })} /></F>
        </div>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy}>{busy ? "Guardando…" : "Crear tercero"}</Button>
        </FormActions>
      </form>
    </Modal>
  );
}
