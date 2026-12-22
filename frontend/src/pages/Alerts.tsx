import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { roleAtLeast } from "@/lib/roles";
import { Loader2, RefreshCw } from "lucide-react";
import { useState } from "react";
import { AlertSettingsPanel } from "@/components/AlertSettingsPanel";
import { AlertSilenceDialog } from "@/components/AlertSilenceDialog";
import { AlertSilencesPanel } from "@/components/AlertSilencesPanel";
import { DataTable, type Column } from "@/components/DataTable";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { toast, toastError } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { RULE_LABEL } from "@/lib/alertRules";
import { useAuth } from "@/lib/auth";
import { dash, fmtDateTime, relFuture, relTime } from "@/lib/format";
import type { AlertItem, AlertsResponse } from "@/lib/types";

// Alertas de Fase 5 (docs/specs/alertas-pagina.md): las abre, recuerda y
// resuelve el job `check_alert_rules`. Cada operador ve las de sus tenants más
// las globales y puede reconocerlas (24 h sin re-avisos) o, con `approver+`,
// silenciarlas (docs/specs/alertas-reconocer-silenciar.md). La pestaña
// Configuración es solo para `platform_admin`.

const SEVERITY: Record<AlertItem["severity"], { label: string; variant: "danger" | "warning" | "info" }> = {
  critical: { label: "Crítica", variant: "danger" },
  warning: { label: "Advertencia", variant: "warning" },
  info: { label: "Informativa", variant: "info" },
};

const TAB_LABEL = {
  active: "Activas",
  resolved: "Resueltas",
  silences: "Silencios",
  settings: "Configuración",
} as const;

const SEVERITY_ORDER: Record<AlertItem["severity"], number> = { critical: 0, warning: 1, info: 2 };

interface RowActions {
  onAck: (a: AlertItem) => void;
  onUnack: (a: AlertItem) => void;
  onSilence: (a: AlertItem) => void;
  busy: boolean;
}

function columns(state: "active" | "resolved", actions: RowActions): Column<AlertItem>[] {
  return [
    {
      key: "severity",
      header: "Severidad",
      width: 120,
      filterable: false,
      mobile: "badge",
      render: (a) => (
        <Badge variant={SEVERITY[a.severity].variant}>{SEVERITY[a.severity].label}</Badge>
      ),
      sortValue: (a) => SEVERITY_ORDER[a.severity],
    },
    {
      key: "rule",
      header: "Regla",
      width: 260,
      render: (a) => RULE_LABEL[a.rule] ?? a.rule,
      sortValue: (a) => RULE_LABEL[a.rule] ?? a.rule,
    },
    {
      key: "tenant",
      header: "Tenant",
      width: 140,
      mobile: "subtitle",
      render: (a) => (a.tenant_id ? dash(a.tenant_name ?? a.tenant_id) : "Global"),
      sortValue: (a) => a.tenant_name ?? a.tenant_id ?? "",
    },
    {
      key: "summary",
      header: "Detalle",
      width: 460,
      mobile: "title",
      render: (a) => (
        <span className="whitespace-normal break-words">
          {a.summary}
          {(a.acked_by || a.silenced_until) && (
            <span className="mt-1 flex flex-wrap gap-1">
              {a.acked_by && (
                <Badge variant="info" title={`Sin re-avisos hasta ${fmtDateTime(a.ack_until)}`}>
                  Reconocida por {a.acked_by}
                </Badge>
              )}
              {a.silenced_until && (
                <Badge variant="neutral" title={`Hasta ${fmtDateTime(a.silenced_until)}`}>
                  Silenciada {relFuture(a.silenced_until).replace("en ", "por ")}
                </Badge>
              )}
            </span>
          )}
        </span>
      ),
      sortValue: (a) => a.summary,
    },
    {
      key: "opened_at",
      header: "Abierta",
      width: 130,
      filterable: false,
      mobile: "meta",
      render: (a) => <span title={fmtDateTime(a.opened_at)}>{relTime(a.opened_at)}</span>,
      sortValue: (a) => a.opened_at,
    },
    state === "resolved"
      ? {
          key: "resolved_at",
          header: "Resuelta",
          width: 130,
          filterable: false,
          render: (a) => <span title={fmtDateTime(a.resolved_at)}>{relTime(a.resolved_at)}</span>,
          sortValue: (a) => a.resolved_at,
        }
      : {
          key: "notify_count",
          header: "Avisos",
          width: 90,
          align: "right",
          filterable: false,
          render: (a) => (
            <span title={a.pending_notify ? "Hay un aviso sin entregar (se reintenta)" : undefined}>
              {a.notify_count}
              {a.pending_notify ? " ⚠" : ""}
            </span>
          ),
          sortValue: (a) => a.notify_count,
        },
    ...(state === "active"
      ? [
          {
            key: "actions",
            header: "Acciones",
            width: 220,
            filterable: false,
            render: (a: AlertItem) => (
              <span className="flex gap-1">
                {a.acked_by ? (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={actions.busy}
                    onClick={() => actions.onUnack(a)}
                    aria-label={`Quitar el reconocimiento de la alerta: ${a.summary}`}
                  >
                    Quitar reconocimiento
                  </Button>
                ) : (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={actions.busy}
                    onClick={() => actions.onAck(a)}
                    aria-label={`Reconocer la alerta: ${a.summary}`}
                  >
                    Reconocer
                  </Button>
                )}
                {!a.silenced_until && (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => actions.onSilence(a)}
                    aria-label={`Silenciar la alerta: ${a.summary}`}
                  >
                    Silenciar
                  </Button>
                )}
              </span>
            ),
          } satisfies Column<AlertItem>,
        ]
      : []),
  ];
}

export default function Alerts() {
  const { operator } = useAuth();
  const isPlatformAdmin = roleAtLeast(operator?.role, "platform_admin");
  const qc = useQueryClient();
  const [view, setView] = useState<"active" | "resolved" | "silences" | "settings">("active");
  const [silencing, setSilencing] = useState<AlertItem | null>(null);
  const state = view === "resolved" ? "resolved" : "active";
  const listing = view === "active" || view === "resolved";
  const q = useQuery({
    queryKey: ["alerts", state],
    queryFn: () => api<AlertsResponse>(`/alerts?state=${state}`),
    refetchInterval: 60_000,
    enabled: listing,
  });
  const ack = useMutation({
    mutationFn: ({ a, on }: { a: AlertItem; on: boolean }) =>
      api(`/alerts/${a.id}/ack`, { method: on ? "POST" : "DELETE" }),
    onSuccess: (_r, { on }) => {
      qc.invalidateQueries({ queryKey: ["alerts"] });
      toast({
        title: on ? "Alerta reconocida (24 h sin re-avisos)" : "Reconocimiento quitado",
        variant: "info",
      });
    },
    onError: (e) => toastError("No se pudo actualizar la alerta", e),
  });
  const actions: RowActions = {
    onAck: (a) => ack.mutate({ a, on: true }),
    onUnack: (a) => ack.mutate({ a, on: false }),
    onSilence: setSilencing,
    busy: ack.isPending,
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Alertas</h1>
          <p className="text-sm text-muted-foreground">
            Condiciones que PAM Web Console vigila cada pocos minutos y avisa por Teams: componentes caídos,
            aprobaciones sin resolver y avisos de CyberArk.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex gap-1 rounded-md border border-border p-0.5">
            {(isPlatformAdmin
              ? (["active", "resolved", "silences", "settings"] as const)
              : (["active", "resolved", "silences"] as const)
            ).map((s) => (
              <button
                key={s}
                onClick={() => setView(s)}
                aria-pressed={view === s}
                className={
                  "rounded px-3 py-1 text-sm max-md:h-10 " +
                  (view === s ? "bg-accent font-medium" : "text-muted-foreground")
                }
              >
                {TAB_LABEL[s]}
              </button>
            ))}
          </div>
          {listing && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => q.refetch()}
              disabled={q.isFetching}
              aria-label="Actualizar alertas"
            >
              <RefreshCw className={q.isFetching ? "size-3.5 animate-spin" : "size-3.5"} />
              Actualizar
            </Button>
          )}
        </div>
      </div>

      {view === "settings" && isPlatformAdmin && <AlertSettingsPanel />}
      {view === "silences" && <AlertSilencesPanel />}
      {listing && q.isPending && (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="size-4 animate-spin" /> Cargando…
        </div>
      )}
      {listing && q.isError && (
        <Alert variant="destructive">{(q.error as Error).message}</Alert>
      )}
      {!listing || !q.data ? null : q.data.alerts.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
          {state === "active" ? "No hay alertas activas." : "Todavía no hay alertas resueltas."}
        </p>
      ) : (
        <>
          {q.data.truncated && (
            <p className="text-xs text-muted-foreground">
              Se muestran las primeras {q.data.count} alertas.
            </p>
          )}
          <DataTable
            rows={q.data.alerts}
            total={q.data.count}
            columns={columns(state, actions)}
            tableId={`alerts-${state}`}
            getRowKey={(a) => a.id}
            filterOn={(a) => [a.summary, a.rule, RULE_LABEL[a.rule], a.tenant_name, a.tenant_id]}
            filterPlaceholder="filtrar por regla / tenant / detalle"
            minWidth={900}
          />
        </>
      )}
      <AlertSilenceDialog alert={silencing} onClose={() => setSilencing(null)} />
    </div>
  );
}
