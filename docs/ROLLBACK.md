# Procedimento de Rollback (V2 → V1)

Antes de implantar a V2 em qualquer equipamento, todos os artefatos originais da V1 são preservados em `/home/<usuario>/backup_v1_rollback/`:

```text
/home/vegaadm/backup_v1_rollback/
├── autostart/
│   └── Sobe telas.desktop      # Autostart XFCE original
├── scripts/
│   ├── grafana.py              # Script V1 original
│   └── posiciona_janelas*      # Scripts legados preservados
├── system/
│   ├── lightdm.conf
│   └── x11vnc.service
├── xrandr_v1.txt               # Estado original dos monitores (1680x1050)
├── wmctrl_v1.txt               # Geometria original das janelas
└── rollback_v1.sh              # Script executável de reversão em 1 passo
```

---

## Opção 1 — Rollback Remoto via Estação de Gerência (Recomendado)

```bash
python scripts/deploy_v2.py --host VOC-SOR-TELA01-06 --rollback
```

## Opção 2 — Rollback Direto via SSH no Mini-Desktop

```bash
sudo /home/vegaadm/backup_v1_rollback/rollback_v1.sh
```

### O que o `rollback_v1.sh` executa automaticamente
1. Para e desabilita `noc-kiosk-v2.service` no `systemd`.
2. Encerra os processos Chromium gerenciados pela V2 (`noc-v2/profile-*`).
3. Restaura `/home/vegaadm/grafana.py` e `/home/vegaadm/.config/autostart/Sobe telas.desktop` originais.
4. Restaura a resolução original (`1680×1050`) via `xrandr`.
5. Sobe o script original `grafana.py` no display `:0`.
