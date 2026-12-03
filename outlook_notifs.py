"""Leitura das notificações do Outlook guardadas pelo macOS (Fase 0: diagnóstico).

O macOS guarda as notificações entregues numa base SQLite protegida pelo TCC.
Para a ler, o app precisa de "Acesso total ao disco".
"""
import datetime
import json
import os
import plistlib
import re
import sqlite3
import subprocess
import tempfile
import threading
import time

DB_CANDIDATES = [
    os.path.expanduser("~/Library/Group Containers/group.com.apple.usernoted/db2/db"),
]

OUTLOOK_HINTS = ("outlook",)

# Devolve o tzinfo das preferências (definido pelo server); None = fuso do sistema
_TZ_PROVIDER = None


def set_tz_provider(fn):
    global _TZ_PROVIDER
    _TZ_PROVIDER = fn


# Datas na base de notificações são segundos desde 2001-01-01 (Core Data / NSDate)
_MAC_EPOCH = 978307200


def _legacy_db_path():
    try:
        d = subprocess.check_output(["getconf", "DARWIN_USER_DIR"], text=True).strip()
        return os.path.join(d, "com.apple.notificationcenter", "db2", "db")
    except Exception:
        return None


def find_db():
    override = os.environ.get("DECK_NOTIF_DB")
    if override:
        if os.path.exists(override):
            return override, None
        return override, "nao_encontrada"
    paths = list(DB_CANDIDATES)
    legacy = _legacy_db_path()
    if legacy:
        paths.append(legacy)
    for p in paths:
        try:
            if os.path.exists(p):
                return p, None
        except PermissionError:
            return p, "sem_permissao"
    # os.path.exists devolve False quando a pasta está protegida: distinguir pelo listdir
    try:
        os.listdir(os.path.dirname(os.path.dirname(paths[0])))
    except PermissionError:
        return paths[0], "sem_permissao"
    except FileNotFoundError:
        pass
    return None, "nao_encontrada"


def _connect(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)


def _describe(value, depth=0):
    """Descreve a estrutura de um valor sem expor o conteúdo (só tipos e tamanhos)."""
    if depth > 4:
        return "…"
    if isinstance(value, dict):
        return {str(k): _describe(v, depth + 1) for k, v in list(value.items())[:40]}
    if isinstance(value, (list, tuple)):
        return [_describe(v, depth + 1) for v in value[:3]]
    if isinstance(value, str):
        return f"str({len(value)})"
    if isinstance(value, bytes):
        return f"bytes({len(value)})"
    return type(value).__name__


def run_diagnostic():
    """Devolve um dicionário com o resultado do diagnóstico (sem conteúdo das notificações)."""
    out = {"ok": False, "checked_at": int(time.time())}
    path, problem = find_db()
    out["db_path"] = path
    if problem == "sem_permissao":
        out["error"] = "Sem permissão: dê 'Acesso total ao disco' ao Mac Tablet Deck."
        return out
    if not path:
        out["error"] = "Base de notificações não encontrada neste macOS."
        return out
    try:
        con = _connect(path)
        cur = con.cursor()
        tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    except Exception as exc:
        if "unable to open" in str(exc) or "authorization" in str(exc):
            out["error"] = "Sem permissão: dê 'Acesso total ao disco' ao Mac Tablet Deck."
        else:
            out["error"] = f"Não foi possível abrir a base: {exc}"
        return out
    try:
        tables =[r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        out["tables"] = tables
        out["schema"] = {}
        for t in ("app", "record"):
            if t in tables:
                out["schema"][t] = [r[1] for r in cur.execute(f"PRAGMA table_info({t})")]
        if "app" not in tables or "record" not in tables:
            out["error"] = "Formato da base diferente do esperado."
            return out

        apps = list(cur.execute("SELECT app_id, identifier FROM app"))
        out["app_count"] = len(apps)
        outlook = [(a, i) for a, i in apps if i and any(h in i.lower() for h in OUTLOOK_HINTS)]
        out["outlook_identifiers"] = [i for _a, i in outlook]
        if not outlook:
            out["ok"] = True
            out["warning"] = "Nenhuma notificação do Outlook na base (ative as notificações do Outlook)."
            return out

        ids = [a for a, _i in outlook]
        qmarks = ",".join("?" * len(ids))
        rec_cols = out["schema"]["record"]
        date_col = "delivered_date" if "delivered_date" in rec_cols else None
        out["outlook_records"] = cur.execute(
            f"SELECT COUNT(*) FROM record WHERE app_id IN ({qmarks})", ids).fetchone()[0]
        order = f"ORDER BY {date_col} DESC" if date_col else "ORDER BY rowid DESC"
        row = cur.execute(
            f"SELECT data{', ' + date_col if date_col else ''} FROM record WHERE app_id IN ({qmarks}) {order} LIMIT 1",
            ids).fetchone()
        if row:
            blob = row[0]
            if date_col and row[1]:
                out["latest_delivered"] = time.strftime(
                    "%Y-%m-%d %H:%M", time.localtime(row[1] + _MAC_EPOCH))
            try:
                pl = plistlib.loads(blob)
                out["latest_structure"] = _describe(pl)
                req = pl.get("req", {}) if isinstance(pl, dict) else {}
                out["latest_has_title"] = bool(req.get("titl"))
                out["latest_has_body"] = bool(req.get("body"))
            except Exception as exc:
                out["plist_error"] = str(exc)
        try:
            cats, thre_lens = {}, {}
            for (blob,) in cur.execute(
                    f"SELECT data FROM record WHERE app_id IN ({qmarks})", ids):
                try:
                    req = (plistlib.loads(blob) or {}).get("req", {}) or {}
                except Exception:
                    continue
                c = req.get("cate")
                c = str(c) if c is not None else "(sem)"
                cats[c] = cats.get(c, 0) + 1
                t = req.get("thre")
                tl = str(len(t)) if isinstance(t, str) else "(sem)"
                thre_lens[tl] = thre_lens.get(tl, 0) + 1
            out["categories"] = {"cate": cats, "thre_lengths": thre_lens}
        except Exception as exc:
            out["categories_error"] = str(exc)
        out["ok"] = True
        return out
    except Exception as exc:
        out["error"] = f"Erro a ler a base: {exc}"
        return out
    finally:
        con.close()


def write_diagnostic(dest_dir):
    res = run_diagnostic()
    try:
        os.makedirs(dest_dir, exist_ok=True)
        with open(os.path.join(dest_dir, "outlook_diag.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return res


# ---------------------------------------------------------------------------
# Watcher: lê as notificações novas do Outlook e mantém um histórico
# ---------------------------------------------------------------------------

POLL_OK_SEC = 3
POLL_ERR_SEC = 30
MAX_ALERTS = 50
FIRST_RUN_IMPORT = 20
MEETING_HINTS = ("calendar", "meeting", "reminder", "event", "agenda")
MSG_PERM = "Sem permissão para ler as notificações (Acesso total ao disco)"
MSG_MISSING = "Base de notificações do macOS não encontrada"
MSG_SCHEMA = "Formato da base de notificações diferente do esperado"


# O Outlook usa a mesma categoria ("OLAlertsNotificationCategorydentifier") para e-mails;
# lembretes de reunião reconhecem-se pelo texto: intervalo de horas ou "começa em N min".
_MEETING_TEXT_RE = re.compile(
    r"(\b\d{1,2}:\d{2}\s*[-–]\s*\d{1,2}:\d{2}\b)"
    r"|(\b(em|in|daqui a)\s+\d+\s*(min|minutos|minutes|h|horas|hours)\b)"
    r"|(\b(come[cç]a|starts?|starting|agora|now|lembrete|reminder|teams meeting|reuni[aã]o do microsoft teams)\b)",
    re.IGNORECASE,
)


def _looks_like_meeting(sub, body):
    return bool(_MEETING_TEXT_RE.search(sub or "")) or bool(
        re.match(r"^\s*(\d{1,2}:\d{2}\s*[-–]|microsoft teams|teams meeting|reuni[aã]o do microsoft teams)",
                 body or "", re.IGNORECASE))


def _text(v):
    return v.strip() if isinstance(v, str) else ""


def parse_record(rec_id, blob, delivered):
    """Converte uma linha da base num alerta (ou None se não houver conteúdo)."""
    try:
        pl = plistlib.loads(blob)
    except Exception:
        return None
    if not isinstance(pl, dict):
        return None
    req = pl.get("req")
    if not isinstance(req, dict):
        req = {}
    title, sub, body = _text(req.get("titl")), _text(req.get("subt")), _text(req.get("body"))
    if not title and not body:
        return None
    cate = req.get("cate")
    cate = cate if isinstance(cate, str) else ""
    thre = req.get("thre")
    thre = thre if isinstance(thre, str) else ""
    hay = (cate + " " + thre).lower()
    kind = "meeting" if any(h in hay for h in MEETING_HINTS) else "mail"
    if kind == "mail" and _looks_like_meeting(sub, body):
        kind = "meeting"
    ts = None
    if isinstance(delivered, (int, float)) and delivered:
        ts = int(delivered + _MAC_EPOCH)
    else:
        d = pl.get("date")
        if isinstance(d, (int, float)) and d:
            ts = int(d + _MAC_EPOCH)
    if not ts:
        ts = int(time.time())
    try:
        tz = _TZ_PROVIDER() if _TZ_PROVIDER else None
    except Exception:
        tz = None
    if tz is not None:
        lt = datetime.datetime.fromtimestamp(ts, tz)
        t_str, d_str = lt.strftime("%H:%M"), lt.strftime("%Y-%m-%d")
    else:
        lt = time.localtime(ts)
        t_str, d_str = time.strftime("%H:%M", lt), time.strftime("%Y-%m-%d", lt)
    return {
        "id": int(rec_id), "kind": kind, "title": title, "subtitle": sub, "body": body,
        "ts": ts, "time": t_str, "date": d_str,
        "category": cate,
    }


class OutlookWatcher:
    def __init__(self, config_dir):
        self._dir = config_dir
        self._lock = threading.Lock()
        self._thread = None
        self._alerts = []          # mais novos primeiro
        self._last_rec_id = 0
        self._seen_id = 0
        self._loaded = False
        self._status = {"ok": False, "error": "A iniciar…", "last_check": None}

    # --- persistência ---
    def _hist_path(self):
        return os.path.join(self._dir, "outlook_history.json")

    def _load_history(self):
        try:
            with open(self._hist_path(), "r", encoding="utf-8") as f:
                d = json.load(f)
            alerts = [a for a in d.get("alerts", []) if isinstance(a, dict) and "id" in a]
            with self._lock:
                self._alerts = sorted(alerts, key=lambda a: -a["id"])[:MAX_ALERTS]
                self._last_rec_id = int(d.get("last_rec_id", 0))
                self._seen_id = int(d.get("seen_id", 0))
            return True
        except Exception:
            return False

    def _save(self):
        with self._lock:
            data = {"last_rec_id": self._last_rec_id, "seen_id": self._seen_id,
                    "alerts": list(self._alerts)}
        try:
            os.makedirs(self._dir, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self._dir, prefix=".outlook_history.")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, self._hist_path())
        except Exception:
            pass

    # --- API pública ---
    def start(self):
        with self._lock:
            if self._thread is not None:
                return
            self._thread = threading.Thread(target=self._run, name="outlook-watch", daemon=True)
            t = self._thread
        t.start()

    def status(self):
        with self._lock:
            return dict(self._status)

    def alerts(self):
        with self._lock:
            return list(self._alerts)

    def new_since(self, since):
        with self._lock:
            return sorted((a for a in self._alerts if a["id"] > since), key=lambda a: a["id"])

    def max_id(self):
        with self._lock:
            return max([a["id"] for a in self._alerts] or [0])

    def unseen(self):
        with self._lock:
            return sum(1 for a in self._alerts if a["id"] > self._seen_id)

    def mark_seen(self, up_to):
        try:
            up_to = int(up_to)
        except (TypeError, ValueError):
            return self.seen_id()
        changed = False
        with self._lock:
            if up_to > self._seen_id:
                self._seen_id = up_to
                changed = True
            cur = self._seen_id
        if changed:
            self._save()
        return cur

    def seen_id(self):
        with self._lock:
            return self._seen_id

    # --- thread ---
    def _set_status(self, ok, error=None):
        with self._lock:
            self._status = {"ok": ok, "last_check": int(time.time())}
            if error:
                self._status["error"] = error

    def _run(self):
        first_run = not self._load_history()
        while True:
            try:
                self._poll(first_run)
                first_run = False if self.status().get("ok") else first_run
                delay = POLL_OK_SEC
            except Exception as exc:  # nunca deixa a thread morrer
                self._set_status(False, self._classify(exc))
                delay = POLL_ERR_SEC
            time.sleep(delay)

    @staticmethod
    def _classify(exc):
        msg = str(exc).lower()
        if isinstance(exc, PermissionError) or "unable to open" in msg \
                or "authorization" in msg or "not permitted" in msg:
            return MSG_PERM
        if isinstance(exc, FileNotFoundError):
            return MSG_MISSING
        if isinstance(exc, sqlite3.DatabaseError):
            return MSG_SCHEMA if "no such" in msg else "Erro a ler a base de notificações"
        return "Erro a ler as notificações: " + str(exc)

    def _poll(self, first_run):
        path, problem = find_db()
        if problem == "sem_permissao":
            raise PermissionError("tcc")
        if not path or problem:
            raise FileNotFoundError("db")
        con = _connect(path)
        try:
            cur = con.cursor()
            tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            if "app" not in tables or "record" not in tables:
                raise sqlite3.DatabaseError("no such table: app/record")
            cols = [r[1] for r in cur.execute("PRAGMA table_info(record)")]
            if not all(c in cols for c in ("rec_id", "app_id", "data")):
                raise sqlite3.DatabaseError("no such column")
            has_date = "delivered_date" in cols
            ids = [a for a, i in cur.execute("SELECT app_id, identifier FROM app")
                   if i and any(h in i.lower() for h in OUTLOOK_HINTS)]
            rows = []
            if ids:
                q = ",".join("?" * len(ids))
                sel = f"SELECT rec_id, data{', delivered_date' if has_date else ''} FROM record WHERE app_id IN ({q})"
                if first_run:
                    rows = list(cur.execute(sel + f" ORDER BY rec_id DESC LIMIT {FIRST_RUN_IMPORT}", ids))
                    rows.reverse()
                else:
                    rows = list(cur.execute(sel + " AND rec_id > ? ORDER BY rec_id ASC",
                                            ids + [self._last_rec_id]))
        finally:
            con.close()
        parsed = []
        top = 0
        for row in rows:
            top = max(top, row[0])
            a = parse_record(row[0], row[1], row[2] if has_date else None)
            if a:
                parsed.append(a)
        with self._lock:
            if parsed:
                have = {a["id"] for a in self._alerts}
                merged = self._alerts + [a for a in parsed if a["id"] not in have]
                self._alerts = sorted(merged, key=lambda a: -a["id"])[:MAX_ALERTS]
            if top > self._last_rec_id:
                self._last_rec_id = top
            if first_run and parsed:
                self._seen_id = max(self._seen_id, max(a["id"] for a in parsed))
            changed = bool(parsed) or top > 0 or first_run
        self._set_status(True)
        if changed:
            self._save()


if __name__ == "__main__":
    print(json.dumps(run_diagnostic(), ensure_ascii=False, indent=2))
