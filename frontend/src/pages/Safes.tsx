import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { UserPlus, X } from "lucide-react";
import { useState } from "react";
import { DataTable, type Column } from "@/components/DataTable";
import { ExportCsvButton } from "@/components/ExportCsvButton";
import { QueryState } from "@/components/QueryState";
import { SafeCreateDialog } from "@/components/SafeCreateDialog";
import { SafeDetailPanel } from "@/components/SafeDetailPanel";
import { SafeMemberBulkAddDialog } from "@/components/SafeMemberBulkAddDialog";
import { SafeMemberCopyDialog } from "@/components/SafeMemberCopyDialog";
import { TenantScope } from "@/components/TenantScope";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useIsMobile } from "@/lib/useIsMobile";
import { dash, fmtDate } from "@/lib/format";
import { boolBadge, useServerGrid } from "@/lib/gridHelpers";
import { roleAtLeast } from "@/lib/roles";
import type { Safe, SafesResponse, TenantSummary } from "@/lib/types";

// Tarjeta en celular: safe / descripción; CPM, retención, OLAC
const safeCols: Column<Safe>[] = [
  { key: "safeName", header: "Safe", mobile: "title", render: (s) => dash(s.safeName) },
  {
    key: "description",
    header: "Descripción",
    sortable: false,
    width: 280,
    mobile: "subtitle",
    render: (s) => dash(s.description),
  },
  {
    key: "managingCPM",
    header: "CPM",
    sortable: false,
    mobile: "meta",
    render: (s) => dash(s.managingCPM),
  },
  {
    key: "retention",
    header: "Retención",
    sortable: false,
    mobile: "meta",
    render: (s) =>
      s.numberOfDaysRetention != null
        ? `${s.numberOfDaysRetention} días`
        : s.numberOfVersionsRetention != null
          ? `${s.numberOfVersionsRetention} versiones`
          : "—",
  },
  {
    key: "olac",
    header: "OLAC",
    sortable: false,
    mobile: "meta",
    render: (s) => boolBadge(s.olacEnabled, "sí", "no"),
  },
  { key: "creationTime", header: "Creado", sortable: false, render: (s) => fmtDate(s.creationTime) },
];

const safeKey = (s: Safe) => String(s.safeUrlId ?? s.safeName ?? "");

function SafesView({ tenant }: { tenant: string }) {
  const [sel, setSel] = useState<Safe | null>(null);
  // La selección vive aquí (no en la grilla) y se guarda por id: buscar, ordenar
  // o cambiar de página NO la desmarca, aunque las safes ya tildadas no
  // aparezcan en el resultado actual. `names` recuerda el nombre de cada una
  // para listarlas en el diálogo.
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [names, setNames] = useState<Map<string, string>>(new Map());
  const [bulkAdding, setBulkAdding] = useState(false);
  const grid = useServerGrid();
  const isMobile = useIsMobile();
  const t = useQuery({
    queryKey: ["tenant", tenant],
    queryFn: () => api<TenantSummary>(`/tenants/${tenant}`),
  });
  const canBulk = roleAtLeast(t.data?.my_role, "operator");
  const q = useQuery({
    queryKey: ["inv", tenant, "safes", grid.params],
    queryFn: () => api<SafesResponse>(`/tenants/${tenant}/safes?${grid.params}`),
    placeholderData: keepPreviousData,
  });
  if (!q.data) return <QueryState isLoading={q.isLoading} error={q.error} tenant={tenant} />;

  function onSelectionChange(next: Set<string>) {
    // recordar el nombre de las recién tildadas (están en las filas visibles);
    // las que ya estaban conservan el suyo aunque ya no se vean
    setNames((cur) => {
      const merged = new Map<string, string>();
      for (const id of next) {
        const row = q.data?.safes.find((s) => safeKey(s) === id);
        merged.set(id, cur.get(id) ?? row?.safeName ?? id);
      }
      return merged;
    });
    setSelectedIds(next);
  }

  const count = selectedIds.size;
  return (
    <div className={cn("flex min-w-0 items-start gap-4", count > 0 && "pb-16")}>
      {/* En celular no entran la lista y el detalle lado a lado: con una
          safe elegida se muestra sólo el detalle, y su "Cerrar" vuelve a la
          lista (la búsqueda y la página se conservan en `grid`). */}
      <div
        className={
          sel ? (isMobile ? "hidden" : "min-w-0 shrink-0 basis-[420px]") : "min-w-0 flex-1"
        }
      >
        <DataTable
          rows={q.data.safes}
          columns={safeCols}
          tableId="inv-safes"
          getRowKey={(s, i) => s.safeUrlId ?? s.safeName ?? i}
          filterPlaceholder="buscar por nombre de safe"
          minWidth={900}
          onRowClick={setSel}
          selectedIds={canBulk ? selectedIds : undefined}
          onSelectedIdsChange={canBulk ? onSelectionChange : undefined}
          toolbar={
            <div className="flex flex-wrap items-center gap-2">
              <ExportCsvButton tenant={tenant} resource="safes" />
              <SafeCreateDialog tenant={tenant} />
              {canBulk && <SafeMemberCopyDialog tenant={tenant} />}
            </div>
          }
          server={{
            total: q.data.count,
            offset: q.data.offset,
            limit: q.data.limit,
            sort: grid.sort,
            search: grid.search,
            loading: q.isFetching,
            onChange: grid.onChange,
          }}
        />
      </div>

      {sel && (
        <SafeDetailPanel
          tenant={tenant}
          safe={sel}
          onClose={() => setSel(null)}
          onDeleted={() => setSel(null)}
        />
      )}

      {count > 0 && (
        <div
          role="region"
          aria-label="Acciones sobre las safes seleccionadas"
          className="fixed bottom-6 left-1/2 z-40 flex -translate-x-1/2 items-center gap-1 rounded-xl bg-navy-900 py-1.5 pl-4 pr-1.5 text-sm text-white shadow-lg"
        >
          <span className="mr-2 font-medium">
            {count.toLocaleString("es-AR")} {count === 1 ? "safe seleccionada" : "safes seleccionadas"}
          </span>
          <Button
            size="sm"
            variant="ghost"
            className="text-white hover:bg-white/10 hover:text-white"
            onClick={() => setBulkAdding(true)}
          >
            <UserPlus className="size-3.5" />
            Agregar miembro
          </Button>
          <Button
            size="icon"
            variant="ghost"
            className="size-8 text-white hover:bg-white/10 hover:text-white"
            onClick={() => onSelectionChange(new Set())}
            aria-label="Quitar la selección"
            title="Quitar la selección"
          >
            <X className="size-4" />
          </Button>
        </div>
      )}

      {bulkAdding && (
        <SafeMemberBulkAddDialog
          tenant={tenant}
          safes={names}
          onClose={() => setBulkAdding(false)}
          onDone={() => {
            setBulkAdding(false);
            onSelectionChange(new Set());
          }}
        />
      )}
    </div>
  );
}

export default function Safes() {
  // `key`: cambiar de tenant remonta la vista y limpia la selección
  return (
    <TenantScope title="Safes">{(tenant) => <SafesView key={tenant} tenant={tenant} />}</TenantScope>
  );
}
