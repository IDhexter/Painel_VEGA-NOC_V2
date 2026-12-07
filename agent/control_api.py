#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Painel_VEGA-NOC_V2 — Micro-API HTTP de Controle em Tempo Real (porta 8765).
100% Python 3.6+ stdlib pura (sem Flask/FastAPI/pip).

Endpoints:
  GET  /api/status                   -> Telemetria + configuracao atual das telas
  GET  /api/screenshot/<screen_id>   -> Captura JPEG ao vivo via CDP (cache 8s)
  POST /api/screen/<screen_id>/config -> Atualiza URLs + rotate_seconds com hot-reload
  POST /api/screen/<screen_id>/action -> next | prev | goto | pause | resume | reload | restart_browser
"""

import http.server
import json
import os
import socket
import socketserver
import threading
import time
import urllib.parse


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _read_mem_mb():
    info = {}
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split(":")
                if len(parts) == 2:
                    info[parts[0].strip()] = int(parts[1].strip().split()[0])
        total = info.get("MemTotal", 0) // 1024
        avail = info.get("MemAvailable", info.get("MemFree", 0)) // 1024
        return max(total - avail, 0), total
    except Exception:
        return 0, 0


def _read_load_1m():
    try:
        with open("/proc/loadavg", "r", encoding="utf-8") as fh:
            return float(fh.read().split()[0])
    except Exception:
        return 0.0


def _make_handler(manager):
    class ControlHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            # Evita poluir stdout; loga apenas via logger do manager se necessario
            pass

        def _cors_headers(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-NOC-PIN")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")

        def _send_json(self, code, payload):
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self._cors_headers()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, code, data, content_type):
            self.send_response(code)
            self._cors_headers()
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0 or length > 512 * 1024:
                return {}
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            return json.loads(raw)

        def _check_pin(self, body):
            expected = manager.get_api_pin()
            if not expected:
                return True
            provided = str(body.get("pin") or self.headers.get("X-NOC-PIN") or "").strip()
            return provided == expected

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors_headers()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/")

            if path == "/api/status" or path == "/api/health":
                used_mb, total_mb = _read_mem_mb()
                payload = {
                    "ok": True,
                    "api_version": "2.1",
                    "hostname": socket.gethostname(),
                    "uptime_seconds": int(time.time() - manager.started_at),
                    "ram_used_mb": used_mb,
                    "ram_total_mb": total_mb,
                    "load_1m": _read_load_1m(),
                    "pin_required": bool(manager.get_api_pin()),
                    "screens": [w.api_dict() for w in manager.workers],
                }
                self._send_json(200, payload)
                return

            if path.startswith("/api/screenshot/"):
                sid = path.split("/api/screenshot/", 1)[1].strip()
                worker = manager.get_worker(sid)
                if not worker:
                    self._send_json(404, {"ok": False, "error": "Tela nao encontrada: {}".format(sid)})
                    return
                qs = urllib.parse.parse_qs(parsed.query)
                force = qs.get("force", ["0"])[0] in ("1", "true", "yes")
                img_bytes, ctype = worker.get_cached_screenshot(force=force)
                if not img_bytes:
                    self._send_json(503, {"ok": False, "error": "Captura indisponivel no momento"})
                    return
                self._send_bytes(200, img_bytes, ctype)
                return

            self._send_json(404, {"ok": False, "error": "Rota nao encontrada"})

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/")

            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": "JSON invalido: {}".format(exc)})
                return

            if not self._check_pin(body):
                self._send_json(401, {"ok": False, "error": "PIN de operador invalido"})
                return

            parts = [p for p in path.split("/") if p]
            # /api/screen/<sid>/config  ou  /api/screen/<sid>/action
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "screen":
                sid, op = parts[2], parts[3]
                worker = manager.get_worker(sid)
                if not worker:
                    self._send_json(404, {"ok": False, "error": "Tela nao encontrada: {}".format(sid)})
                    return

                if op == "config":
                    ok, msg = manager.update_screen_config(
                        sid,
                        body.get("urls"),
                        body.get("rotate_seconds"),
                        body.get("name"),
                        badge_label=body.get("badge_label"),
                        pos_label=body.get("pos_label"),
                        notes=body.get("notes"),
                        url_labels=body.get("url_labels"),
                    )
                    if ok:
                        self._send_json(200, {"ok": True, "message": msg, "screen": worker.api_dict()})
                    else:
                        self._send_json(400, {"ok": False, "error": msg})
                    return

                if op == "action":
                    action = str(body.get("action", "")).strip().lower()
                    ok, msg = worker.execute_action(action, body)
                    if ok:
                        manager.write_status()
                        self._send_json(200, {"ok": True, "message": msg, "screen": worker.api_dict()})
                    else:
                        self._send_json(400, {"ok": False, "error": msg})
                    return

            self._send_json(404, {"ok": False, "error": "Rota POST nao encontrada"})

    return ControlHandler


def start_control_server(manager, host="0.0.0.0", port=8765):
    handler = _make_handler(manager)
    server = _ThreadingHTTPServer((host, int(port)), handler)
    thread = threading.Thread(target=server.serve_forever, name="noc-v2-api", daemon=True)
    thread.start()
    return server
