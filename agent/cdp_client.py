#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cliente leve Chrome DevTools Protocol (CDP) em Python 3.6+ stdlib pura.
Zero dependencias externas (compativel com Rocky Linux 8.10 e Raspberry Pi OS).
"""

import base64
import json
import os
import socket
import struct
import urllib.request


def _recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Conexao WebSocket encerrada inesperadamente")
        buf.extend(chunk)
    return bytes(buf)


def list_tabs(port, host="127.0.0.1", timeout=5):
    url = "http://{}:{}/json".format(host, port)
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def get_version(port, host="127.0.0.1", timeout=5):
    url = "http://{}:{}/json/version".format(host, port)
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def close_tab(port, tab_id, host="127.0.0.1", timeout=5):
    url = "http://{}:{}/json/close/{}".format(host, port, tab_id)
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def new_tab(port, target_url="about:blank", host="127.0.0.1", timeout=5):
    url = "http://{}:{}/json/new?{}".format(host, port, target_url)
    req = urllib.request.Request(url, method="PUT")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))


def _ws_send_frame(sock, opcode, payload_bytes):
    length = len(payload_bytes)
    mask = os.urandom(4)
    header = bytearray([0x80 | (opcode & 0x0F)])
    if length <= 125:
        header.append(0x80 | length)
    elif length <= 65535:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    header.extend(mask)
    masked = bytearray(b ^ mask[i & 3] for i, b in enumerate(payload_bytes))
    sock.sendall(bytes(header) + bytes(masked))


def _ws_recv_message(sock):
    chunks = []
    while True:
        hdr = _recv_exact(sock, 2)
        fin = (hdr[0] & 0x80) != 0
        opcode = hdr[0] & 0x0F
        masked = (hdr[1] & 0x80) != 0
        plen = hdr[1] & 0x7F

        if plen == 126:
            plen = struct.unpack("!H", _recv_exact(sock, 2))[0]
        elif plen == 127:
            plen = struct.unpack("!Q", _recv_exact(sock, 8))[0]

        mask_key = _recv_exact(sock, 4) if masked else None
        payload = _recv_exact(sock, plen) if plen else b""
        if mask_key:
            payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))

        if opcode == 0x8:  # Close
            raise ConnectionError("WebSocket fechado pelo Chromium")
        if opcode == 0x9:  # Ping -> responde Pong
            _ws_send_frame(sock, 0xA, payload)
            continue
        if opcode == 0xA:  # Pong
            continue

        chunks.append(payload)
        if fin:
            return b"".join(chunks)


def _parse_ws_url(ws_url):
    # Exemplo: ws://127.0.0.1:9222/devtools/page/ABC123
    rest = ws_url.split("://", 1)[1]
    hostport, path = rest.split("/", 1)
    if ":" in hostport:
        host, port_s = hostport.split(":", 1)
        port = int(port_s)
    else:
        host, port = hostport, 80
    return host, port, "/" + path


def cdp_call(ws_url, method, params=None, timeout=15):
    host, port, path = _parse_ws_url(ws_url)
    sock = socket.create_connection((host, port), timeout=timeout)
    sock.settimeout(timeout)
    try:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            "GET {path} HTTP/1.1\r\n"
            "Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).format(path=path, host=host, port=port, key=key)
        sock.sendall(req.encode("ascii"))

        # Le cabecalho HTTP ate \r\n\r\n
        header_buf = bytearray()
        while b"\r\n\r\n" not in header_buf:
            b = sock.recv(1)
            if not b:
                raise ConnectionError("Handshake HTTP WebSocket interrompido")
            header_buf.extend(b)
            if len(header_buf) > 16384:
                raise ValueError("Cabecalho WebSocket excedeu limite")

        status_line = header_buf.split(b"\r\n", 1)[0].decode("latin1", errors="replace")
        if "101" not in status_line:
            raise ConnectionError("Handshake WebSocket recusado: {}".format(status_line))

        req_id = 1
        msg = {"id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        _ws_send_frame(sock, 0x1, json.dumps(msg).encode("utf-8"))

        # Ignora eventos assincronos ate chegar a resposta com id == req_id
        for _ in range(50):
            raw = _ws_recv_message(sock)
            data = json.loads(raw.decode("utf-8", errors="replace"))
            if data.get("id") == req_id:
                return data
        raise TimeoutError("Resposta CDP nao recebida para metodo {}".format(method))
    finally:
        try:
            sock.close()
        except Exception:
            pass


def eval_js(ws_url, expression, timeout=15):
    res = cdp_call(
        ws_url,
        "Runtime.evaluate",
        {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": True,
        },
        timeout=timeout,
    )
    return res.get("result", {}).get("result", {}).get("value")


def navigate(ws_url, url, timeout=15):
    return cdp_call(ws_url, "Page.navigate", {"url": url}, timeout=timeout)


def capture_screenshot(ws_url, fmt="png", quality=None, timeout=20):
    params = {"format": fmt, "fromSurface": True}
    if fmt == "jpeg" and quality is not None:
        params["quality"] = int(quality)
    res = cdp_call(
        ws_url,
        "Page.captureScreenshot",
        params,
        timeout=timeout,
    )
    b64 = res.get("result", {}).get("data")
    if not b64:
        return None
    return base64.b64decode(b64)
