#!/usr/bin/env python3
"""Servidor local leve para transformar um tablet Android antigo em Deck + Monitor para macOS."""

import ctypes
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
TEMP_BIN = os.path.join(BASE_DIR, "temp_sensor")
TEMP_SRC = os.path.join(BASE_DIR, "temp_sensor.c")
MEDIA_BIN = os.path.join(BASE_DIR, "media_key")
MEDIA_SRC = os.path.join(BASE_DIR, "media_key.m")

DEFAULT_PORT = int(os.environ.get("DECK_PORT", "8765"))


def resolve_config_path():
    """Resolve onde fica o buttons.json (env > app empacotado > pasta do projeto)."""
    env_path = os.environ.get("DECK_CONFIG")
    if env_path:
        return env_path
    default_cfg = os.path.join(BASE_DIR, "buttons.json")
    if getattr(sys, "frozen", False):
        cfg_dir = os.path.expanduser("~/Library/Application Support/MacTabletDeck")
        cfg_path = os.path.join(cfg_dir, "buttons.json")
        os.makedirs(cfg_dir, exist_ok=True)
        if not os.path.exists(cfg_path) and os.path.exists(default_cfg):
            shutil.copyfile(default_cfg, cfg_path)
        return cfg_path
    return default_cfg


CONFIG_PATH = resolve_config_path()
WEATHER_TTL_SEC = 900  # 15 minutos

# --- Leitura de CPU via Mach host_statistics (sem sudo / sem top) ---
_LIBC = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
_HOST_CPU_LOAD_INFO = 3
_HOST_CPU_LOAD_INFO_COUNT = 4


class _CpuLoadInfo(ctypes.Structure):
    _fields_ = [("cpu_ticks", ctypes.c_uint32 * 4)]


def read_cpu_ticks():
    info = _CpuLoadInfo()
    count = ctypes.c_uint32(_HOST_CPU_LOAD_INFO_COUNT)
    kr = _LIBC.host_statistics(
        _LIBC.mach_host_self(),
        _HOST_CPU_LOAD_INFO,
        ctypes.byref(info),
        ctypes.byref(count),
    )
    if kr != 0:
        return None
    return tuple(info.cpu_ticks)


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.3)
        s.connect(("1.1.1.1", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def ensure_binary(bin_path, src_path, frameworks):
    if os.path.exists(bin_path):
        return True
    if not os.path.exists(src_path):
        return False
    cmd = ["clang", "-O2"]
    for fw in frameworks:
        cmd.extend(["-framework", fw])
    cmd.extend([src_path, "-o", bin_path])
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=15)
        return True
    except Exception:
        return False


def ensure_temp_binary():
    return ensure_binary(TEMP_BIN, TEMP_SRC, ["IOKit", "CoreFoundation"])


def ensure_media_binary():
    return ensure_binary(MEDIA_BIN, MEDIA_SRC, ["Cocoa"])


def read_temperatures():
    if not ensure_temp_binary():
        return {"cpu_c": None, "cpu_max_c": None, "ssd_c": None, "battery_c": None}
    try:
        res = subprocess.run([TEMP_BIN], capture_output=True, text=True, timeout=3)
        if res.returncode != 0 or not res.stdout.strip():
            return {"cpu_c": None, "cpu_max_c": None, "ssd_c": None, "battery_c": None}
        data = json.loads(res.stdout)
        sensors = data.get("sensors", [])
        die_vals = []
        nand_vals = []
        bat_vals = []
        for s in sensors:
            name = s.get("name", "")
            val = s.get("c")
            if val is None:
                continue
            low = name.lower()
            if "tcal" in low:
                continue
            if "tdie" in low:
                die_vals.append(val)
            elif "nand" in low:
                nand_vals.append(val)
            elif "battery" in low:
                bat_vals.append(val)

        return {
            "cpu_c": round(sum(die_vals) / len(die_vals), 1) if die_vals else data.get("avg_c"),
            "cpu_max_c": round(max(die_vals), 1) if die_vals else data.get("max_c"),
            "ssd_c": round(sum(nand_vals) / len(nand_vals), 1) if nand_vals else None,
            "battery_c": round(sum(bat_vals) / len(bat_vals), 1) if bat_vals else None,
        }
    except Exception:
        return {"cpu_c": None, "cpu_max_c": None, "ssd_c": None, "battery_c": None}


def read_ram_stats():
    try:
        mem_bytes = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip())
        vm_out = subprocess.check_output(["vm_stat"], text=True)
        page_match = re.search(r"page size of (\d+) bytes", vm_out)
        page_size = int(page_match.group(1)) if page_match else 16384

        def grab(label):
            m = re.search(rf"{re.escape(label)}:\s+(\d+)", vm_out)
            return int(m.group(1)) if m else 0

        active = grab("Pages active")
        wired = grab("Pages wired down")
        compressed = grab("Pages occupied by compressor")
        used_bytes = (active + wired + compressed) * page_size
        total_gb = round(mem_bytes / (1024 ** 3), 1)
        used_gb = round(used_bytes / (1024 ** 3), 1)
        pct = round(min(100.0, (used_bytes / mem_bytes) * 100.0), 1) if mem_bytes else 0.0
        return {"used_gb": used_gb, "total_gb": total_gb, "pct": pct}
    except Exception:
        return {"used_gb": 0.0, "total_gb": 0.0, "pct": 0.0}


def read_uptime_and_load():
    load_str = "0.00"
    uptime_str = "-"
    try:
        load_raw = subprocess.check_output(["sysctl", "-n", "vm.loadavg"], text=True).strip()
        parts = load_raw.strip("{} ").split()
        if parts:
            load_str = parts[0]
    except Exception:
        pass
    try:
        boot_raw = subprocess.check_output(["sysctl", "-n", "kern.boottime"], text=True)
        m = re.search(r"sec = (\d+)", boot_raw)
        if m:
            elapsed = max(0, int(time.time()) - int(m.group(1)))
            days = elapsed // 86400
            hours = (elapsed % 86400) // 3600
            mins = (elapsed % 3600) // 60
            if days > 0:
                uptime_str = f"{days}d {hours}h {mins}m"
            else:
                uptime_str = f"{hours}h {mins}m"
    except Exception:
        pass
    return load_str, uptime_str


def _is_running(proc_name):
    try:
        res = subprocess.run(["pgrep", "-x", proc_name], capture_output=True, timeout=1.5)
        return res.returncode == 0
    except Exception:
        return False


def _run_osascript(script, timeout=2.5):
    try:
        res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return ""


def _read_volume_settings():
    out = _run_osascript("get volume settings", timeout=1.5)
    vol = None
    muted = False
    if out:
        m_vol = re.search(r"output volume:(\d+)", out)
        if m_vol:
            vol = int(m_vol.group(1))
        m_mut = re.search(r"output muted:(true|false)", out)
        if m_mut:
            muted = (m_mut.group(1) == "true")
    return vol, muted


def read_now_playing():
    vol, muted = _read_volume_settings()
    base = {
        "active": False,
        "playing": False,
        "title": "Nada em reprodução",
        "artist": "Toque Play para iniciar",
        "source": "",
        "volume": vol,
        "muted": muted,
    }

    if _is_running("Spotify"):
        out = _run_osascript(
            'tell application "Spotify"\n'
            '  set st to player state as string\n'
            '  if st is "stopped" then return "stopped|||"\n'
            '  return st & "|||" & (name of current track) & "|||" & (artist of current track) & "|||" & (album of current track)\n'
            'end tell'
        )
        if out:
            parts = out.split("|||")
            st = parts[0] if len(parts) > 0 else "stopped"
            if st != "stopped" and len(parts) >= 3 and parts[1]:
                return {
                    "active": True,
                    "playing": (st == "playing"),
                    "title": parts[1],
                    "artist": parts[2] + (f" · {parts[3]}" if len(parts) > 3 and parts[3] else ""),
                    "source": "Spotify",
                    "volume": vol,
                    "muted": muted,
                }

    if _is_running("Music"):
        out = _run_osascript(
            'tell application "Music"\n'
            '  set st to player state as string\n'
            '  if st is "stopped" then return "stopped|||"\n'
            '  return st & "|||" & (name of current track) & "|||" & (artist of current track) & "|||" & (album of current track)\n'
            'end tell'
        )
        if out:
            parts = out.split("|||")
            st = parts[0] if len(parts) > 0 else "stopped"
            if st != "stopped" and len(parts) >= 3 and parts[1]:
                return {
                    "active": True,
                    "playing": (st == "playing"),
                    "title": parts[1],
                    "artist": parts[2] + (f" · {parts[3]}" if len(parts) > 3 and parts[3] else ""),
                    "source": "Apple Music",
                    "volume": vol,
                    "muted": muted,
                }

    if _is_running("Google Chrome"):
        out = _run_osascript(
            'tell application "Google Chrome"\n'
            '  if (count of windows) is 0 then return ""\n'
            '  repeat with w in windows\n'
            '    repeat with t in tabs of w\n'
            '      set u to URL of t\n'
            '      if u contains "youtube.com/watch" or u contains "music.youtube.com" or u contains "open.spotify.com" or u contains "soundcloud.com" or u contains "twitch.tv" then\n'
            '        return (title of t) & "|||" & u\n'
            '      end if\n'
            '    end repeat\n'
            '  end repeat\n'
            'end tell'
        )
        if out and "|||" in out:
            title_raw, url_raw = out.split("|||", 1)
            title = re.sub(r"\s*[-–]\s*(YouTube Music|YouTube|Spotify).*$", "", title_raw).strip()
            src = "YouTube Music" if "music.youtube.com" in url_raw else ("Spotify Web" if "spotify.com" in url_raw else "YouTube · Chrome")
            if title:
                return {
                    "active": True,
                    "playing": True,
                    "title": title,
                    "artist": src,
                    "source": "Chrome",
                    "volume": vol,
                    "muted": muted,
                }

    if _is_running("Safari"):
        out = _run_osascript(
            'tell application "Safari"\n'
            '  if (count of windows) is 0 then return ""\n'
            '  repeat with w in windows\n'
            '    repeat with t in tabs of w\n'
            '      set u to URL of t\n'
            '      if u contains "youtube.com/watch" or u contains "music.youtube.com" or u contains "open.spotify.com" then\n'
            '        return (name of t) & "|||" & u\n'
            '      end if\n'
            '    end repeat\n'
            '  end repeat\n'
            'end tell'
        )
        if out and "|||" in out:
            title_raw, url_raw = out.split("|||", 1)
            title = re.sub(r"\s*[-–]\s*(YouTube Music|YouTube|Spotify).*$", "", title_raw).strip()
            src = "YouTube · Safari" if "youtube" in url_raw else "Safari"
            if title:
                return {
                    "active": True,
                    "playing": True,
                    "title": title,
                    "artist": src,
                    "source": "Safari",
                    "volume": vol,
                    "muted": muted,
                }

    return base


class TelemetryCache:
    def __init__(self):
        self._lock = threading.Lock()
        self._prev_ticks = read_cpu_ticks()
        self._metrics = {
            "cpu_pct": 0.0,
            "ram": read_ram_stats(),
            "disk": self._read_disk(),
            "temps": read_temperatures(),
            "load": "0.00",
            "uptime": "-",
            "hostname": socket.gethostname(),
            "updated_at": int(time.time()),
        }
        self._media = {
            "active": False,
            "playing": False,
            "title": "Nada em reprodução",
            "artist": "Toque Play para iniciar",
            "source": "",
            "volume": None,
            "muted": False,
        }
        self._weather = None
        self._weather_ts = 0

    @staticmethod
    def _read_disk():
        du = shutil.disk_usage("/")
        total_gb = round(du.total / (1024 ** 3), 0)
        used_gb = round(du.used / (1024 ** 3), 0)
        pct = round((du.used / du.total) * 100.0, 1) if du.total else 0.0
        return {"used_gb": used_gb, "total_gb": total_gb, "pct": pct}

    def start(self):
        with self._lock:
            if getattr(self, "_thread", None) is not None:
                return
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def _loop(self):
        tick_counter = 0
        while True:
            time.sleep(2.0)
            cur_ticks = read_cpu_ticks()
            cpu_pct = self._metrics["cpu_pct"]
            if cur_ticks and self._prev_ticks:
                d = [b - a for a, b in zip(self._prev_ticks, cur_ticks)]
                tot = sum(d)
                if tot > 0:
                    used = d[0] + d[1] + d[3]
                    cpu_pct = round(100.0 * used / tot, 1)
            self._prev_ticks = cur_ticks

            ram = read_ram_stats()
            load_str, uptime_str = read_uptime_and_load()
            temps = self._metrics["temps"]
            disk = self._metrics["disk"]

            if tick_counter % 2 == 0:
                temps = read_temperatures()
            if tick_counter % 15 == 0:
                disk = self._read_disk()
            media = read_now_playing()

            with self._lock:
                self._metrics = {
                    "cpu_pct": cpu_pct,
                    "ram": ram,
                    "disk": disk,
                    "temps": temps,
                    "load": load_str,
                    "uptime": uptime_str,
                    "hostname": socket.gethostname(),
                    "updated_at": int(time.time()),
                }
                self._media = media
            tick_counter += 1

    def get_metrics(self):
        with self._lock:
            return dict(self._metrics)

    def get_media(self):
        with self._lock:
            return dict(self._media)

    def get_weather(self):
        now = time.time()
        with self._lock:
            if self._weather and (now - self._weather_ts) < WEATHER_TTL_SEC:
                return self._weather

        cfg = load_config().get("weather", {})
        lat = cfg.get("latitude", 38.7117)
        lon = cfg.get("longitude", -9.2422)
        label = cfg.get("label", "Linda-a-Velha, Oeiras")

        url = (
            f"https://api.open-meteo.com/v1/forecast?"
            f"latitude={lat}&longitude={lon}"
            f"&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m"
            f"&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
            f"&timezone=Europe%2FLisbon&forecast_days=14"
        )
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "MacTabletDeck/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            parsed = _format_weather(raw, label)
            with self._lock:
                self._weather = parsed
                self._weather_ts = now
            return parsed
        except Exception as exc:
            with self._lock:
                if self._weather:
                    return self._weather
            return {
                "ok": False,
                "location": label,
                "error": str(exc),
                "current": None,
                "daily": [],
            }


_WMO_MAP = {
    0: ("Céu limpo", "\u2600"),
    1: ("Poucas nuvens", "\u2600"),
    2: ("Parcialmente nublado", "\u26c5"),
    3: ("Nublado", "\u2601"),
    45: ("Nevoeiro", "\u2601"),
    48: ("Nevoeiro", "\u2601"),
    51: ("Chuvisco leve", "\u2614"),
    53: ("Chuvisco", "\u2614"),
    55: ("Chuvisco forte", "\u2614"),
    61: ("Chuva fraca", "\u2614"),
    63: ("Chuva moderada", "\u2614"),
    65: ("Chuva forte", "\u2614"),
    56: ("Chuva gelada", "\u2614"),
    57: ("Chuva gelada", "\u2614"),
    66: ("Chuva gelada", "\u2614"),
    67: ("Chuva gelada", "\u2614"),
    71: ("Neve fraca", "\u2744"),
    73: ("Neve", "\u2744"),
    75: ("Neve forte", "\u2744"),
    77: ("Grãos de neve", "\u2744"),
    85: ("Aguaceiros de neve", "\u2744"),
    86: ("Aguaceiros de neve", "\u2744"),
    80: ("Aguaceiros", "\u2614"),
    81: ("Aguaceiros", "\u2614"),
    82: ("Aguaceiros fortes", "\u26c8"),
    95: ("Trovoada", "\u26a1"),
    96: ("Trovoada", "\u26a1"),
    99: ("Trovoada", "\u26a1"),
}


def _wmo_info(code):
    return _WMO_MAP.get(code, ("Variável", "\u2601"))


def _format_weather(raw, label):
    cur = raw.get("current", {})
    daily = raw.get("daily", {})
    cur_code = cur.get("weather_code", 0)
    desc, icon = _wmo_info(cur_code)

    days_out = []
    dates = daily.get("time", [])
    codes = daily.get("weather_code", [])
    tmax = daily.get("temperature_2m_max", [])
    tmin = daily.get("temperature_2m_min", [])
    pprob = daily.get("precipitation_probability_max", [])
    for idx in range(min(14, len(dates))):
        d_code = codes[idx] if idx < len(codes) else 0
        d_desc, d_icon = _wmo_info(d_code)
        days_out.append({
            "date": dates[idx],
            "code": d_code,
            "desc": d_desc,
            "icon": d_icon,
            "max_c": round(tmax[idx], 1) if idx < len(tmax) else None,
            "min_c": round(tmin[idx], 1) if idx < len(tmin) else None,
            "precip_pct": int(pprob[idx]) if idx < len(pprob) and pprob[idx] is not None else None,
        })

    return {
        "ok": True,
        "location": label,
        "current": {
            "temp_c": round(cur.get("temperature_2m", 0), 1),
            "feels_c": round(cur.get("apparent_temperature", 0), 1),
            "humidity": cur.get("relative_humidity_2m"),
            "wind_kmh": round(cur.get("wind_speed_10m", 0), 0),
            "code": cur_code,
            "desc": desc,
            "icon": icon,
        },
        "daily": days_out,
        "updated_at": int(time.time()),
    }


def _app_exists(app_name):
    candidates = [
        f"/Applications/{app_name}.app",
        os.path.expanduser(f"~/Applications/{app_name}.app"),
        f"/System/Applications/{app_name}.app",
    ]
    return any(os.path.exists(p) for p in candidates)


def _run_single_target(spec):
    kind = spec.get("type")
    target = spec.get("target", "")

    if kind == "app":
        if not _app_exists(target):
            return False, f"App não encontrado: {target}"
        res = subprocess.run(["open", "-a", target], capture_output=True, text=True, timeout=5)
        return res.returncode == 0, f"Abrindo {target}"

    if kind == "cli_terminal":
        resolved = target if os.path.exists(target) else shutil.which(target)
        if not resolved:
            return False, f"CLI não encontrado: {target}"
        safe_cmd = resolved.replace('"', '\\"')
        script = f'tell application "Terminal"\nactivate\ndo script "{safe_cmd}"\nend tell'
        res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=5)
        return res.returncode == 0, f"Terminal: {os.path.basename(resolved)}"

    if kind == "url":
        res = subprocess.run(["open", target], capture_output=True, text=True, timeout=5)
        return res.returncode == 0, f"Abrindo link"

    if kind == "osascript":
        script = spec.get("script", "")
        res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=5)
        return res.returncode == 0, spec.get("label", "Executado")

    if kind == "media_key":
        key = spec.get("key", "play_pause")
        app_cmd = {"play_pause": "playpause", "next": "next track", "prev": "previous track"}.get(key, "playpause")
        label_map = {"play_pause": "Play / Pause", "next": "Próxima faixa", "prev": "Faixa anterior"}
        if _is_running("Spotify"):
            _run_osascript(f'tell application "Spotify" to {app_cmd}')
            return True, label_map.get(key, "Mídia")
        if _is_running("Music"):
            _run_osascript(f'tell application "Music" to {app_cmd}')
            return True, label_map.get(key, "Mídia")
        if ensure_media_binary():
            res = subprocess.run([MEDIA_BIN, key], capture_output=True, text=True, timeout=3)
            return res.returncode == 0, label_map.get(key, "Mídia")
        return False, "Player não disponível"

    return False, f"Tipo desconhecido: {kind}"


def execute_action(action_id):
    cfg = load_config()
    all_items = cfg.get("buttons", []) + cfg.get("quick_actions", [])
    item = next((x for x in all_items if x.get("id") == action_id), None)
    if not item:
        return False, "Ação não encontrada"

    if item.get("type") == "multi":
        for candidate in item.get("targets", []):
            ok, msg = _run_single_target(candidate)
            if ok:
                return True, msg
        return False, f"Nenhum alvo disponível para {item.get('label', action_id)}"

    return _run_single_target(item)


TELEMETRY = TelemetryCache()


class DeckHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Mantém log limpo no terminal
        pass

    def _send_json(self, payload, status=HTTPStatus.OK):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, content_type, cache_control="no-store"):
        with open(path, "rb") as f:
            body = f.read()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache_control)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/" or path == "/index.html":
            self._send_file(os.path.join(STATIC_DIR, "index.html"), "text/html; charset=utf-8")
        elif path.startswith("/icons/") and path.endswith(".png"):
            filename = os.path.basename(path)
            icon_path = os.path.join(STATIC_DIR, "icons", filename)
            if os.path.isfile(icon_path):
                self._send_file(icon_path, "image/png", cache_control="public, max-age=86400")
            else:
                self.send_error(HTTPStatus.NOT_FOUND, "Icon not found")
        elif path == "/api/config":
            self._send_json(load_config())
        elif path == "/api/metrics":
            self._send_json(TELEMETRY.get_metrics())
        elif path == "/api/media":
            self._send_json(TELEMETRY.get_media())
        elif path == "/api/weather":
            self._send_json(TELEMETRY.get_weather())
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self):
        path = self.path.split("?")[0]
        if path != "/api/action":
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json({"ok": False, "message": "JSON inválido"}, status=HTTPStatus.BAD_REQUEST)
            return

        action_id = data.get("id", "")
        ok, msg = execute_action(action_id)
        self._send_json({"ok": ok, "message": msg})


class _DeckServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


_SERVER_LOCK = threading.Lock()
_HTTPD = None
_SERVER_THREAD = None
_SERVER_PORT = None


def _build_urls(port):
    return {
        "local": f"http://127.0.0.1:{port}",
        "lan": f"http://{get_local_ip()}:{port}",
    }


def start_server(port=None, host="0.0.0.0"):
    """Inicia o servidor HTTP em thread daemon. Idempotente; nunca levanta OSError."""
    global _HTTPD, _SERVER_THREAD, _SERVER_PORT
    if port is None:
        port = DEFAULT_PORT
    with _SERVER_LOCK:
        if _HTTPD is not None:
            return {"ok": True, "port": _SERVER_PORT, "urls": _build_urls(_SERVER_PORT)}
        try:
            httpd = _DeckServer((host, port), DeckHandler)
        except OSError as exc:
            if exc.errno in (48, 98):
                msg = f"Porta {port} já está em uso"
            else:
                msg = f"Não foi possível iniciar o servidor na porta {port}: {exc.strerror or exc}"
            return {"ok": False, "error": msg}
        TELEMETRY.start()
        ensure_temp_binary()
        ensure_media_binary()
        thread = threading.Thread(target=httpd.serve_forever, name="deck-http", daemon=True)
        thread.start()
        _HTTPD, _SERVER_THREAD, _SERVER_PORT = httpd, thread, port
        return {"ok": True, "port": port, "urls": _build_urls(port)}


def stop_server():
    """Para o servidor HTTP (seguro se já parado)."""
    global _HTTPD, _SERVER_THREAD, _SERVER_PORT
    with _SERVER_LOCK:
        httpd, thread = _HTTPD, _SERVER_THREAD
        _HTTPD = _SERVER_THREAD = _SERVER_PORT = None
    if httpd is None:
        return
    httpd.shutdown()
    httpd.server_close()
    if thread is not None:
        thread.join(timeout=3)


def is_running():
    with _SERVER_LOCK:
        return _HTTPD is not None


def get_status():
    with _SERVER_LOCK:
        running = _HTTPD is not None
        port = _SERVER_PORT
    m = TELEMETRY.get_metrics()
    return {
        "running": running,
        "port": port,
        "urls": _build_urls(port) if running else None,
        "metrics": {
            "cpu_pct": m.get("cpu_pct"),
            "cpu_temp_c": (m.get("temps") or {}).get("cpu_c"),
            "ram_pct": (m.get("ram") or {}).get("pct"),
        },
    }


def main():
    result = start_server()
    if not result["ok"]:
        print(result["error"])
        sys.exit(1)
    urls = result["urls"]
    print("==================================================")
    print(" Mac Tablet Deck ativo!")
    print(f" No Mac (teste):   {urls['local']}")
    print(f" No Galaxy SM-T110: {urls['lan']}")
    print(" Pressione Ctrl+C para encerrar.")
    print("==================================================")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nEncerrando Mac Tablet Deck...")
        stop_server()


if __name__ == "__main__":
    main()
