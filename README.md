# Painel_VEGA-NOC_V2

Controlador unificado de **Video Wall para NOC (10 Telas)** desenvolvido para padronizar e automatizar os **4 Mini-Desktops (Rocky Linux 8.10)** e **2 Raspberry Pis 3B** do NOC Vega Sorocaba — substituindo a arquitetura legada baseada em `xdotool`, múltiplos navegadores (Chromium + Edge) e extensões externas por um agente determinístico leve via **Chrome DevTools Protocol (CDP)**.

---

## Principais Melhorias (V1 vs V2)

| Aspecto | Legado (V1 — `Painel_VEGA-NOC`) | Novo Padrão (V2 — `Painel_VEGA-NOC_V2`) |
| :--- | :--- | :--- |
| **Navegadores por Mini-PC** | 2 navegadores distintos (Chromium + Microsoft Edge) | **1 único motor (Chromium)** com 2 perfis isolados (`--user-data-dir`) |
| **Abas simultâneas na RAM** | 5 a 10 abas abertas ao mesmo tempo consultando Grafana/Zabbix | **Exatamente 1 aba ativa por tela** (rotação via CDP `Page.navigate`) |
| **Login no Grafana** | `xdotool type` + extensão *NextLev Auto-Login* | **API `POST /login` determinística via CDP WebSocket** |
| **Carrossel de Telas** | Extensão *Auto Refresh & Switch Tabs* + `Ctrl+T` | **Controlador Python nativo via CDP** (zero extensões externas) |
| **Posicionamento Multi-HDMI** | `wmctrl -r 'Chromium'` por título + `F11` (frágil a pop-ups) | **`xrandr` declarativo (`1920×1080` nativo) + `wmctrl -lpG` por PID** |
| **Auto-recuperação (24×7)** | Sem watchdog (roda 1 vez no autostart XFCE) | **`systemd` (`Restart=always`) + health-check CDP a cada 10s** |
| **Vazamento de Memória** | Sem reciclagem (chegava a >4,5 GB RAM após dias ligado) | **Reciclagem preventiva diária agendada (04h00)** |
| **Logs** | Crescimento ilimitado (risco de encher SD/disco) | **`RotatingFileHandler` (máx. 5 MB × 3 backups = 20 MB)** |
| **Dependências no Host** | Extensões Web Store + scripts avulsos editados na mão | **100% Python 3.6+ stdlib pura** (zero `pip` nos nós remotos) |
| **Configuração & Deploy** | Edição manual de `grafana.py` em cada máquina | **`config/noc_wall.json` declarativo + `scripts/deploy_v2.py` em 1 comando** |
| **Segurança** | Credenciais hardcoded em scripts locais | **`.env` local (fora do Git) + `secrets.env` (`chmod 600`) no host** |

---

## Arquitetura do Video Wall (Grade 2×5 — 10 Telas)

```text
+--------------------+--------------------+--------------------+--------------------+--------------------+
|  Tela 1 (HDMI-1)   |  Tela 2 (HDMI-1)   |  Tela 3 (Estática) |  Tela 4 (HDMI-1)   |  Tela 5 (HDMI-1)   |
|  VOC-SOR-TELA01-06 |  VOC-SOR-TELA02-07 |   VOC-SOR-TELA03   |  VOC-SOR-TELA04-09 |  VOC-SOR-TELA05-10 |
+--------------------+--------------------+--------------------+--------------------+--------------------+
|  Tela 6 (HDMI-2)   |  Tela 7 (HDMI-2)   |  Tela 8 (Estática) |  Tela 9 (HDMI-2)   |  Tela 10 (HDMI-2)  |
|  VOC-SOR-TELA01-06 |  VOC-SOR-TELA02-07 |   VOC-SOR-TELA08   |  VOC-SOR-TELA04-09 |  VOC-SOR-TELA05-10 |
+--------------------+--------------------+--------------------+--------------------+--------------------+
```

```mermaid
flowchart LR
    DEV["Estação NOC\nconfig/noc_wall.json\nscripts/deploy_v2.py"] -->|SSH / SFTP| HOST["Host Linux\n(Mini-PC ou RPi)"]
    subgraph HOST_BOX["Host Gerenciado (systemd: noc-kiosk-v2.service)"]
        START["start_noc_v2.sh\n(aguarda X11 + XAUTHORITY)"] --> AGENT["noc_kiosk_v2.py\n(Python stdlib + CDP)"]
        AGENT -->|"CDP :9222 (1 aba)"| CH1["Chromium Perfil Tela Topo\nHDMI-1 (1920x1080 +0+0)"]
        AGENT -->|"CDP :9223 (1 aba)"| CH2["Chromium Perfil Tela Base\nHDMI-2 (1920x1080 +0+1080)"]
    end
    CH1 --> GRAF["Grafana / Zabbix\n(${GRAFANA_BASE_URL})"]
    CH2 --> GRAF
```

---

## Estrutura do Repositório

```text
Painel_VEGA-NOC_V2/
├── .env.example                 # Template de variáveis (IPs, SSH, Grafana) — sem segredos
├── .gitattributes               # Garante finais de linha LF para scripts Linux
├── .gitignore                   # Bloqueia .env, secrets.env, chaves e capturas
├── README.md                    # Documentação principal
├── agent/
│   ├── cdp_client.py            # Cliente WebSocket/HTTP CDP puro em Python 3.6+ stdlib
│   ├── control_api.py           # API HTTP embarcada (:8765) com CORS, screenshot JPEG e PIN
│   ├── noc_kiosk_v2.py          # Controlador unificado de telas, login CDP, carrossel, API e watchdog
│   ├── rpi_api.py               # Serviço companion (:8765) para os Raspberry Pis centrais
│   └── start_noc_v2.sh          # Wrapper X11/LightDM/LXDE para systemd
├── config/
│   └── noc_wall.json            # Mapa declarativo das 10 telas (usando placeholders ${...})
├── docs/
│   ├── ARCHITECTURE.md          # Detalhes técnicos da engine V2
│   └── ROLLBACK.md              # Procedimento de rollback instantâneo para V1
├── grafana/
│   └── build_voc_sorocaba_dashboard.py  # Gerador/publicador do painel interativo (10 TVs) no Grafana
├── scripts/
│   ├── deploy_v2.py             # Deploy remoto Mini-PCs, backup automático, rollback e captura CDP
│   ├── deploy_rpi_api.py        # Deploy do serviço companion (:8765) nos 2 Raspberry Pis
│   └── health_check.py          # Inspeção de saúde em tempo real via SSH
└── systemd/
    └── noc-kiosk-v2.service     # Unit systemd com Restart=always
```

---

## Como Usar

### 1. Preparação na Estação de Gerenciamento
Requisito único na estação do operador: Python 3 com `paramiko` (`pip install paramiko`). Nos hosts Linux remotos **não é necessário instalar nenhum pacote Python**.

```bash
cp .env.example .env
# Preencha no .env os IPs reais, credenciais SSH e URL/credenciais do Grafana
```

### 2. Deploy em um Host Específico (Piloto ou Atualização de URLs)
O `deploy_v2.py` valida sintaxe Python/JSON localmente, cria backup automático da V1 (se ainda não existir), envia o agente + `host_config.json` + `secrets.env` (`chmod 600`), ativa o serviço `noc-kiosk-v2.service` e retorna telemetria completa:

```bash
python scripts/deploy_v2.py --host VOC-SOR-TELA01-06
```

Para capturar também evidências visuais diretas de cada tela via CDP (`Page.captureScreenshot`):

```bash
python scripts/deploy_v2.py --host VOC-SOR-TELA01-06 --screenshot captures/
```

### 3. Deploy em Todos os Hosts Habilitados (`enabled: true`)
```bash
python scripts/deploy_v2.py --all
```

### 4. Auditoria de Saúde (Somente Leitura)
```bash
python scripts/health_check.py --host VOC-SOR-TELA01-06
```

### 5. Controle Interativo pelo Grafana (API HTTP `:8765` + Dashboard `VOC - Sorocaba`)
Todos os 6 hosts (4 Mini-Desktops via `noc-kiosk-v2.service` e 2 Raspberry Pis via `noc-rpi-api.service`) expõem uma API HTTP leve na porta `8765` com endpoints `GET /api/status`, `GET /api/screenshot/<id>`, `POST /api/screen/<id>/action` (`next|prev|goto|pause|resume|reload|restart_browser`) e `POST /api/screen/<id>/config` (alteração de links/ordem/tempo com hot-reload via CDP em ~2s), protegida por PIN (`NOC_API_PIN` no `.env` / `secrets.env`).

```bash
# Implantar API companion nos 2 Raspberry Pis centrais
python scripts/deploy_rpi_api.py --all

# Exportar JSON do painel interativo (10 TVs) para importar no Grafana
python grafana/build_voc_sorocaba_dashboard.py --export-json VOC_Sorocaba.json

# Ou publicar diretamente via API (requer GRAFANA_API_TOKEN ou GRAFANA_ADMIN_USER/PASSWORD no .env)
python grafana/build_voc_sorocaba_dashboard.py --publish
```

### 6. Rollback Instantâneo para V1
Consulte [docs/ROLLBACK.md](docs/ROLLBACK.md) ou execute diretamente:

```bash
python scripts/deploy_v2.py --host VOC-SOR-TELA01-06 --rollback
```

---

## Diagnóstico Local no Host Remoto

```bash
# Status do serviço systemd
sudo systemctl status noc-kiosk-v2.service

# Logs em tempo real (rotacionados em até 5 MB x 3)
tail -f /home/vegaadm/.local/share/noc-v2/noc-kiosk-v2.log

# Estado atual de cada tela (URL, índice do carrossel, logins, restarts)
cat /tmp/noc-v2-status.json
```

---

## Status do Rollout

- [x] **`VOC-SOR-TELA01-06` (Telas 1 e 6 — Piloto):** Backup V1 completo + V2 + API `:8765` implantados e validados (incluindo reboot).
- [x] **`VOC-SOR-TELA02-07` (Telas 2 e 7):** Backup V1 completo + V2 + API `:8765` implantados e validados.
- [x] **`VOC-SOR-TELA04-09` (Telas 4 e 9):** Backup V1 completo + V2 + API `:8765` implantados e validados com teste de reboot.
- [x] **`VOC-SOR-TELA05-10` (Telas 5 e 10):** Backup V1 completo + V2 + API `:8765` implantados e validados com teste de reboot (corrigido bug de vírgula em Rotagyn/BAMEX SP e RAM reduzida de 4,7 GB para ~1 GB).
- [x] **`VOC-SOR-TELA03` (Tela 3) & `VOC-SOR-TELA08` (Tela 8):** API companion (`noc-rpi-api.service` na porta `:8765`) implantada e validada para preview ao vivo e controle remoto pelo Grafana.
- [x] **`BARUERI-NOC01` a `BARUERI-NOC06` (6 TVs — NOC Barueri, Grade 2×3):** 6/6 Raspberry Pis 3B migrados para V2 (`noc-kiosk-v2.service` + backup V1/`rollback_v1.sh` + login determinístico Grafana/Zabbix via CDP + teste de cold reboot validado) e integrados ao painel interativo unificado (Sorocaba + Barueri) no Grafana.
