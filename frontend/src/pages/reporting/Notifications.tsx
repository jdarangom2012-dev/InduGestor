import { useEffect, useState } from "react";
import { ApiError } from "../../api/client";
import { getSubscriptions, saveSubscriptions, type Subscription } from "../../api/reporting";
import { Alert } from "../../components/Alert";
import { ApiErrorView } from "../../components/data/ApiErrorView";
import { Button } from "../../components/form/Form";
import { StateView } from "../../components/StateView";

/** Qué avisos recibe el usuario, en la campana o por correo (sin SMS). */
export function NotificationsPage() {
  const [items, setItems] = useState<Subscription[] | null>(null);
  const [hasEmail, setHasEmail] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    getSubscriptions()
      .then((data) => {
        setItems(data.items);
        setHasEmail(data.has_email);
      })
      .catch((reason: unknown) => setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason))));
  }, []);
  const toggle = (kind: string, field: "in_app" | "email") =>
    setItems((current) => (current ?? []).map((item) => (item.kind === kind ? { ...item, [field]: !item[field] } : item)));
  const save = async () => {
    if (!items) return;
    setBusy(true);
    setSaved(null);
    try {
      const data = await saveSubscriptions(items.map(({ kind, in_app, email }) => ({ kind, in_app, email })));
      setItems(data.items);
      setSaved("Preferencias guardadas.");
    } catch (reason) {
      setError(reason instanceof ApiError ? reason : new ApiError(0, String(reason)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <div className="mb-5">
        <p className="text-sm font-semibold text-accent-text">Mi cuenta</p>
        <h1 className="mt-1 text-2xl font-bold tracking-tight text-heading sm:text-3xl">Notificaciones</h1>
        <p className="mt-2 text-sm text-muted">Elige qué avisos ves en la campana y cuáles recibes por correo. Se conservan 90 días.</p>
      </div>
      {!hasEmail && <div className="mb-4"><Alert tone="danger">Tu usuario no tiene correo registrado: los avisos por correo no se podrán enviar.</Alert></div>}
      {saved && <div className="mb-4"><Alert tone="success">{saved}</Alert></div>}
      {error && !items ? <ApiErrorView error={error} /> : !items ? <StateView state="loading" /> : (
        <div className="overflow-x-auto rounded-2xl border border-line bg-card">
          <table className="w-full text-left text-sm">
            <caption className="sr-only">Preferencias por tipo de aviso</caption>
            <thead className="bg-subtle text-xs text-muted"><tr><th scope="col" className="px-4 py-3">Aviso</th><th scope="col" className="px-4 py-3 text-center">En la campana</th><th scope="col" className="px-4 py-3 text-center">Por correo</th></tr></thead>
            <tbody className="divide-y divide-line">
              {items.map((item) => (
                <tr key={item.kind}>
                  <td className="px-4 py-3 font-medium text-fg">{item.label}</td>
                  <td className="px-4 py-3 text-center"><input type="checkbox" className="h-5 w-5" checked={item.in_app} onChange={() => toggle(item.kind, "in_app")} aria-label={`${item.label} en la campana`} /></td>
                  <td className="px-4 py-3 text-center"><input type="checkbox" className="h-5 w-5" checked={item.email} onChange={() => toggle(item.kind, "email")} aria-label={`${item.label} por correo`} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {items && <div className="mt-4"><Button type="button" onClick={() => void save()} disabled={busy}>{busy ? "Guardando…" : "Guardar"}</Button></div>}
    </>
  );
}
