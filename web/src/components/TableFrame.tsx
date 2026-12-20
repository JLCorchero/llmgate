import type { ReactNode } from "react";

interface TableFrameProps {
  label: string;
  children: ReactNode;
}

/** Contenedor de tabla que se desplaza por dentro, también con el teclado, sin mover la página. */
export function TableFrame({ label, children }: TableFrameProps) {
  return (
    <div>
      <p className="mb-2 text-note text-muted lg:hidden">
        Desliza la tabla para ver todas las columnas.
      </p>
      <div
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
