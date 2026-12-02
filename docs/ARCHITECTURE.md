# Arquitetura Técnica — Painel_VEGA-NOC_V2

## 1. Princípios de Design

1. **Zero dependências externas nos nós remotos:** Rocky Linux 8.10 roda Python `3.6.8` e Raspberry Pis rodam Python `3.9`/`3.13`. Todo o agente (`agent/cdp_client.py` e `agent/noc_kiosk_v2.py`) usa exclusivamente biblioteca padrão Python (`socket`, `struct`, `urllib.request`, `subprocess`, `logging.handlers`), eliminando `pip` e problemas de repositórios antigos.
2. **Uma aba ativa por tela física:** Em vez de manter 5–10 abas simultâneas do Grafana executando queries a cada 30s em segundo plano, cada instância de Chromium mantém **estritamente 1 aba** (abas extras são fechadas automaticamente). O carrossel navega a aba única via `Page.navigate` no intervalo configurado (`rotate_seconds`).
3. **Isolamento por perfil e porta CDP:**
   - **Tela Superior (`HDMI-1`):** `--user-data-dir=~/.local/share/noc-v2/profile-tela-XX` + `--remote-debugging-port=9222` (bind restrito a `127.0.0.1`).
   - **Tela Inferior (`HDMI-2`):** `--user-data-dir=~/.local/share/noc-v2/profile-tela-YY` + `--remote-debugging-port=9223` (bind restrito a `127.0.0.1`).
   - Elimina totalmente o Microsoft Edge, reduzindo processos concorrentes, consumo de RAM e pop-ups de atualização.
4. **Resolução nativa Full HD (`1920×1080`) + Posicionamento por PID:**
   - Na V1, o `xrandr` operava em `1680×1050` (16:10) enquanto o script posicionava janelas para `1920×1080` por título de janela (`wmctrl -r 'Chromium'`).
   - Na V2, `noc_kiosk_v2.py` aplica `xrandr` declarativo (`1920×1080` em `0,0` e `0,1080`) e audita a geometria real de cada janela casando o **PID do processo Chromium** em `wmctrl -lpG`.

---

## 2. Fluxo de Inicialização e Supervisão

1. `systemd` inicia `noc-kiosk-v2.service` após `display-manager.service` e `network-online.target`.
2. `start_noc_v2.sh` aguarda até 90s pela disponibilidade do servidor X11 (`:0`) e detecta dinamicamente o arquivo `XAUTHORITY` (compatível com `/run/lightdm/<user>/xauthority` no Rocky Linux e `~/.Xauthority` no Raspberry Pi).
3. `noc_kiosk_v2.py`:
   - Carrega `host_config.json` e expande placeholders `${VAR}` a partir de `secrets.env` (`chmod 600`).
   - Desativa proteção de tela e DPMS (`xset s off -dpms s noblank`), aplica `xrandr` e move o cursor para o canto inferior direito.
   - Limpa flags `"exit_type":"Crashed"` em `Preferences` de cada perfil antes de subir o Chromium (impedindo a barra *"Restaurar páginas?"*).
   - Sobe uma instância Chromium por tela e garante posicionamento fullscreen no monitor correto.
4. **Loop contínuo (a cada 10s):**
   - **Watchdog de processo/CDP:** se o Chromium fechar ou não responder na porta CDP por 4 ciclos seguidos, reinicia isoladamente apenas aquela tela.
   - **Auto-login determinístico:** se detectar `/login` ou campo `input[name='user']`, executa `fetch('/login', { method: 'POST', ... })` dentro do contexto da página via CDP e navega para o dashboard alvo.
   - **Recuperação de falha de rede/renderização:** detecta `chrome-error://` ou `ERR_CONNECTION` e recarrega automaticamente o alvo.
   - **Carrossel / Rota estática:** rotaciona a aba única quando `rotate_seconds` expira (para telas com >1 URL) ou garante permanência na rota fixa (para telas com 1 URL).
   - **Reciclagem diária (`04h00`):** reinicia os processos Chromium uma vez por madrugada para manter o uso de RAM estável 24×7.
   - **Heartbeat:** grava `/tmp/noc-v2-status.json` a cada ciclo.

---

## 3. Segurança e Higiene

- **Zero segredos no Git:** `config/noc_wall.json` contém apenas referências `${GRAFANA_BASE_URL}` e `${ZABBIX_BASE_URL}` (nenhum IP real, senha ou token).
- **Credenciais isoladas:** `.env` na estação local é ignorado pelo `.gitignore`; no host remoto, apenas as variáveis de dashboard necessárias são gravadas em `~/noc-v2/secrets.env` com permissão `0600` pertencente ao usuário de execução (`vegaadm` ou `pi`).
- **CDP restrito a loopback:** `--remote-debugging-address=127.0.0.1` impede acesso externo às portas `9222`/`9223`.
- **Compatibilidade SELinux (`Enforcing` no Rocky Linux 8.10):** o `noc-kiosk-v2.service` invoca `/usr/bin/bash .../start_noc_v2.sh` (`shell_exec_t`), evitando bloqueio `203/EXEC` sobre scripts em `/home` (`user_home_t`) sem precisar relaxar a política SELinux.
