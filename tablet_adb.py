"""Abre a página do deck no tablet Android pelo adb (cabo USB com depuração USB ativa).

Usa o mesmo comando que se corria à mão:
    adb shell am start -a android.intent.action.VIEW -d "http://<ip-do-mac>:8765/index.html"
"""
import glob
import json
import os
import shutil
import subprocess

# Com o mesmo id de aplicação, o browser do Android reutiliza o mesmo separador
# em vez de abrir um novo de cada vez.
_BROWSER_APP_ID = "mac-tablet-deck"

_CANDIDATES = [
    "/opt/homebrew/bin/adb",
    "/usr/local/bin/adb",
    os.path.expanduser("~/Library/Android/sdk/platform-tools/adb"),
]


def find_adb():
    """Caminho do adb, ou None. O app aberto pelo Finder não herda o PATH do terminal."""
    found = shutil.which("adb")
    if found:
        return found
    for path in _CANDIDATES + sorted(glob.glob("/opt/homebrew/Caskroom/android-platform-tools/*/platform-tools/adb")):
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def _run(adb, args, timeout=15):
    return subprocess.run([adb] + args, capture_output=True, text=True, timeout=timeout)


def devices(adb=None):
    """Lista [(serial, estado)] dos aparelhos ligados. Estado: device, unauthorized, offline…"""
    adb = adb or find_adb()
    if not adb:
        return []
    try:
        out = _run(adb, ["devices"]).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    res = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            res.append((parts[0], parts[1]))
    return res


def ready_device(adb=None):
    """Serial do primeiro aparelho pronto (autorizado), ou None."""
    for serial, state in devices(adb):
        if state == "device":
            return serial
    return None


def open_url(url):
    """Abre url no browser do tablet. Devolve {"ok": bool, "error"?: str, "serial"?: str}."""
    adb = find_adb()
    if not adb:
        return {"ok": False, "error": "O adb não está instalado neste Mac.\n\n"
                                      "Instale com: brew install android-platform-tools"}
    devs = devices(adb)
    ready = [s for s, st in devs if st == "device"]
    if not ready:
        if any(st == "unauthorized" for _, st in devs):
            return {"ok": False, "error": "O tablet está ligado mas não autorizou este Mac.\n\n"
                                          "Desbloqueie o tablet e aceite o pedido \"Permitir depuração USB\"."}
        return {"ok": False, "error": "Nenhum tablet ligado por USB.\n\n"
                                      "Ligue o cabo e confirme que a Depuração USB está ativa "
                                      "(Definições › Opções do programador)."}
    serial = ready[0]
    try:
        p = _run(adb, ["-s", serial, "shell", "am", "start",
                       "-a", "android.intent.action.VIEW",
                       "-d", url,
                       "--es", "com.android.browser.application_id", _BROWSER_APP_ID])
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "error": f"O adb não respondeu: {e}"}
    out = (p.stdout or "") + (p.stderr or "")
    if p.returncode != 0 or "Error" in out:
        return {"ok": False, "error": "O tablet recusou abrir a página:\n\n" + out.strip()[:400]}
    return {"ok": True, "serial": serial}


# --- Estado: último endereço enviado e opção de reabrir quando o IP muda ---

def _state_path(config_dir):
    return os.path.join(config_dir, "tablet.json")


def load_state(config_dir):
    try:
        with open(_state_path(config_dir), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            return {"auto": d.get("auto", True) is not False, "last_url": d.get("last_url")}
    except (OSError, ValueError):
        pass
    return {"auto": True, "last_url": None}


def save_state(config_dir, state):
    try:
        os.makedirs(config_dir, exist_ok=True)
        tmp = _state_path(config_dir) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"auto": bool(state.get("auto", True)), "last_url": state.get("last_url")}, f)
        os.replace(tmp, _state_path(config_dir))
    except OSError:
        pass
