import { dash } from "@/lib/format";

export interface DiffRow {
  field: string;
  from?: unknown;
  to?: unknown;
}

/** Diff "Campo / Antes / Después" de un dry-run o de una solicitud de
 *  aprobación. En celular, una lista por campo (campo arriba, antes →
 *  después abajo): la tabla de 3 columnas no entra en 360 px. */
export function ChangeDiff({ diff }: { diff: DiffRow[] }) {
  const val = (v: unknown) => dash(String(v ?? ""));
  return (
    <div className="rounded-lg border border-border">
      <table className="hidden w-full text-xs md:table">
        <thead>
          <tr className="text-left text-muted-foreground">
            <th className="px-3 py-1.5 font-medium">Campo</th>
            <th className="px-3 py-1.5 font-medium">Antes</th>
            <th className="px-3 py-1.5 font-medium">Después</th>
          </tr>
        </thead>
        <tbody>
          {diff.map((d) => (
            <tr key={d.field} className="border-t border-border">
              <td className="px-3 py-1.5 font-medium">{d.field}</td>
              <td className="px-3 py-1.5 text-muted-foreground">{val(d.from)}</td>
              <td className="px-3 py-1.5">{val(d.to)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <dl className="divide-y divide-border text-sm md:hidden">
        {diff.map((d) => (
          <div key={d.field} className="flex flex-col gap-0.5 px-3 py-2">
            <dt className="text-xs font-semibold">{d.field}</dt>
            <dd className="break-words">
              <span className="text-muted-foreground line-through decoration-muted-foreground/50">
                {val(d.from)}
              </span>
              <span className="text-muted-foreground" aria-hidden="true">
                {" → "}
              </span>
              <span className="sr-only"> pasa a </span>
              <span className="font-medium">{val(d.to)}</span>
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
