#!/bin/bash
# Painel_VEGA-NOC_V2 — Launcher de sessao X11 para systemd
set -euo pipefail

APP_DIR="${NOC_V2_DIR:-$HOME/noc-v2}"
CFG_FILE="${NOC_V2_CONFIG:-$APP_DIR/host_config.json}"
SEC_FILE="${NOC_V2_SECRETS:-$APP_DIR/secrets.env}"
LOG_FILE="${NOC_V2_LOG:-$HOME/.local/share/noc-v2/noc-kiosk-v2.log}"

export DISPLAY="${DISPLAY:-:0}"

# 1. Aguarda sessao X11 / LightDM ou LXDE subir apos reboot (ate 90s)
XAUTH_FOUND=""
for _ in $(seq 1 45); do
    for candidate in \
        "/run/lightdm/${USER}/xauthority" \
        "$HOME/.Xauthority" \
        /run/lightdm/*/xauthority; do
        if [ -r "$candidate" ]; then
            if DISPLAY="$DISPLAY" XAUTHORITY="$candidate" xrandr --listmonitors >/dev/null 2>&1; then
                XAUTH_FOUND="$candidate"
                break 2
            fi
        fi
    done
    sleep 2
done

if [ -n "$XAUTH_FOUND" ]; then
    export XAUTHORITY="$XAUTH_FOUND"
fi

# 2. Aguarda rota de rede (importante em Raspberry Pi via Wi-Fi wlan0 apos reboot, ate 30s)
for _ in $(seq 1 15); do
    if ip route show default 2>/dev/null | grep -q default; then
        break
    fi
    sleep 2
done

# 3. Aguarda o Window Manager (xfwm4/openbox) e xfsettingsd terminarem de subir no boot
if command -v wmctrl >/dev/null 2>&1; then
    for _ in $(seq 1 30); do
        if wmctrl -m >/dev/null 2>&1; then
            sleep 3
            break
        fi
        sleep 1
    done
fi

exec /usr/bin/python3 "$APP_DIR/noc_kiosk_v2.py" \
    --config "$CFG_FILE" \
    --secrets "$SEC_FILE" \
    --log "$LOG_FILE"
