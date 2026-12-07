#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Painel_VEGA-NOC_V2 — Controlador Unificado de Video Wall (Chromium + CDP).

Recursos principais:
- 100% Python 3.6+ stdlib (sem pip/dependencias externas)
- 1 instancia isolada de Chromium por tela fisica (zero Edge, zero extensoes)
- Apenas 1 aba ativa por tela (economia drastica de CPU/RAM no Celeron N4020 e RPi)
- Login deterministico no Grafana via API POST /login por CDP (zero xdotool)
- Posicionamento garantido por PID (wmctrl -lpG) + configuracao automatica xrandr Full HD
- Auto-recuperacao de crash/travamento, reciclagem diaria de memoria e log rotativo
"""

import argparse
import datetime
import glob
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import cdp_client
import control_api


ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def load_env_file(path):
    data = {}
    if not path or not os.path.isfile(path):
        return data
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            if " #" in val:
                val = val.split(" #", 1)[0]
            data[key.strip()] = val.strip().strip('"').strip("'")
    return data


def expand_vars(obj, env_map):
    if isinstance(obj, str):
        def repl(m):
            k = m.group(1)
            return env_map.get(k, os.environ.get(k, m.group(0)))
        return ENV_VAR_RE.sub(repl, obj)
    if isinstance(obj, list):
        return [expand_vars(i, env_map) for i in obj]
    if isinstance(obj, dict):
        return {k: expand_vars(v, env_map) for k, v in obj.items()}
    return obj


def detect_xauthority():
    if os.environ.get("XAUTHORITY") and os.path.isfile(os.environ["XAUTHORITY"]):
        return os.environ["XAUTHORITY"]
    user = os.environ.get("USER") or os.path.basename(os.path.expanduser("~"))
    candidates = [
        "/run/lightdm/{}/xauthority".format(user),
        os.path.expanduser("~/.Xauthority"),
        "/run/user/{}/gdm/Xauthority".format(os.getuid()),
    ]
    candidates.extend(sorted(glob.glob("/run/lightdm/*/xauthority")))
    for path in candidates:
        if os.path.isfile(path) and os.access(path, os.R_OK):
            return path
    return os.path.expanduser("~/.Xauthority")


def find_chromium_binary():
    for name in ("chromium-browser", "chromium", "google-chrome", "google-chrome-stable"):
        found = shutil.which(name)
        if found:
            return found
    raise FileNotFoundError("Nenhum binario Chromium encontrado no PATH")


def run_cmd(args, env=None, timeout=15):
    try:
        proc = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            env=env,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except FileNotFoundError as exc:
        return 127, "", str(exc)


def clean_crash_flags(profile_dir):
    for fn in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        try:
            os.unlink(os.path.join(profile_dir, fn))
        except OSError:
            pass
    prefs = os.path.join(profile_dir, "Default", "Preferences")
    if not os.path.isfile(prefs):
        return
    try:
        with open(prefs, "r", encoding="utf-8", errors="replace") as fh:
            txt = fh.read()
        updated = txt.replace('"exited_cleanly":false', '"exited_cleanly":true')
        updated = updated.replace('"exit_type":"Crashed"', '"exit_type":"Normal"')
        if updated != txt:
            with open(prefs, "w", encoding="utf-8") as fh:
                fh.write(updated)
    except Exception:
        pass


class ScreenWorker(object):
    def __init__(self, cfg, base_profile_dir, x_env, chromium_bin, secrets, logger):
        self.cfg = cfg
        self.screen_id = str(cfg["screen_id"])
        self.name = cfg.get("name", "Tela {}".format(self.screen_id))
        self.badge_label = str(cfg.get("badge_label", "") or "").strip()
        self.pos_label = str(cfg.get("pos_label", "") or "").strip()
        self.notes = str(cfg.get("notes", "") or "").strip()
        self.url_labels = dict(cfg.get("url_labels", {}) or {})
        self.output = cfg.get("output", "")
        self.pos = cfg.get("pos", [0, 0])
        self.size = cfg.get("size", [1920, 1080])
        self.cdp_port = int(cfg["cdp_port"])
        self.urls = list(cfg.get("urls", []))
        self.rotate_seconds = int(cfg.get("rotate_seconds", 60))
        self.gpu_flags = bool(cfg.get("gpu_acceleration", True))
        self.profile_dir = os.path.join(base_profile_dir, "profile-tela-{}".format(self.screen_id))
        self.x_env = x_env
        self.chromium_bin = chromium_bin
        self.secrets = secrets
        self.logger = logger

        self.proc = None
        self.url_idx = 0
        self.paused = False
        self.last_rotate_ts = 0.0
        self.last_login_ts = 0.0
        self.last_geometry_ts = 0.0
        self.fail_count = 0
        self.restart_count = 0
        self.login_count = 0
        self.current_title = ""
        self.current_url = ""
        self.lock = threading.RLock()
        self._shot_bytes = None
        self._shot_ts = 0.0

    @property
    def target_url(self):
        return self.urls[self.url_idx] if self.urls else "about:blank"

    def _kill_stale_profile_procs(self):
        try:
            subprocess.run(
                ["pkill", "-f", "user-data-dir={}".format(self.profile_dir)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            time.sleep(1.0)
        except Exception:
            pass

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None
        self._kill_stale_profile_procs()

    def start(self):
        self.stop()
        os.makedirs(self.profile_dir, exist_ok=True)
        clean_crash_flags(self.profile_dir)

        cmd = [
            self.chromium_bin,
            "--start-maximized",
            "--kiosk",
            "--new-window",
            "--user-data-dir={}".format(self.profile_dir),
            "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port={}".format(self.cdp_port),
            "--remote-allow-origins=*",
            "--window-position={},{}".format(self.pos[0], self.pos[1]),
            "--window-size={},{}".format(self.size[0], self.size[1]),
            "--no-first-run",
            "--no-default-browser-check",
            "--noerrdialogs",
            "--disable-infobars",
            "--disable-extensions",
            "--disable-session-crashed-bubble",
            "--disable-component-update",
            "--disable-background-networking",
            "--disable-sync",
            "--disable-dev-shm-usage",
            "--disk-cache-dir=/tmp/noc-v2-cache-{}".format(self.screen_id),
            "--disk-cache-size=52428800",
            "--check-for-update-interval=31536000",
            "--ignore-certificate-errors",
            "--disable-features=Translate,TranslateUI,CertificateTransparencySafetyCheck",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--password-store=basic",
            "--autoplay-policy=no-user-gesture-required",
        ]
        if self.gpu_flags:
            cmd.extend([
                "--enable-gpu-rasterization",
                "--ignore-gpu-blocklist",
                "--enable-zero-copy",
            ])
        cmd.append(self.target_url)

        self.logger.info(
            "[Tela %s] Iniciando Chromium (CDP :%d, pos=%s, size=%s) -> %s",
            self.screen_id,
            self.cdp_port,
            self.pos,
            self.size,
            self._short_url(self.target_url),
        )
        devnull = open(os.devnull, "wb")
        self.proc = subprocess.Popen(
            cmd,
            stdout=devnull,
            stderr=devnull,
            env=self.x_env,
            start_new_session=True,
        )
        self.last_rotate_ts = time.time()
        self.fail_count = 0

        # Aguarda janela X11 abrir e trava no monitor exato (apenas se wmctrl existir)
        if shutil.which("wmctrl"):
            for _ in range(15):
                time.sleep(1.0)
                if self.ensure_window_geometry(force=True):
                    break

    def _short_url(self, url):
        return url.split("?", 1)[0]

    def _find_window_id_by_pid(self):
        if self.proc is None or self.proc.poll() is not None:
            return None, None
        rc, out, _ = run_cmd(["wmctrl", "-lpG"], env=self.x_env)
        if rc != 0 or not out:
            return None, None

        # Coleta PID do processo pai e filhos diretos/indiretos
        target_pids = {str(self.proc.pid)}
        try:
            rc_p, out_p, _ = run_cmd(
                ["pgrep", "-f", "user-data-dir={}".format(self.profile_dir)],
                env=self.x_env,
            )
            if rc_p == 0 and out_p:
                for line in out_p.splitlines():
                    target_pids.add(line.strip())
        except Exception:
            pass

        for line in out.splitlines():
            parts = line.split(None, 7)
            if len(parts) < 7:
                continue
            wid, _desk, pid, x, y, w, h = parts[:7]
            if pid in target_pids:
                return wid, (int(x), int(y), int(w), int(h))
        return None, None

    def ensure_window_geometry(self, force=False):
        if not shutil.which("wmctrl"):
            return True
        now = time.time()
        if not force and (now - self.last_geometry_ts) < 30.0:
            return True
        wid, geom = self._find_window_id_by_pid()
        if not wid:
            return False
        self.last_geometry_ts = now
        cur_x, cur_y, cur_w, cur_h = geom
        tx, ty = int(self.pos[0]), int(self.pos[1])
        tw, th = int(self.size[0]), int(self.size[1])

        if abs(cur_x - tx) > 20 or abs(cur_y - ty) > 20 or abs(cur_w - tw) > 40 or abs(cur_h - th) > 40:
            self.logger.info(
                "[Tela %s] Ajustando geometria wid=%s (%d,%d %dx%d -> %d,%d %dx%d)",
                self.screen_id, wid, cur_x, cur_y, cur_w, cur_h, tx, ty, tw, th,
            )
            run_cmd(
                ["wmctrl", "-i", "-r", wid, "-b", "remove,fullscreen,maximized_vert,maximized_horz"],
                env=self.x_env,
            )
            time.sleep(0.2)
            run_cmd(
                ["wmctrl", "-i", "-r", wid, "-e", "0,{},{},{},{}".format(tx, ty, tw, th)],
                env=self.x_env,
            )
            time.sleep(0.2)
            run_cmd(
                ["wmctrl", "-i", "-r", wid, "-b", "add,fullscreen"],
                env=self.x_env,
            )
        return True

    def tick(self):
        # 1. Verifica se processo morreu
        if self.proc is None or self.proc.poll() is not None:
            self.logger.warning("[Tela %s] Processo Chromium encerrado. Reiniciando...", self.screen_id)
            self.restart_count += 1
            self.start()
            return

        # 2. Garante posicionamento correto no monitor
        self.ensure_window_geometry(force=False)

        # 3. Consulta abas via CDP
        try:
            tabs = cdp_client.list_tabs(self.cdp_port, timeout=5)
        except Exception as exc:
            self.fail_count += 1
            self.logger.warning(
                "[Tela %s] CDP :%d indisponivel (%d/4): %s",
                self.screen_id, self.cdp_port, self.fail_count, exc,
            )
            if self.fail_count >= 4:
                self.logger.error("[Tela %s] CDP travado; reiniciando Chromium.", self.screen_id)
                self.restart_count += 1
                self.start()
            return

        self.fail_count = 0
        page_tabs = [t for t in tabs if t.get("type") == "page"]

        # Garante exatamente 1 aba ativa
        while len(page_tabs) > 1:
            extra = page_tabs.pop()
            try:
                cdp_client.close_tab(self.cdp_port, extra["id"])
                self.logger.info("[Tela %s] Aba excedente fechada: %s", self.screen_id, extra.get("url", ""))
            except Exception:
                break

        if not page_tabs:
            try:
                cdp_client.new_tab(self.cdp_port, self.target_url)
            except Exception:
                self.restart_count += 1
                self.start()
            return

        ws_url = page_tabs[0].get("webSocketDebuggerUrl")
        if not ws_url:
            return

        # 4. Inspeciona estado do DOM via CDP
        js_inspect = """(() => {
            const href = window.location.href || "";
            const title = document.title || "";
            const hasGrafanaLogin = !!document.querySelector("input[name='user'], input[data-testid='data-testid Username input field']");
            const isGrafanaLogin = href.includes("/login") || hasGrafanaLogin;
            const zbxWarnBtn = document.querySelector("button#login[data-login-url]");
            const isZabbixWarn = !!zbxWarnBtn;
            const isZabbixLogin = !!(
                document.querySelector("input#name, input[name='name']") &&
                document.querySelector("input#password, input[name='password']") &&
                document.querySelector("button#enter, button[name='enter']")
            );
            const bodyText = (document.body && document.body.innerText) ? document.body.innerText.slice(0, 400) : "";
            const isError = href.startsWith("chrome-error://") || bodyText.includes("ERR_CONNECTION") || bodyText.includes("ERR_NAME_NOT_RESOLVED") || bodyText.includes("ERR_INTERNET_DISCONNECTED");
            return { href, title, isGrafanaLogin, isZabbixWarn, isZabbixLogin, isError };
        })()"""

        try:
            info = cdp_client.eval_js(ws_url, js_inspect, timeout=10)
        except Exception as exc:
            self.logger.warning("[Tela %s] Falha ao inspecionar DOM: %s", self.screen_id, exc)
            return

        if not isinstance(info, dict):
            return

        self.current_url = info.get("href", "")
        self.current_title = info.get("title", "")

        # 5. Autenticacao deterministica no Grafana ou Zabbix via CDP
        if info.get("isGrafanaLogin"):
            now = time.time()
            if (now - self.last_login_ts) >= 15.0:
                self.last_login_ts = now
                self._do_grafana_login(ws_url)
            return

        if info.get("isZabbixWarn") or info.get("isZabbixLogin"):
            now = time.time()
            if (now - self.last_login_ts) >= 12.0:
                self.last_login_ts = now
                self._do_zabbix_login(ws_url, bool(info.get("isZabbixWarn")))
            return

        # 6. Recuperacao de pagina de erro ou about:blank
        if info.get("isError") or self.current_url in ("", "about:blank"):
            self.logger.warning(
                "[Tela %s] Pagina invalida/erro (%s). Recarregando alvo.",
                self.screen_id, self.current_url,
            )
            try:
                cdp_client.navigate(ws_url, self.target_url)
                self.last_rotate_ts = time.time()
            except Exception as exc:
                self.logger.warning("[Tela %s] Erro ao recarregar: %s", self.screen_id, exc)
            return

        # 7. Carrossel (se houver > 1 URL e nao pausado) ou garantia de rota estatica (1 URL)
        now = time.time()
        if len(self.urls) > 1:
            if (not self.paused) and self.rotate_seconds > 0 and (now - self.last_rotate_ts) >= self.rotate_seconds:
                self.url_idx = (self.url_idx + 1) % len(self.urls)
                next_url = self.target_url
                self.logger.info(
                    "[Tela %s] Carrossel [%d/%d] -> %s",
                    self.screen_id, self.url_idx + 1, len(self.urls), self._short_url(next_url),
                )
                try:
                    cdp_client.navigate(ws_url, next_url)
                    self.last_rotate_ts = now
                    self._shot_ts = 0.0
                except Exception as exc:
                    self.logger.warning("[Tela %s] Erro ao rotacionar aba: %s", self.screen_id, exc)
        else:
            # Tela estatica: garante que nao saiu da rota esperada (incluindo kiosk=1 no Zabbix)
            # Para URLs Grafana (/d/<uid>/<slug>), compara pelo /d/<uid> para evitar loop quando o titulo/slug e renomeado
            expected_base = self._short_url(self.target_url)
            m_uid = re.search(r"(/d/[^/?#]+)", expected_base)
            route_token = m_uid.group(1) if m_uid else expected_base
            need_kiosk = ("kiosk=1" in self.target_url) and ("kiosk=1" not in self.current_url)
            if (route_token and route_token not in self.current_url) or need_kiosk:
                self.logger.info(
                    "[Tela %s] Rota divergente ou sem kiosk (%s). Restaurando -> %s",
                    self.screen_id, self.current_url, expected_base,
                )
                try:
                    cdp_client.navigate(ws_url, self.target_url)
                    self._shot_ts = 0.0
                except Exception:
                    pass

    def _get_active_ws_url(self):
        tabs = cdp_client.list_tabs(self.cdp_port, timeout=5)
        page_tabs = [t for t in tabs if t.get("type") == "page"]
        if not page_tabs:
            return None
        return page_tabs[0].get("webSocketDebuggerUrl")

    def get_cached_screenshot(self, force=False, cache_ttl=8.0):
        now = time.time()
        if (not force) and self._shot_bytes and (now - self._shot_ts) < cache_ttl:
            return self._shot_bytes, "image/jpeg"
        with self.lock:
            try:
                ws_url = self._get_active_ws_url()
                if not ws_url:
                    return self._shot_bytes, "image/jpeg"
                img = cdp_client.capture_screenshot(ws_url, fmt="jpeg", quality=62, timeout=15)
                if img:
                    self._shot_bytes = img
                    self._shot_ts = time.time()
                return self._shot_bytes, "image/jpeg"
            except Exception as exc:
                self.logger.warning("[Tela %s] Falha captura JPEG CDP: %s", self.screen_id, exc)
                return self._shot_bytes, "image/jpeg"

    def navigate_now(self, url):
        with self.lock:
            try:
                ws_url = self._get_active_ws_url()
                if not ws_url:
                    return False, "Nenhuma aba ativa no CDP"
                cdp_client.navigate(ws_url, url, timeout=12)
                self.last_rotate_ts = time.time()
                self._shot_ts = 0.0
                return True, "Navegado com sucesso"
            except Exception as exc:
                return False, str(exc)

    def execute_action(self, action, body=None):
        body = body or {}
        if action == "pause":
            self.paused = True
            self.logger.info("[Tela %s] Carrossel PAUSADO via API", self.screen_id)
            return True, "Carrossel pausado"
        if action == "resume":
            self.paused = False
            self.last_rotate_ts = time.time()
            self.logger.info("[Tela %s] Carrossel RETOMADO via API", self.screen_id)
            return True, "Carrossel retomado"
        if action == "next":
            if not self.urls:
                return False, "Lista de URLs vazia"
            self.url_idx = (self.url_idx + 1) % len(self.urls)
            ok, msg = self.navigate_now(self.target_url)
            self.logger.info("[Tela %s] Avanco manual -> [%d/%d]", self.screen_id, self.url_idx + 1, len(self.urls))
            return ok, msg
        if action == "prev":
            if not self.urls:
                return False, "Lista de URLs vazia"
            self.url_idx = (self.url_idx - 1) % len(self.urls)
            ok, msg = self.navigate_now(self.target_url)
            self.logger.info("[Tela %s] Retorno manual -> [%d/%d]", self.screen_id, self.url_idx + 1, len(self.urls))
            return ok, msg
        if action == "goto":
            idx = int(body.get("index", 0))
            if idx < 0 or idx >= len(self.urls):
                return False, "Indice fora do intervalo"
            self.url_idx = idx
            ok, msg = self.navigate_now(self.target_url)
            self.logger.info("[Tela %s] Salto direto -> [%d/%d]", self.screen_id, self.url_idx + 1, len(self.urls))
            return ok, msg
        if action == "reload":
            ok, msg = self.navigate_now(self.target_url)
            self.logger.info("[Tela %s] Reload manual via API", self.screen_id)
            return ok, msg
        if action == "restart_browser":
            with self.lock:
                self.restart_count += 1
                self.start()
            return True, "Chromium reiniciado"
        return False, "Acao desconhecida: {}".format(action)

    def _do_grafana_login(self, ws_url):
        g_user = self.secrets.get("GRAFANA_USER", "")
        g_pass = self.secrets.get("GRAFANA_PASSWORD", "")
        if not g_user or not g_pass:
            self.logger.error("[Tela %s] GRAFANA_USER/GRAFANA_PASSWORD ausentes em secrets.env!", self.screen_id)
            return
        payload_json = json.dumps({"user": g_user, "password": g_pass})
        target_json = json.dumps(self.target_url)
        js_login = """(async () => {{
            try {{
                const r = await fetch('/login', {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({payload})
                }});
                const status = r.status;
                if (status === 200) {{
                    setTimeout(() => {{ window.location.href = {target}; }}, 400);
                }}
                return {{ ok: status === 200, status }};
            }} catch (e) {{
                return {{ ok: false, error: String(e) }};
            }}
        }})()""".format(payload=payload_json, target=target_json)
        try:
            res = cdp_client.eval_js(ws_url, js_login, timeout=15)
            self.login_count += 1
            self.last_rotate_ts = time.time()
            self.logger.info("[Tela %s] Login Grafana via CDP: %s", self.screen_id, res)
        except Exception as exc:
            self.logger.error("[Tela %s] Erro no login CDP: %s", self.screen_id, exc)

    def _do_zabbix_login(self, ws_url, is_warn_page):
        z_user = self.secrets.get("ZABBIX_USER") or self.secrets.get("GRAFANA_USER", "")
        z_pass = self.secrets.get("ZABBIX_PASSWORD") or self.secrets.get("GRAFANA_PASSWORD", "")
        if is_warn_page:
            js_click = """(() => {
                const btn = document.querySelector("button#login[data-login-url]");
                if (btn) { window.location.href = btn.dataset.loginUrl || '/index.php'; return 'redirected'; }
                window.location.href = '/index.php';
                return 'fallback_index';
            })()"""
            try:
                res = cdp_client.eval_js(ws_url, js_click, timeout=10)
                self.logger.info("[Tela %s] Zabbix tela de aviso -> redirecionando login: %s", self.screen_id, res)
            except Exception as exc:
                self.logger.error("[Tela %s] Erro redirecionamento Zabbix: %s", self.screen_id, exc)
            return

        if not z_user or not z_pass:
            self.logger.error("[Tela %s] Credenciais Zabbix ausentes em secrets.env!", self.screen_id)
            return
        js_zbx = """(() => {{
            const u = document.querySelector("input#name, input[name='name']");
            const p = document.querySelector("input#password, input[name='password']");
            const auto = document.querySelector("input#autologin, input[name='autologin']");
            const btn = document.querySelector("button#enter, button[name='enter']");
            if (!u || !p || !btn) return {{ ok: false, reason: 'missing_fields' }};
            u.value = {user};
            p.value = {pwd};
            if (auto) auto.checked = true;
            btn.click();
            return {{ ok: true }};
        }})()""".format(user=json.dumps(z_user), pwd=json.dumps(z_pass))
        try:
            res = cdp_client.eval_js(ws_url, js_zbx, timeout=12)
            self.login_count += 1
            self.last_rotate_ts = time.time()
            self.logger.info("[Tela %s] Login Zabbix via CDP: %s", self.screen_id, res)
        except Exception as exc:
            self.logger.error("[Tela %s] Erro login Zabbix CDP: %s", self.screen_id, exc)

    def status_dict(self):
        return {
            "screen_id": self.screen_id,
            "name": self.name,
            "badge_label": self.badge_label,
            "pos_label": self.pos_label,
            "notes": self.notes,
            "url_labels": dict(self.url_labels),
            "output": self.output,
            "cdp_port": self.cdp_port,
            "pid": self.proc.pid if (self.proc and self.proc.poll() is None) else None,
            "paused": self.paused,
            "url_index": self.url_idx,
            "url_total": len(self.urls),
            "target_url": self._short_url(self.target_url),
            "current_title": self.current_title,
            "rotate_seconds": self.rotate_seconds,
            "restarts": self.restart_count,
            "logins": self.login_count,
        }

    def api_dict(self):
        d = self.status_dict()
        d["urls"] = list(self.urls)
        d["current_url"] = self.current_url
        if len(self.urls) > 1 and (not self.paused) and self.rotate_seconds > 0:
            rem = max(0, int(self.rotate_seconds - (time.time() - self.last_rotate_ts)))
        else:
            rem = 0
        d["seconds_to_next"] = rem
        return d


class NocKioskManager(object):
    def __init__(self, config_path, secrets_path, log_path):
        self.config_path = config_path
        self.secrets_path = secrets_path
        self.running = True
        self.started_at = time.time()
        self.last_recycle_date = None

        self.logger = self._setup_logger(log_path)
        self.secrets = load_env_file(secrets_path)
        with open(config_path, "r", encoding="utf-8") as fh:
            raw_cfg = json.load(fh)
        self.cfg = expand_vars(raw_cfg, self.secrets)

        self.x_env = os.environ.copy()
        self.x_env["DISPLAY"] = self.cfg.get("display", ":0")
        self.x_env["XAUTHORITY"] = detect_xauthority()
        self.chromium_bin = find_chromium_binary()
        self.profile_base = os.path.expanduser(
            self.cfg.get("profile_base_dir", "~/.local/share/noc-v2")
        )
        self.health_interval = int(self.cfg.get("health_interval_seconds", 10))
        self.daily_recycle_hour = self.cfg.get("daily_recycle_hour", 4)
        self.status_file = self.cfg.get("status_file", "/tmp/noc-v2-status.json")
        self.api_port = int(self.cfg.get("api_port", 8765))
        self.api_server = None
        self.cfg_lock = threading.Lock()

        self.workers = [
            ScreenWorker(s, self.profile_base, self.x_env, self.chromium_bin, self.secrets, self.logger)
            for s in self.cfg.get("screens", [])
        ]

    def get_api_pin(self):
        return self.secrets.get("NOC_API_PIN", "")

    def get_worker(self, screen_id):
        sid = str(screen_id).strip()
        for w in self.workers:
            if w.screen_id == sid or w.screen_id.lstrip("0") == sid.lstrip("0"):
                return w
        return None

    def update_screen_config(
        self,
        screen_id,
        new_urls,
        rotate_seconds=None,
        new_name=None,
        badge_label=None,
        pos_label=None,
        notes=None,
        url_labels=None,
    ):
        worker = self.get_worker(screen_id)
        if not worker:
            return False, "Tela nao encontrada"
        if not isinstance(new_urls, list) or not new_urls:
            return False, "Lista de URLs deve conter ao menos 1 link valido"

        cleaned_raw = []
        cleaned_expanded = []
        for u in new_urls:
            s = str(u).strip()
            if not s:
                continue
            exp = expand_vars(s, self.secrets)
            if not (exp.startswith("http://") or exp.startswith("https://")):
                return False, "URL invalida (deve iniciar com http:// ou https://): {}".format(s)
            cleaned_raw.append(s)
            cleaned_expanded.append(exp)

        if not cleaned_expanded:
            return False, "Nenhuma URL valida informada"

        rot = worker.rotate_seconds
        if rotate_seconds is not None:
            try:
                rot = int(rotate_seconds)
            except (ValueError, TypeError):
                return False, "rotate_seconds deve ser numero inteiro"
            if rot != 0 and rot < 10:
                return False, "rotate_seconds deve ser 0 (fixa) ou >= 10s"

        cleaned_labels = None
        if isinstance(url_labels, dict):
            cleaned_labels = {}
            for k, v in url_labels.items():
                ks = str(k).strip()
                vs = str(v or "").strip()
                if ks and vs:
                    cleaned_labels[ks] = vs

        with self.cfg_lock:
            # Persiste atomicamente em host_config.json preservando backup
            try:
                with open(self.config_path, "r", encoding="utf-8") as fh:
                    disk_cfg = json.load(fh)
                shutil.copy2(self.config_path, self.config_path + ".bak")
                for sc in disk_cfg.get("screens", []):
                    if str(sc.get("screen_id")) == worker.screen_id:
                        sc["urls"] = cleaned_raw
                        sc["rotate_seconds"] = rot
                        if new_name is not None and str(new_name).strip():
                            sc["name"] = str(new_name).strip()
                        if badge_label is not None:
                            sc["badge_label"] = str(badge_label).strip()
                        if pos_label is not None:
                            sc["pos_label"] = str(pos_label).strip()
                        if notes is not None:
                            sc["notes"] = str(notes).strip()
                        if cleaned_labels is not None:
                            sc["url_labels"] = cleaned_labels
                        break
                tmp_path = self.config_path + ".tmp"
                with open(tmp_path, "w", encoding="utf-8") as fh:
                    json.dump(disk_cfg, fh, indent=2, ensure_ascii=False)
                    fh.write("\n")
                os.replace(tmp_path, self.config_path)
            except Exception as exc:
                self.logger.error("[Tela %s] Erro ao salvar host_config.json: %s", worker.screen_id, exc)
                return False, "Falha ao salvar configuracao em disco: {}".format(exc)

            # Hot-reload imediato na TV fisica apenas se as URLs mudaram (zero piscada ao renomear)
            with worker.lock:
                urls_changed = (worker.urls != cleaned_expanded)
                worker.urls = cleaned_expanded
                worker.rotate_seconds = rot
                if new_name is not None and str(new_name).strip():
                    worker.name = str(new_name).strip()
                if badge_label is not None:
                    worker.badge_label = str(badge_label).strip()
                if pos_label is not None:
                    worker.pos_label = str(pos_label).strip()
                if notes is not None:
                    worker.notes = str(notes).strip()
                if cleaned_labels is not None:
                    worker.url_labels = cleaned_labels
                if urls_changed:
                    worker.url_idx = 0
                    worker.paused = False

            if urls_changed:
                ok, nav_msg = worker.navigate_now(worker.target_url)
                self.write_status()
                self.logger.info(
                    "[Tela %s] Config atualizada via API (%d URLs, %ds) -> hot-reload: %s (%s)",
                    worker.screen_id, len(cleaned_expanded), rot, ok, nav_msg,
                )
                return True, "Salvo e aplicado na TV ({} links, {}s)".format(len(cleaned_expanded), rot)

            self.write_status()
            self.logger.info(
                "[Tela %s] Metadados/tempo atualizados via API (nome=%r, %ds) sem recarregar TV",
                worker.screen_id, worker.name, rot,
            )
            return True, "Alteracoes salvas (nome/tempo/rotulos atualizados sem piscar a TV)"

    def _setup_logger(self, log_path):
        os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
        logger = logging.getLogger("noc_kiosk_v2")
        logger.setLevel(logging.INFO)
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        fh = RotatingFileHandler(log_path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        logger.addHandler(fh)
        logger.addHandler(sh)
        return logger

    def configure_display(self):
        # Desativa screensaver e economia de energia
        for args in (["xset", "s", "off"], ["xset", "-dpms"], ["xset", "s", "noblank"]):
            run_cmd(args, env=self.x_env)

        # Aplica layout xrandr declarativo (ex.: 1920x1080 nativo em ambos HDMIs)
        layout = self.cfg.get("xrandr_layout", [])
        if layout:
            cmd = ["xrandr"]
            max_x, max_y = 0, 0
            for item in layout:
                out_name = item["output"]
                mode = item["mode"]
                px, py = item["pos"]
                cmd.extend(["--output", out_name, "--mode", mode, "--pos", "{}x{}".format(px, py)])
                if item.get("primary"):
                    cmd.append("--primary")
                w, h = [int(v) for v in mode.split("x")]
                max_x = max(max_x, px + w)
                max_y = max(max_y, py + h)
            rc, _, err = run_cmd(cmd, env=self.x_env)
            if rc == 0:
                self.logger.info("xrandr aplicado com sucesso: %s", " ".join(cmd))
                time.sleep(1.5)
            else:
                self.logger.warning("Falha ao aplicar xrandr (%s): %s", " ".join(cmd), err)

            # Esconde cursor no canto inferior direito
            if shutil.which("xdotool") and max_x > 0 and max_y > 0:
                run_cmd(["xdotool", "mousemove", str(max_x - 1), str(max_y - 1)], env=self.x_env)

    def ensure_xrandr_layout(self):
        layout = self.cfg.get("xrandr_layout", [])
        if not layout:
            return
        rc, out, _ = run_cmd(["xrandr", "--listmonitors"], env=self.x_env)
        if rc != 0:
            return
        # Verifica se cada output esperado esta com a resolucao e posicao configuradas
        needs_fix = False
        for item in layout:
            out_name = item["output"]
            w, h = item["mode"].split("x")
            px, py = item["pos"]
            pattern = r"{out}\b.*{w}/\d+x{h}/\d+\+{px}\+{py}".format(
                out=re.escape(out_name), w=w, h=h, px=px, py=py
            )
            if not re.search(pattern, out):
                needs_fix = True
                break
        if needs_fix:
            self.logger.warning("Divergencia de xrandr detectada (ex.: xfsettingsd/hotplug); reaplicando layout...")
            self.configure_display()
            for w in self.workers:
                w.ensure_window_geometry(force=True)

    def write_status(self):
        payload = {
            "hostname": socket.gethostname(),
            "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "uptime_seconds": int(time.time() - self.started_at),
            "display": self.x_env.get("DISPLAY"),
            "screens": [w.status_dict() for w in self.workers],
        }
        tmp = self.status_file + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, ensure_ascii=False)
            os.replace(tmp, self.status_file)
        except Exception:
            pass

    def maybe_daily_recycle(self):
        if self.daily_recycle_hour is None:
            return
        now_dt = datetime.datetime.now()
        today = now_dt.strftime("%Y-%m-%d")
        uptime_s = time.time() - self.started_at
        if now_dt.hour == int(self.daily_recycle_hour) and self.last_recycle_date != today and uptime_s > 3600:
            self.last_recycle_date = today
            self.logger.info("Reciclagem preventiva diaria (%02d:00) iniciada.", int(self.daily_recycle_hour))
            self.configure_display()
            for w in self.workers:
                w.restart_count += 1
                w.start()

    def handle_signal(self, signum, _frame):
        self.logger.info("Sinal %s recebido; encerrando controlador V2...", signum)
        self.running = False

    def run(self):
        signal.signal(signal.SIGTERM, self.handle_signal)
        signal.signal(signal.SIGINT, self.handle_signal)

        self.logger.info(
            "=== Painel_VEGA-NOC_V2 iniciado em %s (XAUTHORITY=%s, Chromium=%s) ===",
            socket.gethostname(), self.x_env["XAUTHORITY"], self.chromium_bin,
        )
        self.configure_display()

        for w in self.workers:
            w.start()

        # Inicia micro-API HTTP de controle em tempo real (porta 8765)
        try:
            self.api_server = control_api.start_control_server(self, host="0.0.0.0", port=self.api_port)
            self.logger.info("Micro-API HTTP de controle ativa em http://0.0.0.0:%d/api/status", self.api_port)
        except Exception as exc:
            self.logger.error("Falha ao iniciar Micro-API HTTP na porta %d: %s", self.api_port, exc)

        last_xset_ts = time.time()
        try:
            while self.running:
                for w in self.workers:
                    if not self.running:
                        break
                    with w.lock:
                        w.tick()

                self.maybe_daily_recycle()
                self.write_status()

                # Reforca anti-screensaver, resolucao xrandr e ocultacao de cursor periodicamente
                if (time.time() - last_xset_ts) >= 120:
                    last_xset_ts = time.time()
                    self.ensure_xrandr_layout()
                    for args in (["xset", "s", "off"], ["xset", "-dpms"], ["xset", "s", "noblank"]):
                        run_cmd(args, env=self.x_env)

                for _ in range(self.health_interval):
                    if not self.running:
                        break
                    time.sleep(1.0)
        finally:
            if self.api_server is not None:
                try:
                    self.api_server.shutdown()
                    self.api_server.server_close()
                except Exception:
                    pass
            self.logger.info("Encerrando instancias Chromium gerenciadas...")
            for w in self.workers:
                w.stop()
            self.logger.info("Painel_VEGA-NOC_V2 finalizado.")


def main():
    parser = argparse.ArgumentParser(description="Painel_VEGA-NOC_V2 Controller")
    parser.add_argument("--config", required=True, help="Caminho do host_config.json")
    parser.add_argument("--secrets", required=True, help="Caminho do secrets.env (chmod 600)")
    parser.add_argument(
        "--log",
        default=os.path.expanduser("~/.local/share/noc-v2/noc-kiosk-v2.log"),
        help="Arquivo de log rotativo",
    )
    args = parser.parse_args()
    mgr = NocKioskManager(args.config, args.secrets, args.log)
    mgr.run()


if __name__ == "__main__":
    main()
