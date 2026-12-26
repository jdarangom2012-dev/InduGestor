import { Pencil, Plus, Trash2, Upload, Archive } from "lucide-react";
import { useState } from "react";
import { useSession } from "../App";
import {
  COMMAND_ROLE,
  RISK,
  api,
  type ApiError,
  type CommandRole,
  type Risk,
  type Scalar,
  type WritePolicy,
} from "../api";
import { TagPicker, useTagNames } from "../hmi/TagPicker";
import { Badge, Button, Card, Confirm, Field, Modal, PageHeader, StateView, Table, inputClass, useQuery } from "../ui";

const STATE = { draft: { label: "Borrador", tone: "info" }, published: { label: "Publicada", tone: "success" }, retired: { label: "Retirada", tone: "neutral" } } as const;
const ROLES: CommandRole[] = ["operator", "supervisor", "engineering"];

function limitsText(p: WritePolicy): string {
  if (p.allowed_values?.length) return p.allowed_values.map(String).join(", ");
  const min = p.min_value ?? "—";
  const max = p.max_value ?? "—";
  return `${min} a ${max}`;
}

/** Políticas de escritura por tag: sin política publicada, el tag es de solo lectura. */
export function Policies() {
  const me = useSession();
  const list = useQuery<{ results: WritePolicy[] }>("/write-policies");
  const [editing, setEditing] = useState<WritePolicy | "new" | null>(null);
  const [confirm, setConfirm] = useState<{ policy: WritePolicy; action: "publish" | "retire" | "delete" } | null>(null);
  const policies = list.data?.results ?? [];
  return (
    <>
      <PageHeader title="Políticas de escritura" subtitle="Quién puede escribir cada tag, con qué límites, riesgo y verificación. Una política publicada no se edita."
        actions={me.can_configure && <Button variant="primary" icon={Plus} onClick={() => setEditing("new")}>Nueva política</Button>} />
      <Card>
        <StateView loading={list.loading} error={list.error} empty={policies.length === 0}
          emptyText="Todavía no hay políticas: todos los tags son de solo lectura.">
          <Table head={["Tag", "Versión", "Estado", "Roles", "Límites", "Riesgo", "Espera", "Verificación", "Acciones"]}>
            {policies.map((p) => (
              <tr key={p.id} className={p.state === "retired" ? "opacity-60" : ""}>
                <td className="px-3 py-2 font-medium">{p.tag_code}</td>
                <td className="px-3 py-2">v{p.number}</td>
                <td className="px-3 py-2"><Badge tone={STATE[p.state].tone}>{STATE[p.state].label}</Badge></td>
                <td className="px-3 py-2 text-xs">{p.allowed_roles.map((r) => COMMAND_ROLE[r]).join(", ")}</td>
                <td className="px-3 py-2 text-xs">{limitsText(p)}</td>
                <td className="px-3 py-2"><Badge tone={RISK[p.risk].tone}>{RISK[p.risk].label}</Badge></td>
                <td className="px-3 py-2 text-xs">{p.cooldown_s} s</td>
                <td className="px-3 py-2 text-xs">{p.verify_timeout_s} s{p.tolerance ? ` · ±${p.tolerance}` : ""}</td>
                <td className="px-3 py-2">
                  {me.can_configure && (
                    <span className="flex flex-wrap gap-1">
                      {p.state === "draft" && <Button icon={Pencil} onClick={() => setEditing(p)} aria-label={`Editar ${p.tag_code}`}>Editar</Button>}
                      {p.state === "draft" && <Button variant="primary" icon={Upload} onClick={() => setConfirm({ policy: p, action: "publish" })} aria-label={`Publicar ${p.tag_code}`}>Publicar</Button>}
                      {p.state === "draft" && <Button icon={Trash2} onClick={() => setConfirm({ policy: p, action: "delete" })} aria-label={`Descartar ${p.tag_code}`}>Descartar</Button>}
                      {p.state === "published" && <Button icon={Archive} onClick={() => setConfirm({ policy: p, action: "retire" })} aria-label={`Retirar ${p.tag_code}`}>Retirar</Button>}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </Table>
        </StateView>
      </Card>
      {editing && <PolicyForm policy={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={() => { setEditing(null); list.reload(); }} />}
      {confirm && (
        <Confirm
          title={{ publish: "Publicar política", retire: "Retirar política", delete: "Descartar borrador" }[confirm.action]}
          text={{
            publish: `Desde ahora ${confirm.policy.tag_code} admite escritura con esta política. La anterior queda retirada y los comandos que esperaban aprobación se deniegan.`,
            retire: `${confirm.policy.tag_code} vuelve a ser de solo lectura. Los comandos que esperan aprobación se deniegan.`,
            delete: "El borrador se elimina.",
          }[confirm.action]}
          confirm={{ publish: "Publicar", retire: "Retirar", delete: "Descartar" }[confirm.action]}
          danger={confirm.action !== "publish"}
          onConfirm={async () => {
            const { policy, action } = confirm;
            if (action === "delete") await api(`/write-policies/${policy.id}`, { method: "DELETE" });
            else await api(`/write-policies/${policy.id}/${action}`, { method: "POST" });
            list.reload();
          }}
          onClose={() => setConfirm(null)}
        />
      )}
    </>
  );
}

const numberOrNull = (text: string) => (text.trim() === "" ? null : Number(text.replace(",", ".")));

function parseList(text: string): Scalar[] | null {
  const items = text.split(/[;|]/).map((t) => t.trim()).filter(Boolean);
  if (items.length === 0) return null;
  return items.map((t) => (t.toLowerCase() === "true" || t.toLowerCase() === "sí" ? true : t.toLowerCase() === "false" || t.toLowerCase() === "no" ? false : Number(t.replace(",", "."))));
}

function PolicyForm({ policy, onClose, onSaved }: { policy: WritePolicy | null; onClose: () => void; onSaved: () => void }) {
  const [names, remember] = useTagNames([policy?.tag_id ?? "", policy?.verify_tag_id ?? ""].filter(Boolean));
  const [form, setForm] = useState({
    tag_id: policy?.tag_id,
    allowed_roles: policy?.allowed_roles ?? (["supervisor", "engineering"] as CommandRole[]),
    min_value: policy?.min_value?.toString() ?? "",
    max_value: policy?.max_value?.toString() ?? "",
    allowed_values: policy?.allowed_values?.map(String).join("; ") ?? "",
    risk: policy?.risk ?? ("low" as Risk),
    cooldown_s: String(policy?.cooldown_s ?? 0),
    verify_tag_id: policy?.verify_tag_id ?? undefined,
    verify_timeout_s: String(policy?.verify_timeout_s ?? 5),
    tolerance: policy?.tolerance?.toString() ?? "0",
    note: policy?.note ?? "",
  });
  const [fields, setFields] = useState<Record<string, string[]>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = <K extends keyof typeof form>(key: K, value: (typeof form)[K]) => setForm((f) => ({ ...f, [key]: value }));

  async function save() {
    setBusy(true);
    setError(null);
    setFields({});
    const body: Record<string, unknown> = {
      allowed_roles: form.allowed_roles,
      min_value: numberOrNull(form.min_value),
      max_value: numberOrNull(form.max_value),
      allowed_values: parseList(form.allowed_values),
      risk: form.risk,
      cooldown_s: Number(form.cooldown_s) || 0,
      verify_tag_id: form.verify_tag_id ?? null,
      verify_timeout_s: Number(form.verify_timeout_s) || 5,
      tolerance: numberOrNull(form.tolerance) ?? 0,
      note: form.note.trim() || null,
    };
    try {
      if (policy) await api(`/write-policies/${policy.id}`, { method: "PATCH", body });
      else await api("/write-policies", { method: "POST", body: { ...body, tag_id: form.tag_id ?? "" } });
      onSaved();
    } catch (exc) {
      const failure = exc as ApiError;
      setError(failure.message);
      setFields(failure.fields ?? {});
      setBusy(false);
    }
  }

  return (
    <Modal title={policy ? `Editar borrador · ${policy.tag_code}` : "Nueva política de escritura"} onClose={onClose} footer={
      <>
        <Button onClick={onClose}>Cancelar</Button>
        <Button variant="primary" disabled={busy} onClick={save}>Guardar borrador</Button>
      </>
    }>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <Field label="Tag que se escribe" error={fields.tag_id} hint="Debe tener acceso lectura y escritura y estar en un área escribible.">
            {(id) => policy
              ? <p id={id} className="font-medium">{policy.tag_code}</p>
              : <TagPicker id={id} value={form.tag_id} types={["bool", "int", "float"]} names={names} onRemember={remember} onChange={(v) => set("tag_id", v)} allowEmpty={false} />}
          </Field>
        </div>
        <fieldset className="sm:col-span-2">
          <legend className="mb-1 text-sm font-medium">Roles que pueden pedirlo</legend>
          <div className="flex flex-wrap gap-4">
            {ROLES.map((role) => (
              <label key={role} className="flex min-h-11 items-center gap-2 text-sm">
                <input type="checkbox" checked={form.allowed_roles.includes(role)}
                  onChange={(e) => set("allowed_roles", e.target.checked ? [...form.allowed_roles, role] : form.allowed_roles.filter((r) => r !== role))} />
                {COMMAND_ROLE[role]}
              </label>
            ))}
          </div>
          {fields.allowed_roles && <p className="text-sm text-danger">{fields.allowed_roles.join(" ")}</p>}
        </fieldset>
        <Field label="Mínimo" error={fields.min_value}>{(id) => <input id={id} className={inputClass} inputMode="decimal" value={form.min_value} onChange={(e) => set("min_value", e.target.value)} />}</Field>
        <Field label="Máximo" error={fields.max_value}>{(id) => <input id={id} className={inputClass} inputMode="decimal" value={form.max_value} onChange={(e) => set("max_value", e.target.value)} />}</Field>
        <div className="sm:col-span-2">
          <Field label="O lista de valores permitidos" error={fields.allowed_values} hint="Separados por punto y coma, por ejemplo 0; 1; 2 o true; false. Si hay lista, no uses mínimo ni máximo.">
            {(id) => <input id={id} className={inputClass} value={form.allowed_values} onChange={(e) => set("allowed_values", e.target.value)} />}
          </Field>
        </div>
        <Field label="Riesgo" error={fields.risk} hint={RISK[form.risk].help}>
          {(id) => (
            <select id={id} className={inputClass} value={form.risk} onChange={(e) => set("risk", e.target.value as Risk)}>
              {(Object.keys(RISK) as Risk[]).map((r) => <option key={r} value={r}>{RISK[r].label}</option>)}
            </select>
          )}
        </Field>
        <Field label="Espera entre comandos (s)" error={fields.cooldown_s} hint="De 0 a 3600.">
          {(id) => <input id={id} className={inputClass} inputMode="numeric" value={form.cooldown_s} onChange={(e) => set("cooldown_s", e.target.value)} />}
        </Field>
        <div className="sm:col-span-2">
          <Field label="Tag de verificación" error={fields.verify_tag_id} hint="Se lee de vuelta para confirmar el resultado. Vacío: el mismo tag.">
            {(id) => <TagPicker id={id} value={form.verify_tag_id} types={["bool", "int", "float"]} names={names} onRemember={remember} onChange={(v) => set("verify_tag_id", v)} allowEmpty />}
          </Field>
        </div>
        <Field label="Tiempo de verificación (s)" error={fields.verify_timeout_s} hint="De 1 a 60.">
          {(id) => <input id={id} className={inputClass} inputMode="numeric" value={form.verify_timeout_s} onChange={(e) => set("verify_timeout_s", e.target.value)} />}
        </Field>
        <Field label="Tolerancia" error={fields.tolerance}>
          {(id) => <input id={id} className={inputClass} inputMode="decimal" value={form.tolerance} onChange={(e) => set("tolerance", e.target.value)} />}
        </Field>
        <div className="sm:col-span-2">
          <Field label="Nota" error={fields.note}>{(id) => <input id={id} className={inputClass} maxLength={200} value={form.note} onChange={(e) => set("note", e.target.value)} />}</Field>
        </div>
      </div>
      {error && <p role="alert" className="mt-3 text-sm text-danger">{error}</p>}
    </Modal>
  );
}
