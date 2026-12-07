#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Painel_VEGA-NOC_V2 — Ferramenta Centralizada de Deploy, Validacao e Rollback via SSH.

Exemplos de uso:
  python scripts/deploy_v2.py --host VOC-SOR-TELA01-06
  python scripts/deploy_v2.py --host VOC-SOR-TELA01-06 --screenshot captures/
  python scripts/deploy_v2.py --host VOC-SOR-TELA01-06 --rollback
"""

import argparse
import base64
import json
import pathlib
import py_compile
import sys
import time
import paramiko


REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_env(path):
    env = {}
    p = pathlib.Path(path)
    if not p.is_file():
        raise FileNotFoundError("Arquivo .env nao encontrado em: {}".format(p))
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if " #" in v:
            v = v.split(" #", 1)[0]
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def resolve_env_path(cli_env):
    if cli_env:
        return pathlib.Path(cli_env)
    for candidate in (REPO_ROOT / ".env", REPO_ROOT.parent / ".env"):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Nenhum .env encontrado na raiz do repositorio ou pasta pai.")


def validate_local_files(config_path):
    # Valida sintaxe Python em memoria (evita conflito de __pycache__ em deploys paralelos)
    for py_file in (
        REPO_ROOT / "agent" / "cdp_client.py",
        REPO_ROOT / "agent" / "control_api.py",
        REPO_ROOT / "agent" / "noc_kiosk_v2.py",
    ):
        compile(py_file.read_text(encoding="utf-8"), str(py_file), "exec")
    with open(str(config_path), "r", encoding="utf-8") as fh:
        return json.load(fh)


def sftp_put_lf(sftp, content_str, remote_path, mode=0o644):
    normalized = content_str.replace("\r\n", "\n").encode("utf-8")
    with sftp.open(remote_path, "wb") as f:
        f.write(normalized)
    sftp.chmod(remote_path, mode)


def run_ssh(client, cmd, timeout=30):
    _, out, err = client.exec_command(cmd, timeout=timeout)
    rc = out.channel.recv_exit_status()
    return (
        rc,
        out.read().decode("utf-8", errors="replace").strip(),
        err.read().decode("utf-8", errors="replace").strip(),
    )


def connect_host(host_cfg, env):
    ip = env[host_cfg["host_env"]]
    user = env[host_cfg["ssh_user_env"]]
    pw = env[host_cfg["ssh_pass_env"]]
    port = int(env.get("SSH_PORT", "22"))
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        hostname=ip,
        port=port,
        username=user,
        password=pw,
        timeout=10,
        look_for_keys=False,
        allow_agent=False,
    )
    return client, ip, user


def deploy_host(hostname, wall_cfg, env, screenshot_dir=None, code_only=False):
    host_cfg = wall_cfg["hosts"][hostname]
    run_user = host_cfg.get("run_user", "vegaadm")
    run_home = "/home/{}".format(run_user)
    app_dir = "{}/noc-v2".format(run_home)

    print("=" * 72)
    print("[DEPLOY V2{}] Host: {} (usuario servico: {})".format(" CODE-ONLY" if code_only else "", hostname, run_user))
    client, ip, ssh_user = connect_host(host_cfg, env)
    sudo_prefix = "" if ssh_user == "root" else "sudo "

    try:
        # 1. Garante backup V1 antes de qualquer mudanca
        rc, out, err = run_ssh(
            client,
            "test -x {home}/backup_v1_rollback/rollback_v1.sh && echo BACKUP_OK || echo NO_BACKUP".format(
                home=run_home
            ),
        )
        if "BACKUP_OK" not in out:
            print("  [!] Backup V1 nao encontrado; criando backup automatico + rollback_v1.sh...")
            bk_cmd = """
set -e
BDIR="{home}/backup_v1_rollback"
{sudo}mkdir -p "$BDIR/autostart" "$BDIR/scripts"
cp -a {home}/grafana.py "$BDIR/scripts/" 2>/dev/null || true
cp -a {home}/posiciona_janelas* "$BDIR/scripts/" 2>/dev/null || true
cp -a {home}/logon.sh {home}/optimize_kiosk.sh {home}/rollback_kiosk.sh "$BDIR/scripts/" 2>/dev/null || true
cp -a {home}/.config/autostart/* "$BDIR/autostart/" 2>/dev/null || true
if [ -f /etc/xdg/lxsession/LXDE-pi/autostart ]; then
  {sudo}cp -a /etc/xdg/lxsession/LXDE-pi/autostart "$BDIR/autostart/lxde_autostart"
fi
cat << 'RBEOT' | {sudo}tee "$BDIR/rollback_v1.sh" >/dev/null
#!/bin/bash
set -e
sudo systemctl stop noc-kiosk-v2.service 2>/dev/null || true
sudo systemctl disable noc-kiosk-v2.service 2>/dev/null || true
pkill -u {u} -f "noc_kiosk_v2.py" 2>/dev/null || true
pkill -u {u} -f "chromium" 2>/dev/null || true
if [ -f "{home}/.config/autostart/Sobe telas.desktop" ]; then
  sudo sed -i 's/^Hidden=true/Hidden=false/' "{home}/.config/autostart/Sobe telas.desktop"
fi
if [ -f "{home}/backup_v1_rollback/autostart/lxde_autostart" ]; then
  sudo cp -a "{home}/backup_v1_rollback/autostart/lxde_autostart" /etc/xdg/lxsession/LXDE-pi/autostart
fi
echo "ROLLBACK_V1_CONCLUIDO — reinicie o equipamento para subir a V1."
RBEOT
{sudo}chmod +x "$BDIR/rollback_v1.sh"
{sudo}chown -R {u}:{u} "$BDIR"
""".format(sudo=sudo_prefix, home=run_home, u=run_user)
            run_ssh(client, bk_cmd)

        # 2. Prepara diretorios
        run_ssh(
            client,
            "{sudo}mkdir -p {app} {home}/.local/share/noc-v2 && {sudo}chown -R {u}:{u} {app} {home}/.local/share/noc-v2".format(
                sudo=sudo_prefix, app=app_dir, home=run_home, u=run_user
            ),
        )

        # 3. Monta host_config.json individual (sem segredos)
        merged = dict(wall_cfg.get("defaults", {}))
        merged["hostname"] = hostname
        if "xrandr_layout" in host_cfg:
            merged["xrandr_layout"] = host_cfg["xrandr_layout"]
        merged["screens"] = host_cfg["screens"]

        # 4. Monta secrets.env local do host (somente variaveis de dashboard + PIN da API)
        secret_keys = [
            "GRAFANA_BASE_URL",
            "GRAFANA_LEGACY_URL",
            "ZABBIX_BASE_URL",
            "GRAFANA_USER",
            "GRAFANA_PASSWORD",
            "NOC_API_PIN",
        ]
        secrets_lines = ["# Gerado por deploy_v2.py — permissao 600"]
        for k in secret_keys:
            if k in env:
                secrets_lines.append("{}={}".format(k, env[k]))
        secrets_text = "\n".join(secrets_lines) + "\n"

        # 5. Envia arquivos com normalizacao LF via SFTP
        sftp = client.open_sftp()
        try:
            sftp_put_lf(
                sftp,
                (REPO_ROOT / "agent" / "cdp_client.py").read_text(encoding="utf-8"),
                "{}/cdp_client.py".format(app_dir),
                0o755,
            )
            sftp_put_lf(
                sftp,
                (REPO_ROOT / "agent" / "control_api.py").read_text(encoding="utf-8"),
                "{}/control_api.py".format(app_dir),
                0o755,
            )
            sftp_put_lf(
                sftp,
                (REPO_ROOT / "agent" / "noc_kiosk_v2.py").read_text(encoding="utf-8"),
                "{}/noc_kiosk_v2.py".format(app_dir),
                0o755,
            )
            sftp_put_lf(
                sftp,
                (REPO_ROOT / "agent" / "start_noc_v2.sh").read_text(encoding="utf-8"),
                "{}/start_noc_v2.sh".format(app_dir),
                0o755,
            )
            if not code_only:
                sftp_put_lf(
                    sftp,
                    json.dumps(merged, indent=2, ensure_ascii=False) + "\n",
                    "{}/host_config.json".format(app_dir),
                    0o644,
                )
            else:
                print("  [CODE-ONLY] Preservando host_config.json existente no host.")
            sftp_put_lf(
                sftp,
                secrets_text,
                "{}/secrets.env".format(app_dir),
                0o600,
            )

            unit_tpl = (REPO_ROOT / "systemd" / "noc-kiosk-v2.service").read_text(encoding="utf-8")
            unit_rendered = unit_tpl.replace("__RUN_USER__", run_user).replace("__RUN_HOME__", run_home)
            sftp_put_lf(sftp, unit_rendered, "/tmp/noc-kiosk-v2.service", 0o644)
        finally:
            sftp.close()

        # 6. Ajusta permissoes, desativa autostart V1 (backup preservado), encerra V1 e sobe V2
        activate_cmd = """#!/bin/bash
set -e
{sudo}chown -R {u}:{u} {app}
{sudo}chmod 600 {app}/secrets.env
{sudo}mv /tmp/noc-kiosk-v2.service /etc/systemd/system/noc-kiosk-v2.service
{sudo}chmod 644 /etc/systemd/system/noc-kiosk-v2.service

# Garante cookie X11 sincronizado com o hostname atual (evita falha apos hostnamectl sem reboot)
XAUTH_LIVE=$(ls /run/lightdm/{u}/* {home}/.Xauthority 2>/dev/null | head -n 1 || true)
if [ -n "$XAUTH_LIVE" ]; then
  CURHOST=$(hostname)
  COOKIE=$(xauth -f "$XAUTH_LIVE" list 2>/dev/null | grep -E '/unix:0[[:space:]]' | head -n 1 | awk '{{print $3}}' || true)
  if [ -n "$COOKIE" ]; then
    {sudo}su - {u} -c "xauth -f $XAUTH_LIVE add ${{CURHOST}}/unix:0 MIT-MAGIC-COOKIE-1 $COOKIE" 2>/dev/null || true
  fi
fi

# Desabilita autostart V1 no XFCE e LXDE-pi (arquivo original intacto em backup_v1_rollback)
if [ -f "{home}/.config/autostart/Sobe telas.desktop" ]; then
  {sudo}sed -i 's/^Hidden=false/Hidden=true/' "{home}/.config/autostart/Sobe telas.desktop"
fi
if [ -f /etc/xdg/lxsession/LXDE-pi/autostart ]; then
  {sudo}sed -i 's|^@bash /home/pi/logon.sh|#@bash /home/pi/logon.sh # disabled-by-v2|' /etc/xdg/lxsession/LXDE-pi/autostart
fi

# Para servico V2 anterior (se existir) e processos legados V1 (rodando via script em /tmp evita self-kill)
{sudo}systemctl stop noc-kiosk-v2.service 2>/dev/null || true
pkill -u {u} -f "grafana.py" 2>/dev/null || true
pkill -u {u} -f "/home/pi/logon.sh" 2>/dev/null || true
pkill -u {u} -f "microsoft-edge" 2>/dev/null || true
pkill -u {u} -f "msedge" 2>/dev/null || true
pkill -u {u} -f "chromium-browser" 2>/dev/null || true
pkill -u {u} -f "crashpad_handler" 2>/dev/null || true
sleep 2

# Libera porta 8765/tcp da Micro-API no firewalld (mesmo padrao do VNC 5900/tcp)
if command -v firewall-cmd >/dev/null 2>&1 && systemctl is-active firewalld >/dev/null 2>&1; then
  {sudo}firewall-cmd --permanent --add-port=8765/tcp >/dev/null 2>&1 || true
  {sudo}firewall-cmd --reload >/dev/null 2>&1 || true
fi

{sudo}systemctl daemon-reload
{sudo}systemctl enable noc-kiosk-v2.service
{sudo}systemctl restart noc-kiosk-v2.service
echo "SERVICE_STARTED"
""".format(sudo=sudo_prefix, u=run_user, app=app_dir, home=run_home)

        sftp2 = client.open_sftp()
        try:
            sftp_put_lf(sftp2, activate_cmd, "/tmp/noc_v2_activate.sh", 0o755)
        finally:
            sftp2.close()

        rc, out, err = run_ssh(client, "bash /tmp/noc_v2_activate.sh && rm -f /tmp/noc_v2_activate.sh", timeout=30)
        print("  Ativacao systemd (rc={}): {}".format(rc, out))
        if rc != 0:
            print("  STDERR:", err)
            return False

        # 7. Aguarda subida dos navegadores, login CDP e renderizacao dos dashboards
        print("  Aguardando 25s para subida dos 2 Chromium + login automatico via CDP...")
        time.sleep(25)

        verify_cmd = """
echo "=== SYSTEMD ==="
systemctl is-active noc-kiosk-v2.service || true
echo "=== XRANDR ==="
XAUTH=$(ls /run/lightdm/{u}/* {home}/.Xauthority 2>/dev/null | head -n 1)
DISPLAY=:0 XAUTHORITY="$XAUTH" xrandr --listmonitors 2>/dev/null || true
echo "=== WMCTRL ==="
DISPLAY=:0 XAUTHORITY="$XAUTH" wmctrl -lpG 2>/dev/null || true
echo "=== RESOURCES ==="
free -m | awk '/Mem:/ {{printf "RAM: %d/%dMB (avail %dMB)\\n", $3, $2, $7}}'
cat /proc/loadavg
echo "PROCS: chromium=$(pgrep -cf chromium || true) msedge=$(pgrep -cf msedge || true)"
echo "=== STATUS JSON ==="
cat /tmp/noc-v2-status.json 2>/dev/null || echo "(ainda gerando)"
echo "=== LAST LOGS ==="
tail -n 20 {home}/.local/share/noc-v2/noc-kiosk-v2.log 2>/dev/null || true
""".format(u=run_user, home=run_home)

        rc_v, out_v, _ = run_ssh(client, verify_cmd, timeout=20)
        print(out_v)

        # 8. Opcional: captura screenshot de cada tela diretamente via CDP (Page.captureScreenshot)
        if screenshot_dir:
            sdir = pathlib.Path(screenshot_dir)
            sdir.mkdir(parents=True, exist_ok=True)
            for s in host_cfg["screens"]:
                sid = str(s["screen_id"])
                port = int(s["cdp_port"])
                cap_py = (
                    "import sys, base64; sys.path.insert(0, '{app}'); import cdp_client; "
                    "tabs = [t for t in cdp_client.list_tabs({port}) if t.get('type')=='page']; "
                    "img = cdp_client.capture_screenshot(tabs[0]['webSocketDebuggerUrl']) if tabs else None; "
                    "print(base64.b64encode(img).decode('ascii') if img else '')"
                ).format(app=app_dir, port=port)
                rc_s, b64_out, err_s = run_ssh(client, 'python3 -c "{}"'.format(cap_py), timeout=30)
                if rc_s == 0 and b64_out:
                    out_file = sdir / "{}_tela{}.png".format(hostname, sid)
                    out_file.write_bytes(base64.b64decode(b64_out))
                    print("  [SCREENSHOT CDP] Salvo: {} ({} bytes)".format(out_file, out_file.stat().st_size))
                else:
                    print("  [SCREENSHOT CDP] Falha na Tela {}: {}".format(sid, err_s))
        return True
    finally:
        client.close()


def rollback_host(hostname, wall_cfg, env):
    host_cfg = wall_cfg["hosts"][hostname]
    run_user = host_cfg.get("run_user", "vegaadm")
    run_home = "/home/{}".format(run_user)
    client, ip, ssh_user = connect_host(host_cfg, env)
    sudo_prefix = "" if ssh_user == "root" else "sudo "
    try:
        rc, out, err = run_ssh(
            client,
            "{sudo}{home}/backup_v1_rollback/rollback_v1.sh".format(sudo=sudo_prefix, home=run_home),
            timeout=30,
        )
        print("[ROLLBACK {}] rc={}\n{}".format(hostname, rc, out))
        if err:
            print("STDERR:", err)
        return rc == 0
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description="Deploy centralizado Painel_VEGA-NOC_V2")
    parser.add_argument("--config", default=str(REPO_ROOT / "config" / "noc_wall.json"))
    parser.add_argument("--env", default=None, help="Caminho para .env local")
    parser.add_argument("--host", help="Nome do host alvo (ex.: VOC-SOR-TELA01-06)")
    parser.add_argument("--all", action="store_true", help="Aplica em todos os hosts com enabled=true")
    parser.add_argument("--rollback", action="store_true", help="Executa rollback para V1 no host")
    parser.add_argument("--code-only", action="store_true", help="Atualiza apenas os scripts do agente preservando host_config.json")
    parser.add_argument("--screenshot", default=None, help="Diretorio para salvar screenshots CDP pos-deploy")
    args = parser.parse_args()

    env_path = resolve_env_path(args.env)
    env = load_env(env_path)
    wall_cfg = validate_local_files(args.config)

    if args.host:
        if args.host not in wall_cfg["hosts"]:
            print("Host '{}' nao encontrado em {}".format(args.host, args.config))
            sys.exit(1)
        targets = [args.host]
    elif args.all:
        targets = [h for h, cfg in wall_cfg["hosts"].items() if cfg.get("enabled")]
    else:
        parser.print_help()
        sys.exit(1)

    ok = True
    for h in targets:
        if args.rollback:
            ok = rollback_host(h, wall_cfg, env) and ok
        else:
            ok = deploy_host(h, wall_cfg, env, screenshot_dir=args.screenshot, code_only=args.code_only) and ok

    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
