import { DEFAULT_TENANT } from "@/lib/demo";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, Loader2, Play, Scale } from "lucide-react";
import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { type Column, DataTable } from "@/components/DataTable";
import { PlatformBulkPsmDialog } from "@/components/PlatformBulkPsmDialog";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { toastError } from "@/components/ui/toast";
import { api } from "@/lib/api";
import { saveBlob } from "@/lib/download";
import { roleAtLeast } from "@/lib/roles";
import type {
  PsmBalancePlatform,
  PsmBalancePsm,
  PsmBalanceResponse,
  PsmBalanceSuggestion,
  TenantSummary,
} from "@/lib/types";

/** Tope de plataformas por lote que fija el backend por defecto
 *  (`PAM_PLATFORM_PSM_BULK_CAP`); sólo se usa para avisar antes de aplicar. */
const DEFAULT_BATCH_CAP = 100;

const PLACEHOLDER_PSM = /^\(.*\)$/;

const NUM = new Intl.NumberFormat("es-CL");

/** Neutraliza CSV/formula injection (=, +, -, @) igual que el export del ITR. */
function csvCell(value: string | number | null | undefined): string {
  let text = value === null || value === undefined ? "" : String(value);
  if (/^[=+\-@]/.test(text)) text = `'${text}`;
  return `"${text.replace(/"/g, '""')}"`;
}

function downloadCsv(filename: string, header: string[], rows: (string | number | null)[][]) {
  const lines = [header.map(csvCell).join(";"), ...rows.map((r) => r.map(csvCell).join(";"))];
  // BOM para que Excel (con configuración regional en español) lea UTF-8
  const blob = new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
  saveBlob(blob, filename);
}

/** Balance de carga entre los PSM de un tenant: cómo se reparten las cuentas
 *  (o las sesiones de los últimos 30 días) y qué plataformas conviene mover de
 *  un PSM a otro. Aplicar reutiliza la reasignación de PSM en lote
 *  (`PlatformBulkPsmDialog`: previsualización, verificación y rollback por
 *  plataforma). Ver `docs/specs/done/psm-balance.md`. */
export default function PsmBalance() {
  const [params, setParams] = useSearchParams();
  const tenant = params.get("tenant") || DEFAULT_TENANT;

  const tenants = useQuery({
    queryKey: ["tenants"],
    queryFn: () => api<TenantSummary[]>("/tenants"),
  });
  const tenantRole = tenants.data?.find((t) => t.id === tenant)?.my_role;
  const canApply = roleAtLeast(tenantRole, "approver");

  const [includeSessions, setIncludeSessions] = useState(false);
  const [analysis, setAnalysis] = useState<PsmBalanceResponse | null>(null);
  const [source, setSource] = useState("");
  const [target, setTarget] = useState("");
  const [percent, setPercent] = useState("50");
  const [suggestion, setSuggestion] = useState<PsmBalanceSuggestion | null>(null);
  const [excluded, setExcluded] = useState<Set<string>>(new Set());
  const [applying, setApplying] = useState(false);
  const [applied, setApplied] = useState(false);

  function setTenant(id: string) {
    const next = new URLSearchParams(params);
    next.set("tenant", id);
    setParams(next, { replace: true });
    resetAll();
  }

  function resetAll() {
    setAnalysis(null);
    setSuggestion(null);
    setSource("");
    setTarget("");
    setExcluded(new Set());
    setApplied(false);
  }

  const analyze = useMutation({
    mutationFn: () =>
      api<PsmBalanceResponse>(`/tenants/${tenant}/psm-balance`, {
        method: "POST",
        body: { include_sessions: includeSessions },
      }),
    onMutate: resetAll,
    onSuccess: (data) => {
      setAnalysis(data);
      if (data.available_psm.length >= 2) {
        // por defecto: del más cargado al menos cargado
        const ordered = data.by_psm
          .map((r) => r.psm_server_id)
          .filter((id) => data.available_psm.includes(id));
        setSource(ordered[0] ?? "");
        setTarget(ordered[ordered.length - 1] ?? "");
      }
    },
    onError: (e) => toastError("No se pudo analizar el balance", e),
  });

  const suggest = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api<{ suggestion: PsmBalanceSuggestion }>(`/tenants/${tenant}/psm-balance/suggest`, {
        method: "POST",
        body,
      }),
    onSuccess: (data) => {
      setSuggestion(data.suggestion);
      setExcluded(new Set());
      setApplied(false);
    },
    onError: (e) => toastError("No se pudo calcular la sugerencia", e),
  });

  const percentValue = Number(percent.replace(",", "."));
  const percentValid = Number.isFinite(percentValue) && percentValue > 0 && percentValue <= 100;

  function calculate() {
    if (!analysis || !source || !target) return;
    suggest.mutate({
      metric: analysis.metric,
      by_platform: analysis.by_platform,
      by_psm: analysis.by_psm,
      source_psm: source,
      target_psm: target,
      target_percent: percentValue,
    });
  }

  const metric = analysis?.metric ?? "accounts";
  const metricLabel = metric === "sessions" ? "sesiones" : "cuentas";

  const picked = suggestion?.picked ?? null;
  const selectedPlatforms = useMemo(
    () => (picked?.platforms ?? []).filter((p) => !excluded.has(p.platform_id)),
    [picked, excluded],
  );
  const movedSelected = selectedPlatforms.reduce((acc, p) => acc + (p[metric] ?? 0), 0);
  const resultingPct =
    suggestion && suggestion.pool > 0
      ? Math.round(((suggestion.target_count + movedSelected) / suggestion.pool) * 1000) / 10
      : 0;

  const psmColumns: Column<PsmBalancePsm>[] = [
    { key: "psm_server_id", header: "PSM", render: (r) => <span className="font-medium">{r.psm_server_id}</span> },
    { key: "platforms", header: "Plataformas", align: "right", sortValue: (r) => r.platforms },
    { key: "accounts", header: "Cuentas", align: "right", sortValue: (r) => r.accounts, render: (r) => NUM.format(r.accounts) },
    {
      key: "accounts_pct",
      header: "% cuentas",
      align: "right",
      sortValue: (r) => r.accounts_pct,
      render: (r) => `${r.accounts_pct}%`,
    },
    ...(analysis?.metric === "sessions"
      ? ([
          { key: "sessions", header: "Sesiones (30 d)", align: "right", sortValue: (r) => r.sessions, render: (r) => NUM.format(r.sessions ?? 0) },
          { key: "sessions_pct", header: "% sesiones", align: "right", sortValue: (r) => r.sessions_pct, render: (r) => `${r.sessions_pct ?? 0}%` },
        ] as Column<PsmBalancePsm>[])
      : []),
  ];

  const platformColumns: Column<PsmBalancePlatform>[] = [
    { key: "platform_id", header: "Plataforma", render: (r) => <span className="font-medium">{r.platform_id}</span> },
    { key: "psm_server_id", header: "PSM" },
    { key: "accounts", header: "Cuentas", align: "right", sortValue: (r) => r.accounts, render: (r) => NUM.format(r.accounts) },
    ...(analysis?.metric === "sessions"
      ? ([
          { key: "sessions", header: "Sesiones (30 d)", align: "right", sortValue: (r) => r.sessions, render: (r) => NUM.format(r.sessions ?? 0) },
        ] as Column<PsmBalancePlatform>[])
      : []),
  ];

  function exportAnalysis() {
    if (!analysis) return;
    const withSessions = analysis.metric === "sessions";
    downloadCsv(
      `psm_balance_detalle_${tenant}.csv`,
      ["Plataforma", "PSM", "Cuentas", ...(withSessions ? ["Sesiones30Dias"] : [])],
      analysis.by_platform.map((r) => [
        r.platform_id,
        r.psm_server_id,
        r.accounts,
        ...(withSessions ? [r.sessions ?? 0] : []),
      ]),
    );
    downloadCsv(
      `psm_balance_resumen_${tenant}.csv`,
      [
        "PSM",
        "Plataformas",
        "Cuentas",
        "PorcentajeCuentas",
        ...(withSessions ? ["Sesiones30Dias", "PorcentajeSesiones"] : []),
      ],
      analysis.by_psm.map((r) => [
        r.psm_server_id,
        r.platforms,
        r.accounts,
        r.accounts_pct,
        ...(withSessions ? [r.sessions ?? 0, r.sessions_pct ?? 0] : []),
      ]),
    );
  }

  function exportSuggestion() {
    if (!suggestion || selectedPlatforms.length === 0) return;
    const withSessions = suggestion.metric === "sessions";
    downloadCsv(
      `psm_rebalanceo_sugerencia_${tenant}.csv`,
      ["PlatformID", "PSMOrigen", "PSMDestino", "Cuentas", ...(withSessions ? ["Sesiones30Dias"] : [])],
      selectedPlatforms.map((p) => [
        p.platform_id,
        suggestion.source,
        suggestion.target,
        p.accounts,
        ...(withSessions ? [p.sessions ?? 0] : []),
      ]),
    );
  }

  const realPsmCount = analysis?.available_psm.length ?? 0;

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h1 className="text-[22px] font-bold text-navy-900">Balance de PSM</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Cómo se reparte la carga entre los servidores PSM de un tenant, según las cuentas reales
          de cada plataforma (no cuántas plataformas apuntan a cada PSM), y qué plataformas mover
          de uno a otro para acercarse a un reparto objetivo.
        </p>
      </div>

      <Card>
        <CardContent className="flex flex-col gap-3 p-4">
          <div className="flex flex-wrap items-end gap-4">
            <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
              Tenant
              <Select value={tenant} onValueChange={setTenant}>
                <SelectTrigger className="w-64" aria-label="Tenant">
                  <SelectValue placeholder="Elija un tenant" />
                </SelectTrigger>
                <SelectContent>
                  {(tenants.data ?? [])
                    .filter((t) => roleAtLeast(t.my_role, "tenant_admin"))
                    .map((t) => (
                      <SelectItem key={t.id} value={t.id}>
                        {t.name}
                      </SelectItem>
                    ))}
                </SelectContent>
              </Select>
            </label>

            <div className="flex items-center gap-2 pb-1.5">
              <Switch
                id="psm-sessions"
                checked={includeSessions}
                onCheckedChange={setIncludeSessions}
                disabled={analyze.isPending}
              />
              <label htmlFor="psm-sessions" className="text-sm">
                Usar sesiones reales (30 días)
              </label>
            </div>

            <Button onClick={() => analyze.mutate()} disabled={!tenant || analyze.isPending}>
              {analyze.isPending ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <Play className="size-4" />
              )}
              {analyze.isPending ? "Analizando…" : "Analizar"}
            </Button>
          </div>

          {includeSessions && (
            <Alert variant="warning">
              Con sesiones reales PAM Web Console consulta la actividad de cada cuenta del tenant, así que en
              un tenant grande puede tardar varios minutos. Sin esta opción el análisis se hace
              por cantidad de cuentas y tarda segundos.
            </Alert>
          )}
        </CardContent>
      </Card>

      {applied && (
        <Alert variant="success">
          El cambio de PSM terminó. Vuelva a analizar para ver el balance actualizado.
        </Alert>
      )}

      {analysis && (
        <>
          <Card>
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle>
                Reparto actual por PSM ({analysis.metric === "sessions"
                  ? "sesiones PSM Connect, últimos 30 días"
                  : "cuentas reales"})
              </CardTitle>
              <Button variant="outline" size="sm" onClick={exportAnalysis}>
                <Download className="size-3.5" /> Exportar CSV
              </Button>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              {analysis.warnings.map((w) => (
                <Alert key={w} variant="warning">
                  {w}
                </Alert>
              ))}
              <div className="flex flex-col gap-2">
                {analysis.by_psm.map((r) => {
                  const pct = (metric === "sessions" ? r.sessions_pct : r.accounts_pct) ?? 0;
                  return (
                    <div key={r.psm_server_id} className="flex flex-col gap-1">
                      <div className="flex items-center justify-between text-sm">
                        <span className="font-medium">{r.psm_server_id}</span>
                        <span className="text-muted-foreground">
                          {NUM.format((metric === "sessions" ? r.sessions : r.accounts) ?? 0)}{" "}
                          {metricLabel} · {pct}%
                        </span>
                      </div>
                      <div
                        className="h-2 overflow-hidden rounded-full bg-muted"
                        role="img"
                        aria-label={`${r.psm_server_id}: ${pct}% de las ${metricLabel}`}
                      >
                        <div
                          className={`h-full ${PLACEHOLDER_PSM.test(r.psm_server_id) ? "bg-warning" : "bg-primary"}`}
                          style={{ width: `${Math.min(pct, 100)}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
              <DataTable
                rows={analysis.by_psm}
                columns={psmColumns}
                getRowKey={(r) => r.psm_server_id}
                tableId="psm-balance-by-psm"
                countNoun="PSM"
              />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Detalle por plataforma</CardTitle>
            </CardHeader>
            <CardContent>
              <DataTable
                rows={analysis.by_platform}
                columns={platformColumns}
                getRowKey={(r) => r.platform_id}
                tableId="psm-balance-by-platform"
                filterOn={(r) => [r.platform_id, r.psm_server_id]}
                filterPlaceholder="Buscar plataforma o PSM…"
                countNoun="plataformas"
              />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Rebalanceo sugerido</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              {realPsmCount < 2 ? (
                <p className="text-sm text-muted-foreground">
                  {realPsmCount === 1
                    ? `Se encontró un solo PSM real (${analysis.available_psm[0]}): no hay nada que sugerir entre dos PSM.`
                    : "No se encontró ningún PSM asignado a las plataformas."}
                </p>
              ) : (
                <>
                  <div className="flex flex-wrap items-end gap-3">
                    <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
                      PSM de origen (sobrecargado)
                      <Select value={source} onValueChange={setSource}>
                        <SelectTrigger className="w-60" aria-label="PSM de origen">
                          <SelectValue placeholder="Elegir PSM…" />
                        </SelectTrigger>
                        <SelectContent>
                          {analysis.available_psm.map((p) => (
                            <SelectItem key={p} value={p}>
                              {p}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </label>
                    <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
                      PSM de destino
                      <Select value={target} onValueChange={setTarget}>
                        <SelectTrigger className="w-60" aria-label="PSM de destino">
                          <SelectValue placeholder="Elegir PSM…" />
                        </SelectTrigger>
                        <SelectContent>
                          {analysis.available_psm
                            .filter((p) => p !== source)
                            .map((p) => (
                              <SelectItem key={p} value={p}>
                                {p}
                              </SelectItem>
                            ))}
                        </SelectContent>
                      </Select>
                    </label>
                    <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
                      % objetivo para el destino
                      <Input
                        value={percent}
                        onChange={(e) => setPercent(e.target.value)}
                        inputMode="decimal"
                        className="w-28"
                        aria-invalid={!percentValid}
                      />
                    </label>
                    <Button
                      onClick={calculate}
                      disabled={
                        !source || !target || source === target || !percentValid || suggest.isPending
                      }
                    >
                      {suggest.isPending ? (
                        <Loader2 className="size-4 animate-spin" />
                      ) : (
                        <Scale className="size-4" />
                      )}
                      Calcular sugerencia
                    </Button>
                  </div>
                  {!percentValid && (
                    <p className="text-xs text-danger-ink">
                      El porcentaje debe ser un número mayor que 0 y hasta 100.
                    </p>
                  )}
                </>
              )}

              {suggestion && (
                <SuggestionView
                  suggestion={suggestion}
                  metricLabel={metricLabel}
                  excluded={excluded}
                  onToggle={(id) =>
                    setExcluded((prev) => {
                      const next = new Set(prev);
                      if (next.has(id)) next.delete(id);
                      else next.add(id);
                      return next;
                    })
                  }
                  selectedCount={selectedPlatforms.length}
                  resultingPct={resultingPct}
                  movedSelected={movedSelected}
                  canApply={canApply}
                  onExport={exportSuggestion}
                  onReview={() => setApplying(true)}
                />
              )}
            </CardContent>
          </Card>
        </>
      )}

      {applying && suggestion && (
        <PlatformBulkPsmDialog
          tenant={tenant}
          platformIds={selectedPlatforms.map((p) => p.platform_id)}
          initialPsmServerId={suggestion.target}
          onClose={() => setApplying(false)}
          onDone={() => {
            setApplying(false);
            setAnalysis(null);
            setSuggestion(null);
            setApplied(true);
          }}
        />
      )}
    </div>
  );
}

function SuggestionView({
  suggestion,
  metricLabel,
  excluded,
  onToggle,
  selectedCount,
  resultingPct,
  movedSelected,
  canApply,
  onExport,
  onReview,
}: {
  suggestion: PsmBalanceSuggestion;
  metricLabel: string;
  excluded: Set<string>;
  onToggle: (platformId: string) => void;
  selectedCount: number;
  resultingPct: number;
  movedSelected: number;
  canApply: boolean;
  onExport: () => void;
  onReview: () => void;
}) {
  const header = (
    <p className="text-sm">
      Hoy {suggestion.target} tiene el <strong>{suggestion.current_target_pct}%</strong> de las{" "}
      {metricLabel} combinadas de {suggestion.source} y {suggestion.target} (
      {NUM.format(suggestion.pool)}). Objetivo: <strong>{suggestion.target_percent}%</strong>.
    </p>
  );

  if (suggestion.status === "no_pool") {
    return (
      <>
        {header}
        <Alert variant="warning">
          Ninguno de los dos PSM tiene {metricLabel}: no hay nada que rebalancear entre ellos.
        </Alert>
      </>
    );
  }
  if (suggestion.status === "already_at_target") {
    return (
      <>
        {header}
        <Alert variant="success">
          {suggestion.target} ya está en o por encima del reparto objetivo. No se sugiere mover
          nada de {suggestion.source}.
        </Alert>
      </>
    );
  }
  if (suggestion.status === "no_candidates" || !suggestion.picked) {
    return (
      <>
        {header}
        <Alert variant="warning">
          Ninguna combinación de plataformas de {suggestion.source} acerca el reparto al objetivo
          (los tamaños son discretos y moverlas dejaría el balance igual o más lejos).
        </Alert>
      </>
    );
  }

  const withSessions = suggestion.metric === "sessions";
  return (
    <div className="flex flex-col gap-3">
      {header}
      <p className="text-sm text-muted-foreground">
        Hacen falta ~{NUM.format(suggestion.needed)} {metricLabel} moviéndose de {suggestion.source}{" "}
        a {suggestion.target}. Es una heurística (no un cálculo óptimo): quite las plataformas que
        no quiera mover.
      </p>

      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-xs text-muted-foreground">
              <th className="w-10 px-3 py-1.5" />
              <th className="px-3 py-1.5 font-medium">Plataforma</th>
              <th className="px-3 py-1.5 text-right font-medium">Cuentas</th>
              {withSessions && <th className="px-3 py-1.5 text-right font-medium">Sesiones (30 d)</th>}
            </tr>
          </thead>
          <tbody>
            {suggestion.picked.platforms.map((p) => (
              <tr key={p.platform_id} className="border-t border-border">
                <td className="px-3 py-1.5">
                  <input
                    type="checkbox"
                    checked={!excluded.has(p.platform_id)}
                    onChange={() => onToggle(p.platform_id)}
                    aria-label={`Mover ${p.platform_id}`}
                  />
                </td>
                <td className="px-3 py-1.5 font-medium">{p.platform_id}</td>
                <td className="px-3 py-1.5 text-right">{NUM.format(p.accounts)}</td>
                {withSessions && (
                  <td className="px-3 py-1.5 text-right">{NUM.format(p.sessions ?? 0)}</td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge variant={selectedCount > 0 ? "success" : "neutral"}>
          {selectedCount} plataforma(s) · {NUM.format(movedSelected)} {metricLabel}
        </Badge>
        <span>
          {suggestion.target} quedaría en <strong>{resultingPct}%</strong> (objetivo{" "}
          {suggestion.target_percent}%).
        </span>
      </div>

      {suggestion.alternative && (
        <p className="text-xs text-muted-foreground">
          Alternativa descartada: mover {suggestion.alternative.platforms.length} plataforma(s) (
          {NUM.format(suggestion.alternative.moved)} {metricLabel}) dejaría a {suggestion.target} en{" "}
          {suggestion.alternative.resulting_pct}%, más lejos del objetivo.
        </p>
      )}

      {selectedCount > DEFAULT_BATCH_CAP && (
        <Alert variant="warning">
          Son más de {DEFAULT_BATCH_CAP} plataformas: el lote admite ese máximo por defecto.
          Quite algunas y aplique el cambio por tandas.
        </Alert>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {canApply ? (
          <Button onClick={onReview} disabled={selectedCount === 0}>
            Revisar cambio de PSM
          </Button>
        ) : (
          <p className="text-xs text-muted-foreground">
            Aplicar el cambio requiere el rol de aprobador o superior en este tenant.
          </p>
        )}
        <Button variant="outline" onClick={onExport} disabled={selectedCount === 0}>
          <Download className="size-3.5" /> Exportar sugerencia CSV
        </Button>
      </div>
      {canApply && (
        <p className="text-xs text-muted-foreground">
          Las sesiones en curso no se cortan, pero las nuevas se conectan al PSM destino: conviene
          aplicarlo fuera de la hora pico.
        </p>
      )}
    </div>
  );
}
