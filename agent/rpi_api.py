#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Painel_VEGA-NOC_V2 — Micro-API Companion para Raspberry Pis Centrais (Telas 03 e 08).
Expoe o mesmo contrato JSON/CORS na porta 8765 que os Mini-Desktops V2,
permitindo preview ao vivo e troca de URL pelo painel interativo do Grafana.
"""

import argparse
import http.server
import json
import os
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import cdp_client


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _load_env(path):
    data = {}
    if not path or not os.path.isfile(path):
        return data
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if " #" in v:
                v = v.split(" #", 1)[0]
            data[k.strip()] = v.strip().strip('"').strip("'")
    return data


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


class RpiController(object):
    def __init__(self, screen_id, name, mode, secrets_path):
        self.screen_id = str(screen_id)
        self.name = name
        self.badge_label = ""
        self.pos_label = ""
        self.notes = ""
        self.url_labels = {}
        self.mode = mode  # "tela03_logon" ou "tela08_cdp"
        self.secrets = _load_env(secrets_path)
        self.meta_path = os.path.join(os.path.dirname(os.path.abspath(secrets_path)), "screen_meta.json")
        self._load_meta()
        self.started_at = time.time()
        self.lock = threading.RLock()
        self._shot_bytes = None
        self._shot_ts = 0.0
        self.x_env = os.environ.copy()
        self.x_env["DISPLAY"] = ":0"
        self.x_env["XAUTHORITY"] = "/home/pi/.Xauthority"

    def _load_meta(self):
        if not os.path.isfile(self.meta_path):
            return
        try:
            with open(self.meta_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                if data.get("name"):
                    self.name = str(data["name"]).strip()
                self.badge_label = str(data.get("badge_label", "") or "").strip()
                self.pos_label = str(data.get("pos_label", "") or "").strip()
                self.notes = str(data.get("notes", "") or "").strip()
                if isinstance(data.get("url_labels"), dict):
                    self.url_labels = dict(data["url_labels"])
        except Exception:
            pass

    def _save_meta(self):
        payload = {
            "name": self.name,
            "badge_label": self.badge_label,
            "pos_label": self.pos_label,
            "notes": self.notes,
            "url_labels": self.url_labels,
        }
        tmp = self.meta_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, self.meta_path)

    def get_pin(self):
        return self.secrets.get("NOC_API_PIN", "")

    def read_current_url(self):
        if self.mode == "tela08_cdp":
            try:
                txt = open("/home/pi/kiosk_controller.py", "r", encoding="utf-8", errors="replace").read()
                m = re.search(r'^TARGET_URL\s*=\s*["\']([^"\']+)["\']', txt, re.M)
                if m:
                    return m.group(1)
            except Exception:
                pass
            return ""
        else:
            try:
                txt = open("/home/pi/logon.sh", "r", encoding="utf-8", errors="replace").read()
                m = re.search(r'chromium-browser[^\n]*?["\'](https?://[^"\']+)["\']', txt)
                if m:
                    return m.group(1)
            except Exception:
                pass
            return ""

    def read_title(self):
        if self.mode == "tela08_cdp":
            try:
                tabs = cdp_client.list_tabs(9222, timeout=4)
                page_tabs = [t for t in tabs if t.get("type") == "page"]
                if page_tabs:
                    return page_tabs[0].get("title", "")
            except Exception:
                pass
        return self.name

    def get_screenshot(self, force=False, ttl=12.0):
        now = time.time()
        if (not force) and self._shot_bytes and (now - self._shot_ts) < ttl:
            return self._shot_bytes, "image/jpeg"
        with self.lock:
            # Tenta CDP primeiro na Tela 8 (mais rapido e leve)
            if self.mode == "tela08_cdp":
                try:
                    tabs = cdp_client.list_tabs(9222, timeout=4)
                    page_tabs = [t for t in tabs if t.get("type") == "page"]
                    if page_tabs and page_tabs[0].get("webSocketDebuggerUrl"):
                        img = cdp_client.capture_screenshot(
                            page_tabs[0]["webSocketDebuggerUrl"], fmt="jpeg", quality=62, timeout=12
                        )
                        if img:
                            self._shot_bytes = img
                            self._shot_ts = time.time()
                            return self._shot_bytes, "image/jpeg"
                except Exception:
                    pass
            # Fallback universal via scrot (Tela 3 e Tela 8)
            tmp_jpg = os.path.join(tempfile.gettempdir(), "noc_rpi_shot_{}.jpg".format(self.screen_id))
            try:
                subprocess.run(
                    ["scrot", "-q", "65", "-o", tmp_jpg],
                    env=self.x_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=12,
                )
                if os.path.isfile(tmp_jpg):
                    with open(tmp_jpg, "rb") as fh:
                        self._shot_bytes = fh.read()
                    self._shot_ts = time.time()
            except Exception:
                pass
            return self._shot_bytes, "image/jpeg"

    def update_config(self, new_urls, new_name=None, badge_label=None, pos_label=None, notes=None, url_labels=None):
        with self.lock:
            if new_name is not None and str(new_name).strip():
                self.name = str(new_name).strip()
            if badge_label is not None:
                self.badge_label = str(badge_label).strip()
            if pos_label is not None:
                self.pos_label = str(pos_label).strip()
            if notes is not None:
                self.notes = str(notes).strip()
            if isinstance(url_labels, dict):
                self.url_labels = {
                    str(k).strip(): str(v or "").strip()
                    for k, v in url_labels.items()
                    if str(k).strip() and str(v or "").strip()
                }
            self._save_meta()

            cur_url = self.read_current_url()
            if isinstance(new_urls, list) and new_urls:
                target = str(new_urls[0]).strip()
                if target != cur_url:
                    return self.update_url(new_urls)
            return True, "Metadados da tela salvos (sem reiniciar navegador)"

    def update_url(self, new_urls):
        if not isinstance(new_urls, list) or not new_urls:
            return False, "Informe ao menos 1 URL valida"
        url = str(new_urls[0]).strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            return False, "URL deve iniciar com http:// ou https://"

        with self.lock:
            if self.mode == "tela08_cdp":
                path = "/home/pi/kiosk_controller.py"
                shutil.copy2(path, path + ".bak")
                txt = open(path, "r", encoding="utf-8").read()
                new_txt = re.sub(
                    r'^TARGET_URL\s*=\s*["\'][^"\']+["\']',
                    'TARGET_URL = {}'.format(json.dumps(url)),
                    txt,
                    count=1,
                    flags=re.M,
                )
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(new_txt)
                try:
                    tabs = cdp_client.list_tabs(9222, timeout=5)
                    page_tabs = [t for t in tabs if t.get("type") == "page"]
                    if page_tabs:
                        cdp_client.navigate(page_tabs[0]["webSocketDebuggerUrl"], url, timeout=12)
                except Exception:
                    pass
                self._shot_ts = 0.0
                return True, "URL da Tela 08 atualizada e aplicada via CDP"
            else:
                path = "/home/pi/logon.sh"
                shutil.copy2(path, path + ".bak")
                txt = open(path, "r", encoding="utf-8").read()
                new_txt = re.sub(
                    r'(chromium-browser[^\n]*?)["\']https?://[^"\']+["\']',
                    r'\1"{}"'.format(url),
                    txt,
                    count=1,
                )
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(new_txt)
                # Reinicia Chromium com nova URL (limpando Singleton* para evitar trava pos-hostname/queda)
                subprocess.run(["pkill", "-x", "chromium-browser"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                time.sleep(1.5)
                for fn in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
                    try:
                        os.unlink(os.path.join("/home/pi/.config/chromium", fn))
                    except OSError:
                        pass
                devnull = open(os.devnull, "wb")
                subprocess.Popen(
                    [
                        "chromium-browser", "--start-maximized", "--kiosk",
                        "--noerrdialogs", "--disable-infobars", "--disable-session-crashed-bubble", url,
                    ],
                    env=self.x_env,
                    stdout=devnull,
                    stderr=devnull,
                    start_new_session=True,
                )
                self._shot_ts = 0.0
                return True, "URL da Tela 03 atualizada e Chromium recarregado"

    def action(self, act):
        with self.lock:
            url = self.read_current_url()
            if act == "reload":
                if self.mode == "tela08_cdp":
                    try:
                        tabs = cdp_client.list_tabs(9222, timeout=5)
                        page_tabs = [t for t in tabs if t.get("type") == "page"]
                        if page_tabs:
                            cdp_client.navigate(page_tabs[0]["webSocketDebuggerUrl"], url, timeout=12)
                            self._shot_ts = 0.0
                            return True, "Tela 08 recarregada via CDP"
                    except Exception as exc:
                        return False, str(exc)
                else:
                    subprocess.run(["xdotool", "key", "F5"], env=self.x_env)
                    self._shot_ts = 0.0
                    return True, "F5 enviado para Tela 03"
            if act == "restart_browser":
                if self.mode == "tela08_cdp":
                    subprocess.run(["pkill", "-x", "chromium"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    time.sleep(1.5)
                    subprocess.Popen(["/bin/bash", "/home/pi/kiosk.sh"], env=self.x_env, start_new_session=True)
                    self._shot_ts = 0.0
                    return True, "Kiosk da Tela 08 reiniciado"
                else:
                    return self.update_url([url])
            return False, "Acao nao aplicavel em tela estatica: {}".format(act)

    def api_dict(self):
        url = self.read_current_url()
        return {
            "screen_id": self.screen_id,
            "name": self.name,
            "badge_label": self.badge_label,
            "pos_label": self.pos_label,
            "notes": self.notes,
            "url_labels": dict(self.url_labels),
            "output": "HDMI-1",
            "cdp_port": 9222 if self.mode == "tela08_cdp" else None,
            "pid": None,
            "paused": False,
            "url_index": 0,
            "url_total": 1,
            "urls": [url] if url else [],
            "target_url": url.split("?", 1)[0] if url else "",
            "current_url": url,
            "current_title": self.read_title(),
            "rotate_seconds": 0,
            "seconds_to_next": 0,
            "restarts": 0,
            "logins": 0,
        }


def make_handler(ctrl):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-NOC-PIN")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")

        def _json(self, code, payload):
            b = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/")
            if path in ("/api/status", "/api/health"):
                used, total = _read_mem_mb()
                self._json(200, {
                    "ok": True,
                    "api_version": "2.1-rpi",
                    "hostname": socket.gethostname(),
                    "uptime_seconds": int(time.time() - ctrl.started_at),
                    "ram_used_mb": used,
                    "ram_total_mb": total,
                    "load_1m": _read_load_1m(),
                    "pin_required": bool(ctrl.get_pin()),
                    "screens": [ctrl.api_dict()],
                })
                return
            if path.startswith("/api/screenshot/"):
                qs = urllib.parse.parse_qs(parsed.query)
                force = qs.get("force", ["0"])[0] in ("1", "true", "yes")
                img, ctype = ctrl.get_screenshot(force=force)
                if not img:
                    self._json(503, {"ok": False, "error": "Captura indisponivel"})
                    return
                self.send_response(200)
                self._cors()
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(img)))
                self.end_headers()
                self.wfile.write(img)
                return
            self._json(404, {"ok": False, "error": "Rota nao encontrada"})

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
            except Exception as exc:
                self._json(400, {"ok": False, "error": "JSON invalido: {}".format(exc)})
                return
            expected = ctrl.get_pin()
            if expected and str(body.get("pin") or self.headers.get("X-NOC-PIN") or "").strip() != expected:
                self._json(401, {"ok": False, "error": "PIN de operador invalido"})
                return
            if path.endswith("/config"):
                ok, msg = ctrl.update_config(
                    body.get("urls"),
                    new_name=body.get("name"),
                    badge_label=body.get("badge_label"),
                    pos_label=body.get("pos_label"),
                    notes=body.get("notes"),
                    url_labels=body.get("url_labels"),
                )
                self._json(200 if ok else 400, {"ok": ok, "message": msg, "screen": ctrl.api_dict()})
                return
            if path.endswith("/action"):
                ok, msg = ctrl.action(str(body.get("action", "")).lower())
                self._json(200 if ok else 400, {"ok": ok, "message": msg, "screen": ctrl.api_dict()})
                return
            self._json(404, {"ok": False, "error": "Rota nao encontrada"})

    return Handler


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--screen-id", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--mode", choices=["tela03_logon", "tela08_cdp"], required=True)
    p.add_argument("--secrets", required=True)
    p.add_argument("--port", type=int, default=8765)
    args = p.parse_args()
    ctrl = RpiController(args.screen_id, args.name, args.mode, args.secrets)
    srv = _ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(ctrl))
    srv.serve_forever()


if __name__ == "__main__":
    main()
