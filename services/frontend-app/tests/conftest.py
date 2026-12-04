import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest


@dataclass
class Stub:
    """workout-coach de mentira, por HTTP de verdad: rutas → (estado, cuerpo JSON); guarda las peticiones."""
    url: str
    routes: dict[str, tuple[int, object]] = field(default_factory=dict)
    seen: list[str] = field(default_factory=list)


@pytest.fixture
def coach_stub():
    stub = Stub(url="")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            stub.seen.append(self.path)
            status, body = stub.routes.get(urlsplit(self.path).path, (404, {"detail": "No existe"}))
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):  # sin ruido en la salida de pytest
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    stub.url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    yield stub
    server.shutdown()
    server.server_close()
