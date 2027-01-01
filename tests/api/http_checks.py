"""Comprobaciones HTTP compartidas entre pytest (`TestClient`) y smoke (`httpx`)."""

from collections.abc import Iterable
from decimal import Decimal
from typing import Any, Protocol

SECTION_PATHS = ("costs", "budgets", "fallbacks", "eval-runs", "pii")
ALL_ROUTES = ("/health", *(f"/api/v1/{path}" for path in SECTION_PATHS))
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")


class HttpClient(Protocol):
    """Subconjunto común entre `TestClient` de FastAPI y `httpx.Client`."""

    def get(self, url: str) -> Any: ...

    def request(self, method: str, url: str) -> Any: ...


def assert_error_response(
    response: Any,
    status_code: int,
    expected_code: str,
    *,
    forbidden_values: Iterable[str] = (),
) -> None:
    """Comprueba estado, JSON, cuerpo cerrado `ErrorResponse` y ausencia de fugas."""
    assert response.status_code == status_code, (
        f"esperado {status_code}, recibido {response.status_code}: {response.text!r}"
    )
    content_type = response.headers.get("content-type", "")
    assert content_type.startswith("application/json"), f"content-type inesperado: {content_type!r}"
    assert response.json() == {"error": {"code": expected_code}}
    for forbidden in forbidden_values:
        assert forbidden not in response.text, f"valor prohibido filtrado en respuesta: {forbidden}"


def check_health(client: HttpClient) -> None:
    """`/health` responde 200 con `{"status": "ok"}` en JSON."""
    response = client.get("/health")
    assert response.status_code == 200
    assert response.headers.get("content-type", "").startswith("application/json")
    assert response.json() == {"status": "ok"}


def check_invalid_parameters(client: HttpClient, *, seeded_value: str) -> None:
    """422 en parámetros inválidos sin repetir el valor recibido."""
    queries = (
        "limit=abc",
        "limit=101",
        "limit=0",
        "limit=-1",
        "offset=-1",
        f"limit={seeded_value}",
    )
    for path in SECTION_PATHS:
        for query in queries:
            response = client.get(f"/api/v1/{path}?{query}")
            assert_error_response(
                response,
                422,
                "invalid_parameter",
                forbidden_values=(seeded_value, "limit=abc", "limit=101"),
            )


def check_not_found(client: HttpClient) -> None:
    """Rutas inexistentes y barra final `/api/v1/costs/` devuelven 404 sin redirección."""
    for path in ("/no-existe", "/api/v1/unknown", "/api/v1/costs/"):
        response = client.get(path)
        assert_error_response(response, 404, "not_found", forbidden_values=(path,))


def check_method_not_allowed(client: HttpClient) -> None:
    """POST, PUT, PATCH y DELETE devuelven 405 con cabecera `Allow` en todas las rutas."""
    for route in ALL_ROUTES:
        for method in WRITE_METHODS:
            response = client.request(method, route)
            assert_error_response(response, 405, "method_not_allowed")
            allow = response.headers.get("allow", "")
            assert "GET" in allow, f"cabecera Allow sin GET en {method} {route}: {allow!r}"


def check_empty_sections(client: HttpClient) -> None:
    """Sin filas, cada sección devuelve lista vacía `[]`, total 0 y `data_until` nulo."""
    for path in SECTION_PATHS:
        response = client.get(f"/api/v1/{path}")
        assert response.status_code == 200
        assert response.headers.get("content-type", "").startswith("application/json")
        body = response.json()
        assert (body["items"], body["total"], body["data_until"]) == ([], 0, None)


def _costs(client: HttpClient) -> dict[str, Any]:
    response = client.get("/api/v1/costs?limit=100")
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == body["total"], "los datos de prueba deben caber en una página"
    return body


def check_unknown_cost_is_null(client: HttpClient) -> None:
    """Si no se conoce ningún coste de una fila, su importe es `null`, nunca 0."""
    rows = _costs(client)["items"]
    unknown_rows = [row for row in rows if row["unknown_cost_count"] == row["records"]]
    assert unknown_rows, "se esperaba al menos una fila sin ningún coste conocido"
    assert [row["known_cost_usd"] for row in unknown_rows] == [None] * len(unknown_rows)


def check_real_and_simulated_not_summed(client: HttpClient) -> None:
    """Cada total de `costs` es la suma exacta de las filas no acotadas de su propio origen."""
    body = _costs(client)
    expected: dict[str, Decimal] = {}
    for row in body["items"]:
        if row["upper_bound"]:
            continue
        amount = Decimal(row["known_cost_usd"] or "0")
        expected[row["origin"]] = expected.get(row["origin"], Decimal("0")) + amount
    # Hay filas de los dos orígenes; un origen que solo tiene cotas del gate no lleva total.
    assert {row["origin"] for row in body["items"]} == {"real", "simulated"}
    assert expected, "se esperaba al menos un origen con gasto registrado"
    totals = {total["origin"]: Decimal(total["known_cost_usd"] or "0") for total in body["totals"]}
    assert totals == expected
