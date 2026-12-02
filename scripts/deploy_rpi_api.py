#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Painel_VEGA-NOC_V2 — Deploy da Micro-API Companion (:8765) nos 2 Raspberry Pis (Telas 03 e 08).
Nao altera os scripts originais de exibicao (logon.sh / kiosk_controller.py),
apenas instala o servico systemd noc-rpi-api.service para preview e controle via Grafana.
"""

import pathlib
import sys
import time

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from deploy_v2 import load_env, resolve_env_path, run_ssh, sftp_put_lf
import paramiko


RPI_TARGETS = [
    ("VOC-SOR-TELA03", "RPI_TELA03_HOST", "03", "Tela 3 — Grupo Vega Alertas (Fixa)", "tela03_logon"),
    ("VOC-SOR-TELA08", "RPI_TELA08_HOST", "08", "Tela 8 — NextStream LatAm NOC (Fixa)", "tela08_cdp"),
]

SERVICE_TPL = """[Unit]
Description=Painel VEGA-NOC V2 — Companion Control API (RPi Tela __SID__)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=pi
Group=pi
Environment=HOME=/home/pi
Environment=DISPLAY=:0
Environment=XAUTHORITY=/home/pi/.Xauthority
ExecStart=/usr/bin/python3 /home/pi/noc-v2/rpi_api.py --screen-id __SID__ --name "__NAME__" --mode __MODE__ --secrets /home/pi/noc-v2/secrets.env --port 8765
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
"""


def main():
    env = load_env(resolve_env_path(None))
    user = env["RPI_SSH_USER"]
    pw = env["RPI_SSH_PASSWORD"]
    port = int(env.get("SSH_PORT", "22"))
    pin = env.get("NOC_API_PIN", "")

    for host_name, env_key, sid, title, mode in RPI_TARGETS:
        ip = env[env_key]
        print("=" * 68)
        print("[DEPLOY RPI API] {} (Tela {})".format(host_name, sid))
        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        c.connect(ip, port=port, username=user, password=pw, timeout=10, look_for_keys=False, allow_agent=False)
        try:
            run_ssh(c, "mkdir -p /home/pi/noc-v2")
            sftp = c.open_sftp()
            try:
                sftp_put_lf(
                    sftp,
                    (REPO_ROOT / "agent" / "cdp_client.py").read_text(encoding="utf-8"),
                    "/home/pi/noc-v2/cdp_client.py",
                    0o755,
                )
                sftp_put_lf(
                    sftp,
                    (REPO_ROOT / "agent" / "rpi_api.py").read_text(encoding="utf-8"),
                    "/home/pi/noc-v2/rpi_api.py",
                    0o755,
                )
                sftp_put_lf(
                    sftp,
                    "# Gerado por deploy_rpi_api.py\nNOC_API_PIN={}\n".format(pin),
                    "/home/pi/noc-v2/secrets.env",
                    0o600,
                )
                unit = (
                    SERVICE_TPL.replace("__SID__", sid)
                    .replace("__NAME__", title)
                    .replace("__MODE__", mode)
                )
                sftp_put_lf(sftp, unit, "/tmp/noc-rpi-api.service", 0o644)
            finally:
                sftp.close()

            rc, out, err = run_ssh(
                c,
                "sudo mv /tmp/noc-rpi-api.service /etc/systemd/system/noc-rpi-api.service && "
                "sudo chmod 644 /etc/systemd/system/noc-rpi-api.service && "
                "sudo systemctl daemon-reload && "
                "sudo systemctl enable noc-rpi-api.service && "
                "sudo systemctl restart noc-rpi-api.service && "
                "sleep 2 && systemctl is-active noc-rpi-api.service && "
                "curl -s http://127.0.0.1:8765/api/status",
                timeout=25,
            )
            print("  rc={} -> {}".format(rc, out[:400]))
            if err:
                print("  STDERR:", err)
        finally:
            c.close()


if __name__ == "__main__":
    main()
