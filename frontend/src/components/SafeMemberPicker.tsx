import { useQuery } from "@tanstack/react-query";
import { Loader2, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api";
import {
  ADMIN_PERMISSION_KEYS,
  matchPreset,
  PERMISSION_GROUPS,
  PERMISSION_LABELS,
  PRESET_OPTIONS,
  PRESETS,
} from "@/lib/permissions";
import type { MemberSearchResponse, MemberSearchResult } from "@/lib/types";

type Obj = Record<string, unknown>;
const KIND_LABEL = (k: string) =>
  k === "group" ? "Grupo" : k === "role" ? "Rol" : "Usuario";

/** Principal (buscador o a mano) + permisos estilo PVWA + vencimiento. Lo usan
 *  "Agregar miembro" de una safe y el alta en lote. Avisa hacia arriba con
 *  `onChange(changes)` — el `changes` del backend (`SafeMemberChanges`), o
 *  `null` mientras el formulario no sea válido (sin principal o sin permisos).
 *  `safeId` es opcional: sólo sirve para marcar "ya es miembro" en el buscador.
 *  `principalOnly` oculta permisos y vencimiento y devuelve sólo
 *  `{member_name, member_type, search_in}` (lo usa "Copiar membresías"). */
export function SafeMemberPicker({
  tenant,
  safeId,
  principalOnly = false,
  onChange,
}: {
  tenant: string;
  safeId?: string;
  principalOnly?: boolean;
  onChange: (changes: Obj | null) => void;
}) {
  const [term, setTerm] = useState("");
  const [debounced, setDebounced] = useState("");
  const [manual, setManual] = useState(false);
  const [picked, setPicked] = useState<MemberSearchResult | null>(null);
  const [manualName, setManualName] = useState("");
  const [manualType, setManualType] = useState("User");
  const [manualSearchIn, setManualSearchIn] = useState("Vault");
  const [perms, setPerms] = useState<Record<string, boolean>>(
    PRESETS.read_only,
  );
  const [expiration, setExpiration] = useState("");

  useEffect(() => {
    const id = setTimeout(() => setDebounced(term.trim()), 300);
    return () => clearTimeout(id);
  }, [term]);

  const search = useQuery({
    queryKey: ["member-search", tenant, safeId ?? null, debounced],
    queryFn: () =>
      api<MemberSearchResponse>(
        `/tenants/${tenant}/member-search?q=${encodeURIComponent(debounced)}` +
          (safeId ? `&safe_id=${encodeURIComponent(safeId)}` : ""),
      ),
    enabled: !manual && debounced.length >= 2,
  });

  const preset = matchPreset(perms);
  const name = manual ? manualName.trim() : (picked?.name ?? "");
  const memberType = manual
    ? manualType
    : picked?.kind === "group"
      ? "Group"
      : picked?.kind === "role"
        ? "Role"
        : "User";
  // al elegir un candidato, `manualSearchIn` se precarga con el suyo; para un
  // rol queda editable (no se verificó qué `searchIn` acepta CyberArk)
  const searchIn = manualSearchIn.trim() || picked?.searchIn || "Vault";
  const grantsAdmin = ADMIN_PERMISSION_KEYS.some((k) => perms[k]);
  const anyPerm = Object.values(perms).some(Boolean);

  useEffect(() => {
    if (principalOnly) {
      onChange(name ? { member_name: name, member_type: memberType, search_in: searchIn } : null);
      return;
    }
    if (!name || !anyPerm) {
      onChange(null);
      return;
    }
    const changes: Obj = {
      member_name: name,
      member_type: memberType,
      search_in: searchIn,
      preset,
      permissions: perms,
    };
    if (expiration) {
      const epoch = Math.floor(new Date(expiration).getTime() / 1000);
      if (!Number.isNaN(epoch)) changes.membership_expiration_date = epoch;
    }
    onChange(changes);
    // `onChange` es un setState del padre: no hace falta como dependencia
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [name, memberType, searchIn, preset, perms, expiration, anyPerm, principalOnly]);

  return (
    <div className="flex flex-col gap-4">
      {/* 1. principal */}
      <div>
        <p className="mb-1.5 text-xs font-medium text-muted-foreground">
          Principal
        </p>
        {picked ? (
          <>
            <div className="flex items-center justify-between gap-2 rounded-md border border-border bg-card px-2.5 py-1.5 text-sm">
              <span className="min-w-0 truncate">
                <span className="font-medium">{picked.name}</span>
                {picked.displayName ? (
                  <span className="text-muted-foreground">
                    {" "}
                    · {picked.displayName}
                  </span>
                ) : null}
                <span className="text-muted-foreground">
                  {" "}
                  · {KIND_LABEL(picked.kind)} · {picked.source}
                </span>
              </span>
              <button
                onClick={() => setPicked(null)}
                className="shrink-0 text-xs text-sky-600 hover:underline max-md:-my-2 max-md:py-3"
              >
                cambiar
              </button>
            </div>
            {picked.kind === "role" && (
              <label className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                Buscar en
                <Input
                  className="h-8 w-48 text-sm max-md:h-10"
                  aria-label="Buscar en (Vault / directorio) del rol"
                  value={manualSearchIn}
                  onChange={(e) => setManualSearchIn(e.target.value)}
                />
                <span>
                  (si CyberArk rechaza el rol, pruebe con el nombre del
                  directorio)
                </span>
              </label>
            )}
          </>
        ) : manual ? (
          <div className="flex flex-col gap-2">
            <Input
              autoFocus
              className="h-9 text-sm max-md:h-10"
              placeholder="Nombre exacto del usuario / grupo / rol"
              value={manualName}
              onChange={(e) => setManualName(e.target.value)}
            />
            {/* en celular, uno debajo del otro: el placeholder del segundo no
                entraba en la mitad de 360 px */}
            <div className="flex flex-col gap-2 sm:flex-row">
              <select
                aria-label="Tipo de miembro"
                className="h-9 flex-1 rounded-md border border-input bg-card px-2 text-sm max-md:h-10"
                value={manualType}
                onChange={(e) => setManualType(e.target.value)}
              >
                <option value="User">Usuario</option>
                <option value="Group">Grupo</option>
                <option value="Role">Rol</option>
              </select>
              <Input
                className="h-9 flex-1 text-sm max-md:h-10"
                aria-label="Buscar en (Vault / dominio)"
                placeholder="Buscar en (Vault / dominio)"
                value={manualSearchIn}
                onChange={(e) => setManualSearchIn(e.target.value)}
              />
            </div>
            <button
              onClick={() => setManual(false)}
              className="self-start text-xs text-sky-600 hover:underline max-md:py-2"
            >
              ← usar el buscador
            </button>
          </div>
        ) : (
          <div className="flex flex-col gap-1.5">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                autoFocus
                className="h-9 pl-8 text-sm max-md:h-10"
                placeholder="Buscar usuario, grupo o rol…"
                value={term}
                onChange={(e) => setTerm(e.target.value)}
              />
            </div>
            {search.isFetching && (
              <span className="flex items-center gap-1 text-xs text-muted-foreground">
                <Loader2 className="size-3 animate-spin" /> buscando…
              </span>
            )}
            {search.data &&
              search.data.results.length === 0 &&
              debounced.length >= 2 && (
                <span className="text-xs text-muted-foreground">
                  Sin resultados.
                </span>
              )}
            {!!search.data?.results.length && (
              <ul className="max-h-48 divide-y divide-border overflow-y-auto rounded-md border border-border bg-card">
                {search.data.results.map((r) => (
                  <li key={`${r.kind}:${r.name}`}>
                    <button
                      disabled={r.alreadyMember}
                      onClick={() => {
                        setPicked(r);
                        setManualSearchIn(r.searchIn);
                      }}
                      className="flex w-full flex-col items-start gap-0.5 px-2.5 py-1.5 text-left text-sm max-md:py-2.5 hover:bg-muted disabled:opacity-45 disabled:hover:bg-transparent"
                    >
                      <span className="flex w-full items-center justify-between gap-2">
                        <span className="font-medium">{r.name}</span>
                        <span className="shrink-0 text-[11px] text-muted-foreground">
                          {r.alreadyMember
                            ? "ya es miembro"
                            : KIND_LABEL(r.kind)}
                        </span>
                      </span>
                      <span className="text-[11px] text-muted-foreground">
                        {r.displayName ? `${r.displayName} · ` : ""}
                        {r.source}
                        {r.email ? ` · ${r.email}` : ""}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            <button
              onClick={() => setManual(true)}
              className="self-start text-xs text-sky-600 hover:underline max-md:py-2"
            >
              …o ingresar el nombre a mano (usuario, grupo o rol)
            </button>
          </div>
        )}
      </div>

      {/* 2. permisos — estilo PVWA */}
      {!principalOnly && (
      <div>
        <div className="mb-1.5 flex items-baseline justify-between">
          <p className="text-xs font-medium text-muted-foreground">Permisos</p>
          <span className="text-xs text-muted-foreground">
            perfil:{" "}
            <span className="font-medium text-foreground">
              {PRESET_OPTIONS.find((o) => o.value === preset)?.label}
            </span>
          </span>
        </div>
        <div className="mb-2 flex flex-wrap gap-1.5">
          {PRESET_OPTIONS.filter((o) => o.value !== "custom").map((o) => (
            <button
              key={o.value}
              title={o.hint}
              onClick={() => setPerms(PRESETS[o.value])}
              className={
                "rounded-full border px-2.5 py-0.5 text-xs transition-colors max-md:px-3 max-md:py-2 " +
                (preset === o.value
                  ? "border-primary bg-primary text-primary-foreground"
                  : "border-border hover:bg-muted")
              }
            >
              {o.label}
            </button>
          ))}
        </div>
        <div className="grid gap-x-4 gap-y-3 rounded-md border border-border bg-card p-2.5 sm:grid-cols-2">
          {PERMISSION_GROUPS.map((g) => (
            <div key={g.title}>
              <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                {g.title}
              </p>
              <div className="flex flex-col gap-1">
                {g.keys.map((k) => (
                  <label
                    key={k}
                    className="flex items-center gap-2 text-xs max-md:py-1.5"
                  >
                    <input
                      type="checkbox"
                      className="size-3.5 accent-primary max-md:size-5"
                      checked={!!perms[k]}
                      onChange={() => setPerms((s) => ({ ...s, [k]: !s[k] }))}
                    />
                    {PERMISSION_LABELS[k] ?? k}
                  </label>
                ))}
              </div>
            </div>
          ))}
        </div>
        {grantsAdmin && (
          <Alert variant="warning" className="mt-2">
            Incluye "Gestionar la safe" / "Gestionar miembros": el miembro podrá
            cambiar la configuración y los accesos de la safe.
          </Alert>
        )}
      </div>
      )}

      {/* 3. vencimiento */}
      {!principalOnly && (
      <label className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        Vence
        <Input
          type="date"
          className="h-8 w-auto text-sm max-md:h-10"
          value={expiration}
          onChange={(e) => setExpiration(e.target.value)}
        />
        <span>(opcional)</span>
      </label>
      )}
    </div>
  );
}
