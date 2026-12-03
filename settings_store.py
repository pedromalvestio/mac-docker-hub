"""Preferências locais do app (URL do calendário, local do tempo, fuso horário).

Ficam em `settings.json` ao lado do buttons.json (modo 600, escrita atómica).
O URL do calendário é um segredo: nunca é devolvido por nenhuma API.
"""
import json
import os
import tempfile
import threading
import zoneinfo

DEFAULT_WEATHER = {"label": "Linda-a-Velha, Oeiras", "latitude": 38.7117, "longitude": -9.2422}
DEFAULT_TZ = "Europe/Lisbon"

_TZ_CACHE = None


def available_timezones():
    global _TZ_CACHE
    if _TZ_CACHE is None:
        _TZ_CACHE = sorted(z for z in zoneinfo.available_timezones() if "/" in z or z == "UTC")
    return _TZ_CACHE


def mac_timezone():
    """Fuso configurado no Mac (/etc/localtime -> .../zoneinfo/Area/City)."""
    try:
        link = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in link:
            name = link.split("zoneinfo/", 1)[1]
            if name in zoneinfo.available_timezones():
                return name
    except Exception:
        pass
    return DEFAULT_TZ


class SettingsStore:
    def __init__(self, config_dir, buttons_path=None):
        self._dir = config_dir
        self._buttons = buttons_path or os.path.join(config_dir, "buttons.json")
        self._path = os.environ.get("DECK_SETTINGS_FILE") or os.path.join(config_dir, "settings.json")
        self._lock = threading.RLock()
        self._data = None
        self._version = 0
        self._listeners = []

    # -- migração --
    def _legacy_ics(self):
        path = os.environ.get("DECK_CALENDAR_FILE") or os.path.join(self._dir, "calendar.json")
        try:
            with open(path, "r", encoding="utf-8") as f:
                return (json.load(f).get("ics_url") or "").strip()
        except Exception:
            return ""

    def _legacy_weather(self):
        try:
            with open(self._buttons, "r", encoding="utf-8") as f:
                w = json.load(f).get("weather") or {}
            return {"label": str(w.get("label") or DEFAULT_WEATHER["label"]),
                    "latitude": float(w.get("latitude", DEFAULT_WEATHER["latitude"])),
                    "longitude": float(w.get("longitude", DEFAULT_WEATHER["longitude"]))}
        except Exception:
            return dict(DEFAULT_WEATHER)

    def _load_locked(self):
        if self._data is not None:
            return
        data = {}
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}
        changed = False
        if not isinstance(data.get("ics_url"), str):
            data["ics_url"] = self._legacy_ics()
            changed = True
        w = data.get("weather")
        if not (isinstance(w, dict) and isinstance(w.get("label"), str)
                and isinstance(w.get("latitude"), (int, float))
                and isinstance(w.get("longitude"), (int, float))):
            data["weather"] = self._legacy_weather()
            changed = True
        if data.get("timezone") not in zoneinfo.available_timezones():
            data["timezone"] = mac_timezone()
            changed = True
        self._data = data
        if changed or not os.path.exists(self._path):
            self._write_locked()

    def _write_locked(self):
        d = os.path.dirname(self._path) or "."
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".settings-", suffix=".tmp")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self._path)
            os.chmod(self._path, 0o600)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # -- API --
    def get(self):
        with self._lock:
            self._load_locked()
            return json.loads(json.dumps(self._data))

    def version(self):
        with self._lock:
            return self._version

    def add_listener(self, cb):
        """cb(changed_keys:set) é chamado (fora do lock) depois de cada alteração."""
        self._listeners.append(cb)

    @staticmethod
    def _validate(partial):
        out = {}
        if "ics_url" in partial:
            u = partial["ics_url"]
            if not isinstance(u, str):
                raise ValueError("Link do calendário inválido")
            u = u.strip()
            if u and not u.lower().startswith("https://"):
                raise ValueError("O link do calendário tem de começar por https://")
            if len(u) > 4096:
                raise ValueError("Link do calendário demasiado longo")
            out["ics_url"] = u
        if "weather" in partial:
            w = partial["weather"]
            if not isinstance(w, dict):
                raise ValueError("Local inválido")
            try:
                lat = float(w.get("latitude"))
                lon = float(w.get("longitude"))
            except (TypeError, ValueError):
                raise ValueError("Coordenadas inválidas")
            if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
                raise ValueError("Coordenadas fora do intervalo")
            label = str(w.get("label") or "").strip()[:80]
            if not label:
                raise ValueError("Nome do local em falta")
            out["weather"] = {"label": label, "latitude": round(lat, 4), "longitude": round(lon, 4)}
        if "timezone" in partial:
            tz = partial["timezone"]
            if not isinstance(tz, str) or tz not in zoneinfo.available_timezones():
                raise ValueError("Fuso horário inválido")
            out["timezone"] = tz
        return out

    def update(self, partial):
        clean = self._validate(partial or {})
        changed = set()
        with self._lock:
            self._load_locked()
            for k, v in clean.items():
                if self._data.get(k) != v:
                    self._data[k] = v
                    changed.add(k)
            if changed:
                self._write_locked()
                self._version += 1
        if changed:
            for cb in list(self._listeners):
                try:
                    cb(set(changed))
                except Exception:
                    pass
        return self.get()

    def timezone(self):
        return self.get()["timezone"]

    def tzinfo(self):
        try:
            return zoneinfo.ZoneInfo(self.timezone())
        except Exception:
            return zoneinfo.ZoneInfo(DEFAULT_TZ)
