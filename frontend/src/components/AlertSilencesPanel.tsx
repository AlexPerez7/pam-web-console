import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { toast, toastError } from "@/components/ui/toast";
import { RULE_LABEL } from "@/lib/alertRules";
import { api } from "@/lib/api";
import { dash, fmtDateTime, relFuture } from "@/lib/format";
import type { AlertSilenceItem, AlertSilencesResponse } from "@/lib/types";

// Silencios de alertas (docs/specs/alertas-reconocer-silenciar.md): vigentes,
// vencidos y cancelados (historial). Cancelar es `approver+`; el backend lo valida.

const STATUS: Record<AlertSilenceItem["status"], { label: string; variant: "success" | "neutral" }> = {
  active: { label: "Vigente", variant: "success" },
  expired: { label: "Vencido", variant: "neutral" },
  cancelled: { label: "Cancelado", variant: "neutral" },
};

export function AlertSilencesPanel() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["alert-silences"],
    queryFn: () => api<AlertSilencesResponse>("/alerts/silences"),
    refetchInterval: 60_000,
  });
  const cancel = useMutation({
    mutationFn: (id: number) => api(`/alerts/silences/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["alert-silences"] });
      qc.invalidateQueries({ queryKey: ["alerts"] });
      toast({ title: "Silencio cancelado", variant: "info" });
    },
    onError: (e) => toastError("No se pudo cancelar el silencio", e),
  });

  if (q.isPending)
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="size-4 animate-spin" /> Cargando…
      </div>
    );
  if (q.isError) return <Alert variant="destructive">{(q.error as Error).message}</Alert>;
  if (q.data.silences.length === 0)
    return (
      <p className="rounded-lg border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
        No hay silencios. Se crean desde una alerta activa, con «Silenciar».
      </p>
    );

  return (
    <ul className="flex flex-col gap-2">
      {q.data.silences.map((s) => {
        const st = STATUS[s.status];
        return (
          <li
            key={s.id}
            className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-border bg-card p-3"
          >
            <div className="min-w-0 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={st.variant}>{st.label}</Badge>
                <span className="font-medium">{RULE_LABEL[s.rule] ?? s.rule}</span>
                <span className="text-muted-foreground">
                  · {s.tenant_id ? dash(s.tenant_name ?? s.tenant_id) : "Global"} ·{" "}
                  {s.target ?? "todas las alertas de la regla"}
                </span>
              </div>
              <p className="mt-1 break-words">{s.reason}</p>
              <p className="mt-1 text-xs text-muted-foreground">
                Creado por {s.created_by} el {fmtDateTime(s.created_at)} ·{" "}
                {s.status === "active" ? (
                  <span title={fmtDateTime(s.until)}>vence {relFuture(s.until)}</span>
                ) : (
                  `venció el ${fmtDateTime(s.until)}`
                )}
                {s.cancelled_by && ` · cancelado por ${s.cancelled_by}`}
              </p>
            </div>
            {s.status === "active" && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => cancel.mutate(s.id)}
                disabled={cancel.isPending}
                aria-label={`Cancelar el silencio de ${RULE_LABEL[s.rule] ?? s.rule}`}
              >
                Cancelar
              </Button>
            )}
          </li>
        );
      })}
    </ul>
  );
}
