#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Painel_VEGA-NOC_V2 — Auditoria de saude (somente leitura) dos hosts do Video Wall.
"""

import argparse
import json
import pathlib
import sys
import paramiko

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from deploy_v2 import connect_host, load_env, resolve_env_path, run_ssh


def check_host(hostname, host_cfg, env):
    print("=" * 72)
    print("[HEALTH] {}".format(hostname))
    client, _ip, _user = connect_host(host_cfg, env)
    try:
        cmd = r"""
echo "SVC_V2: $(systemctl is-active noc-kiosk-v2.service 2>/dev/null || echo inactive)"
echo "UPTIME: $(uptime -p 2>/dev/null || uptime)"
free -m | awk '/Mem:/ {printf "RAM: %d/%dMB (avail %dMB)\n", $3, $2, $7}'
echo "LOAD: $(cat /proc/loadavg)"
echo "PROCS: chromium=$(pgrep -cf chrom || true) msedge=$(pgrep -cf msedge || true)"
if [ -f /tmp/noc-v2-status.json ]; then
  echo "STATUS_JSON:"
  cat /tmp/noc-v2-status.json
fi
"""
        _, out, _ = run_ssh(client, cmd, timeout=15)
        print(out)
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description="Health check Painel_VEGA-NOC_V2")
    parser.add_argument("--config", default=str(REPO_ROOT / "config" / "noc_wall.json"))
    parser.add_argument("--env", default=None)
    parser.add_argument("--host", help="Host especifico (ou todos habilitados se omitido)")
    args = parser.parse_args()

    env = load_env(resolve_env_path(args.env))
    wall_cfg = json.loads(pathlib.Path(args.config).read_text(encoding="utf-8"))
    targets = [args.host] if args.host else [h for h, c in wall_cfg["hosts"].items() if c.get("enabled")]
    for h in targets:
        check_host(h, wall_cfg["hosts"][h], env)


if __name__ == "__main__":
    main()
