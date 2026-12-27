import { useCallback, useEffect, useRef, useState } from "react";
import { Bell } from "lucide-react";
import { listNotifications, readAll, readNotification, type Notification } from "../api/reporting";
import { href } from "../router";

const clock = new Intl.DateTimeFormat("es-CO", { dateStyle: "short", timeStyle: "short" });
const TONE = { info: "bg-info", warning: "bg-warning", critical: "bg-danger" } as const;

/** Campana de notificaciones: se consulta cada minuto; el detalle abre la pantalla relacionada. */
export function NotificationBell() {
  const [items, setItems] = useState<Notification[]>([]);
  const [unread, setUnread] = useState(0);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const load = useCallback(() => {
    listNotifications()
      .then((page) => {
        setItems(page.results);
        setUnread(page.unread);
      })
      .catch(() => undefined);
  }, []);
  useEffect(() => {
    load();
    const timer = window.setInterval(load, 60_000);
    return () => window.clearInterval(timer);
  }, [load]);
  useEffect(() => {
    if (!open) return;
    const onClick = (event: MouseEvent) => !box.current?.contains(event.target as Node) && setOpen(false);
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onClick);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onClick);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);
  const follow = (item: Notification) => {
    if (!item.read_at) void readNotification(item.id).then(load).catch(() => undefined);
    if (item.link) window.location.hash = item.link;
    setOpen(false);
  };
  return (
    <div className="relative" ref={box}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="ig-touch relative grid h-11 w-11 place-items-center rounded-xl border border-line text-fg hover:bg-subtle"
        aria-label={unread ? `Notificaciones: ${unread} sin leer` : "Notificaciones"}
        aria-expanded={open}
        aria-haspopup="true"
      >
        <Bell size={20} aria-hidden="true" />
        {unread > 0 && <span className="absolute right-2 top-2 h-2 w-2 rounded-full bg-danger ring-2 ring-card" aria-hidden="true" />}
      </button>
      {open && (
        <div className="absolute right-0 z-30 mt-2 w-[min(22rem,90vw)] rounded-2xl border border-line bg-card shadow-lg" role="dialog" aria-label="Notificaciones">
          <div className="flex items-center justify-between border-b border-line px-4 py-3">
            <b className="text-sm text-heading">Notificaciones</b>
            {unread > 0 && (
              <button type="button" className="text-xs font-semibold text-accent-text" onClick={() => void readAll().then(load).catch(() => undefined)}>Marcar todas como leídas</button>
            )}
          </div>
          {items.length === 0 ? (
            <p className="px-4 py-6 text-center text-sm text-muted">No tienes notificaciones.</p>
          ) : (
            <ul className="max-h-96 divide-y divide-line overflow-y-auto">
              {items.map((item) => (
                <li key={item.id}>
                  <button type="button" onClick={() => follow(item)} className={`flex w-full gap-3 px-4 py-3 text-left hover:bg-subtle ${item.read_at ? "" : "bg-accent-soft/40"}`}>
                    <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${TONE[item.severity]}`} aria-hidden="true" />
                    <span className="min-w-0">
                      <span className="block text-sm font-semibold text-heading">{item.title}</span>
                      {item.body && <span className="block text-xs text-muted">{item.body}</span>}
                      <span className="block text-[11px] text-muted">{item.kind_label} · {clock.format(new Date(item.created_at))}{item.read_at ? "" : " · sin leer"}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <a href={href("/notificaciones")} onClick={() => setOpen(false)} className="block border-t border-line px-4 py-3 text-center text-xs font-semibold text-accent-text">Preferencias de notificación</a>
        </div>
      )}
    </div>
  );
}
