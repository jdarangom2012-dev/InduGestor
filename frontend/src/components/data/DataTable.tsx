import type { ReactNode } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";

export type Column<T> = {
  key: string;
  label: string;
  /** Campo de ordenamiento aceptado por la API; sin valor, la columna no se ordena. */
  sort?: string;
  render: (row: T) => ReactNode;
  className?: string;
};

type Props<T> = {
  caption: string;
  columns: Column<T>[];
  rows: T[];
  ordering: string;
  onSort: (ordering: string) => void;
  rowKey: (row: T) => string;
  actions?: (row: T) => ReactNode;
};

/** Tabla con encabezado persistente y ordenamiento accesible (aria-sort, botones en el encabezado). */
export function DataTable<T>({ caption, columns, rows, ordering, onSort, rowKey, actions }: Props<T>) {
  const active = ordering.replace(/^-/, "");
  const descending = ordering.startsWith("-");
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[40rem] border-collapse text-left text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead className="sticky top-0 z-10 bg-subtle text-xs font-semibold text-muted">
          <tr>
            {columns.map((column) => {
              const sorted = column.sort && column.sort === active;
              const ariaSort = sorted ? (descending ? "descending" : "ascending") : column.sort ? "none" : undefined;
              const Icon = sorted ? (descending ? ArrowDown : ArrowUp) : ArrowUpDown;
              return (
                <th key={column.key} scope="col" aria-sort={ariaSort} className={`px-4 py-3 ${column.className ?? ""}`}>
                  {column.sort ? (
                    <button
                      type="button"
                      onClick={() => onSort(sorted && !descending ? `-${column.sort}` : column.sort!)}
                      className="inline-flex items-center gap-1 rounded font-semibold hover:text-fg"
                    >
                      {column.label}
                      <Icon size={14} aria-hidden="true" className={sorted ? "text-accent-text" : "opacity-60"} />
                    </button>
                  ) : (
                    column.label
                  )}
                </th>
              );
            })}
            {actions && <th scope="col" className="px-4 py-3 text-right"><span className="sr-only">Acciones</span></th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)} className="border-t border-line hover:bg-subtle/50">
              {columns.map((column) => (
                <td key={column.key} className={`px-4 py-3 align-middle text-fg ${column.className ?? ""}`}>{column.render(row)}</td>
              ))}
              {actions && <td className="px-4 py-2 text-right whitespace-nowrap">{actions(row)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
