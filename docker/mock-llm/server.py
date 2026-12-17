"""Servidor mock OpenAI-compatible para pruebas locales y smoke (sin red ni dependencias)."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

RECEIVED: list[dict[str, Any]] = []


class MockLLMHandler(BaseHTTPRequestHandler):
    """Manejador HTTP mínimo (stub Etapa 1: responde 501)."""

    def log_message(self, format: str, *args: Any) -> None:
        """Silencia los logs de peticiones para no registrar cuerpos."""

    def do_GET(self) -> None:
        self.send_response(501)
        self.end_headers()

    def do_POST(self) -> None:
        self.send_response(501)
        self.end_headers()


def build_server(port: int = 8080) -> ThreadingHTTPServer:
    """Construye el servidor HTTP en 127.0.0.1 y el puerto indicado."""
    return ThreadingHTTPServer(("127.0.0.1", port), MockLLMHandler)


if __name__ == "__main__":
    server = build_server(8080)
    server.serve_forever()
