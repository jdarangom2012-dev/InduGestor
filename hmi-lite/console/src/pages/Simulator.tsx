import { Pencil, Play, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useSession } from "../App";
import { ApiError, api, type Fault, type Page, type Scenario } from "../api";
import { Button, Card, Confirm, Field, Modal, PageHeader, Sparkline, StateView, Table, inputClass, useQuery } from "../ui";

const EXAMPLES = [
  ["Constante", "const(value=5)"],
  ["Rampa", "ramp(min=0, max=100, period=60)"],
  ["Seno", "sine(offset=50, amplitude=10, period=30)"],
  ["Pulso", "pulse(low=0, high=1, period=10, width=3)"],
  ["Aleatorio acotado", "random(min=480, max=520, step=5)"],
  ["Falla", "fault(every=60, duration=10, value=1)"],
];

export function Simulator() {
  const me = useSession();
  const { data, error, loading, reload } = useQuery<Page<Scenario>>("/simulator/scenarios?page_size=200");
  const [editing, setEditing] = useState<Scenario | "new" | null>(null);
  const [removing, setRemoving] = useState<Scenario | null>(null);
  return (
    <>
      <PageHeader title="Simulador" subtitle="Con la misma semilla y la misma configuración, el simulador siempre da la misma secuencia."
        actions={me.can_configure && <Button variant="primary" icon={Plus} onClick={() => setEditing("new")}>Nuevo escenario</Button>} />
      <div className="grid gap-4">
        <Preview scenarios={data?.results ?? []} />
        <Card title="Escenarios">
          <StateView loading={loading} error={error} empty={!data || data.results.length === 0} emptyText="Aún no hay escenarios.">
            <Table head={["Código", "Nombre", "Semilla", "Fallas", "Acciones"]}>
              {data?.results.map((s) => (
                <tr key={s.id}>
                  <td className="px-3 py-2 font-medium">{s.code}</td>
                  <td className="px-3 py-2">{s.name}</td>
                  <td className="px-3 py-2">{s.seed}</td>
                  <td className="px-3 py-2 text-muted">{s.faults.length === 0 ? "Ninguna" : s.faults.map(describe).join("; ")}</td>
                  <td className="px-3 py-2">
                    {me.can_configure && (
                      <div className="flex gap-1">
                        <Button variant="ghost" icon={Pencil} onClick={() => setEditing(s)}>Editar</Button>
                        <Button variant="ghost" icon={Trash2} onClick={() => setRemoving(s)}>Eliminar</Button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </Table>
          </StateView>
        </Card>
      </div>
      {editing && <ScenarioDialog scenario={editing === "new" ? null : editing} onClose={() => setEditing(null)} onSaved={reload} />}
      {removing && (
        <Confirm title="Eliminar escenario" text={`Se eliminará ${removing.code}. No es posible si un dispositivo lo usa.`} confirm="Eliminar" danger
          onClose={() => setRemoving(null)} onConfirm={async () => { await api(`/simulator/scenarios/${removing.id}`, { method: "DELETE" }); reload(); }} />
      )}
    </>
  );
}

function describe(f: Fault) {
  const target = f.target === "device" ? "equipo" : `tag ${f.target}`;
  return `${target}: ${f.duration} s desde ${f.start} s${f.every ? `, cada ${f.every} s` : ""}`;
}

function Preview({ scenarios }: { scenarios: Scenario[] }) {
  const [address, setAddress] = useState(EXAMPLES[2][1]);
  const [scenarioId, setScenarioId] = useState("");
  const [points, setPoints] = useState<{ value: number | null; error?: string }[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function run() {
    try {
      const body: Record<string, unknown> = { address, count: 120, step: 1 };
      if (scenarioId) body.scenario_id = scenarioId;
      const data = await api<{ points: { value: number | null; error?: string }[] }>("/simulator/preview", { method: "POST", body });
      setPoints(data.points);
      setError(null);
    } catch (exc) {
      const e = exc as ApiError;
      setError(e.fields.address?.join(" ") ?? e.message);
    }
  }
  const faults = points?.filter((p) => p.error).length ?? 0;
  return (
    <Card title="Probar un patrón">
      <div className="mb-3 flex flex-wrap gap-2">
        {EXAMPLES.map(([label, value]) => <Button key={label} onClick={() => setAddress(value)}>{label}</Button>)}
      </div>
      <div className="grid gap-3 sm:grid-cols-[1fr_16rem_auto] sm:items-end">
        <Field label="Patrón">{(id) => <input id={id} className={`${inputClass} font-technical`} value={address} onChange={(e) => setAddress(e.target.value)} />}</Field>
        <Field label="Escenario">
          {(id) => (
            <select id={id} className={inputClass} value={scenarioId} onChange={(e) => setScenarioId(e.target.value)}>
              <option value="">Semilla 0, sin fallas</option>
              {scenarios.map((s) => <option key={s.id} value={s.id}>{s.code}</option>)}
            </select>
          )}
        </Field>
        <Button variant="primary" icon={Play} onClick={run}>Ver 2 minutos</Button>
      </div>
      {error && <p role="alert" className="mt-3 text-sm text-danger">{error}</p>}
      {points && (
        <div className="mt-4">
          <Sparkline points={points.filter((p) => p.value !== null).map((p) => Number(p.value))} label="Vista previa del patrón" />
          {faults > 0 && <p className="mt-1 text-xs text-danger">{faults} de {points.length} lecturas fallan en este escenario.</p>}
        </div>
      )}
    </Card>
  );
}

function ScenarioDialog({ scenario, onClose, onSaved }: { scenario: Scenario | null; onClose: () => void; onSaved: () => void }) {
  const [code, setCode] = useState(scenario?.code ?? "");
  const [name, setName] = useState(scenario?.name ?? "");
  const [seed, setSeed] = useState(String(scenario?.seed ?? 0));
  const [faults, setFaults] = useState<Fault[]>(scenario?.faults ?? []);
  const [error, setError] = useState<ApiError | null>(null);
  const update = (i: number, key: keyof Fault, value: string) =>
    setFaults(faults.map((f, j) => (j === i ? { ...f, [key]: key === "target" ? value : value === "" ? null : Number(value) } : f)));
  async function save() {
    try {
      const body = { name, seed: Number(seed), faults: faults.map((f) => ({ ...f, every: f.every || null })) };
      if (scenario) await api(`/simulator/scenarios/${scenario.id}`, { method: "PATCH", body: { ...body, row_version: scenario.row_version } });
      else await api("/simulator/scenarios", { method: "POST", body: { ...body, code } });
      onSaved();
      onClose();
    } catch (exc) {
      setError(exc as ApiError);
    }
  }
  return (
    <Modal title={scenario ? `Editar ${scenario.code}` : "Nuevo escenario"} onClose={onClose}
      footer={<><Button onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Guardar</Button></>}>
      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="Código" error={error?.fields.code}>{(id) => <input id={id} className={inputClass} value={code} disabled={!!scenario} onChange={(e) => setCode(e.target.value)} />}</Field>
        <Field label="Nombre" error={error?.fields.name}>{(id) => <input id={id} className={inputClass} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <Field label="Semilla" error={error?.fields.seed}>{(id) => <input id={id} type="number" className={inputClass} value={seed} onChange={(e) => setSeed(e.target.value)} />}</Field>
      </div>
      <h3 className="mt-5 text-sm font-semibold text-heading">Fallas programadas</h3>
      <p className="text-xs text-muted">Destino «device» es el equipo completo; también puede ser el código de un tag. Los tiempos son segundos desde la época del escenario.</p>
      {faults.map((f, i) => (
        <div key={i} className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-5 sm:items-end">
          <Field label="Destino">{(id) => <input id={id} className={inputClass} value={f.target} onChange={(e) => update(i, "target", e.target.value)} />}</Field>
          <Field label="Inicio (s)">{(id) => <input id={id} type="number" className={inputClass} value={f.start} onChange={(e) => update(i, "start", e.target.value)} />}</Field>
          <Field label="Duración (s)">{(id) => <input id={id} type="number" className={inputClass} value={f.duration} onChange={(e) => update(i, "duration", e.target.value)} />}</Field>
          <Field label="Repetir cada (s)">{(id) => <input id={id} type="number" className={inputClass} value={f.every ?? ""} onChange={(e) => update(i, "every", e.target.value)} />}</Field>
          <Button onClick={() => setFaults(faults.filter((_, j) => j !== i))}>Quitar</Button>
        </div>
      ))}
      <Button className="mt-3" icon={Plus} onClick={() => setFaults([...faults, { target: "device", start: 60, duration: 10, every: null }])}>Agregar falla</Button>
      {error && <p role="alert" className="mt-3 text-sm text-danger">{error.message} {error.fields.faults?.join(" ")}</p>}
    </Modal>
  );
}
