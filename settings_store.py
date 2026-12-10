"""Preferências locais do app (calendários, local do tempo, fuso horário).

Ficam em `settings.json` ao lado do buttons.json (modo 600, escrita atómica).
Os URLs dos calendários são segredos: nunca são devolvidos por nenhuma API.
"""
import json
import os
import re
import secrets
import tempfile
import threading
import zoneinfo

DEFAULT_WEATHER = {"label": "Linda-a-Velha, Oeiras", "latitude": 38.7117, "longitude": -9.2422}
DEFAULT_TZ = "Europe/Lisbon"

MAX_CALENDARS = 6
# Modo Auto (botão ▶ do tablet): telas que entram na rotação e segundos em cada uma
ROTATION_TABS = ("deck", "outlook", "monitor", "weather", "clock")
ROTATION_MIN_SECS, ROTATION_MAX_SECS = 3, 600
DEFAULT_ROTATION = [{"id": t, "secs": 7} for t in ROTATION_TABS]
CAL_PALETTE = ("#3b82f6", "#10b981", "#f59e0b", "#ec4899", "#8b5cf6", "#ef4444")
_ID_RE = re.compile(r"^[a-z0-9_-]{1,24}$")

_TZ_CACHE = None


def _clean_calendar(c, need_url=True):
    """Valida um calendário {id?, name, color, url}; levanta ValueError (PT, sem o URL)."""
    if not isinstance(c, dict):
        raise ValueError("Calendário inválido")
    name = c.get("name")
    if not isinstance(name, str) or not (1 <= len(name.strip()) <= 30):
        raise ValueError("O nome do calendário deve ter entre 1 e 30 caracteres")
    color = c.get("color")
    if color not in CAL_PALETTE:
        raise ValueError("Cor inválida")
    out = {"name": name.strip(), "color": color}
    if need_url or "url" in c:
        out["url"] = _clean_url(c.get("url"))
    if "id" in c:
        if not isinstance(c["id"], str) or not _ID_RE.match(c["id"]):
            raise ValueError("Identificador de calendário inválido")
        out["id"] = c["id"]
    return out


def _clean_url(u):
    if not isinstance(u, str):
        raise ValueError("Link do calendário inválido")
    u = u.strip()
    if not u.lower().startswith("https://"):
        raise ValueError("O link do calendário tem de começar por https://")
    if len(u) > 4096:
        raise ValueError("Link do calendário demasiado longo")
    return u


def _clean_rotation(rot):
    """[{id, secs}] só com telas conhecidas, sem repetidas, 3–600 s. Levanta ValueError (PT)."""
    if not isinstance(rot, list) or len(rot) > len(ROTATION_TABS):
        raise ValueError("Rotação inválida")
    out, seen = [], set()
    for r in rot:
        if not isinstance(r, dict) or r.get("id") not in ROTATION_TABS or r["id"] in seen:
            raise ValueError("Tela inválida na rotação")
        secs = r.get("secs")
        if isinstance(secs, bool) or not isinstance(secs, (int, float)) or secs != int(secs):
            raise ValueError("O tempo de cada tela é um número inteiro de segundos")
        secs = int(secs)
        if not (ROTATION_MIN_SECS <= secs <= ROTATION_MAX_SECS):
            raise ValueError("O tempo de cada tela vai de %d a %d segundos" % (ROTATION_MIN_SECS, ROTATION_MAX_SECS))
        seen.add(r["id"])
        out.append({"id": r["id"], "secs": secs})
    return out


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
        if not isinstance(data.get("calendars"), list):
            old = data.get("ics_url") if isinstance(data.get("ics_url"), str) else self._legacy_ics()
            old = (old or "").strip()
            data["calendars"] = ([{"id": "work", "name": "Trabalho", "color": CAL_PALETTE[0], "url": old}]
                                 if old else [])
            changed = True
        if "ics_url" in data:
            del data["ics_url"]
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
        try:
            data["rotation"] = _clean_rotation(data.get("rotation"))
        except ValueError:
            data["rotation"] = [dict(r) for r in DEFAULT_ROTATION]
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
        if "calendars" in partial:
            cals = partial["calendars"]
            if not isinstance(cals, list) or len(cals) > MAX_CALENDARS:
                raise ValueError("No máximo %d calendários" % MAX_CALENDARS)
            clean, seen = [], set()
            for c in cals:
                cc = _clean_calendar(c)
                if not cc.get("id") or cc["id"] in seen:
                    raise ValueError("Identificador de calendário inválido")
                seen.add(cc["id"])
                clean.append({"id": cc["id"], "name": cc["name"], "color": cc["color"], "url": cc["url"]})
            out["calendars"] = clean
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
        if "rotation" in partial:
            out["rotation"] = _clean_rotation(partial["rotation"])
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

    # -- calendários --
    @staticmethod
    def _new_id(existing):
        while True:
            i = "c" + secrets.token_hex(4)
            if i not in existing:
                return i

    def calendars(self):
        """Lista completa (com URLs) — só para uso interno do servidor."""
        return self.get().get("calendars", [])

    def add_calendar(self, c):
        cc = _clean_calendar(c)
        cals = self.calendars()
        if len(cals) >= MAX_CALENDARS:
            raise ValueError("No máximo %d calendários" % MAX_CALENDARS)
        cc["id"] = self._new_id({x["id"] for x in cals})
        self.update({"calendars": cals + [cc]})
        return cc["id"]

    def update_calendar(self, cid, changes):
        cals = self.calendars()
        for x in cals:
            if x["id"] == cid:
                merged = dict(x)
                for k in ("name", "color", "url"):
                    if changes.get(k) is not None:
                        merged[k] = changes[k]
                x.update(_clean_calendar(merged))
                self.update({"calendars": cals})
                return
        raise ValueError("Calendário não encontrado")

    def remove_calendar(self, cid):
        cals = self.calendars()
        rest = [x for x in cals if x["id"] != cid]
        if len(rest) == len(cals):
            raise ValueError("Calendário não encontrado")
        self.update({"calendars": rest})

    def timezone(self):
        return self.get()["timezone"]

    def tzinfo(self):
        try:
            return zoneinfo.ZoneInfo(self.timezone())
        except Exception:
            return zoneinfo.ZoneInfo(DEFAULT_TZ)
