import { ChevronLeft, ChevronRight } from "lucide-react";

const sizes = [10, 25, 50, 100];

type Props = {
  page: number;
  pageSize: number;
  count: number;
  totalPages: number;
  onPage: (page: number) => void;
  onPageSize: (size: number) => void;
};

/** Paginación del servidor: resumen, tamaño de página y navegación anterior/siguiente. */
export function Pagination({ page, pageSize, count, totalPages, onPage, onPageSize }: Props) {
  const from = count === 0 ? 0 : (page - 1) * pageSize + 1;
  const to = Math.min(page * pageSize, count);
  const button =
    "ig-touch inline-flex min-h-10 items-center gap-1 rounded-lg border border-line-strong px-3 text-sm font-medium text-fg hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50";
  return (
    <nav aria-label="Paginación" className="flex flex-col gap-3 border-t border-line px-4 py-3 text-sm text-muted sm:flex-row sm:items-center sm:justify-between sm:px-5">
      <p aria-live="polite">
        Mostrando <b className="text-fg tabular-nums">{from}–{to}</b> de <b className="text-fg tabular-nums">{count}</b>
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-2">
          <span>Por página</span>
          <select
            value={pageSize}
            onChange={(event) => onPageSize(Number(event.target.value))}
            className="ig-control min-h-10 rounded-lg border border-line-strong bg-card px-2 text-fg"
          >
            {sizes.map((size) => <option key={size} value={size}>{size}</option>)}
          </select>
        </label>
        <button type="button" className={button} onClick={() => onPage(page - 1)} disabled={page <= 1}>
          <ChevronLeft size={16} aria-hidden="true" />Anterior
        </button>
        <span className="tabular-nums">Página {page} de {totalPages}</span>
        <button type="button" className={button} onClick={() => onPage(page + 1)} disabled={page >= totalPages}>
          Siguiente<ChevronRight size={16} aria-hidden="true" />
        </button>
      </div>
    </nav>
  );
}
