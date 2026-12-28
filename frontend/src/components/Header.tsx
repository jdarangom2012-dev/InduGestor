import { useEffect, useMemo, useState } from "react";
import { CircleHelp, Menu, Search } from "lucide-react";
import { NotificationBell } from "./NotificationBell";
import { useOpenHelp } from "../help/HelpProvider";
import { useOrgContext } from "../org/OrgContext";
import { ConnectionStatus } from "./ConnectionStatus";
import { ThemeSwitcher } from "./ThemeSwitcher";

/** Zona del servidor mientras no haya planta activa. */
const DEFAULT_TIME_ZONE = "America/Bogota";

function useNow() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 30_000);
    return () => window.clearInterval(id);
  }, []);
  return now;
}

export function Header({ menuOpen, openMenu }: { menuOpen: boolean; openMenu: () => void }) {
  const now = useNow();
  const openHelp = useOpenHelp();
  const { plant, company } = useOrgContext();
  const timeZone = plant?.timezone ?? company?.timezone ?? DEFAULT_TIME_ZONE;
  // La hora se muestra en la zona horaria de la planta activa.
  const formatter = useMemo(() => new Intl.DateTimeFormat("es-CO", { dateStyle: "medium", timeStyle: "short", timeZone }), [timeZone]);
  return (
    <header className="sticky top-0 z-20 flex h-16 items-center gap-2 border-b border-line bg-card/95 px-3 backdrop-blur sm:h-20 sm:gap-4 sm:px-8">
      <button onClick={openMenu} className="ig-touch rounded-lg p-2 text-fg hover:bg-subtle lg:hidden" aria-label="Abrir menú" aria-expanded={menuOpen} aria-controls="sidebar">
        <Menu />
      </button>
      <img src="/brand/indugestor-mark.svg" alt="InduGestor" className="h-8 w-8 lg:hidden dark:hidden" />
      <img src="/brand/indugestor-mark-inverse.svg" alt="InduGestor" className="hidden h-8 w-8 dark:block dark:lg:hidden" />

      <form role="search" className="relative hidden max-w-md flex-1 md:block" onSubmit={(event) => event.preventDefault()}>
        <label htmlFor="global-search" className="sr-only">Buscar orden, producto o lote</label>
        <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" size={18} aria-hidden="true" />
        <input
          id="global-search"
          type="search"
          className="ig-control h-11 w-full rounded-xl border border-line bg-subtle pl-10 pr-4 text-fg placeholder:text-muted focus:border-accent focus:bg-card focus:outline-none focus:ring-3 focus:ring-accent/30"
          placeholder="Buscar orden, producto o lote"
        />
      </form>

      <div className="ml-auto flex items-center gap-2 sm:gap-3">
        <div className="hidden text-right xl:block">
          <b className="block text-sm text-heading">{plant ? `${plant.name} · ${company?.code ?? ""}` : "Sin planta activa"}</b>
          <small className="text-muted">
            <time dateTime={now.toISOString()}>{formatter.format(now)}</time> · {timeZone}
          </small>
        </div>
        <ConnectionStatus />
        <button type="button" onClick={openHelp} className="ig-touch rounded-lg p-2 text-fg hover:bg-subtle" aria-label="Ayuda de esta pantalla (F1)" title="Ayuda de esta pantalla (F1)">
          <CircleHelp size={20} aria-hidden="true" />
        </button>
        <ThemeSwitcher compact />
        <NotificationBell />
      </div>
    </header>
  );
}
