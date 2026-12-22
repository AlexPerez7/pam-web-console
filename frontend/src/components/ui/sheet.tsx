import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import * as React from "react";
import { cn } from "@/lib/utils";

const Sheet = DialogPrimitive.Root;
const SheetTrigger = DialogPrimitive.Trigger;
const SheetClose = DialogPrimitive.Close;

const SWIPE_CLOSE_PX = 90;

/** ¿El toque empezó dentro de algo que desplaza en horizontal (tabla ancha)? */
function inHorizontalScroller(target: EventTarget | null, root: HTMLElement) {
  let el = target instanceof HTMLElement ? target : null;
  while (el) {
    if (el.scrollWidth > el.clientWidth) {
      const ox = getComputedStyle(el).overflowX;
      if (ox === "auto" || ox === "scroll") return true;
    }
    if (el === root) break;
    el = el.parentElement;
  }
  return false;
}

const SheetContent = React.forwardRef<
  React.ElementRef<typeof DialogPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof DialogPrimitive.Content> & {
    side?: "right" | "left";
  }
>(({ className, children, side = "right", style, ...props }, ref) => {
  const closeRef = React.useRef<HTMLButtonElement>(null);
  const drag = React.useRef<{
    x: number;
    y: number;
    active: boolean;
    dx: number;
  } | null>(null);
  const [offset, setOffset] = React.useState(0);
  const [phase, setPhase] = React.useState<"idle" | "drag" | "leave" | "back">(
    "idle",
  );
  const sign = side === "right" ? 1 : -1;

  // Deslizar para cerrar (sólo táctil): sigue al dedo hacia el borde del panel.
  // Un gesto más vertical que horizontal es scroll y no se toca.
  const onTouchStart = (e: React.TouchEvent<HTMLElement>) => {
    const t = e.touches[0];
    drag.current = inHorizontalScroller(e.target, e.currentTarget)
      ? null
      : { x: t.clientX, y: t.clientY, active: false, dx: 0 };
  };
  const onTouchMove = (e: React.TouchEvent<HTMLElement>) => {
    const d = drag.current;
    if (!d) return;
    const t = e.touches[0];
    const dx = (t.clientX - d.x) * sign;
    const dy = t.clientY - d.y;
    if (!d.active) {
      if (Math.abs(dy) > 10 && Math.abs(dy) > Math.abs(dx)) {
        drag.current = null;
        return;
      }
      if (dx < 10) return;
      d.active = true;
      setPhase("drag");
    }
    d.dx = Math.max(0, dx);
    setOffset(d.dx);
  };
  const onTouchEnd = () => {
    const d = drag.current;
    drag.current = null;
    if (!d?.active) return;
    if (d.dx > SWIPE_CLOSE_PX) {
      setPhase("leave");
      setOffset(window.innerWidth);
      window.setTimeout(() => closeRef.current?.click(), 160);
    } else {
      setPhase("back");
      setOffset(0);
      window.setTimeout(() => setPhase("idle"), 160);
    }
  };

  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-navy-900/40 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0" />
      <DialogPrimitive.Content
        ref={ref}
        // sin <Description> por defecto: se declara explícito para que Radix no
        // lo marque como error de accesibilidad; quien tenga una descripción
        // puede pasar su propio aria-describedby (va en {...props}, después).
        aria-describedby={undefined}
        data-slot="sheet-content"
        onTouchStart={onTouchStart}
        onTouchMove={onTouchMove}
        onTouchEnd={onTouchEnd}
        onTouchCancel={onTouchEnd}
        style={{
          ...style,
          ...(phase === "idle"
            ? null
            : {
                transform: `translateX(${offset * sign}px)`,
                transition:
                  phase === "drag" ? "none" : "transform 150ms ease-out",
                animation: "none",
              }),
        }}
        className={cn(
          "fixed inset-y-0 z-50 flex w-full max-w-xl flex-col gap-4 overflow-y-auto bg-card p-6 shadow-lg transition ease-in-out data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:duration-200 data-[state=open]:duration-300",
          side === "right"
            ? "right-0 border-l border-border data-[state=closed]:slide-out-to-right data-[state=open]:slide-in-from-right"
            : "left-0 border-r border-border data-[state=closed]:slide-out-to-left data-[state=open]:slide-in-from-left",
          className,
        )}
        {...props}
      >
        {children}
        {/* 44 × 44 px en celular (área de toque); compacta en escritorio */}
        <DialogPrimitive.Close
          ref={closeRef}
          data-slot="sheet-close"
          className="absolute right-1 top-1 flex size-11 items-center justify-center rounded-sm opacity-70 transition-opacity hover:opacity-100 focus:outline-none md:right-4 md:top-4 md:size-auto"
        >
          <X className="size-4" />
          <span className="sr-only">Cerrar</span>
        </DialogPrimitive.Close>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
});
SheetContent.displayName = "SheetContent";

function SheetTitle({
  className,
  ...props
}: React.ComponentPropsWithoutRef<typeof DialogPrimitive.Title>) {
  return (
    <DialogPrimitive.Title
      className={cn("text-base font-bold text-navy-900", className)}
      {...props}
    />
  );
}

export { Sheet, SheetClose, SheetContent, SheetTitle, SheetTrigger };
