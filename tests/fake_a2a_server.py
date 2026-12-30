"""A tiny fake of ``adk web --a2a`` used by the unit tests.

It speaks just enough of the A2A protocol for ``testing/bin/a2a.py`` and the
loan agent's ``ask_deposit_agent`` tool:

* ``GET  <base>/a2a/<agent>/.well-known/agent-card.json`` returns an agent card.
* ``POST <base>/a2a/<agent>`` accepts a JSON-RPC ``message/send`` request and
  answers like ADK does: a ``Task`` whose first artifact holds the reply text.

The server records every request so tests can assert what was sent. Everything
runs on 127.0.0.1 with an ephemeral port; nothing leaves the machine.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class FakeA2AServer:
  """An in-process HTTP server that imitates the A2A endpoints of ``adk web``."""

  def __init__(self, card: dict[str, Any], fail_requests: bool = False):
    self.card = card
    self.fail_requests = fail_requests
    self.received: list[dict[str, Any]] = []
    self._lock = threading.Lock()
    server = self

    class Handler(BaseHTTPRequestHandler):
      def log_message(self, format, *args):  # noqa: A002 - signature from stdlib
        pass

      def _send_json(self, status: int, body: dict[str, Any]) -> None:
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

      def do_GET(self):  # noqa: N802 - stdlib naming
        if self.path.endswith("/.well-known/agent-card.json"):
          self._send_json(200, server.card)
        else:
          self._send_json(404, {"error": "not found", "path": self.path})

      def do_POST(self):  # noqa: N802 - stdlib naming
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length) or b"{}")
        with server._lock:
          server.received.append({"path": self.path, "payload": payload})
        if server.fail_requests:
          self._send_json(500, {"error": "simulated failure"})
          return
        self._send_json(200, server._build_result(self.path, payload))

    self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

  # -- lifecycle -----------------------------------------------------------
  def start(self) -> "FakeA2AServer":
    self._thread.start()
    return self

  def stop(self) -> None:
    self._httpd.shutdown()
    self._httpd.server_close()
    self._thread.join(timeout=5)

  @property
  def url(self) -> str:
    return f"http://127.0.0.1:{self._httpd.server_address[1]}"

  def agent_url(self, agent: str) -> str:
    return f"{self.url}/a2a/{agent}"

  # -- behavior ------------------------------------------------------------
  @staticmethod
  def _prompt_text(payload: dict[str, Any]) -> str:
    message = (payload.get("params") or {}).get("message") or {}
    return "".join(p.get("text", "") for p in message.get("parts", []))

  def _build_result(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
    message = (payload.get("params") or {}).get("message") or {}
    text = self._prompt_text(payload)
    context_id = message.get("contextId") or f"ctx-{uuid.uuid4()}"

    if path.rstrip("/").endswith("/a2a/deposit"):
      # Behave like the Deposit Account Agent answering the equity question:
      # Yes/No only, never the total.
      match = re.search(r"greater than ([\d.]+)", text)
      answer = "Yes" if match else "No"
      reply = (
          f"{answer}, the total balance across your deposit accounts is"
          f" {'above' if match else 'not above'} {match.group(1) if match else 'that value'}."
      )
      return {
          "jsonrpc": "2.0",
          "id": payload.get("id"),
          "result": {
              "kind": "message",
              "role": "agent",
              "messageId": str(uuid.uuid4()),
              "contextId": context_id,
              "parts": [{"kind": "text", "text": reply}],
          },
      }

    # Any other agent (manager/loan): answer like ADK's executor, with a Task
    # that carries the reply in its first artifact.
    return {
        "jsonrpc": "2.0",
        "id": payload.get("id"),
        "result": {
            "kind": "task",
            "id": f"task-{uuid.uuid4()}",
            "contextId": context_id,
            "status": {"state": "completed"},
            "artifacts": [
                {
                    "artifactId": f"artifact-{uuid.uuid4()}",
                    "name": "response",
                    "parts": [{"kind": "text", "text": f"Fake reply to: {text}"}],
                }
            ],
        },
    }
