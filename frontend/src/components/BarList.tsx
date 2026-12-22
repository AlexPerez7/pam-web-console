import { useState } from "react";
import { useIsMobile } from "@/lib/useIsMobile";
import { cn } from "@/lib/utils";
import type { ChartDatum } from "@/lib/types";

interface Props {
  data: ChartDatum[];
  /** color de la barra (CSS var o hex). Default: sky-500. */
  color?: string;
  labelWidth?: number;
  emptyLabel?: string;
  /** tope de filas; el resto se colapsa en "+N más" */
  maxItems?: number;
  /** si viene, cada fila es clickeable (drill-down por categoría) */
  onItemClick?: (label: string) => void;
}

/** en celular, sin `maxItems`, se muestran estas y un "Ver todas" */
const MOBILE_ITEMS = 8;

/** Lista de barras horizontales (look de la maqueta del design system). Sin librería.
 *  En celular la etiqueta va arriba de la barra y completa (sin truncar: no
 *  hay hover para ver el `title`). */
export function BarList({
  data,
  color = "var(--color-sky-500)",
  labelWidth = 150,
  emptyLabel = "Sin datos",
  maxItems,
  onItemClick,
}: Props) {
  const isMobile = useIsMobile();
  const [expanded, setExpanded] = useState(false);
  if (data.length === 0)
    return <p className="text-sm text-muted-foreground">{emptyLabel}</p>;

  const max = Math.max(1, ...data.map((d) => d.value));
  const mobileCap = isMobile && !maxItems && !expanded && data.length > MOBILE_ITEMS;
  const cap = maxItems ?? (mobileCap ? MOBILE_ITEMS : undefined);
  const shown = cap ? data.slice(0, cap) : data;
  const hidden = data.length - shown.length;

  return (
    <div className="flex flex-col gap-2.5">
      {shown.map((d) => (
        <div
          key={d.label}
          role={onItemClick ? "button" : undefined}
          tabIndex={onItemClick ? 0 : undefined}
          onClick={onItemClick ? () => onItemClick(d.label) : undefined}
          onKeyDown={
            onItemClick
              ? (e) => {
                  if (e.key === "Enter" || e.key === " ") onItemClick(d.label);
                }
              : undefined
          }
          className={cn(
            "grid items-center gap-x-2.5 gap-y-1",
            onItemClick && "cursor-pointer rounded-sm hover:bg-muted/60 max-md:py-1",
          )}
          style={{
            gridTemplateColumns: isMobile ? "minmax(0,1fr) 44px" : `${labelWidth}px 1fr 44px`,
          }}
        >
          <span
            className="break-words text-xs text-foreground md:truncate"
            title={d.label}
          >
            {d.label}
          </span>
          <div className="col-span-2 row-start-2 h-2 overflow-hidden rounded-sm bg-muted md:col-span-1 md:row-start-auto">
            <div
              className="h-full rounded-sm transition-[width] duration-500 ease-out motion-reduce:transition-none"
              style={{
                width: `${(d.value / max) * 100}%`,
                minWidth: d.value > 0 ? 3 : 0,
                background: color,
              }}
            />
          </div>
          <span className="col-start-2 row-start-1 text-right text-xs text-muted-foreground md:col-start-auto md:row-start-auto">
            {d.value.toLocaleString("es")}
          </span>
        </div>
      ))}
      {hidden > 0 &&
        (mobileCap ? (
          <button
            type="button"
            onClick={() => setExpanded(true)}
            className="h-11 self-start text-sm font-medium text-sky-600"
          >
            Ver todas ({data.length})
          </button>
        ) : (
          <p className="text-[11px] text-muted-foreground">+{hidden} más</p>
        ))}
    </div>
  );
}
