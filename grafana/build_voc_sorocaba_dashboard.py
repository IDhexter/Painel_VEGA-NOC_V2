#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Painel_VEGA-NOC_V2 — Construtor e Publicador do Dashboard Interativo no Grafana
(Controlador Visual das 10 TVs — VOC - Sorocaba, UID: alw8fm9).

- Zero IPs ou senhas hardcoded neste script (le tudo do .env local).
- Usa o plugin marcusolsson-dynamictext-panel (Business Text).
- Segue rigorosamente as diretrizes de sanitizacao DOMPurify (inputs injetados via JS,
  HTML sem indentacao inicial, CORS sem preflight).

Uso:
  python grafana/build_voc_sorocaba_dashboard.py --export-json /tmp/voc_sorocaba.json
  python grafana/build_voc_sorocaba_dashboard.py --publish
"""

import argparse
import http.cookiejar
import json
import pathlib
import sys
import urllib.error
import urllib.request

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_env(path):
    env = {}
    for raw in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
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
    for cand in (REPO_ROOT / ".env", REPO_ROOT.parent / ".env"):
        if cand.is_file():
            return cand
    raise FileNotFoundError("Arquivo .env nao encontrado.")


def build_sites_catalog(env):
    sorocaba_cols = [
        {
            "key": "col1",
            "hostname": "VOC-SOR-TELA01-06",
            "ip": env["MINI_PC_COL1_HOST"],
            "apiPort": 8765,
            "kind": "mini-pc",
            "topScreen": {"id": "01", "label": "TV 01", "pos": "Topo · Coluna 1"},
            "botScreen": {"id": "06", "label": "TV 06", "pos": "Base · Coluna 1"},
        },
        {
            "key": "col2",
            "hostname": "VOC-SOR-TELA02-07",
            "ip": env["MINI_PC_COL2_HOST"],
            "apiPort": 8765,
            "kind": "mini-pc",
            "topScreen": {"id": "02", "label": "TV 02", "pos": "Topo · Coluna 2"},
            "botScreen": {"id": "07", "label": "TV 07", "pos": "Base · Coluna 2"},
        },
        {
            "key": "col3",
            "hostname": "Raspberry Pis",
            "ip": env["RPI_TELA03_HOST"],
            "apiPort": 8765,
            "kind": "rpi-pair",
            "centerAccent": True,
            "topScreen": {
                "id": "03",
                "label": "TV 03",
                "pos": "Topo · Centro (Fixa)",
                "ip": env["RPI_TELA03_HOST"],
                "hostname": "VOC-SOR-TELA03",
                "shortTag": "T03",
                "accent": "amber",
            },
            "botScreen": {
                "id": "08",
                "label": "TV 08",
                "pos": "Base · Centro (Fixa)",
                "ip": env["RPI_TELA08_HOST"],
                "hostname": "VOC-SOR-TELA08",
                "shortTag": "T08",
                "accent": "teal",
            },
        },
        {
            "key": "col4",
            "hostname": "VOC-SOR-TELA04-09",
            "ip": env["MINI_PC_COL4_HOST"],
            "apiPort": 8765,
            "kind": "mini-pc",
            "topScreen": {"id": "04", "label": "TV 04", "pos": "Topo · Coluna 4"},
            "botScreen": {"id": "09", "label": "TV 09", "pos": "Base · Coluna 4"},
        },
        {
            "key": "col5",
            "hostname": "VOC-SOR-TELA05-10",
            "ip": env["MINI_PC_COL5_HOST"],
            "apiPort": 8765,
            "kind": "mini-pc",
            "topScreen": {"id": "05", "label": "TV 05", "pos": "Topo · Coluna 5"},
            "botScreen": {"id": "10", "label": "TV 10", "pos": "Base · Coluna 5"},
        },
    ]

    barueri_cols = [
        {
            "key": "b_col1",
            "hostname": "Coluna 1 (RPis)",
            "ip": env["BARUERI_NOC1_HOST"],
            "apiPort": 8765,
            "kind": "rpi-pair",
            "topScreen": {
                "id": "b01",
                "label": "TV 01",
                "pos": "Topo · Esquerda",
                "ip": env["BARUERI_NOC1_HOST"],
                "hostname": "vegawallBarueri-Noc1",
                "shortTag": "Noc1",
                "accent": "amber",
            },
            "botScreen": {
                "id": "b04",
                "label": "TV 04",
                "pos": "Base · Esquerda",
                "ip": env["BARUERI_NOC4_HOST"],
                "hostname": "vegawallBarueri-Noc4",
                "shortTag": "Noc4",
            },
        },
        {
            "key": "b_col2",
            "hostname": "Coluna 2 (RPis)",
            "ip": env["BARUERI_NOC2_HOST"],
            "apiPort": 8765,
            "kind": "rpi-pair",
            "topScreen": {
                "id": "b02",
                "label": "TV 02",
                "pos": "Topo · Centro",
                "ip": env["BARUERI_NOC2_HOST"],
                "hostname": "vegawallBarueri-Noc2",
                "shortTag": "Noc2",
                "accent": "teal",
            },
            "botScreen": {
                "id": "b05",
                "label": "TV 05",
                "pos": "Base · Centro",
                "ip": env["BARUERI_NOC5_HOST"],
                "hostname": "vegawallBarueri-Noc5",
                "shortTag": "Noc5",
            },
        },
        {
            "key": "b_col3",
            "hostname": "Coluna 3 (RPis)",
            "ip": env["BARUERI_NOC3_HOST"],
            "apiPort": 8765,
            "kind": "rpi-pair",
            "topScreen": {
                "id": "b03",
                "label": "TV 03",
                "pos": "Topo · Direita",
                "ip": env["BARUERI_NOC3_HOST"],
                "hostname": "vegawallBarueri-Noc3",
                "shortTag": "Noc3",
            },
            "botScreen": {
                "id": "b06",
                "label": "TV 06",
                "pos": "Base · Direita",
                "ip": env["BARUERI_NOC6_HOST"],
                "hostname": "vegawallBarueri-Noc6",
                "shortTag": "Noc6",
            },
        },
    ]

    return [
        {
            "id": "sorocaba",
            "title": "NOC — SOROCABA",
            "meta": "10 TVs · 4 Mini-PCs + 2 Raspberry Pis (Grade 2×5)",
            "gridCols": 5,
            "accent": "sky",
            "columns": sorocaba_cols,
        },
        {
            "id": "barueri",
            "title": "NOC — BARUERI",
            "meta": "6 TVs · 6 Raspberry Pis dedicados (Grade 2×3)",
            "gridCols": 3,
            "accent": "emerald",
            "columns": barueri_cols,
        },
    ]


CSS_STYLES = r"""
.nocw-root {
  font-family: 'Inter', 'Segoe UI', system-ui, sans-serif;
  background: radial-gradient(ellipse 900px 360px at 50% 0%, rgba(56,189,248,0.10), transparent 70%), #090f1d;
  color: #e2e8f0;
  min-height: 820px;
  padding: 16px 18px 18px 18px;
  border-radius: 12px;
  box-sizing: border-box;
  position: relative;
}
.nocw-root * { box-sizing: border-box; }
.nocw-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 14px;
  margin-bottom: 14px;
  border-bottom: 1px solid rgba(148,163,184,0.18);
}
.nocw-brand { display: flex; align-items: center; gap: 12px; }
.nocw-logo {
  width: 42px; height: 42px; border-radius: 11px;
  background: linear-gradient(135deg, #0ea5e9, #10b981);
  color: #04101d; font-weight: 900; font-size: 15px;
  display: flex; align-items: center; justify-content: center;
  box-shadow: 0 0 18px rgba(14,165,233,0.32);
}
.nocw-title { font-size: 19px; font-weight: 800; color: #f8fafc; letter-spacing: 0.2px; }
.nocw-sub { font-size: 12px; color: #94a3b8; margin-top: 2px; }
.nocw-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.nocw-kpi {
  padding: 6px 12px; border-radius: 9px;
  background: rgba(15,23,42,0.9); border: 1px solid rgba(148,163,184,0.22);
  font-size: 12px; font-weight: 700; color: #cbd5e1;
  display: inline-flex; align-items: center; gap: 6px;
}
.nocw-dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
.nocw-dot.on { background: #10b981; box-shadow: 0 0 8px #10b981; }
.nocw-dot.off { background: #ef4444; box-shadow: 0 0 8px #ef4444; }
.nocw-dot.warn { background: #f59e0b; box-shadow: 0 0 8px #f59e0b; }

.nocw-btn {
  padding: 7px 13px; border-radius: 8px; border: 1px solid rgba(148,163,184,0.28);
  background: #162238; color: #f1f5f9; font-size: 12px; font-weight: 700;
  cursor: pointer; transition: all 0.15s ease; display: inline-flex; align-items: center; gap: 6px;
  white-space: nowrap; flex-shrink: 0;
}
.nocw-btn:hover { background: #1e3150; border-color: #38bdf8; }
.nocw-btn.primary { background: linear-gradient(135deg, #059669, #10b981); border-color: #34d399; color: #031510; }
.nocw-btn.primary:hover { filter: brightness(1.08); }
.nocw-btn.accent { background: linear-gradient(135deg, #0284c7, #0ea5e9); border-color: #38bdf8; color: #041220; }
.nocw-btn.danger { background: rgba(239,68,68,0.16); border-color: rgba(239,68,68,0.45); color: #fca5a5; }
.nocw-btn.danger:hover { background: rgba(239,68,68,0.28); }
.nocw-btn.unlocked { background: rgba(16,185,129,0.16); border-color: rgba(16,185,129,0.5); color: #6ee7b7; }
.nocw-btn.sm { padding: 4px 8px; font-size: 11px; border-radius: 6px; }

.nocw-site-section { margin-top: 18px; }
.nocw-site-section:first-of-type { margin-top: 4px; }
.nocw-site-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 14px;
  margin-bottom: 12px;
  border-radius: 10px;
  background: linear-gradient(90deg, rgba(14,165,233,0.16), rgba(15,23,42,0.85) 55%);
  border: 1px solid rgba(56,189,248,0.32);
  border-left: 4px solid #38bdf8;
}
.nocw-site-bar.emerald {
  background: linear-gradient(90deg, rgba(16,185,129,0.16), rgba(15,23,42,0.85) 55%);
  border-color: rgba(52,211,153,0.34);
  border-left-color: #10b981;
}
.nocw-site-left { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.nocw-site-title {
  font-size: 14.5px;
  font-weight: 900;
  color: #f8fafc;
  letter-spacing: 0.8px;
  text-transform: uppercase;
}
.nocw-site-meta {
  font-size: 11.5px;
  font-weight: 600;
  color: #94a3b8;
  padding: 2px 8px;
  border-radius: 6px;
  background: rgba(15,23,42,0.75);
  border: 1px solid rgba(148,163,184,0.2);
}
.nocw-site-stat {
  font-size: 11.5px;
  font-weight: 700;
  color: #cbd5e1;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.nocw-cols {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  grid-template-rows: auto auto auto;
  column-gap: 12px;
  row-gap: 10px;
}
/* Mantem exatamente a mesma largura de coluna de Sorocaba, centralizando as 3 colunas de Barueri (cols 2, 3 e 4) */
.nocw-cols.cols-3 {
  grid-template-columns: repeat(5, minmax(0, 1fr));
}
.nocw-cols.cols-3 > .nocw-col:nth-child(1) { grid-column: 2; }
.nocw-cols.cols-3 > .nocw-col:nth-child(2) { grid-column: 3; }
.nocw-cols.cols-3 > .nocw-col:nth-child(3) { grid-column: 4; }
.nocw-col {
  background: rgba(15,23,42,0.72);
  border: 1px solid rgba(148,163,184,0.16);
  border-radius: 14px;
  padding: 10px;
  grid-row: span 3;
  display: grid;
  grid-template-rows: subgrid;
  row-gap: 10px;
  min-width: 0;
}
@media (max-width: 1280px) {
  .nocw-cols, .nocw-cols.cols-3 { grid-template-columns: repeat(2, minmax(0, 1fr)); grid-template-rows: auto; row-gap: 12px; }
  .nocw-cols.cols-3 > .nocw-col { grid-column: auto !important; }
  .nocw-col { grid-row: auto; display: flex; flex-direction: column; gap: 10px; }
}
.nocw-col.center {
  border-color: rgba(20,184,166,0.34);
  background: rgba(10,27,32,0.72);
}

.nocw-tv {
  background: #10192c;
  border: 1.5px solid rgba(148,163,184,0.18);
  border-radius: 12px;
  padding: 9px;
  cursor: pointer;
  transition: transform 0.14s ease, border-color 0.16s ease, box-shadow 0.16s ease;
  display: flex;
  flex-direction: column;
  gap: 8px;
  height: 100%;
  min-width: 0;
}
.nocw-tv:hover {
  transform: translateY(-2px);
  border-color: #38bdf8;
  box-shadow: 0 8px 24px rgba(14,165,233,0.18);
}
.nocw-tv.selected {
  border-color: #10b981;
  box-shadow: 0 0 0 2px rgba(16,185,129,0.35), 0 8px 24px rgba(16,185,129,0.18);
}

.nocw-bezel {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  background: #060911;
  border: 3px solid #1e293b;
  border-bottom-width: 7px;
  border-radius: 8px;
  overflow: hidden;
}
.nocw-bezel img {
  width: 100%; height: 100%; object-fit: cover; display: block;
}
.nocw-bezel-placeholder {
  width: 100%; height: 100%;
  display: flex; align-items: center; justify-content: center;
  font-size: 11px; color: #64748b; text-align: center; padding: 8px;
}
.nocw-tv-badge {
  position: absolute; top: 6px; left: 6px; z-index: 3;
  padding: 2px 8px; border-radius: 6px;
  font-size: 11px; font-weight: 900; color: #fff;
  background: rgba(29,78,216,0.92);
  border: 1px solid rgba(255,255,255,0.28);
}
.nocw-tv-badge.amber { background: rgba(217,119,6,0.94); color: #0b0f19; }
.nocw-tv-badge.teal  { background: rgba(15,118,110,0.94); }

.nocw-tv-state {
  position: absolute; top: 6px; right: 6px; z-index: 3;
  padding: 2px 7px; border-radius: 6px;
  font-size: 10px; font-weight: 800;
  background: rgba(6,11,22,0.84); border: 1px solid rgba(148,163,184,0.3);
  color: #e2e8f0;
  display: inline-flex; align-items: center; gap: 5px;
}
.nocw-tv-state.paused { border-color: #f59e0b; color: #fde68a; }
.nocw-tv-state.offline { border-color: #ef4444; color: #fca5a5; }

.nocw-tv-meta {
  display: flex; justify-content: space-between; align-items: center; gap: 6px;
}
.nocw-tv-pos { font-size: 10.5px; font-weight: 700; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.4px; }
.nocw-tv-ip {
  font-family: 'Consolas', monospace; font-size: 11px; font-weight: 800;
  color: #7dd3fc; background: rgba(14,165,233,0.12);
  border: 1px solid rgba(56,189,248,0.28); padding: 1px 6px; border-radius: 5px;
}
.nocw-tv-now {
  font-size: 11.5px; font-weight: 700; color: #f1f5f9;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.nocw-tv-client {
  font-size: 10.5px; font-weight: 600; color: #94a3b8;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  margin-top: -4px;
}
.nocw-meta-grid {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 0.9fr) minmax(0, 1.2fr);
  gap: 8px;
  padding: 10px 11px;
  border-radius: 10px;
  background: rgba(7,13,27,0.82);
  border: 1px solid rgba(56,189,248,0.24);
  min-width: 0;
}
.nocw-meta-grid > * { min-width: 0; }
.nocw-meta-notes { grid-column: 1 / -1; }
@media (max-width: 900px) {
  .nocw-meta-grid { grid-template-columns: minmax(0, 1fr); }
}
.nocw-url-edit-box {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed rgba(148,163,184,0.25);
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.6fr) auto;
  gap: 6px;
  align-items: center;
  width: 100%;
}
@media (max-width: 900px) {
  .nocw-url-edit-box { grid-template-columns: minmax(0, 1fr); }
}
.nocw-url-row-wrap {
  display: flex; flex-direction: column;
  padding: 8px 10px; border-radius: 9px;
  background: #132038; border: 1px solid rgba(148,163,184,0.2);
  min-width: 0;
}
.nocw-url-row-wrap.current { border-color: #10b981; background: rgba(16,185,129,0.1); }
.nocw-url-row-top {
  display: flex; align-items: center; gap: 6px; min-width: 0;
}
.nocw-presets { display: inline-flex; flex-wrap: wrap; gap: 4px; }
.nocw-preset {
  padding: 3px 7px; border-radius: 6px;
  border: 1px solid rgba(148,163,184,0.28);
  background: #111c33; color: #cbd5e1;
  font-size: 10.5px; font-weight: 700; cursor: pointer;
}
.nocw-preset:hover { border-color: #38bdf8; color: #f8fafc; }
.nocw-preset.active { border-color: #10b981; background: rgba(16,185,129,0.18); color: #6ee7b7; }
.nocw-chips { display: flex; flex-wrap: wrap; gap: 3.5px; align-content: flex-start; }
.nocw-chip {
  font-size: 9.8px; font-weight: 600; color: #cbd5e1;
  background: rgba(30,41,59,0.85); border: 1px solid rgba(148,163,184,0.16);
  padding: 2px 5.5px; border-radius: 5px;
  max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.nocw-chip.active {
  border-color: rgba(16,185,129,0.55); background: rgba(16,185,129,0.15); color: #6ee7b7;
}
.nocw-col-foot {
  margin-top: auto;
  padding: 6px 8px; border-radius: 9px;
  background: #070d1b; border: 1px solid rgba(148,163,184,0.16);
  display: flex; justify-content: space-between; align-items: center; gap: 4px;
  font-family: 'Consolas', monospace; font-size: 10px; color: #94a3b8;
  overflow: hidden;
}
.nocw-col-foot strong { color: #f8fafc; font-size: 10.5px; white-space: nowrap; }
.nocw-col-foot span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

/* Interactive Editor Panel (Bottom Drawer inside Dashboard — Zero clipping!) */
.nocw-editor {
  margin-top: 16px;
  background: #0d1629;
  border: 1.5px solid rgba(56,189,248,0.45);
  border-radius: 14px;
  padding: 16px 18px;
  box-shadow: 0 12px 32px rgba(0,0,0,0.45);
  display: none;
  overflow: hidden;
}
.nocw-editor.open { display: block; }
.nocw-ed-head {
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
  gap: 10px; padding-bottom: 12px; margin-bottom: 14px;
  border-bottom: 1px solid rgba(148,163,184,0.18);
}
.nocw-ed-title { font-size: 17px; font-weight: 800; color: #f8fafc; }
.nocw-ed-sub { font-size: 12px; color: #94a3b8; margin-top: 2px; font-family: 'Consolas', monospace; }
.nocw-ed-grid {
  display: grid;
  grid-template-columns: minmax(290px, 340px) minmax(0, 1fr);
  gap: 16px;
}
.nocw-ed-grid > * { min-width: 0; }
@media (max-width: 1100px) {
  .nocw-ed-grid { grid-template-columns: minmax(0, 1fr); }
}
.nocw-preview-box {
  background: #060b16; border: 1px solid rgba(148,163,184,0.22);
  border-radius: 11px; padding: 10px;
  display: flex; flex-direction: column; gap: 10px; min-width: 0;
}
.nocw-preview-img {
  width: 100%; aspect-ratio: 16 / 9; border-radius: 7px;
  background: #02050b; object-fit: cover; display: block;
}
.nocw-act-row { display: flex; flex-wrap: wrap; gap: 6px; }
.nocw-telemetry {
  font-family: 'Consolas', monospace; font-size: 11.5px; color: #94a3b8;
  display: flex; flex-wrap: wrap; gap: 10px;
  padding-top: 8px; border-top: 1px solid rgba(148,163,184,0.14);
}

.nocw-list-box { display: flex; flex-direction: column; gap: 10px; min-width: 0; }
.nocw-url-list { display: flex; flex-direction: column; gap: 7px; max-height: 280px; overflow-y: auto; padding-right: 4px; min-width: 0; }
.nocw-url-row {
  display: flex; align-items: center; gap: 8px; min-width: 0;
  padding: 8px 10px; border-radius: 9px;
  background: #132038; border: 1px solid rgba(148,163,184,0.2);
}
.nocw-url-row.current { border-color: #10b981; background: rgba(16,185,129,0.1); }
.nocw-url-idx {
  width: 24px; height: 24px; border-radius: 6px;
  background: rgba(56,189,248,0.18); color: #7dd3fc;
  font-size: 11px; font-weight: 800; display: flex; align-items: center; justify-content: center; flex-shrink: 0;
}
.nocw-url-info { flex: 1; min-width: 0; overflow: hidden; }
.nocw-url-label { font-size: 12.5px; font-weight: 700; color: #f1f5f9; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.nocw-url-raw { font-family: 'Consolas', monospace; font-size: 10.5px; color: #64748b; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.nocw-add-panel {
  display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 10px;
  padding: 11px; border-radius: 10px; min-width: 0;
  background: rgba(7,13,27,0.8); border: 1px solid rgba(148,163,184,0.18);
}
.nocw-add-panel > * { min-width: 0; }
@media (max-width: 900px) { .nocw-add-panel { grid-template-columns: minmax(0, 1fr); } }
.nocw-field-lbl { font-size: 11px; font-weight: 700; color: #94a3b8; margin-bottom: 5px; display: block; text-transform: uppercase; letter-spacing: 0.4px; }
.nocw-input {
  width: 100%; height: 32px !important; padding: 4px 10px;
  border-radius: 7px; border: 1px solid rgba(148,163,184,0.35);
  background: #0b1324; color: #f8fafc; font-size: 12.5px; outline: none;
}
.nocw-input:focus { border-color: #38bdf8; }
.nocw-search-results {
  margin-top: 6px; max-height: 150px; overflow-y: auto;
  display: flex; flex-direction: column; gap: 4px;
}
.nocw-sr-item {
  display: flex; justify-content: space-between; align-items: center; gap: 8px;
  padding: 5px 8px; border-radius: 6px;
  background: #132038; border: 1px solid rgba(148,163,184,0.16);
  font-size: 11.5px; color: #e2e8f0; cursor: pointer;
}
.nocw-sr-item:hover { border-color: #38bdf8; background: #1a2d4e; }
.nocw-sr-folder { font-size: 10px; color: #94a3b8; }

.nocw-save-bar {
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 10px; padding-top: 10px; border-top: 1px solid rgba(148,163,184,0.18);
}
.nocw-rot-wrap { display: flex; align-items: center; gap: 8px; font-size: 12px; color: #cbd5e1; }
.nocw-toast {
  position: fixed; bottom: 22px; right: 24px; z-index: 9999;
  padding: 11px 16px; border-radius: 10px;
  background: #0f172a; border: 1.5px solid #38bdf8; color: #f8fafc;
  font-size: 12.5px; font-weight: 700; box-shadow: 0 12px 30px rgba(0,0,0,0.5);
  display: none;
}
.nocw-toast.ok { border-color: #10b981; color: #a7f3d0; }
.nocw-toast.err { border-color: #ef4444; color: #fecaca; }
.nocw-pin-modal {
  position: fixed; inset: 0; z-index: 9998;
  background: rgba(2,6,14,0.72); display: none;
  align-items: center; justify-content: center;
}
.nocw-pin-modal.open { display: flex; }
.nocw-pin-card {
  width: 340px; padding: 20px; border-radius: 14px;
  background: #0f172a; border: 1.5px solid rgba(56,189,248,0.45);
  box-shadow: 0 20px 48px rgba(0,0,0,0.6);
  display: flex; flex-direction: column; gap: 12px;
}
"""


HTML_CONTENT = """
<div class="nocw-root" id="nocwRoot">
  <div class="nocw-header">
    <div class="nocw-brand">
      <div class="nocw-logo">NOC</div>
      <div>
        <div class="nocw-title">VIDEO WALL VEGA — CONTROLE INTERATIVO (SOROCABA + BARUERI)</div>
        <div class="nocw-sub">Clique em qualquer TV para visualizar, pausar, avançar ou alterar os dashboards em tempo real</div>
      </div>
    </div>
    <div class="nocw-toolbar">
      <span class="nocw-kpi" id="nocwKpiOnline"><span class="nocw-dot warn"></span>Conectando...</span>
      <span class="nocw-kpi" id="nocwKpiRam">RAM: --</span>
      <button type="button" class="nocw-btn" id="nocwBtnRefresh">🔄 Atualizar Tudo</button>
      <button type="button" class="nocw-btn" id="nocwBtnPin">🔒 Desbloquear Edição (PIN)</button>
    </div>
  </div>

  <div id="nocwSites"></div>

  <div class="nocw-editor" id="nocwEditor">
    <div class="nocw-ed-head">
      <div>
        <div class="nocw-ed-title" id="nocwEdTitle">TV --</div>
        <div class="nocw-ed-sub" id="nocwEdSub">--</div>
      </div>
      <button type="button" class="nocw-btn sm" id="nocwEdClose">✕ Fechar Painel</button>
    </div>

    <div class="nocw-ed-grid">
      <div class="nocw-preview-box">
        <img class="nocw-preview-img" id="nocwEdImg" alt="Preview Ao Vivo" />
        <div class="nocw-act-row" id="nocwEdActions">
          <button type="button" class="nocw-btn sm" data-act="prev">⏮ Anterior</button>
          <button type="button" class="nocw-btn sm accent" data-act="next">⏭ Próxima Agora</button>
          <button type="button" class="nocw-btn sm" id="nocwBtnPauseToggle" data-act="pause">⏸ Pausar</button>
          <button type="button" class="nocw-btn sm" data-act="reload">🔄 F5</button>
          <button type="button" class="nocw-btn sm" id="nocwBtnShotNow">📸 Atualizar Print</button>
          <button type="button" class="nocw-btn sm danger" data-act="restart_browser">⚡ Reiniciar Browser</button>
        </div>
        <div class="nocw-telemetry" id="nocwEdTelemetry">--</div>
      </div>

      <div class="nocw-list-box">
        <div class="nocw-meta-grid">
          <div>
            <span class="nocw-field-lbl">✎ Nome da Tela / Cliente</span>
            <div id="nocwNameMount"></div>
          </div>
          <div>
            <span class="nocw-field-lbl">🏷 Etiqueta (Badge)</span>
            <div id="nocwBadgeMount"></div>
          </div>
          <div>
            <span class="nocw-field-lbl">📍 Posição / Local</span>
            <div id="nocwPosMount"></div>
          </div>
          <div class="nocw-meta-notes">
            <span class="nocw-field-lbl">📝 Observação / Nota da TV (opcional)</span>
            <div id="nocwNotesMount"></div>
          </div>
        </div>

        <div class="nocw-field-lbl">Dashboards Configurados Nesta TV (▶ exibir na hora · ✎ editar apelido/URL · ↑↓ ordenar)</div>
        <div class="nocw-url-list" id="nocwUrlList"></div>

        <div class="nocw-add-panel">
          <div>
            <span class="nocw-field-lbl">🔍 Buscar Dashboard no Grafana (1 clique)</span>
            <div id="nocwSearchMount"></div>
            <div class="nocw-search-results" id="nocwSearchResults"></div>
          </div>
          <div>
            <span class="nocw-field-lbl">🔗 Adicionar Link Manual (Grafana / Zabbix / URL)</span>
            <div id="nocwManualAliasMount" style="margin-bottom:6px;"></div>
            <div id="nocwManualMount" style="display:flex;gap:6px;"></div>
            <div style="font-size:11px;color:#64748b;margin-top:6px;">
              Dica: mudar só o nome/etiqueta/apelido salva na hora sem piscar a TV; alterar links aplica em ~2s.
            </div>
          </div>
        </div>

        <div class="nocw-save-bar">
          <div class="nocw-rot-wrap">
            <span>Carrossel (s):</span>
            <div id="nocwRotMount" style="width:74px;"></div>
            <div class="nocw-presets" id="nocwRotPresets"></div>
          </div>
          <div style="display:flex;gap:8px;">
            <button type="button" class="nocw-btn" id="nocwBtnRevert">↺ Descartar Alterações</button>
            <button type="button" class="nocw-btn primary" id="nocwBtnSave">💾 Salvar e Aplicar na TV</button>
          </div>
        </div>
      </div>
    </div>
  </div>

  <div class="nocw-toast" id="nocwToast"></div>
  <div class="nocw-pin-modal" id="nocwPinModal">
    <div class="nocw-pin-card">
      <div style="font-size:15px;font-weight:800;color:#f8fafc;">🔑 PIN de Operador NOC</div>
      <div style="font-size:12px;color:#94a3b8;">Informe o PIN para liberar alterações nas TVs durante esta sessão do navegador.</div>
      <div id="nocwPinInputMount"></div>
      <div style="display:flex;justify-content:flex-end;gap:8px;">
        <button type="button" class="nocw-btn sm" id="nocwPinCancel">Cancelar</button>
        <button type="button" class="nocw-btn sm primary" id="nocwPinConfirm">Confirmar PIN</button>
      </div>
    </div>
  </div>
</div>
"""


def build_after_render_js(sites_catalog, grafana_base_url):
    catalog_json = json.dumps(sites_catalog, ensure_ascii=False)
    grafana_json = json.dumps(grafana_base_url)

    return r"""
return (() => {
  const root = document.getElementById("nocwRoot");
  if (!root || root.dataset.nocwInit === "1") return;
  root.dataset.nocwInit = "1";

  const SITES = __CATALOG_JSON__;
  const GRAFANA_BASE = __GRAFANA_BASE__;
  const PIN_STORAGE_KEY = "vega_noc_v2_operator_pin";

  const state = {
    hosts: {},         // ip -> status JSON
    dashboards: [],    // /api/search catalog
    selected: null,    // { ip, port, screenId, label, pos, hostname, accent }
    draftUrls: [],
    draftLabels: {},   // url -> custom alias
    draftName: "",
    draftBadge: "",
    draftPos: "",
    draftNotes: "",
    draftRotate: 60,
    editingIdx: -1,
    shotNonce: Date.now(),
    pin: sessionStorage.getItem(PIN_STORAGE_KEY) || "",
  };

  const $ = (id) => document.getElementById(id);

  function showToast(msg, kind) {
    const el = $("nocwToast");
    if (!el) return;
    el.textContent = msg;
    el.className = "nocw-toast " + (kind || "ok");
    el.style.display = "block";
    clearTimeout(el._t);
    el._t = setTimeout(() => { el.style.display = "none"; }, 4200);
  }

  function shortNameFromUrl(url) {
    try {
      const u = new URL(url);
      const parts = u.pathname.split("/").filter(Boolean);
      if (parts[0] === "d" && parts.length >= 3) {
        return decodeURIComponent(parts[2]).replace(/[-_]+/g, " ").toUpperCase();
      }
      if (u.pathname.includes("zabbix")) return "ZABBIX — ALERTAS NOC";
      return u.host + u.pathname;
    } catch (e) {
      return String(url || "").slice(0, 48);
    }
  }

  function displayUrlLabel(url, labelsMap) {
    if (labelsMap && labelsMap[url] && String(labelsMap[url]).trim()) {
      return String(labelsMap[url]).trim();
    }
    return shortNameFromUrl(url);
  }

  function updatePinButton() {
    const btn = $("nocwBtnPin");
    if (!btn) return;
    if (state.pin) {
      btn.textContent = "🔓 Edição Liberada";
      btn.className = "nocw-btn unlocked";
    } else {
      btn.textContent = "🔒 Desbloquear Edição (PIN)";
      btn.className = "nocw-btn";
    }
  }

  // Injeta <input> dinamicamente (DOMPurify remove <input> do HTML estatico do Business Text)
  const nameInput = document.createElement("input");
  nameInput.type = "text";
  nameInput.className = "nocw-input";
  nameInput.placeholder = "Ex: Tela 1 — Cliente Novo (Topo Col. 1)";
  $("nocwNameMount").appendChild(nameInput);

  const badgeInput = document.createElement("input");
  badgeInput.type = "text";
  badgeInput.className = "nocw-input";
  badgeInput.placeholder = "Ex: TV 01";
  $("nocwBadgeMount").appendChild(badgeInput);

  const posInput = document.createElement("input");
  posInput.type = "text";
  posInput.className = "nocw-input";
  posInput.placeholder = "Ex: Topo · Coluna 1";
  $("nocwPosMount").appendChild(posInput);

  const notesInput = document.createElement("input");
  notesInput.type = "text";
  notesInput.className = "nocw-input";
  notesInput.placeholder = "Ex: Contato do cliente, turno, chamado ou aviso interno...";
  $("nocwNotesMount").appendChild(notesInput);

  const syncHeaderPreview = () => {
    state.draftName = nameInput.value;
    state.draftBadge = badgeInput.value;
    state.draftPos = posInput.value;
    state.draftNotes = notesInput.value;
    if (state.selected) {
      const b = state.draftBadge.trim() || state.selected.label;
      const n = state.draftName.trim() || state.selected.pos;
      $("nocwEdTitle").textContent = b + " — " + n;
    }
  };
  nameInput.addEventListener("input", syncHeaderPreview);
  badgeInput.addEventListener("input", syncHeaderPreview);
  posInput.addEventListener("input", syncHeaderPreview);
  notesInput.addEventListener("input", syncHeaderPreview);

  const searchInput = document.createElement("input");
  searchInput.type = "text";
  searchInput.className = "nocw-input";
  searchInput.placeholder = "Digite cliente ou painel (ex: BAMEX, NextStream, Hanna)...";
  $("nocwSearchMount").appendChild(searchInput);

  const manualAliasInput = document.createElement("input");
  manualAliasInput.type = "text";
  manualAliasInput.className = "nocw-input";
  manualAliasInput.placeholder = "Apelido opcional (ex: Hagrafoods — Rede)";
  $("nocwManualAliasMount").appendChild(manualAliasInput);

  const manualInput = document.createElement("input");
  manualInput.type = "text";
  manualInput.className = "nocw-input";
  manualInput.placeholder = "http://... ou https://...";
  const manualBtn = document.createElement("button");
  manualBtn.type = "button";
  manualBtn.className = "nocw-btn sm accent";
  manualBtn.textContent = "+ URL";
  $("nocwManualMount").appendChild(manualInput);
  $("nocwManualMount").appendChild(manualBtn);

  const rotInput = document.createElement("input");
  rotInput.type = "number";
  rotInput.min = "0";
  rotInput.max = "3600";
  rotInput.className = "nocw-input";
  rotInput.value = "60";
  $("nocwRotMount").appendChild(rotInput);

  const PRESETS = [
    { label: "Fixa", val: 0 },
    { label: "30s", val: 30 },
    { label: "60s", val: 60 },
    { label: "120s", val: 120 },
    { label: "300s", val: 300 },
  ];
  function renderRotPresets() {
    const wrap = $("nocwRotPresets");
    if (!wrap) return;
    wrap.innerHTML = "";
    const cur = parseInt(rotInput.value || "0", 10);
    PRESETS.forEach((p) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "nocw-preset" + (cur === p.val ? " active" : "");
      b.textContent = p.label;
      b.addEventListener("click", () => {
        rotInput.value = String(p.val);
        state.draftRotate = p.val;
        renderRotPresets();
      });
      wrap.appendChild(b);
    });
  }
  rotInput.addEventListener("input", () => {
    state.draftRotate = parseInt(rotInput.value || "0", 10) || 0;
    renderRotPresets();
  });
  renderRotPresets();

  const pinInput = document.createElement("input");
  pinInput.type = "password";
  pinInput.className = "nocw-input";
  pinInput.placeholder = "Digite o PIN de operador...";
  $("nocwPinInputMount").appendChild(pinInput);

  let pendingActionAfterPin = null;
  function requestPin(cb) {
    if (state.pin) { cb(state.pin); return; }
    pendingActionAfterPin = cb;
    pinInput.value = "";
    $("nocwPinModal").classList.add("open");
    setTimeout(() => pinInput.focus(), 50);
  }

  $("nocwBtnPin").addEventListener("click", () => {
    pendingActionAfterPin = null;
    pinInput.value = state.pin || "";
    $("nocwPinModal").classList.add("open");
    setTimeout(() => pinInput.focus(), 50);
  });
  $("nocwPinCancel").addEventListener("click", () => {
    $("nocwPinModal").classList.remove("open");
    pendingActionAfterPin = null;
  });
  function confirmPin() {
    state.pin = pinInput.value.trim();
    if (state.pin) sessionStorage.setItem(PIN_STORAGE_KEY, state.pin);
    else sessionStorage.removeItem(PIN_STORAGE_KEY);
    updatePinButton();
    $("nocwPinModal").classList.remove("open");
    if (state.pin && pendingActionAfterPin) {
      const fn = pendingActionAfterPin;
      pendingActionAfterPin = null;
      fn(state.pin);
    } else if (state.pin) {
      showToast("PIN salvo para esta sessão.", "ok");
    }
  }
  $("nocwPinConfirm").addEventListener("click", confirmPin);
  pinInput.addEventListener("keydown", (e) => { if (e.key === "Enter") confirmPin(); });

  function getScreenMeta(col, slot) {
    const s = slot === "top" ? col.topScreen : col.botScreen;
    return {
      ip: s.ip || col.ip,
      port: col.apiPort || 8765,
      screenId: s.id,
      label: s.label,
      pos: s.pos,
      hostname: s.hostname || col.hostname,
      accent: s.accent || "",
      kind: col.kind,
    };
  }

  // Auto-descoberta resiliente a troca de IP via DHCP (ex.: Barueri wlan0 .41-.46):
  // Procura primeiro no IP configurado; se o screen_id estiver em outro host polled, resolve automaticamente!
  function resolveLiveScreen(meta) {
    const sid = String(meta.screenId);
    const direct = state.hosts[meta.ip];
    if (direct && Array.isArray(direct.screens)) {
      const hit = direct.screens.find((s) => String(s.screen_id) === sid);
      if (hit) {
        return { ip: meta.ip, hostname: direct.hostname || meta.hostname, hostData: direct, screen: hit };
      }
    }
    for (const [ip, h] of Object.entries(state.hosts)) {
      if (h && h.ok && Array.isArray(h.screens)) {
        const hit = h.screens.find((s) => String(s.screen_id) === sid);
        if (hit) {
          return { ip, hostname: h.hostname || meta.hostname, hostData: h, screen: hit };
        }
      }
    }
    return { ip: meta.ip, hostname: meta.hostname, hostData: direct || null, screen: null };
  }

  function renderGrid() {
    const sitesWrap = $("nocwSites");
    if (!sitesWrap) return;
    sitesWrap.innerHTML = "";

    let onlineHosts = 0;
    let totalHosts = 0;
    let ramSum = 0;
    let ramCount = 0;

    const uniqueIps = new Set();
    SITES.forEach((site) => {
      site.columns.forEach((c) => {
        uniqueIps.add(c.topScreen.ip || c.ip);
        uniqueIps.add(c.botScreen.ip || c.ip);
      });
    });
    uniqueIps.forEach((ip) => {
      totalHosts++;
      const h = state.hosts[ip];
      if (h && h.ok) {
        onlineHosts++;
        if (h.ram_used_mb) { ramSum += h.ram_used_mb; ramCount++; }
      }
    });

    const kpiOn = $("nocwKpiOnline");
    kpiOn.innerHTML =
      '<span class="nocw-dot ' + (onlineHosts === totalHosts ? "on" : onlineHosts > 0 ? "warn" : "off") + '"></span>' +
      "Hosts Online: " + onlineHosts + "/" + totalHosts;
    $("nocwKpiRam").textContent = "RAM Média: " + (ramCount ? Math.round(ramSum / ramCount) + " MB" : "--");

    SITES.forEach((site) => {
      const sec = document.createElement("div");
      sec.className = "nocw-site-section";

      const siteIps = new Set();
      site.columns.forEach((c) => {
        siteIps.add(c.topScreen.ip || c.ip);
        siteIps.add(c.botScreen.ip || c.ip);
      });
      let sOn = 0;
      siteIps.forEach((ip) => { if (state.hosts[ip] && state.hosts[ip].ok) sOn++; });

      const bar = document.createElement("div");
      bar.className = "nocw-site-bar" + (site.accent === "emerald" ? " emerald" : "");
      bar.innerHTML =
        '<div class="nocw-site-left">' +
          '<span class="nocw-site-title">' + site.title + '</span>' +
          '<span class="nocw-site-meta">' + site.meta + '</span>' +
        '</div>' +
        '<span class="nocw-site-stat"><span class="nocw-dot ' +
          (sOn === siteIps.size ? "on" : sOn > 0 ? "warn" : "off") +
        '"></span>Online: ' + sOn + "/" + siteIps.size + '</span>';
      sec.appendChild(bar);

      const grid = document.createElement("div");
      grid.className = "nocw-cols" + (site.gridCols === 3 ? " cols-3" : "");

      site.columns.forEach((col) => {
        const colEl = document.createElement("div");
        colEl.className = "nocw-col" + (col.centerAccent ? " center" : "");

        const resolvedBySlot = {};
        ["top", "bot"].forEach((slot) => {
          const meta = getScreenMeta(col, slot);
          const res = resolveLiveScreen(meta);
          resolvedBySlot[slot] = res;
          const live = res.screen;
          const activeIp = res.ip;
          const isSel = state.selected && state.selected.screenId === meta.screenId;

          const tv = document.createElement("div");
          tv.className = "nocw-tv" + (isSel ? " selected" : "");
          tv.addEventListener("click", () => selectScreen(meta));

          const bezel = document.createElement("div");
          bezel.className = "nocw-bezel";

          const badge = document.createElement("span");
          badge.className = "nocw-tv-badge" + (meta.accent ? " " + meta.accent : "");
          badge.textContent = (live && live.badge_label) ? live.badge_label : meta.label;
          bezel.appendChild(badge);

          const stBadge = document.createElement("span");
          if (!live) {
            stBadge.className = "nocw-tv-state offline";
            stBadge.innerHTML = '<span class="nocw-dot off"></span>Offline';
          } else if (live.paused) {
            stBadge.className = "nocw-tv-state paused";
            stBadge.textContent = "⏸ PAUSADO";
          } else if (live.url_total <= 1 || live.rotate_seconds === 0) {
            stBadge.className = "nocw-tv-state";
            stBadge.innerHTML = '<span class="nocw-dot on"></span>★ FIXA';
          } else {
            stBadge.className = "nocw-tv-state";
            stBadge.innerHTML =
              '<span class="nocw-dot on"></span>' +
              (live.url_index + 1) + "/" + live.url_total + " · " + live.seconds_to_next + "s";
          }
          bezel.appendChild(stBadge);

          if (live) {
            const img = document.createElement("img");
            img.src = "http://" + activeIp + ":" + meta.port + "/api/screenshot/" + meta.screenId + "?t=" + state.shotNonce;
            img.alt = badge.textContent;
            img.onerror = () => {
              img.style.display = "none";
            };
            bezel.appendChild(img);
          } else {
            const ph = document.createElement("div");
            ph.className = "nocw-bezel-placeholder";
            ph.textContent = "Sem resposta em " + activeIp + ":" + meta.port;
            bezel.appendChild(ph);
          }
          tv.appendChild(bezel);

          const metaRow = document.createElement("div");
          metaRow.className = "nocw-tv-meta";
          const posSpan = document.createElement("span");
          posSpan.className = "nocw-tv-pos";
          posSpan.textContent = (live && live.pos_label) ? live.pos_label : meta.pos;
          const ipSpan = document.createElement("span");
          ipSpan.className = "nocw-tv-ip";
          ipSpan.textContent = activeIp;
          metaRow.appendChild(posSpan);
          metaRow.appendChild(ipSpan);
          tv.appendChild(metaRow);

          const nowEl = document.createElement("div");
          nowEl.className = "nocw-tv-now";
          nowEl.textContent = live
            ? (live.name || live.current_title || shortNameFromUrl(live.current_url || live.target_url))
            : "Aguardando telemetria...";
          nowEl.title = nowEl.textContent;
          tv.appendChild(nowEl);

          if (live && live.notes) {
            const noteEl = document.createElement("div");
            noteEl.className = "nocw-tv-client";
            noteEl.textContent = "📝 " + live.notes;
            noteEl.title = live.notes;
            tv.appendChild(noteEl);
          }

          const chips = document.createElement("div");
          chips.className = "nocw-chips";
          const urls = live && Array.isArray(live.urls) ? live.urls : [];
          const labelsMap = (live && live.url_labels) ? live.url_labels : {};
          urls.slice(0, 6).forEach((u, idx) => {
            const ch = document.createElement("span");
            ch.className = "nocw-chip" + (live && idx === live.url_index ? " active" : "");
            ch.textContent = displayUrlLabel(u, labelsMap);
            ch.title = u;
            chips.appendChild(ch);
          });
          tv.appendChild(chips);

          colEl.appendChild(tv);
        });

        // Column footer
        const foot = document.createElement("div");
        foot.className = "nocw-col-foot";
        if (col.kind === "rpi-pair") {
          const hTop = resolvedBySlot.top.hostData;
          const hBot = resolvedBySlot.bot.hostData;
          const tTag = col.topScreen.shortTag || col.topScreen.label;
          const bTag = col.botScreen.shortTag || col.botScreen.label;
          foot.innerHTML =
            "<strong>" + col.hostname + "</strong>" +
            "<span>" + tTag + ": " + (hTop && hTop.ok ? hTop.ram_used_mb + "MB" : "off") +
            " · " + bTag + ": " + (hBot && hBot.ok ? hBot.ram_used_mb + "MB" : "off") + "</span>";
        } else {
          const h = state.hosts[col.ip];
          foot.innerHTML =
            "<strong>" + col.hostname + "</strong>" +
            "<span>" + (h && h.ok ? h.ram_used_mb + " MB · L:" + h.load_1m.toFixed(1) : "offline") + "</span>";
        }
        colEl.appendChild(foot);
        grid.appendChild(colEl);
      });

      sec.appendChild(grid);
      sitesWrap.appendChild(sec);
    });
  }

  function selectScreen(meta) {
    state.selected = meta;
    const res = resolveLiveScreen(meta);
    const live = res.screen;
    state.draftUrls = live && Array.isArray(live.urls) ? live.urls.slice() : [];
    state.draftLabels = Object.assign({}, (live && live.url_labels) ? live.url_labels : {});
    state.draftName = (live && live.name) ? live.name : meta.pos;
    state.draftBadge = (live && live.badge_label) ? live.badge_label : meta.label;
    state.draftPos = (live && live.pos_label) ? live.pos_label : meta.pos;
    state.draftNotes = (live && live.notes) ? live.notes : "";
    state.draftRotate = live ? Number(live.rotate_seconds || 0) : 60;
    state.editingIdx = -1;

    nameInput.value = state.draftName;
    badgeInput.value = state.draftBadge;
    posInput.value = state.draftPos;
    notesInput.value = state.draftNotes;
    rotInput.value = String(state.draftRotate);
    renderRotPresets();

    $("nocwEditor").classList.add("open");
    renderGrid();
    renderEditor();
    $("nocwEditor").scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function renderEditor() {
    if (!state.selected) return;
    const m = state.selected;
    const res = resolveLiveScreen(m);
    const activeIp = res.ip;
    const activeHost = res.hostname;
    const hostData = res.hostData;
    const live = res.screen;

    const dispBadge = state.draftBadge.trim() || (live && live.badge_label) || m.label;
    const dispName = state.draftName.trim() || (live && live.name) || m.pos;
    $("nocwEdTitle").textContent = dispBadge + " — " + dispName;
    $("nocwEdSub").textContent =
      activeHost + " · " + activeIp + ":" + m.port +
      (live && live.output ? " · " + live.output : "") +
      (live && live.paused ? " · ⏸ CARROSSEL PAUSADO" : "");

    $("nocwEdImg").src =
      "http://" + activeIp + ":" + m.port + "/api/screenshot/" + m.screenId + "?t=" + Date.now();

    const pBtn = $("nocwBtnPauseToggle");
    if (live && live.paused) {
      pBtn.textContent = "▶ Retomar";
      pBtn.dataset.act = "resume";
    } else {
      pBtn.textContent = "⏸ Pausar";
      pBtn.dataset.act = "pause";
    }

    $("nocwEdTelemetry").textContent = hostData && hostData.ok
      ? "RAM: " + hostData.ram_used_mb + "/" + hostData.ram_total_mb + " MB | Load: " +
        hostData.load_1m.toFixed(2) + " | Uptime API: " + Math.floor(hostData.uptime_seconds / 60) + " min" +
        (live ? " | Logins: " + live.logins + " | Restarts: " + live.restarts : "")
      : "Host offline ou porta 8765 inacessível.";

    const listEl = $("nocwUrlList");
    listEl.innerHTML = "";
    if (!state.draftUrls.length) {
      const empty = document.createElement("div");
      empty.style.cssText = "font-size:12px;color:#94a3b8;padding:10px;";
      empty.textContent = "Nenhuma URL na lista. Adicione um dashboard abaixo.";
      listEl.appendChild(empty);
      return;
    }

    state.draftUrls.forEach((url, idx) => {
      const wrap = document.createElement("div");
      wrap.className = "nocw-url-row-wrap" + (live && idx === live.url_index ? " current" : "");

      const topRow = document.createElement("div");
      topRow.className = "nocw-url-row-top";

      const idxEl = document.createElement("div");
      idxEl.className = "nocw-url-idx";
      idxEl.textContent = String(idx + 1);
      topRow.appendChild(idxEl);

      const info = document.createElement("div");
      info.className = "nocw-url-info";
      const lblDiv = document.createElement("div");
      lblDiv.className = "nocw-url-label";
      lblDiv.textContent = displayUrlLabel(url, state.draftLabels);
      const rawDiv = document.createElement("div");
      rawDiv.className = "nocw-url-raw";
      rawDiv.textContent = url;
      rawDiv.title = url;
      info.appendChild(lblDiv);
      info.appendChild(rawDiv);
      topRow.appendChild(info);

      const btnGo = document.createElement("button");
      btnGo.type = "button";
      btnGo.className = "nocw-btn sm";
      btnGo.textContent = "▶";
      btnGo.title = "Exibir este dashboard agora na TV";
      btnGo.addEventListener("click", () => sendAction("goto", { index: idx }));
      topRow.appendChild(btnGo);

      const btnEdit = document.createElement("button");
      btnEdit.type = "button";
      btnEdit.className = "nocw-btn sm" + (state.editingIdx === idx ? " accent" : "");
      btnEdit.textContent = "✎";
      btnEdit.title = "Editar apelido e URL deste item";
      btnEdit.addEventListener("click", () => {
        state.editingIdx = (state.editingIdx === idx) ? -1 : idx;
        renderEditor();
      });
      topRow.appendChild(btnEdit);

      const btnUp = document.createElement("button");
      btnUp.type = "button";
      btnUp.className = "nocw-btn sm";
      btnUp.textContent = "↑";
      btnUp.disabled = idx === 0;
      btnUp.addEventListener("click", () => {
        if (idx === 0) return;
        const t = state.draftUrls[idx - 1];
        state.draftUrls[idx - 1] = state.draftUrls[idx];
        state.draftUrls[idx] = t;
        state.editingIdx = -1;
        renderEditor();
      });
      topRow.appendChild(btnUp);

      const btnDn = document.createElement("button");
      btnDn.type = "button";
      btnDn.className = "nocw-btn sm";
      btnDn.textContent = "↓";
      btnDn.disabled = idx === state.draftUrls.length - 1;
      btnDn.addEventListener("click", () => {
        if (idx >= state.draftUrls.length - 1) return;
        const t = state.draftUrls[idx + 1];
        state.draftUrls[idx + 1] = state.draftUrls[idx];
        state.draftUrls[idx] = t;
        state.editingIdx = -1;
        renderEditor();
      });
      topRow.appendChild(btnDn);

      const btnDel = document.createElement("button");
      btnDel.type = "button";
      btnDel.className = "nocw-btn sm danger";
      btnDel.textContent = "✕";
      btnDel.title = "Remover da lista";
      btnDel.addEventListener("click", () => {
        delete state.draftLabels[url];
        state.draftUrls.splice(idx, 1);
        state.editingIdx = -1;
        renderEditor();
      });
      topRow.appendChild(btnDel);

      wrap.appendChild(topRow);

      // Edicao inline do apelido e da URL
      if (state.editingIdx === idx) {
        const edBox = document.createElement("div");
        edBox.className = "nocw-url-edit-box";

        const aInp = document.createElement("input");
        aInp.type = "text";
        aInp.className = "nocw-input";
        aInp.placeholder = "Apelido no card (opcional)";
        aInp.value = state.draftLabels[url] || "";

        const uInp = document.createElement("input");
        uInp.type = "text";
        uInp.className = "nocw-input";
        uInp.placeholder = "http://... ou https://...";
        uInp.value = url;

        const btnApply = document.createElement("button");
        btnApply.type = "button";
        btnApply.className = "nocw-btn sm primary";
        btnApply.textContent = "✓ OK";
        btnApply.addEventListener("click", () => {
          const newUrl = uInp.value.trim();
          const newAlias = aInp.value.trim();
          if (!newUrl.startsWith("http://") && !newUrl.startsWith("https://")) {
            showToast("A URL deve começar com http:// ou https://", "err");
            return;
          }
          delete state.draftLabels[url];
          state.draftUrls[idx] = newUrl;
          if (newAlias) state.draftLabels[newUrl] = newAlias;
          state.editingIdx = -1;
          renderEditor();
          showToast("Item atualizado na lista (clique em Salvar para aplicar).", "ok");
        });

        edBox.appendChild(aInp);
        edBox.appendChild(uInp);
        edBox.appendChild(btnApply);
        wrap.appendChild(edBox);
      }

      listEl.appendChild(wrap);
    });
  }

  function renderSearchResults() {
    const q = searchInput.value.trim().toLowerCase();
    const box = $("nocwSearchResults");
    box.innerHTML = "";
    const filtered = state.dashboards
      .filter((d) => {
        if (!q) return true;
        return (d.title || "").toLowerCase().includes(q) || (d.folderTitle || "").toLowerCase().includes(q);
      })
      .slice(0, 12);

    if (!filtered.length) {
      box.innerHTML = '<div style="font-size:11px;color:#64748b;padding:4px;">Nenhum dashboard encontrado.</div>';
      return;
    }
    filtered.forEach((d) => {
      const item = document.createElement("div");
      item.className = "nocw-sr-item";
      item.innerHTML =
        '<div><strong>' + (d.title || d.uid) + '</strong><div class="nocw-sr-folder">' +
        (d.folderTitle || "Geral") + "</div></div>" +
        '<span style="color:#38bdf8;font-weight:800;">+ Add</span>';
      item.addEventListener("click", () => {
        const fullUrl =
          GRAFANA_BASE.replace(/\/$/, "") +
          d.url +
          "?orgId=1&from=now-5m&to=now&refresh=30s&kiosk=true";
        state.draftUrls.push(fullUrl);
        if (d.title) state.draftLabels[fullUrl] = d.title;
        renderEditor();
        showToast("Adicionado à lista (clique em Salvar para aplicar na TV).", "ok");
      });
      box.appendChild(item);
    });
  }

  searchInput.addEventListener("input", renderSearchResults);

  manualBtn.addEventListener("click", () => {
    const val = manualInput.value.trim();
    const alias = manualAliasInput.value.trim();
    if (!val.startsWith("http://") && !val.startsWith("https://")) {
      showToast("A URL deve começar com http:// ou https://", "err");
      return;
    }
    state.draftUrls.push(val);
    if (alias) state.draftLabels[val] = alias;
    manualInput.value = "";
    manualAliasInput.value = "";
    renderEditor();
    showToast("URL adicionada à lista (clique em Salvar para aplicar).", "ok");
  });

  async function apiPost(ip, port, path, bodyObj) {
    const resp = await fetch("http://" + ip + ":" + port + path, {
      method: "POST",
      headers: { "Content-Type": "text/plain" },
      body: JSON.stringify(bodyObj),
    });
    const data = await resp.json().catch(() => ({}));
    if (resp.status === 401) {
      state.pin = "";
      sessionStorage.removeItem(PIN_STORAGE_KEY);
      updatePinButton();
      throw new Error("PIN inválido! Informe o PIN correto.");
    }
    if (!resp.ok || data.ok === false) {
      throw new Error(data.error || "Erro HTTP " + resp.status);
    }
    return data;
  }

  function sendAction(act, extra) {
    if (!state.selected) return;
    const m = state.selected;
    const activeIp = resolveLiveScreen(m).ip;
    requestPin(async (pin) => {
      try {
        const payload = Object.assign({ pin, action: act }, extra || {});
        const res = await apiPost(activeIp, m.port, "/api/screen/" + m.screenId + "/action", payload);
        showToast("✅ " + (res.message || "Comando enviado!"), "ok");
        await pollHost(activeIp, m.port);
        setTimeout(() => {
          state.shotNonce = Date.now();
          renderGrid();
          renderEditor();
        }, 1800);
      } catch (e) {
        showToast("❌ " + e.message, "err");
      }
    });
  }

  $("nocwEdActions").addEventListener("click", (ev) => {
    const btn = ev.target.closest("button");
    if (!btn) return;
    if (btn.id === "nocwBtnShotNow") {
      if (!state.selected) return;
      const m = state.selected;
      const activeIp = resolveLiveScreen(m).ip;
      $("nocwEdImg").src =
        "http://" + activeIp + ":" + m.port + "/api/screenshot/" + m.screenId + "?force=1&t=" + Date.now();
      showToast("📸 Atualizando print ao vivo...", "ok");
      return;
    }
    if (btn.dataset.act) sendAction(btn.dataset.act);
  });

  $("nocwBtnSave").addEventListener("click", () => {
    if (!state.selected) return;
    if (!state.draftUrls.length) {
      showToast("Adicione ao menos 1 URL antes de salvar.", "err");
      return;
    }
    const m = state.selected;
    const activeIp = resolveLiveScreen(m).ip;
    const rot = parseInt(rotInput.value || "60", 10);
    // Filtra url_labels apenas para URLs presentes na lista atual
    const cleanLabels = {};
    state.draftUrls.forEach((u) => {
      if (state.draftLabels[u] && String(state.draftLabels[u]).trim()) {
        cleanLabels[u] = String(state.draftLabels[u]).trim();
      }
    });
    requestPin(async (pin) => {
      try {
        const res = await apiPost(activeIp, m.port, "/api/screen/" + m.screenId + "/config", {
          pin,
          name: nameInput.value.trim(),
          badge_label: badgeInput.value.trim(),
          pos_label: posInput.value.trim(),
          notes: notesInput.value.trim(),
          url_labels: cleanLabels,
          urls: state.draftUrls,
          rotate_seconds: isNaN(rot) ? 60 : rot,
        });
        showToast("✅ " + (res.message || "Salvo e aplicado!"), "ok");
        await pollHost(activeIp, m.port);
        renderGrid();
        renderEditor();
        setTimeout(() => {
          state.shotNonce = Date.now();
          renderGrid();
          renderEditor();
        }, 2500);
      } catch (e) {
        showToast("❌ " + e.message, "err");
      }
    });
  });

  $("nocwBtnRevert").addEventListener("click", () => {
    if (state.selected) selectScreen(state.selected);
  });

  $("nocwEdClose").addEventListener("click", () => {
    state.selected = null;
    $("nocwEditor").classList.remove("open");
    renderGrid();
  });

  async function pollHost(ip, port) {
    try {
      const ctrl = new AbortController();
      const t = setTimeout(() => ctrl.abort(), 5000);
      const r = await fetch("http://" + ip + ":" + port + "/api/status", { signal: ctrl.signal });
      clearTimeout(t);
      if (r.ok) {
        state.hosts[ip] = await r.json();
      } else {
        state.hosts[ip] = { ok: false };
      }
    } catch (e) {
      state.hosts[ip] = { ok: false };
    }
  }

  async function pollAll(refreshShots) {
    const targets = [];
    const seen = new Set();
    SITES.forEach((site) => {
      site.columns.forEach((c) => {
        [c.topScreen.ip || c.ip, c.botScreen.ip || c.ip].forEach((ip) => {
          if (!seen.has(ip)) {
            seen.add(ip);
            targets.push(pollHost(ip, c.apiPort || 8765));
          }
        });
      });
    });
    await Promise.all(targets);
    if (refreshShots) state.shotNonce = Date.now();
    renderGrid();
    if (state.selected) renderEditor();
  }

  async function loadGrafanaCatalog() {
    try {
      const r = await fetch("/api/search?type=dash-db&limit=500");
      if (r.ok) {
        state.dashboards = await r.json();
        renderSearchResults();
      }
    } catch (e) {
      // Silencioso se usuario nao tiver permissao de busca
    }
  }

  $("nocwBtnRefresh").addEventListener("click", () => {
    showToast("🔄 Atualizando status e prints das 16 TVs (Sorocaba + Barueri)...", "ok");
    pollAll(true);
  });

  updatePinButton();
  renderGrid();
  loadGrafanaCatalog();
  pollAll(true);

  // Atualiza telemetria a cada 12s e miniaturas a cada 36s (com limpeza automatica ao sair da tela)
  let tick = 0;
  const pollTimer = setInterval(() => {
    if (!document.body.contains(root)) {
      clearInterval(pollTimer);
      return;
    }
    tick++;
    pollAll(tick % 3 === 0);
  }, 12000);
  return () => {
    clearInterval(pollTimer);
  };
})();
""".replace("__CATALOG_JSON__", catalog_json).replace("__GRAFANA_BASE__", grafana_json).strip()


def build_dashboard_json(env, uid="alw8fm9", title="VOC - Sorocaba", folder_uid="dg1idf9h7widcf"):
    sites = build_sites_catalog(env)
    grafana_base = env["GRAFANA_BASE_URL"].rstrip("/")
    clean_html = "\n".join(line.strip() for line in HTML_CONTENT.splitlines() if line.strip())
    after_js = build_after_render_js(sites, grafana_base)

    dashboard = {
        "annotations": {"list": []},
        "uid": uid,
        "title": title,
        "tags": ["noc", "vega-sorocaba", "vega-barueri", "videowall", "interativo"],
        "timezone": "browser",
        "schemaVersion": 39,
        "editable": True,
        "fiscalYearStartMonth": 0,
        "graphTooltip": 0,
        "links": [],
        "liveNow": False,
        "refresh": "",
        "time": {"from": "now-6h", "to": "now"},
        "timepicker": {},
        "panels": [
            {
                "id": 1,
                "type": "marcusolsson-dynamictext-panel",
                "datasource": {"type": "datasource", "uid": "-- Mixed --"},
                "title": "",
                "transparent": True,
                "gridPos": {"h": 74, "w": 24, "x": 0, "y": 0},
                "targets": [],
                "options": {
                    "content": clean_html,
                    "defaultContent": clean_html,
                    "editor": {
                        "format": "auto",
                        "language": "html",
                    },
                    "editors": ["styles", "afterRender"],
                    "externalStyles": [],
                    "renderMode": "everyRow",
                    "styles": CSS_STYLES.strip(),
                    "afterRender": after_js,
                    "wrap": False,
                },
            }
        ],
    }
    return {
        "dashboard": dashboard,
        "folderUid": folder_uid,
        "overwrite": True,
        "message": "Atualizacao via Painel_VEGA-NOC_V2: Controlador Interativo das 10 TVs",
    }


def publish_to_grafana(env, payload):
    base = env["GRAFANA_BASE_URL"].rstrip("/")
    token = env.get("GRAFANA_API_TOKEN", "").strip()
    admin_u = env.get("GRAFANA_ADMIN_USER", "").strip()
    admin_p = env.get("GRAFANA_ADMIN_PASSWORD", "").strip()

    data_bytes = json.dumps(payload).encode("utf-8")
    if token:
        req = urllib.request.Request(
            base + "/api/dashboards/db",
            data=data_bytes,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + token,
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read().decode("utf-8"))

    if admin_u and admin_p:
        cj = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        login_req = urllib.request.Request(
            base + "/login",
            data=json.dumps({"user": admin_u, "password": admin_p}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(login_req, timeout=10) as r:
            if r.status != 200:
                raise RuntimeError("Login Grafana falhou: HTTP {}".format(r.status))
        post_req = urllib.request.Request(
            base + "/api/dashboards/db",
            data=data_bytes,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(post_req, timeout=15) as r:
            return r.status, json.loads(r.read().decode("utf-8"))

    raise RuntimeError(
        "Defina GRAFANA_API_TOKEN ou GRAFANA_ADMIN_USER/GRAFANA_ADMIN_PASSWORD no .env para publicar."
    )


def main():
    p = argparse.ArgumentParser(description="Build/Publish Grafana Interactive Video Wall Dashboard")
    p.add_argument("--env", default=None)
    p.add_argument("--uid", default="alw8fm9")
    p.add_argument("--title", default="VOC - Sorocaba")
    p.add_argument("--folder-uid", default="dg1idf9h7widcf")
    p.add_argument("--export-json", default=None, help="Exporta JSON do dashboard (sem publicar)")
    p.add_argument("--publish", action="store_true", help="Publica direto no Grafana via API")
    args = p.parse_args()

    env = load_env(resolve_env_path(args.env))
    payload = build_dashboard_json(env, uid=args.uid, title=args.title, folder_uid=args.folder_uid)

    if args.export_json:
        out_p = pathlib.Path(args.export_json)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(payload["dashboard"], indent=2, ensure_ascii=False), encoding="utf-8")
        print("JSON exportado:", out_p)

    if args.publish:
        status, res = publish_to_grafana(env, payload)
        print("PUBLICADO NO GRAFANA:", status, res)


if __name__ == "__main__":
    main()
