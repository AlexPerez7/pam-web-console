import { useQuery, useQueryClient } from "@tanstack/react-query";
import { UserPlus, X } from "lucide-react";
import { useState } from "react";
import { DryRunDialog } from "@/components/DryRunDialog";
import { SafeMemberPicker } from "@/components/SafeMemberPicker";
import { Button } from "@/components/ui/button";
import { FormActions } from "@/components/ui/form-actions";
import { api } from "@/lib/api";
import { invalidateSafe } from "@/lib/invalidate";
import { roleAtLeast } from "@/lib/roles";
import type { TenantSummary } from "@/lib/types";

type Obj = Record<string, unknown>;

/** "Agregar miembro" en el detalle de una safe. Sólo si el operador es
 *  `operator+`. El principal y los permisos los resuelve `SafeMemberPicker`
 *  (compartido con el alta en lote). */
export function SafeMemberAddSection({ tenant, safeId }: { tenant: string; safeId: string }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [changes, setChanges] = useState<Obj | null>(null);
  const [dialog, setDialog] = useState<Obj | null>(null);

  const t = useQuery({
    queryKey: ["tenant", tenant],
    queryFn: () => api<TenantSummary>(`/tenants/${tenant}`),
  });

  const allowed = roleAtLeast(t.data?.my_role, "operator");
  if (!allowed) return null;

  function reset() {
    setOpen(false);
    setChanges(null);
  }

  if (!open) {
    return (
      <div className="pt-3">
        <Button
          variant="outline"
          size="sm"
          className="max-md:h-11 max-md:w-full"
          onClick={() => setOpen(true)}
        >
          <UserPlus className="size-3.5" />
          Agregar miembro
        </Button>
      </div>
    );
  }

  return (
    <div className="mt-3 rounded-lg border border-border bg-muted/30 p-3">
      <div className="mb-3 flex items-center justify-between">
        <p className="text-sm font-semibold">Agregar miembro</p>
        <button
          onClick={reset}
          className="text-muted-foreground hover:text-foreground max-md:-m-3 max-md:flex max-md:size-11 max-md:items-center max-md:justify-center"
          aria-label="Cerrar agregar miembro"
        >
          <X className="size-4" />
        </button>
      </div>

      <div className="flex flex-col gap-4">
        <SafeMemberPicker tenant={tenant} safeId={safeId} onChange={setChanges} />

        <FormActions>
          <Button size="sm" onClick={() => setDialog(changes)} disabled={!changes}>
            Previsualizar
          </Button>
          <Button variant="ghost" size="sm" onClick={reset}>
            Cancelar
          </Button>
        </FormActions>
      </div>

      <DryRunDialog
        open={dialog !== null}
        onClose={() => setDialog(null)}
        path={`/tenants/${tenant}/safes/${encodeURIComponent(safeId)}/members`}
        changes={dialog ?? {}}
        title="Agregar miembro a la safe"
        onDone={() => {
          reset();
          invalidateSafe(qc, tenant, safeId);
        }}
      />
    </div>
  );
}
