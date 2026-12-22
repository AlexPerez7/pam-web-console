import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Download, Loader2, Trash2 } from "lucide-react";
import { useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogTitle,
} from "@/components/ui/dialog";
import { toast, toastError } from "@/components/ui/toast";
import { api, apiBlob } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { saveBlob } from "@/lib/download";
import { roleAtLeast } from "@/lib/roles";
import type { TenantSummary } from "@/lib/types";

function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

interface ItrRun {
  id: string;
  tenant_id: string;
  period: string;
  status: "ok" | "error";
  trigger: "scheduled" | "manual";
  size_bytes: number;
  error: string | null;
  requested_by: string | null;
  duration_s: number;
  created_at: string;
}

interface ItrSchedule {
  enabled: boolean;
  day_of_month: number;
  updated_by: string | null;
  updated_at: string | null;
  used_bytes: number;
  max_total_mb: number;
  retention_months: number;
  keep_per_tenant: number;
  recent_runs: ItrRun[];
}

function fmtDateTime(iso: string): string {
  return new Date(iso).toLocaleString("es-CL", {
    dateStyle: "short",
    timeStyle: "short",
  });
}

function RunRow({ run, showTenant }: { run: ItrRun; showTenant: boolean }) {
  const qc = useQueryClient();
  const { operator } = useAuth();
  const [confirming, setConfirming] = useState(false);
  const manual = run.trigger === "manual";
  // un tenant_admin borra los manuales; los programados, sólo platform_admin
  const canDelete = manual || roleAtLeast(operator?.role, "platform_admin");

  const download = useMutation({
    mutationFn: async () => {
      const { blob, filename } = await apiBlob(
        `/tenants/${run.tenant_id}/reports/itr/runs/${run.id}/download`,
      );
      saveBlob(blob, filename);
    },
    onError: (e) => toastError("No se pudo descargar el informe", e),
  });

  const remove = useMutation({
    mutationFn: () =>
      api(`/tenants/${run.tenant_id}/reports/itr/runs/${run.id}`, {
        method: "DELETE",
      }),
    onSuccess: () => {
      setConfirming(false);
      qc.invalidateQueries({ queryKey: ["itr-runs"] });
      qc.invalidateQueries({ queryKey: ["itr-schedule"] });
      toast({ title: "Informe eliminado" });
    },
    onError: (e) => toastError("No se pudo eliminar el informe", e),
  });

  return (
    <li className="flex items-center justify-between gap-2 text-sm">
      <span className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5">
        {showTenant && <span className="font-medium">{run.tenant_id} ·</span>}
        <span>{run.period}</span>
        <Badge variant={manual ? "warning" : "info"}>
          {manual ? "Manual" : "Programado"}
        </Badge>
        <span className="text-muted-foreground">
          {fmtDateTime(run.created_at)}
          {manual && run.requested_by ? ` · ${run.requested_by}` : ""}
        </span>
        {run.status === "error" ? (
          <span className="text-danger-ink">
            falló{run.error ? `: ${run.error}` : ""}
          </span>
        ) : (
          <span className="text-muted-foreground">
            · {formatBytes(run.size_bytes)}
          </span>
        )}
      </span>
      <span className="flex shrink-0 items-center">
        {run.status === "ok" && (
          <Button
            size="sm"
            variant="ghost"
            disabled={download.isPending}
            onClick={() => download.mutate()}
            aria-label={`Descargar ITR ${run.tenant_id} ${run.period}`}
          >
            {download.isPending ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Download className="size-3.5" />
            )}
          </Button>
        )}
        {canDelete && (
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setConfirming(true)}
            aria-label={`Eliminar ITR ${run.tenant_id} ${run.period}`}
          >
            <Trash2 className="size-3.5" />
          </Button>
        )}
      </span>

      <Dialog open={confirming} onOpenChange={setConfirming}>
        <DialogContent>
          <DialogTitle>Eliminar informe</DialogTitle>
          <p className="text-sm text-muted-foreground">
            Se elimina el ITR {manual ? "manual" : "programado"} de{" "}
            <span className="font-medium">{run.tenant_id}</span> ({run.period},{" "}
            {formatBytes(run.size_bytes)}) para liberar espacio. No se puede
            recuperar; habría que volver a generarlo.
          </p>
          <DialogFooter>
            <Button variant="outline" onClick={() => setConfirming(false)}>
              Cancelar
            </Button>
            <Button
              variant="destructive"
              disabled={remove.isPending}
              onClick={() => remove.mutate()}
            >
              {remove.isPending && (
                <Loader2 className="size-3.5 animate-spin" />
              )}
              Eliminar
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </li>
  );
}

/** ITR generados por el worker (y por "Generar ahora") del tenant elegido,
 *  con su descarga. `tenant_admin+`; cada descarga queda auditada. Ver
 *  docs/specs/done/itr-programado.md. */
export function ItrScheduledRuns({ tenant }: { tenant: string }) {
  const t = useQuery({
    queryKey: ["tenant", tenant],
    queryFn: () => api<TenantSummary>(`/tenants/${tenant}`),
    enabled: !!tenant,
  });
  const allowed = !!tenant && roleAtLeast(t.data?.my_role, "tenant_admin");
  const runs = useQuery({
    queryKey: ["itr-runs", tenant],
    queryFn: () =>
      api<{ runs: ItrRun[] }>(`/tenants/${tenant}/reports/itr/runs`),
    enabled: allowed,
  });

  if (!allowed) return null;
  const rows = runs.data?.runs ?? [];

  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border bg-card p-3">
      <div className="flex items-start gap-2">
        <CalendarClock className="mt-0.5 size-4 shrink-0 text-primary" />
        <div>
          <p className="text-sm font-semibold">ITR guardados</p>
          <p className="text-xs text-muted-foreground">
            Aquí quedan los que PAM Web Console genera cada mes (Programado) y los que se
            generan a mano desde la pestaña Generar (Manual). Los manuales se
            pueden eliminar para liberar espacio. Cada descarga y cada borrado
            queda en el audit.
          </p>
        </div>
      </div>
      {runs.isLoading ? (
        <p className="text-xs text-muted-foreground">Cargando…</p>
      ) : rows.length === 0 ? (
        <p className="text-xs text-muted-foreground">
          Aún no hay ITR guardados para este tenant.
        </p>
      ) : (
        <ul className="flex flex-col gap-1">
          {rows.map((r) => (
            <RunRow key={r.id} run={r} showTenant={false} />
          ))}
        </ul>
      )}
    </div>
  );
}

/** Configuración del ITR mensual: activar, día del mes, "Generar ahora" y
 *  espacio usado por el historial. Sólo `platform_admin`. */
export function ItrScheduleAdmin() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["itr-schedule"],
    queryFn: () => api<ItrSchedule>("/reports/itr/schedule"),
    refetchInterval: 30_000,
  });

  const save = useMutation({
    mutationFn: (body: { enabled: boolean; day_of_month: number }) =>
      api<ItrSchedule>("/reports/itr/schedule", { method: "PUT", body }),
    onSuccess: (data) => {
      qc.setQueryData(["itr-schedule"], data);
      toast({ title: "Programación guardada" });
    },
    onError: (e) => toastError("No se pudo guardar la programación", e),
  });

  const runNow = useMutation({
    mutationFn: () => api("/reports/itr/schedule/run-now", { method: "POST" }),
    onSuccess: () =>
      toast({
        title: "Generación encolada",
        description:
          "Corre en segundo plano; avisa al chat de Teams al terminar.",
      }),
    onError: (e) => toastError("No se pudo encolar la generación", e),
  });

  const s = q.data;
  if (q.isLoading || !s) return null;

  const usedPct =
    s.max_total_mb > 0
      ? (s.used_bytes / (s.max_total_mb * 1024 * 1024)) * 100
      : 0;

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border bg-card p-3">
      <div className="flex items-start gap-2">
        <CalendarClock className="mt-0.5 size-4 shrink-0 text-primary" />
        <div>
          <p className="text-sm font-semibold">ITR mensual automático</p>
          <p className="text-xs text-muted-foreground">
            Genera el ITR con Sesiones de todos los tenants activos el día
            elegido (reporta el mes anterior) y avisa al chat de Teams. Un
            tenant que falla se reintenta al día siguiente.
          </p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            className="size-4"
            checked={s.enabled}
            disabled={save.isPending}
            onChange={(e) =>
              save.mutate({
                enabled: e.target.checked,
                day_of_month: s.day_of_month,
              })
            }
          />
          Activado
        </label>
        <label className="flex items-center gap-2">
          Día del mes
          <select
            className="rounded-md border border-input bg-card px-2 py-1 text-sm"
            value={s.day_of_month}
            disabled={save.isPending}
            onChange={(e) =>
              save.mutate({
                enabled: s.enabled,
                day_of_month: Number(e.target.value),
              })
            }
          >
            {[1, 2, 3, 4, 5].map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
        </label>
        <Button
          size="sm"
          variant="outline"
          disabled={runNow.isPending}
          onClick={() => runNow.mutate()}
        >
          {runNow.isPending && <Loader2 className="size-3.5 animate-spin" />}
          Generar ahora
        </Button>
      </div>

      <p className="text-xs text-muted-foreground">
        Espacio usado: {formatBytes(s.used_bytes)}
        {s.max_total_mb > 0 ? ` de ${s.max_total_mb} MB` : ""}. Retención:{" "}
        {s.retention_months} meses y {s.keep_per_tenant} informes por tenant
        como máximo; siempre se conserva el último de cada tenant.
      </p>
      {usedPct >= 80 && (
        <Alert variant="warning">
          El historial ocupa el {Math.round(usedPct)}% del tope: se empezarán a
          borrar los informes más viejos.
        </Alert>
      )}

      {s.recent_runs.length > 0 && (
        <div>
          <p className="text-xs font-medium text-muted-foreground">
            Últimas corridas
          </p>
          <ul className="mt-1 flex flex-col gap-1">
            {s.recent_runs.slice(0, 10).map((r) => (
              <RunRow key={r.id} run={r} showTenant />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
