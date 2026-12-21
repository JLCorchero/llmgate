import { compactModelName } from "../lib/format";

interface ModelNameProps {
  name: string;
}

/**
 * Muestra el nombre corto del modelo sin prefijo de proveedor, conservando
 * el identificador completo en `title` y para lectores de pantalla.
 */
export function ModelName({ name }: ModelNameProps) {
  const shortName = compactModelName(name);
  const parts = shortName.split("/");

  return (
    <span title={name} className="inline">
      <span className="sr-only">{name}</span>
      <span aria-hidden="true">
        {parts.map((part, idx) => (
          <span key={`${part}-${idx}`}>
            {idx > 0 && (
              <>
                /<wbr />
              </>
            )}
            {part}
          </span>
        ))}
      </span>
    </span>
  );
}

interface ModelListProps {
  names: string[];
}

/** Lista de nombres compactos de modelo separados por coma. */
export function ModelList({ names }: ModelListProps) {
  return (
    <span>
      {names.map((name, idx) => (
        <span key={`${name}-${idx}`}>
          {idx > 0 && ", "}
          <ModelName name={name} />
        </span>
      ))}
    </span>
  );
}
