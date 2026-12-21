import { type ReactNode, useEffect, useRef, useState } from "react";

interface TableFrameProps {
  label: string;
  children: ReactNode;
}

/**
 * Contenedor de tabla que se desplaza por dentro, también con el teclado, sin mover la página.
 * Muestra el aviso de desplazamiento en cualquier ancho si la tabla realmente no cabe.
 */
export function TableFrame({ label, children }: TableFrameProps) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [hasOverflow, setHasOverflow] = useState(false);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;

    const checkOverflow = () => {
      setHasOverflow(el.scrollWidth > el.clientWidth + 1);
    };

    checkOverflow();

    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", checkOverflow);
      return () => window.removeEventListener("resize", checkOverflow);
    }

    const observer = new ResizeObserver(checkOverflow);
    observer.observe(el);
    if (el.firstElementChild) {
      observer.observe(el.firstElementChild);
    }
    return () => observer.disconnect();
  }, []);

  return (
    <div>
      {hasOverflow && (
        <p className="mb-2 text-note text-muted">
          Desliza la tabla para ver todas las columnas.
        </p>
      )}
      <div
        ref={scrollRef}
        role="region"
        aria-label={label}
        tabIndex={0}
        className="glass-panel overflow-x-auto rounded-lg"
      >
        {children}
      </div>
    </div>
  );
}
