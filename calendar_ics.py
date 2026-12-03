"""Agenda do dia a partir de calendários ICS publicados (Outlook na web, Google Calendar…).

Os URLs dos ICS são segredos (dão acesso de leitura ao calendário): ficam só nas
preferências locais (`settings.json`, via settings_store; `calendar.json` serve
apenas de migração) e nunca é registado, devolvido pela API nem escrito no repositório.
"""
import datetime as dt
import json
import os
import re
import threading
import time
import urllib.request

FETCH_INTERVAL_SEC = 300
FETCH_TIMEOUT_SEC = 15
USER_AGENT = "MacTabletDeck/1.0 (calendar sync)"

_TEAMS_RE = re.compile(r"https://teams\.microsoft\.com/[^\s<>\"'\)\]]+", re.I)
_URL_RE = re.compile(r"https?://\S+", re.I)
_CANCEL_PREFIXES = ("cancelado:", "cancelada:", "canceled:", "cancelled:")
_BUSY_MAP = {"FREE": "free", "BUSY": "busy", "OOF": "oof", "TENTATIVE": "tentative",
             "WORKINGELSEWHERE": "busy"}


def calendar_file(config_dir):
    return os.environ.get("DECK_CALENDAR_FILE") or os.path.join(config_dir, "calendar.json")


def _local_tz():
    """Fuso local do Mac (com DST); recai no offset atual se não for possível resolver."""
    try:
        import zoneinfo
        link = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in link:
            return zoneinfo.ZoneInfo(link.split("zoneinfo/", 1)[1])
    except Exception:
        pass
    return dt.datetime.now().astimezone().tzinfo


def _s(v):
    return "" if v is None else str(v)


def _short_location(loc, teams_found):
    loc = _s(loc).replace("\r", " ").replace("\n", " ").strip()
    if not loc:
        return ""
    loc = _URL_RE.sub("", loc)
    parts = [p.strip() for p in re.split(r"[;|]", loc) if p.strip()]
    parts = [p for p in parts if not re.search(r"microsoft teams|reunião do teams|teams meeting", p, re.I)]
    loc = "; ".join(parts).strip(" ;,-")
    return loc[:80]


def _find_teams(comp):
    u = _s(comp.get("X-MICROSOFT-SKYPETEAMSMEETINGURL")).strip()
    if u.startswith("https://teams.microsoft.com/"):
        return u
    for key in ("LOCATION", "DESCRIPTION"):
        m = _TEAMS_RE.search(_s(comp.get(key)))
        if m:
            return m.group(0).rstrip(".,;")
    return ""


def _to_local_ts(v, tz):
    """date/datetime -> (unix, datetime local, all_day)."""
    if isinstance(v, dt.datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=tz)
        loc = v.astimezone(tz)
        return int(loc.timestamp()), loc, False
    d = dt.datetime(v.year, v.month, v.day, tzinfo=tz)
    return int(d.timestamp()), d, True


def parse_events(ics_bytes, start, end, tz=None):
    """Expande o ICS entre start e end (datetimes com tz) e devolve eventos normalizados."""
    import icalendar
    import recurring_ical_events
    tz = tz or _local_tz()
    cal = icalendar.Calendar.from_ical(ics_bytes)
    out = []
    for ev in recurring_ical_events.of(cal).between(start, end):
        if ev.name != "VEVENT":
            continue
        status = _s(ev.get("STATUS")).upper()
        title = _s(ev.get("SUMMARY")).strip()
        if status == "CANCELLED" or title.lower().startswith(_CANCEL_PREFIXES):
            continue
        ds = ev.get("DTSTART")
        if ds is None:
            continue
        s_ts, s_loc, all_day = _to_local_ts(ds.dt, tz)
        de = ev.get("DTEND")
        if de is not None:
            e_ts, e_loc, _ = _to_local_ts(de.dt, tz)
        else:
            dur = ev.get("DURATION")
            delta = dur.dt if dur is not None else (dt.timedelta(days=1) if all_day else dt.timedelta(0))
            e_loc = s_loc + delta
            e_ts = int(e_loc.timestamp())
        if not all_day and e_ts - s_ts >= 86400:
            all_day = True  # eventos de vários dias (ex.: férias) tratam-se como "dia inteiro"
        busy = _s(ev.get("X-MICROSOFT-CDO-BUSYSTATUS")).upper()
        if busy:
            st = _BUSY_MAP.get(busy, "busy")
        else:  # Google & outros: TRANSP:TRANSPARENT = livre
            st = "free" if _s(ev.get("TRANSP")).upper() == "TRANSPARENT" else "busy"
        if status == "TENTATIVE":
            st = "tentative"
        teams = _find_teams(ev)
        out.append({
            "uid": "%s@%d" % (_s(ev.get("UID")), s_ts),
            "title": title or "(sem título)",
            "start": s_ts, "end": e_ts,
            "start_str": s_loc.strftime("%H:%M"), "end_str": e_loc.strftime("%H:%M"),
            "all_day": all_day,
            "location": _short_location(ev.get("LOCATION"), bool(teams)),
            "teams_url": teams,
            "status": st,
            "cancelled": False,
        })
    out.sort(key=lambda e: (e["start"], e["end"]))
    return out


def window_events(ics_bytes, now_ts=None, tz=None):
    tz = tz or _local_tz()
    now = dt.datetime.fromtimestamp(now_ts if now_ts else time.time(), tz)
    return parse_events(ics_bytes, now - dt.timedelta(days=1), now + dt.timedelta(days=2), tz)


def fetch_ics(url):
    if url.startswith("file://"):
        with open(url[7:], "rb") as f:
            return f.read()
    if not url.lower().startswith("https://") and not url.lower().startswith("http://"):
        raise ValueError("esquema inválido")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_SEC) as r:
        return r.read()


def test_url(url, tz):
    """Descarrega e analisa o ICS; devolve nº de eventos ou levanta ValueError (PT, sem o URL)."""
    try:
        data = fetch_ics(url)
    except Exception:
        raise ValueError("Não foi possível descarregar o calendário (verifique o link e a ligação)")
    try:
        return len(window_events(data, tz=tz))
    except Exception:
        raise ValueError("O link não devolveu um calendário ICS válido")


def merge_events(feeds):
    """feeds: lista de (cal_dict{id,name,color}, [eventos]) por ordem de prioridade.
    Junta tudo, marca cal_id/cal_name/cal_color e remove duplicados (mesmo UID + início):
    o primeiro calendário ganha."""
    seen = set()
    out = []
    for cal, events in feeds:
        for e in events:
            if e["uid"] in seen:
                continue
            seen.add(e["uid"])
            m = dict(e)
            m["cal_id"] = cal["id"]
            m["cal_name"] = cal["name"]
            m["cal_color"] = cal["color"]
            out.append(m)
    out.sort(key=lambda e: (e["start"], e["end"]))
    return out


def _host(url):
    try:
        import urllib.parse
        return urllib.parse.urlparse(url).hostname or ""
    except Exception:
        return ""


class CalendarWatcher:
    def __init__(self, config_dir, store=None):
        self._dir = config_dir
        self._store = store
        self._refresh_lock = threading.Lock()
        self._lock = threading.Lock()
        # id -> {"key": hash do url, "events": [...], "ok", "error", "last_fetch"}
        self._cache = {}
        self._started = False

    @property
    def _tz(self):
        if self._store is not None:
            try:
                return self._store.tzinfo()
            except Exception:
                pass
        return _local_tz()

    # -- configuração (os URLs nunca saem deste módulo) --
    def _read_calendars(self):
        if self._store is not None:
            return [c for c in self._store.calendars() if c.get("url")]
        try:
            with open(calendar_file(self._dir), "r", encoding="utf-8") as f:
                url = (json.load(f).get("ics_url") or "").strip()
            return [{"id": "work", "name": "Trabalho", "color": "#3b82f6", "url": url}] if url else []
        except Exception:
            return []

    def start(self):
        with self._lock:
            if self._started:
                return
            self._started = True
        threading.Thread(target=self._loop, name="deck-calendar", daemon=True).start()

    def _loop(self):
        while True:
            try:
                self.refresh()
            except Exception:
                pass
            time.sleep(FETCH_INTERVAL_SEC)

    def refresh(self):
        with self._refresh_lock:
            self._refresh()

    def refresh_async(self):
        threading.Thread(target=self.refresh, name="deck-calendar-now", daemon=True).start()

    def _fetch_one(self, cal, tz, results):
        try:
            results[cal["id"]] = ("ok", window_events(fetch_ics(cal["url"]), tz=tz))
        except Exception:
            # Mensagem genérica de propósito: exceções de urllib podem conter o URL.
            results[cal["id"]] = ("err", None)

    def _refresh(self):
        cals = self._read_calendars()
        tz = self._tz
        results = {}
        threads = [threading.Thread(target=self._fetch_one, args=(c, tz, results), daemon=True) for c in cals]
        for t in threads:
            t.start()
        for t in threads:
            t.join(FETCH_TIMEOUT_SEC * 2)
        now = int(time.time())
        with self._lock:
            ids = {c["id"] for c in cals}
            for cid in list(self._cache):
                if cid not in ids:
                    del self._cache[cid]
            for c in cals:
                key = hash(c["url"])
                ent = self._cache.get(c["id"])
                if ent is None or ent["key"] != key:
                    ent = {"key": key, "events": [], "ok": False, "error": None, "last_fetch": None}
                    self._cache[c["id"]] = ent
                kind, evs = results.get(c["id"], ("err", None))
                if kind == "ok":
                    ent.update(events=evs, ok=True, error=None, last_fetch=now)
                else:  # mantém o último resultado bom
                    ent.update(ok=False, error="Falha ao obter o calendário")

    def _meta(self):
        """Calendários configurados (sem URL), pela ordem das preferências."""
        return [{"id": c["id"], "name": c["name"], "color": c["color"], "host": _host(c["url"])}
                for c in self._read_calendars()]

    def calendars_status(self):
        out = []
        with self._lock:
            for m in self._meta():
                ent = self._cache.get(m["id"])
                st = dict(m)
                st.update(ok=bool(ent and ent["ok"]), last_fetch=ent["last_fetch"] if ent else None,
                          count=len(ent["events"]) if ent else 0)
                if ent and ent.get("error"):
                    st["error"] = ent["error"]
                out.append(st)
        return out

    def status(self):
        cs = self.calendars_status()
        if not cs:
            return {"ok": False, "error": "Calendário não configurado", "last_fetch": None,
                    "configured": False}
        st = {"ok": any(c["ok"] for c in cs), "configured": True,
              "last_fetch": max([c["last_fetch"] for c in cs if c["last_fetch"]] or [None])}
        if not st["ok"]:
            st["error"] = "Falha ao obter o calendário"
        return st

    def _merged(self):
        with self._lock:
            feeds = []
            for m in self._meta():
                ent = self._cache.get(m["id"])
                if ent:
                    feeds.append((m, list(ent["events"])))
        return merge_events(feeds)

    def _day_events(self, now_ts, offset):
        """Eventos do dia local (hoje + offset): dia inteiro primeiro, depois por hora."""
        now = dt.datetime.fromtimestamp(now_ts, self._tz)
        d0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
        d0 = (d0 + dt.timedelta(days=offset)).replace(hour=0, minute=0, second=0, microsecond=0)
        d1 = (d0 + dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        a, b = int(d0.timestamp()), int(d1.timestamp())
        res = [dict(e) for e in self._merged()
               if e["start"] < b and (e["end"] > a or (e["end"] == e["start"] and e["start"] >= a))]
        res.sort(key=lambda e: (0 if e["all_day"] else 1, e["start"], e["end"]))
        return res, d0.strftime("%Y-%m-%d")

    def today(self, now_ts=None):
        now_ts = int(now_ts if now_ts else time.time())
        res, _ = self._day_events(now_ts, 0)
        nxt = None
        for e in res:
            if e["all_day"]:
                continue
            e["in_progress"] = e["start"] <= now_ts < e["end"]
            if nxt is None and e["end"] > now_ts and e["status"] != "free":
                nxt = e
        for e in res:
            e.setdefault("in_progress", False)
            e["starts_in_min"] = None
            if not e["all_day"] and e["start"] > now_ts:
                e["starts_in_min"] = int((e["start"] - now_ts + 59) // 60)
        return {"events": res, "next_uid": nxt["uid"] if nxt else None, "now": now_ts}

    def tomorrow(self, now_ts=None):
        """Eventos de amanhã (lista simples) e a data YYYY-MM-DD."""
        now_ts = int(now_ts if now_ts else time.time())
        res, date = self._day_events(now_ts, 1)
        return {"events": res, "date": date}

    def event(self, uid):
        for e in self._merged():
            if e["uid"] == uid:
                return dict(e)
        return None

    def next_str(self):
        t = self.today()
        for e in t["events"]:
            if e["uid"] == t["next_uid"]:
                return e["start_str"]
        return None
