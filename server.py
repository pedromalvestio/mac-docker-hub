#!/usr/bin/env python3
"""Servidor local leve para transformar um tablet Android antigo em Deck + Monitor para macOS."""

import ctypes
import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zoneinfo
import datetime
from collections import OrderedDict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import buttons_editor
import calendar_ics
import outlook_notifs
import script_host
import settings_store

BASE_DIR = (sys._MEIPASS if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")
            else os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "static")
# Ícone da app (gerado a partir de assets/AppIcon.icns) servido como favicon
_APP_ICON_ROUTES = {
    "/favicon.ico": "icon-32.png",
    "/favicon-32.png": "icon-32.png",
    "/favicon-64.png": "icon-64.png",
    "/apple-touch-icon.png": "icon-192.png",
    "/apple-touch-icon-precomposed.png": "icon-192.png",
}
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
SETTINGS = settings_store.SettingsStore(os.path.dirname(CONFIG_PATH), CONFIG_PATH)
outlook_notifs.set_tz_provider(SETTINGS.tzinfo)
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


_ROTATION_VER = 0


def config_version():
    """Muda quando o buttons.json é gravado ou a rotação do Modo Auto muda
    (o tablet volta a pedir /api/config)."""
    try:
        mtime = int(os.path.getmtime(CONFIG_PATH) * 1000)
    except OSError:
        mtime = 0
    return "%d-%d" % (mtime, _ROTATION_VER)


def public_config():
    """buttons.json + a rotação do Modo Auto (só essa chave das Preferências)."""
    cfg = load_config()
    cfg["rotation"] = SETTINGS.get().get("rotation", settings_store.DEFAULT_ROTATION)
    return cfg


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
    if getattr(sys, "frozen", False):
        return False  # app empacotado: nunca compila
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
    """AppleScript no osascript permanente (ver script_host). Tem de devolver texto."""
    ok, out = script_host.HOST.run(script, timeout=timeout)
    return out if ok else ""


def _read_volume_settings():
    out = _run_osascript(
        'set v to get volume settings\n'
        'return "output volume:" & (output volume of v) & ", output muted:" & (output muted of v)',
        timeout=1.5)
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


# ---------------------------------------------------------------------------
# Now playing (Spotify / Music / Chrome / Safari)
# ---------------------------------------------------------------------------

MEDIA_IDLE_TITLE = "Nada em reprodução"
MEDIA_IDLE_ARTIST = "Toque Play para iniciar"
FIELD_SEP = "|~|"
REC_SEP = "@@@@"

# (substring da URL, site, tipo, host usado para validar a aba antes de controlar)
MEDIA_SITES = [
    ("music.youtube.com", "YouTube Music", "music", "music.youtube.com"),
    ("youtube.com/watch", "YouTube", "video", "youtube.com"),
    ("youtube.com/shorts", "YouTube", "video", "youtube.com"),
    ("open.spotify.com", "Spotify Web", "music", "open.spotify.com"),
    ("soundcloud.com", "SoundCloud", "music", "soundcloud.com"),
    ("twitch.tv", "Twitch", "video", "twitch.tv"),
]

# Corpo JS (apenas aspas simples, sem barras invertidas) -> devolve JSON string
_MEDIA_PROBE_JS = (
    "(function(){var m=document.querySelector('video, audio');"
    "var ms=navigator.mediaSession;var md=ms&&ms.metadata;var art='';"
    "if(md&&md.artwork&&md.artwork.length){art=md.artwork[md.artwork.length-1].src||'';}"
    "return JSON.stringify({paused:m?m.paused:null,t:m?m.currentTime:null,d:m?m.duration:null,"
    "ps:ms?ms.playbackState:null,title:md?md.title:'',artist:md?md.artist:'',album:md?md.album:'',"
    "art:art,dt:document.title});})()"
)

_JS_DISABLED_MARKERS = ("turned off", "Allow JavaScript", "Apple Events")

_ART_DIR = os.path.join(tempfile.gettempdir(), "macdeck_art")
_ART_LOCK = threading.Lock()
_ART_SRC = OrderedDict()    # key -> origem (url http(s) ou caminho de ficheiro gerado por nós)
_ART_CACHE = OrderedDict()  # key -> (bytes, content-type)  (LRU pequeno)
_ART_SRC_MAX = 64
_ART_CACHE_MAX = 8
_ART_KEY_RE = re.compile(r"^[0-9a-f]{12}$")
_music_art_state = {"pid": None, "path": None}


def _as_float(v):
    if v is None:
        return None
    try:
        f = float(str(v).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return f


def _as_script_str(s):
    return s.replace("\\", "\\\\").replace('"', '\\"')


def register_artwork(src):
    """Regista uma origem de artwork e devolve o caminho '/api/artwork?k=...' (ou None)."""
    if not src:
        return None
    key = hashlib.sha1(src.encode("utf-8", "replace")).hexdigest()[:12]
    with _ART_LOCK:
        _ART_SRC[key] = src
        _ART_SRC.move_to_end(key)
        while len(_ART_SRC) > _ART_SRC_MAX:
            _ART_SRC.popitem(last=False)
    return "/api/artwork?k=" + key


def _sniff_image(data, fallback="image/jpeg"):
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"GIF8":
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return fallback


def _is_private_host(host):
    host = (host or "").lower()
    if host in ("localhost", "") or host.endswith(".local") or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
    except ValueError:
        return False


def load_artwork(key):
    """Devolve (bytes, content_type) para uma key conhecida, ou None."""
    if not _ART_KEY_RE.match(key or ""):
        return None
    with _ART_LOCK:
        if key in _ART_CACHE:
            _ART_CACHE.move_to_end(key)
            return _ART_CACHE[key]
        src = _ART_SRC.get(key)
    if not src:
        return None

    data, ctype = None, None
    try:
        if src.startswith("//"):
            src = "https:" + src
        if src.startswith("http://") or src.startswith("https://"):
            host = urllib.parse.urlparse(src).hostname
            if _is_private_host(host):
                return None
            req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0 (Macintosh) MacDeck/1.0", "Accept": "image/jpeg,image/png,image/gif;q=0.8"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = resp.read(6 * 1024 * 1024)
                ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
        else:
            real = os.path.realpath(src)
            if not real.startswith(os.path.realpath(_ART_DIR) + os.sep) or not os.path.isfile(real):
                return None
            with open(real, "rb") as f:
                data = f.read(6 * 1024 * 1024)
    except Exception:
        return None
    if not data:
        return None
    if not ctype or not ctype.startswith("image/"):
        ctype = _sniff_image(data)
    with _ART_LOCK:
        _ART_CACHE[key] = (data, ctype)
        _ART_CACHE.move_to_end(key)
        while len(_ART_CACHE) > _ART_CACHE_MAX:
            _ART_CACHE.popitem(last=False)
    return data, ctype


def _empty_media(vol, muted, js_disabled=False):
    return {
        "active": False,
        "playing": False,
        "title": MEDIA_IDLE_TITLE,
        "artist": MEDIA_IDLE_ARTIST,
        "album": "",
        "source": "",
        "site": "",
        "kind": "music",
        "artwork": None,
        "position_s": None,
        "duration_s": None,
        "volume": vol,
        "muted": muted,
        "js_disabled": js_disabled,
        "target": None,
    }


def _make_media(vol, muted, **kw):
    m = _empty_media(vol, muted)
    m["active"] = True
    m.update(kw)
    return m


def _read_spotify_app():
    out = _run_osascript(
        'tell application "Spotify"\n'
        '  set st to player state as string\n'
        '  if st is "stopped" then return "stopped"\n'
        '  set aurl to ""\n'
        '  try\n'
        '    set aurl to artwork url of current track\n'
        '  end try\n'
        '  return st & "|||" & (name of current track) & "|||" & (artist of current track) & "|||" & (album of current track)'
        ' & "|||" & aurl & "|||" & (player position as string) & "|||" & (duration of current track as string)\n'
        'end tell'
    )
    if not out:
        return None
    p = out.split("|||")
    if p[0] == "stopped" or len(p) < 3 or not p[1]:
        return None
    p += [""] * (7 - len(p))
    dur = _as_float(p[6])
    return {
        "playing": p[0] == "playing",
        "title": p[1], "artist": p[2], "album": p[3],
        "artwork": register_artwork(p[4]) if p[4].startswith("http") else None,
        "position_s": _as_float(p[5]),
        "duration_s": (dur / 1000.0) if dur is not None else None,
        "source": "Spotify", "target": {"app": "Spotify"},
    }


def _music_artwork_path(pid):
    """Extrai a capa da faixa atual do Music para um ficheiro em cache (ou None)."""
    if not pid:
        return None
    if _music_art_state["pid"] == pid:
        return _music_art_state["path"]
    try:
        os.makedirs(_ART_DIR, exist_ok=True)
    except OSError:
        return None
    safe = re.sub(r"[^A-Za-z0-9]", "", pid)[:40]
    path = os.path.join(_ART_DIR, safe + ".img")
    if not os.path.isfile(path):
        _run_osascript(
            'tell application "Music"\n'
            '  try\n'
            '    set d to raw data of artwork 1 of current track\n'
            f'    set fp to open for access POSIX file "{_as_script_str(path)}" with write permission\n'
            '    set eof fp to 0\n'
            '    write d to fp\n'
            '    close access fp\n'
            '  on error\n'
            '    return "err"\n'
            '  end try\n'
            'end tell',
            timeout=3,
        )
    ok = False
    try:
        with open(path, "rb") as f:
            head = f.read(2048)
        idx = [i for i in (head.find(b"\xff\xd8\xff"), head.find(b"\x89PNG")) if i >= 0]
        if idx and min(idx) > 0:  # cabeçalho extra antes da imagem
            with open(path, "rb") as f:
                full = f.read()
            with open(path, "wb") as f:
                f.write(full[min(idx):])
        ok = bool(idx)
    except OSError:
        ok = False
    if not ok:
        try:
            os.remove(path)
        except OSError:
            pass
    _music_art_state["pid"] = pid
    _music_art_state["path"] = path if ok else None
    return _music_art_state["path"]


def _read_music_app():
    out = _run_osascript(
        'tell application "Music"\n'
        '  set st to player state as string\n'
        '  if st is "stopped" then return "stopped"\n'
        '  set pid to ""\n'
        '  try\n'
        '    set pid to persistent ID of current track\n'
        '  end try\n'
        '  return st & "|||" & (name of current track) & "|||" & (artist of current track) & "|||" & (album of current track)'
        ' & "|||" & pid & "|||" & (player position as string) & "|||" & (duration of current track as string)\n'
        'end tell'
    )
    if not out:
        return None
    p = out.split("|||")
    if p[0] == "stopped" or len(p) < 3 or not p[1]:
        return None
    p += [""] * (7 - len(p))
    art = _music_artwork_path(p[4])
    return {
        "playing": p[0] == "playing",
        "title": p[1], "artist": p[2], "album": p[3],
        "artwork": register_artwork(art) if art else None,
        "position_s": _as_float(p[5]),
        "duration_s": _as_float(p[6]),
        "source": "Apple Music", "target": {"app": "Music"},
    }


def _classify_url(url):
    for needle, site, kind, host in MEDIA_SITES:
        if needle in url:
            return site, kind, host
    return None


def _youtube_id(url):
    m = re.search(r"[?&]v=([A-Za-z0-9_-]{6,15})", url) or re.search(r"youtube\.com/shorts/([A-Za-z0-9_-]{6,15})", url)
    return m.group(1) if m else None


def _clean_tab_title(title):
    t = re.sub(r"^\(\d+\)\s*", "", title or "")
    t = re.sub(r"\s*[-–|:]\s*(?:on\s+)?(YouTube Music|YouTube|Spotify|SoundCloud|Twitch)\s*$", "", t).strip()
    return t


def _browser_list_script(app):
    cond = " or ".join(f'u contains "{n}"' for n, _s, _k, _h in MEDIA_SITES)
    js = _as_script_str(_MEDIA_PROBE_JS)
    if app == "Safari":
        titles = "name of every tab of window wi"
        run_js = f'do JavaScript "{js}" in tab ti of window wi'
    else:
        titles = "title of every tab of window wi"
        run_js = f'execute (tab ti of window wi) javascript "{js}"'
    return (
        f'tell application "{app}"\n'
        '  set out to ""\n'
        '  repeat with wi from 1 to (count of windows)\n'
        '    set urls to URL of every tab of window wi\n'
        f'    set ttls to {titles}\n'
        '    repeat with ti from 1 to (count of urls)\n'
        '      set u to item ti of urls\n'
        '      if u is not missing value and u starts with "http" then\n'
        f'        if {cond} then\n'
        '          set r to ""\n'
        '          try\n'
        '            with timeout of 1 second\n'
        f'              set r to {run_js}\n'
        '            end timeout\n'
        '            if r is missing value then set r to ""\n'
        '          on error e\n'
        '            set r to "ERR:" & e\n'
        '          end try\n'
        f'          set out to out & wi & "{FIELD_SEP}" & ti & "{FIELD_SEP}" & u & "{FIELD_SEP}" & (item ti of ttls) & "{FIELD_SEP}" & r & "{REC_SEP}"\n'
        '        end if\n'
        '      end if\n'
        '    end repeat\n'
        '  end repeat\n'
        '  return out\n'
        'end tell'
    )


_CHROME_EXE = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
_CHROME_AUTOMATION_FLAGS = ("--headless", "--remote-debugging", "--enable-automation", "--user-data-dir", "--test-type")


def _chrome_user_pid():
    """PID do Chrome do utilizador. Ignora instâncias de automação (Playwright, Puppeteer,
    etc.), que partilham o nome "Google Chrome" e confundem o AppleScript."""
    try:
        res = subprocess.run(["ps", "-ax", "-o", "pid=,command="], capture_output=True, text=True, timeout=2)
    except Exception:
        return None
    best = None
    for line in res.stdout.splitlines():
        line = line.strip()
        pid, _, cmd = line.partition(" ")
        cmd = cmd.strip()
        if not cmd.startswith(_CHROME_EXE):
            continue
        rest = cmd[len(_CHROME_EXE):]
        if rest and not rest.startswith(" "):
            continue  # "Google Chrome Helper" e afins
        if any(f in rest for f in _CHROME_AUTOMATION_FLAGS):
            continue
        try:
            pid = int(pid)
        except ValueError:
            continue
        if best is None or pid < best:
            best = pid
    return best


def _chrome_list_jxa(pid):
    """JXA que lista as abas de média do Chrome `pid` no mesmo formato do AppleScript."""
    pats = [n for n, _s, _k, _h in MEDIA_SITES]
    return (
        "(function(){\n"
        "var FS=%s, RS=%s, PATS=%s, JS=%s;\n"
        # Abas adormecidas não respondem: 1 s de limite por aba e 60 s sem voltar a tentar
        # (a memória fica no osascript permanente). A aba ativa é sempre tentada.
        "var G=globalThis.__deckStuck||(globalThis.__deckStuck={}), t0=Date.now();\n"
        "for (var g in G) if (G[g]<t0) delete G[g];\n"
        "var c=Application(%d); var out='';\n"
        "var ws=c.windows();\n"
        "for (var wi=0; wi<ws.length; wi++) {\n"
        "  var w=ws[wi]; var urls=w.tabs.url(); var ttls=w.tabs.title(); var act=-1;\n"
        "  for (var ti=0; ti<urls.length; ti++) {\n"
        "    var u=urls[ti];\n"
        "    if (!u || u.indexOf('http')!==0) continue;\n"
        "    var hit=false; for (var k=0;k<PATS.length;k++){ if(u.indexOf(PATS[k])>=0){hit=true;break;} }\n"
        "    if (!hit) continue;\n"
        "    if (act<0) act=w.activeTabIndex()-1;\n"
        "    var r='';\n"
        "    if ((G[u] && ti!==act) || Date.now()-t0>1800) r='ERR:sem resposta';\n"
        "    else {\n"
        "      var t1=Date.now();\n"
        "      try { r=w.tabs[ti].execute({javascript: JS}, {timeout: 1}); if (r===null||r===undefined) r=''; }\n"
        "      catch(e) { r='ERR:'+e.message; if (Date.now()-t1>900) G[u]=Date.now()+60000; }\n"
        "    }\n"
        "    out += (wi+1)+FS+(ti+1)+FS+u+FS+ttls[ti]+FS+r+RS;\n"
        "  }\n"
        "}\n"
        "return out;\n"
        "})()"
    ) % (json.dumps(FIELD_SEP), json.dumps(REC_SEP), json.dumps(pats), json.dumps(_MEDIA_PROBE_JS), pid)


def _run_jxa(src, timeout=3):
    ok, out = script_host.HOST.run(src, lang="js", timeout=timeout)
    return (0, out, "") if ok else (1, "", out)


def _parse_browser_output(app, out):
    """Interpreta a saída do script; devolve (lista de candidatos, js_disabled)."""
    cands = []
    js_disabled = False
    for rec in (out or "").split(REC_SEP):
        parts = rec.strip().split(FIELD_SEP, 4)
        if len(parts) < 5:
            continue
        try:
            wi, ti = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        url, tab_title, raw = parts[2], parts[3], parts[4].strip()
        cls = _classify_url(url)
        if not cls:
            continue
        site, kind, host = cls
        info = None
        if raw.startswith("ERR:"):
            if any(mk in raw for mk in _JS_DISABLED_MARKERS):
                js_disabled = True
        else:
            try:
                info = json.loads(raw)
            except ValueError:
                info = None
        playing = None
        has_media = False
        title = _clean_tab_title(tab_title)
        artist = album = art_src = ""
        pos = dur = None
        if isinstance(info, dict):
            paused = info.get("paused")
            ps = info.get("ps")
            playing = (paused is False) or (ps == "playing")
            has_media = (paused is not None) or (ps in ("playing", "paused"))
            title =info.get("title") or _clean_tab_title(info.get("dt") or tab_title) or title
            artist = info.get("artist") or ""
            album = info.get("album") or ""
            art_src = info.get("art") or ""
            pos = _as_float(info.get("t"))
            dur = _as_float(info.get("d"))
        if art_src.startswith("//"):
            art_src = "https:" + art_src
        if not art_src.startswith("http"):
            art_src = ""
        if site == "YouTube":
            # JPEG simples do i.ytimg (a arte do mediaSession pode vir em AVIF, que o Android 4.2 não lê)
            vid = _youtube_id(url)
            if vid:
                art_src = f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
        cands.append({
            "playing": playing, "title": title or site, "artist": artist, "album": album,
            "artwork": register_artwork(art_src) if art_src else None,
            "position_s": pos, "duration_s": dur, "has_media": has_media,
            "source": "Safari" if app == "Safari" else "Chrome", "site": site, "kind": kind,
            "target": {"app": "Safari" if app == "Safari" else "Google Chrome",
                       "window": wi, "tab": ti, "site": site, "host": host},
        })
    return cands, js_disabled


def _read_browser(app):
    """Lê as abas de média de um browser. Devolve (melhor candidato | None, js_disabled)."""
    pid = None
    if time.monotonic() < _BROWSER_RETRY_AT.get(app, 0):
        return None, False
    t0 = time.monotonic()
    if app == "Google Chrome":
        pid = _chrome_user_pid()
        if pid is None:
            return None, False
        _rc, out, _err = _run_jxa(_chrome_list_jxa(pid), timeout=4)
    else:
        out = _run_osascript(_browser_list_script(app), timeout=4)
    if not out and time.monotonic() - t0 >= 4:
        # Browser bloqueado: cada tentativa mata e relança o osascript, por isso espera 1 min
        _BROWSER_RETRY_AT[app] = time.monotonic() + 60
    cands, js_disabled = _parse_browser_output(app, out)
    if pid is not None:
        for c in cands:
            c["target"]["pid"] = pid
    if not cands:
        return None, js_disabled

    def tab_key(c):
        t = c["target"]
        return (t["app"], t["window"], t["tab"])

    for c in cands:
        if c["playing"]:
            _LAST_BROWSER_TAB[app] = tab_key(c)
            return c, js_disabled
    # Nada a tocar: manter o separador que tocou por último (ex.: vídeo em pausa),
    # depois um separador com média carregada e já iniciada, e só então o primeiro.
    last = _LAST_BROWSER_TAB.get(app)
    for c in cands:
        if last and tab_key(c) == last:
            return c, js_disabled
    started = [c for c in cands if c.get("has_media") and (c.get("position_s") or 0) > 0]
    if started:
        return started[0], js_disabled
    with_media = [c for c in cands if c.get("has_media")]
    return (with_media or cands)[0], js_disabled


_LAST_BROWSER_TAB = {}
_BROWSER_RETRY_AT = {}  # app -> instante a partir do qual se volta a tentar


def read_now_playing():
    vol, muted = _read_volume_settings()

    def done(c, js_disabled=False):
        keys = ("playing", "title", "artist", "album", "artwork", "position_s", "duration_s",
                "source", "site", "kind", "target")
        kw = dict((k, c[k]) for k in keys if k in c)
        return _make_media(vol, muted, js_disabled=js_disabled, **kw)

    paused_native = []
    for name, proc, reader in (("Spotify", "Spotify", _read_spotify_app), ("Music", "Music", _read_music_app)):
        if _is_running(proc):
            c = reader()
            if c:
                if c["playing"]:
                    return done(c)
                paused_native.append(c)

    browser_hits = []
    js_dis = False
    for app, proc in (("Google Chrome", "Google Chrome"), ("Safari", "Safari")):
        if _is_running(proc):
            c, dis = _read_browser(app)
            js_dis = js_dis or dis
            if c:
                if c["playing"]:
                    return done(c, dis)
                browser_hits.append((c, dis))

    if paused_native:
        return done(paused_native[0], js_dis)
    if browser_hits:
        c, dis = browser_hits[0]
        return done(c, dis)
    return _empty_media(vol, muted, js_dis)


# ---------------------------------------------------------------------------
# Controlo de média (dirigido ao player que está realmente ativo)
# ---------------------------------------------------------------------------

_MEDIA_APP_CMD = {"play_pause": "playpause", "next": "next track", "prev": "previous track"}

# site -> {play/next/prev: seletor CSS do botão (ou None)}; prev "back" = history.back()
_SITE_BUTTONS = {
    "YouTube": {"play_pause": None, "next": ".ytp-next-button", "prev": "back"},
    "YouTube Music": {"play_pause": "#play-pause-button", "next": ".next-button", "prev": ".previous-button"},
    "SoundCloud": {"play_pause": ".playControl", "next": ".skipControl__next", "prev": ".skipControl__previous"},
    "Spotify Web": {"play_pause": "[data-testid='control-button-playpause']",
                    "next": "[data-testid='control-button-skip-forward']",
                    "prev": "[data-testid='control-button-skip-back']"},
    "Twitch": {"play_pause": None, "next": None, "prev": None},
}


def _media_control_js(site, key):
    """JS (aspas simples) para executar na aba; None se a ação não é suportada."""
    btns = _SITE_BUTTONS.get(site, {})
    if key == "play_pause":
        sel = btns.get("play_pause")
        fallback = ('var b=document.querySelector("' + sel + '");if(b){b.click();}') if sel else ""
        return ("var m=document.querySelector('video, audio');"
                "if(m){m.paused?m.play():m.pause();}else{" + fallback + "}")
    sel = btns.get(key)
    if sel == "back":
        return "history.back();"
    if not sel:
        return None
    return "var b=document.querySelector(\"" + sel + "\");if(b){b.click();}"


def _media_action_script(target, key):
    """Gera o AppleScript para controlar `target`; None se não suportado."""
    app = (target or {}).get("app")
    if app in ("Spotify", "Music"):
        return f'tell application "{app}" to {_MEDIA_APP_CMD.get(key, "playpause")}'
    if app in ("Google Chrome", "Safari") and target.get("window") and target.get("tab"):
        js = _media_control_js(target.get("site", ""), key)
        if js is None:
            return None
        wi, ti = int(target["window"]), int(target["tab"])
        host = _as_script_str(target.get("host", ""))
        js = _as_script_str(js)
        if app == "Safari":
            urlref = f"URL of tab {ti} of window {wi}"
            run = f'do JavaScript "{js}" in tab {ti} of window {wi}'
        else:
            urlref = f"URL of tab {ti} of window {wi}"
            run = f'execute (tab {ti} of window {wi}) javascript "{js}"'
        return (
            f'tell application "{app}"\n'
            f'  if (URL of tab {ti} of window {wi}) contains "{host}" then\n'
            f'    {run}\n'
            '    return "ok"\n'
            '  end if\n'
            '  return "moved"\n'
            'end tell'
        )
    return None


def _chrome_action_jxa(target, key):
    """JXA para controlar a aba do Chrome `target` (pelo PID); None se não suportado."""
    js = _media_control_js(target.get("site", ""), key)
    pid = target.get("pid") or _chrome_user_pid()
    if js is None or not pid or not target.get("window") or not target.get("tab"):
        return None
    return (
        "(function(){\n"
        "var t=Application(%d).windows[%d].tabs[%d];\n"
        "if (String(t.url()).indexOf(%s) < 0) return 'moved';\n"
        "t.execute({javascript: %s});\n"
        "return 'ok';\n"
        "})()"
    ) % (int(pid), int(target["window"]) - 1, int(target["tab"]) - 1,
         json.dumps(target.get("host", "")), json.dumps(js))


def _osascript_raw(script, timeout=3):
    try:
        res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
        return res.returncode, res.stdout.strip(), res.stderr.strip()
    except Exception as e:
        return 1, "", str(e)


def media_control(key, media=None):
    """Tenta controlar o player ativo. Devolve True se foi enviado, False para usar fallback."""
    media = media if media is not None else TELEMETRY.get_media()
    target = media.get("target")
    if not target:
        return False
    app = target.get("app")
    if app in ("Google Chrome", "Safari") and media.get("js_disabled"):
        return False
    if app == "Google Chrome":
        src = _chrome_action_jxa(target, key)
        if not src:
            return False
        rc, out, _err = _run_jxa(src)
        return rc == 0 and out == "ok"
    script = _media_action_script(target, key)
    if not script:
        return False
    rc, out, _err = _osascript_raw(script)
    if rc != 0:
        return False
    return app in ("Spotify", "Music") or out == "ok"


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
        self._media = _empty_media(None, False)
        self._weather = None
        self._weather_ts = 0
        self._weather_key = None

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

    def refresh_media(self, delay=0.0):
        """Relê o estado de média já (usado após ações) e atualiza a cache."""
        if delay:
            time.sleep(delay)
        media = read_now_playing()
        with self._lock:
            self._media = media
        return media

    def refresh_media_async(self, delay=0.3):
        threading.Thread(target=self.refresh_media, args=(delay,), daemon=True).start()

    def get_weather(self):
        now = time.time()
        st = SETTINGS.get()
        wcfg = st["weather"]
        lat, lon, label, tz = wcfg["latitude"], wcfg["longitude"], wcfg["label"], st["timezone"]
        key = (lat, lon, tz, label)
        with self._lock:
            if self._weather_key != key:
                self._weather = None
                self._weather_ts = 0
            elif self._weather and (now - self._weather_ts) < WEATHER_TTL_SEC:
                return self._weather

        url = (
            f"https://api.open-meteo.com/v1/forecast?"
            f"latitude={lat}&longitude={lon}"
            f"&current=temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m,wind_direction_10m"
            f"&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
            f",wind_speed_10m_max,wind_gusts_10m_max,wind_direction_10m_dominant"
            f",apparent_temperature_max,apparent_temperature_min,relative_humidity_2m_mean"
            f",precipitation_sum,uv_index_max,sunrise,sunset"
            f"&hourly=temperature_2m"
            f"&timezone={urllib.parse.quote(tz, safe='')}&forecast_days=14"
        )
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "MacTabletDeck/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            parsed = _format_weather(raw, label)
            with self._lock:
                self._weather_key = key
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


_COMPASS_PT = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
               "S", "SSO", "SO", "OSO", "O", "ONO", "NO", "NNO"]


def _compass_pt(deg):
    if deg is None:
        return None
    try:
        return _COMPASS_PT[int((float(deg) % 360) / 22.5 + 0.5) % 16]
    except (TypeError, ValueError):
        return None


def _hhmm(v):
    if not v or not isinstance(v, str):
        return None
    return v.split("T")[-1][:5]


def _fmt_weather_day_val(arr, idx, nd=None):
    if idx >= len(arr) or arr[idx] is None:
        return None
    v = arr[idx]
    if nd is None:
        return int(round(v))
    return round(v, nd)


def _peak_hours(raw):
    """Para cada data (YYYY-MM-DD), a hora (HH:MM) da temperatura máxima e da mínima."""
    hourly = raw.get("hourly") or {}
    times = hourly.get("time") or []
    temps = hourly.get("temperature_2m") or []
    out = {}
    for t, v in zip(times, temps):
        if v is None or not isinstance(t, str) or "T" not in t:
            continue
        day, hm = t.split("T", 1)
        e = out.get(day)
        if e is None:
            out[day] = {"max": v, "max_at": hm[:5], "min": v, "min_at": hm[:5]}
            continue
        if v > e["max"]:
            e["max"], e["max_at"] = v, hm[:5]
        if v < e["min"]:
            e["min"], e["min_at"] = v, hm[:5]
    return out


def _format_weather(raw, label):
    cur = raw.get("current", {})
    peaks = _peak_hours(raw)
    daily = raw.get("daily", {})
    cur_code = cur.get("weather_code", 0)
    desc, icon = _wmo_info(cur_code)

    days_out = []
    dates = daily.get("time", [])
    codes = daily.get("weather_code", [])
    tmax = daily.get("temperature_2m_max", [])
    tmin = daily.get("temperature_2m_min", [])
    pprob = daily.get("precipitation_probability_max", [])
    g = lambda k: daily.get(k, [])
    wmax, gust, wdir = g("wind_speed_10m_max"), g("wind_gusts_10m_max"), g("wind_direction_10m_dominant")
    fmax, fmin, hum = g("apparent_temperature_max"), g("apparent_temperature_min"), g("relative_humidity_2m_mean")
    psum, uvm, srs, sst = g("precipitation_sum"), g("uv_index_max"), g("sunrise"), g("sunset")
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
            "wind_kmh": _fmt_weather_day_val(wmax, idx),
            "gust_kmh": _fmt_weather_day_val(gust, idx),
            "wind_dir": _compass_pt(wdir[idx]) if idx < len(wdir) else None,
            "feels_max_c": _fmt_weather_day_val(fmax, idx, 1),
            "feels_min_c": _fmt_weather_day_val(fmin, idx, 1),
            "humidity": _fmt_weather_day_val(hum, idx),
            "precip_mm": _fmt_weather_day_val(psum, idx, 1),
            "uv": _fmt_weather_day_val(uvm, idx, 1),
            "sunrise": _hhmm(srs[idx]) if idx < len(srs) else None,
            "sunset": _hhmm(sst[idx]) if idx < len(sst) else None,
            "max_at": (peaks.get(dates[idx]) or {}).get("max_at"),
            "min_at": (peaks.get(dates[idx]) or {}).get("min_at"),
        })

    return {
        "ok": True,
        "location": label,
        "current": {
            "temp_c": round(cur.get("temperature_2m", 0), 1),
            "feels_c": round(cur.get("apparent_temperature", 0), 1),
            "humidity": cur.get("relative_humidity_2m"),
            "wind_kmh": round(cur.get("wind_speed_10m", 0), 0),
            "wind_dir": _compass_pt(cur.get("wind_direction_10m")),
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
        app_cmd = _MEDIA_APP_CMD.get(key, "playpause")
        label_map = {"play_pause": "Play / Pause", "next": "Próxima faixa", "prev": "Faixa anterior"}
        label = label_map.get(key, "Mídia")
        media = TELEMETRY.get_media()
        target = media.get("target")
        if target:
            sent = media_control(key, media)
            if sent:
                TELEMETRY.refresh_media_async()
                return True, label
            if target.get("site") == "Twitch" and key != "play_pause":
                return False, "Não suportado neste site"
        elif _is_running("Spotify"):
            _run_osascript(f'tell application "Spotify" to {app_cmd}')
            TELEMETRY.refresh_media_async()
            return True, label
        elif _is_running("Music"):
            _run_osascript(f'tell application "Music" to {app_cmd}')
            TELEMETRY.refresh_media_async()
            return True, label
        if ensure_media_binary():
            res = subprocess.run([MEDIA_BIN, key], capture_output=True, text=True, timeout=3)
            TELEMETRY.refresh_media_async()
            return res.returncode == 0, label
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


_POMO_LABELS = {"focus": "Foco", "short": "Pausa curta", "long": "Pausa longa"}
_POMO_SOUND = "/System/Library/Sounds/Glass.aiff"


def pomodoro_alert(phase, next_phase):
    """Toca um som e mostra uma notificação no Mac quando uma fase do Pomodoro termina."""
    ended = _POMO_LABELS.get(phase, phase or "Fase")
    nxt = _POMO_LABELS.get(next_phase, next_phase or "")
    body = f"{ended} terminado." + (f" A seguir: {nxt}." if nxt else "")
    safe_body = body.replace("\\", "").replace('"', "'")

    def run():
        try:
            subprocess.run(["afplay", _POMO_SOUND], capture_output=True, timeout=5)
        except Exception:
            pass
        _osascript_raw(f'display notification "{safe_body}" with title "Pomodoro"', timeout=3)

    threading.Thread(target=run, daemon=True).start()


TELEMETRY = TelemetryCache()
OUTLOOK = outlook_notifs.OutlookWatcher(os.path.dirname(CONFIG_PATH))
CALENDAR = calendar_ics.CalendarWatcher(os.path.dirname(CONFIG_PATH), SETTINGS)


def _on_settings_changed(keys):
    global _ROTATION_VER
    if "calendars" in keys or "timezone" in keys:
        CALENDAR.refresh_async()
    if "rotation" in keys:
        _ROTATION_VER += 1


SETTINGS.add_listener(_on_settings_changed)


def _public_alert(a):
    """E-mails vão para o tablet só com remetente, assunto e hora (sem a prévia do conteúdo)."""
    a = dict(a)
    if a.get("kind") == "mail":
        a["body"] = ""
    return a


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

    def _outlook_ip_ok(self):
        ip = self.client_address[0]
        if ip in ("127.0.0.1", "::1"):
            return True
        try:
            allowed = load_config().get("outlook_allowed_ips") or []
        except Exception:
            allowed = []
        return not allowed or ip in allowed

    def _outlook_allowed(self):
        ip = self.client_address[0]
        if self._outlook_ip_ok():
            return True
        self._send_json({"ok": False, "error": "Este aparelho não está autorizado",
                         "client_ip": ip}, status=HTTPStatus.FORBIDDEN)
        return False

    # --- Preferências (só no próprio Mac) ---
    def _settings_guard(self, post=False):
        """403 a menos que o cliente seja o próprio Mac (127.0.0.1/::1). POST: CSRF extra."""
        ip = self.client_address[0]
        if ip not in ("127.0.0.1", "::1"):
            self._send_json({"ok": False, "error": "Só disponível no próprio Mac"},
                            status=HTTPStatus.FORBIDDEN)
            return False
        host = (self.headers.get("Host") or "").strip().lower()
        hname = host.rsplit(":", 1)[0] if not host.endswith("]") else host
        if hname not in ("127.0.0.1", "localhost", "[::1]"):
            self._send_json({"ok": False, "error": "Host não permitido"}, status=HTTPStatus.FORBIDDEN)
            return False
        if post:
            port = self.server.server_address[1]
            origin = self.headers.get("Origin")
            ok_origins = ("http://127.0.0.1:%d" % port, "http://localhost:%d" % port)
            if self.headers.get("X-Deck-Settings") != "1" or (origin is not None and origin not in ok_origins):
                self._send_json({"ok": False, "error": "Pedido recusado"}, status=HTTPStatus.FORBIDDEN)
                return False
        return True

    def _settings_view(self):
        st = SETTINGS.get()
        cals = []
        for c in st.get("calendars", []):
            host = urllib.parse.urlparse(c.get("url") or "").hostname or ""
            cals.append({"id": c["id"], "name": c["name"], "color": c["color"], "host": host,
                         "configured": True})
        return {"calendars": cals, "max_calendars": settings_store.MAX_CALENDARS,
                "palette": list(settings_store.CAL_PALETTE), "weather": st["weather"],
                "timezone": st["timezone"], "mac_timezone": settings_store.mac_timezone(),
                "timezones": settings_store.available_timezones(),
                "rotation": st.get("rotation", settings_store.DEFAULT_ROTATION),
                "rotation_limits": [settings_store.ROTATION_MIN_SECS, settings_store.ROTATION_MAX_SECS],
                "pages": self._pages_order()}

    @staticmethod
    def _pages_order():
        """Ordem das telas do tablet (chave "pages" do buttons.json; inválidas ignoradas)."""
        try:
            pages = load_config().get("pages")
        except Exception:
            pages = None
        out = []
        for p in pages if isinstance(pages, list) else []:
            if p in settings_store.ROTATION_TABS and p not in out:
                out.append(p)
        return out or list(settings_store.ROTATION_TABS)

    def _settings_get(self, path):
        if not self._settings_guard():
            return
        if path == "/settings":
            self._send_file(os.path.join(STATIC_DIR, "settings.html"), "text/html; charset=utf-8")
        elif path == "/api/settings":
            self._send_json(self._settings_view())
        elif path == "/api/settings/buttons":
            try:
                buttons = load_config().get("buttons", [])
            except Exception:
                self._send_json({"ok": False, "error": "O buttons.json não é JSON válido"},
                                status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return
            self._send_json({"ok": True, "buttons": buttons_editor.editor_view(buttons),
                             "apps": buttons_editor.list_apps(), "max": buttons_editor.MAX_BUTTONS})
        elif path == "/api/settings/appicon":
            q = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("name") or [""])[0]
            png = buttons_editor.icon_png(q)
            if not png:
                self.send_error(HTTPStatus.NOT_FOUND, "App não encontrada")
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "private, max-age=600")
            self.send_header("Content-Length", str(len(png)))
            self.end_headers()
            self.wfile.write(png)
        elif path == "/api/settings/geocode":
            q = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("q") or [""])[0].strip()
            if len(q) < 2:
                self._send_json({"ok": False, "error": "Escreva pelo menos 2 letras"},
                                status=HTTPStatus.BAD_REQUEST)
                return
            url = ("https://geocoding-api.open-meteo.com/v1/search?name=%s&count=8&language=pt&format=json"
                   % urllib.parse.quote(q[:80], safe=""))
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "MacTabletDeck/1.0"})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    raw = json.loads(resp.read().decode("utf-8"))
            except Exception:
                self._send_json({"ok": False, "error": "Não foi possível pesquisar (sem ligação?)"},
                                status=HTTPStatus.BAD_GATEWAY)
                return
            results = []
            for r in raw.get("results") or []:
                try:
                    name = str(r.get("name") or "")
                    adm = str(r.get("admin1") or "")
                    results.append({"name": name, "admin1": adm, "country": str(r.get("country") or ""),
                                    "label": ", ".join(x for x in (name, adm) if x),
                                    "latitude": float(r["latitude"]), "longitude": float(r["longitude"])})
                except Exception:
                    continue
            self._send_json({"ok": True, "results": results})
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def _settings_post(self):
        if not self._settings_guard(post=True):
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 65536:
                raise ValueError
            data = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
            if not isinstance(data, dict):
                raise ValueError
        except Exception:
            self._send_json({"ok": False, "error": "JSON inválido"}, status=HTTPStatus.BAD_REQUEST)
            return
        if "buttons" in data:
            try:
                saved = buttons_editor.save_buttons(CONFIG_PATH, data["buttons"],
                                                    os.path.join(STATIC_DIR, "icons"))
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            except Exception:
                self._send_json({"ok": False, "error": "Não foi possível gravar o buttons.json"},
                                status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return
            self._send_json({"ok": True, "buttons": buttons_editor.editor_view(saved)})
            return
        keys = ("weather", "timezone", "rotation", "calendar_add", "calendar_update", "calendar_remove")
        partial = {k: data[k] for k in keys if k in data}
        if not partial:
            self._send_json({"ok": False, "error": "Nada para guardar"}, status=HTTPStatus.BAD_REQUEST)
            return
        extra = {}
        try:
            tz = SETTINGS.tzinfo()
            if "timezone" in partial and partial["timezone"] in zoneinfo.available_timezones():
                tz = zoneinfo.ZoneInfo(partial["timezone"])
            if "calendar_add" in partial:
                c = partial.pop("calendar_add")
                c = settings_store._clean_calendar(c)  # valida antes de qualquer rede
                extra["events"] = calendar_ics.test_url(c["url"], tz)
                extra["id"] = SETTINGS.add_calendar(c)
            if "calendar_update" in partial:
                c = partial.pop("calendar_update")
                if not isinstance(c, dict) or not isinstance(c.get("id"), str):
                    raise ValueError("Calendário inválido")
                changes = {k: c.get(k) for k in ("name", "color", "url") if c.get(k) is not None}
                if changes.get("url") is not None:
                    changes["url"] = settings_store._clean_url(changes["url"])
                    extra["events"] = calendar_ics.test_url(changes["url"], tz)
                SETTINGS.update_calendar(c["id"], changes)
            if "calendar_remove" in partial:
                cid = partial.pop("calendar_remove")
                if not isinstance(cid, str):
                    raise ValueError("Calendário inválido")
                SETTINGS.remove_calendar(cid)
            if partial:
                SETTINGS.update(partial)
        except ValueError as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        view = self._settings_view()
        view["ok"] = True
        view.update(extra)
        self._send_json(view)

    def _time_get(self):
        tz_name = SETTINGS.timezone()
        now = datetime.datetime.now(SETTINGS.tzinfo())
        off = now.utcoffset() or datetime.timedelta(0)
        self._send_json({"now_ms": int(time.time() * 1000), "tz": tz_name,
                         "offset_min": int(off.total_seconds() // 60)})

    def _outlook_get(self):
        if not self._outlook_allowed():
            return
        self._send_json(self._outlook_payload(self._query_since()))

    def _query_since(self):
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        try:
            return int((qs.get("since") or ["0"])[0])
        except ValueError:
            return 0

    def _outlook_payload(self, since):
        st = OUTLOOK.status()
        status = {"ok": bool(st.get("ok")), "last_check": st.get("last_check")}
        if st.get("error"):
            status["error"] = st["error"]
        return {
            "ok": True, "status": status,
            "alerts": [_public_alert(a) for a in OUTLOOK.alerts()],
            "new": [_public_alert(a) for a in OUTLOOK.new_since(since)] if since > 0 else [],
            "max_id": OUTLOOK.max_id(), "unseen": OUTLOOK.unseen(),
            "seen_id": OUTLOOK.seen_id(),
            "client_ip": self.client_address[0],
        }

    def _poll_get(self):
        """Um só pedido com métricas, média e Outlook (poupa o Wi-Fi do tablet)."""
        if self._outlook_ip_ok():
            ol = {"code": 200, "data": self._outlook_payload(self._query_since())}
        else:
            ol = {"code": 403, "data": {"ok": False, "error": "Este aparelho não está autorizado",
                                        "client_ip": self.client_address[0]}}
        self._send_json({"metrics": TELEMETRY.get_metrics(), "media": TELEMETRY.get_media(),
                         "outlook": ol, "cfg": config_version()})

    def _calendar_get(self):
        if not self._outlook_allowed():
            return
        st = CALENDAR.status()
        status = {"ok": bool(st.get("ok")), "configured": bool(st.get("configured")),
                  "last_fetch": st.get("last_fetch")}
        if st.get("error"):
            status["error"] = st["error"]
        t = CALENDAR.today()
        tm = CALENDAR.tomorrow(t["now"])

        def _pub(lst):
            return [{k: v for k, v in e.items() if k != "teams_url"} | {"teams": bool(e.get("teams_url"))}
                    for e in lst]
        events = _pub(t["events"])
        cals = [{"id": c["id"], "name": c["name"], "color": c["color"], "ok": c["ok"]}
                for c in CALENDAR.calendars_status()]
        self._send_json({"ok": True, "status": status, "events": events, "calendars": cals,
                         "tomorrow": _pub(tm["events"]), "tomorrow_date": tm["date"],
                         "next_uid": t["next_uid"], "now": t["now"]})

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/outlook":
            self._outlook_get()
            return
        if path == "/api/calendar":
            self._calendar_get()
            return
        if path == "/api/poll":
            self._poll_get()
            return
        if path == "/api/time":
            self._time_get()
            return
        if path == "/settings" or path.startswith("/api/settings"):
            self._settings_get(path)
            return
        if path == "/" or path == "/index.html":
            self._send_file(os.path.join(STATIC_DIR, "index.html"), "text/html; charset=utf-8")
        elif path.startswith("/icons/") and path.endswith(".png"):
            filename = os.path.basename(path)
            icon_path = os.path.join(STATIC_DIR, "icons", filename)
            if os.path.isfile(icon_path):
                self._send_file(icon_path, "image/png", cache_control="public, max-age=86400")
            else:
                self.send_error(HTTPStatus.NOT_FOUND, "Icon not found")
        elif path.startswith("/user-icons/") and path.endswith(".png"):
            # Ícones extraídos das apps pelo editor de botões (pasta icons/ ao lado do buttons.json)
            filename = os.path.basename(path)
            icon_path = os.path.join(buttons_editor.user_icons_dir(os.path.dirname(CONFIG_PATH)), filename)
            if re.match(r"^[a-z0-9_-]{1,40}\.png$", filename) and os.path.isfile(icon_path):
                self._send_file(icon_path, "image/png", cache_control="public, max-age=86400")
            else:
                self.send_error(HTTPStatus.NOT_FOUND, "Icon not found")
        elif path in _APP_ICON_ROUTES:
            # Ícone da app do Mac como favicon / ícone do ecrã inicial
            self._send_file(os.path.join(STATIC_DIR, "appicon", _APP_ICON_ROUTES[path]), "image/png",
                            cache_control="public, max-age=86400")
        elif path == "/api/config":
            self._send_json(public_config())
        elif path == "/api/metrics":
            self._send_json(TELEMETRY.get_metrics())
        elif path == "/api/media":
            self._send_json(TELEMETRY.get_media())
        elif path == "/api/artwork":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            art = load_artwork((qs.get("k") or [""])[0])
            if not art:
                self.send_error(HTTPStatus.NOT_FOUND, "Artwork not found")
            else:
                body, ctype = art
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "public, max-age=3600")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        elif path == "/api/weather":
            self._send_json(TELEMETRY.get_weather())
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/api/settings":
            self._settings_post()
            return
        if path not in ("/api/action", "/api/pomodoro_alert", "/api/outlook/seen", "/api/outlook/open",
                    "/api/calendar/join", "/api/calendar/open"):
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json({"ok": False, "message": "JSON inválido"}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/calendar/join":
            if not self._outlook_allowed():
                return
            ev = CALENDAR.event(str(data.get("uid", "")))
            url = (ev or {}).get("teams_url") or ""
            if not url or not url.startswith(("https://teams.microsoft.com/", "msteams:")):
                self._send_json({"ok": False, "error": "Esta reunião não tem ligação Teams"},
                                status=HTTPStatus.BAD_REQUEST)
                return
            try:
                subprocess.Popen(["open", url])
                self._send_json({"ok": True})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)})
            return

        if path == "/api/calendar/open":
            # Abre no Mac a app do calendário do evento: Google → browser, resto → Outlook
            if not self._outlook_allowed():
                return
            cal_id = str(data.get("cal_id", ""))
            host = ""
            for c in CALENDAR._meta():
                if c["id"] == cal_id:
                    host = (c.get("host") or "").lower()
                    break
            cmd = (["open", "https://calendar.google.com/calendar/r/day"] if "google" in host
                   else ["open", "-a", "Microsoft Outlook"])
            try:
                subprocess.Popen(cmd)
                self._send_json({"ok": True})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)})
            return

        if path.startswith("/api/outlook/"):
            if not self._outlook_allowed():
                return
            if path == "/api/outlook/seen":
                OUTLOOK.mark_seen(data.get("up_to"))
                self._send_json({"ok": True, "unseen": OUTLOOK.unseen()})
            else:
                try:
                    subprocess.Popen(["open", "-a", "Microsoft Outlook"])
                    self._send_json({"ok": True})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)})
            return

        if path == "/api/pomodoro_alert":
            pomodoro_alert(data.get("phase", ""), data.get("next", ""))
            self._send_json({"ok": True})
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
        OUTLOOK.start()
        CALENDAR.start()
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
        "outlook": {"status": OUTLOOK.status(), "unseen": OUTLOOK.unseen(),
                    "count": len(OUTLOOK.alerts())},
        "calendar": {"configured": bool(CALENDAR.status().get("configured")),
                     "next": CALENDAR.next_str()},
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
