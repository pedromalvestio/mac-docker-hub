"""Editor dos botões do deck (página de Preferências, só no próprio Mac).

Valida a lista de botões vinda do editor, grava-a no buttons.json (só a chave "buttons",
o resto do ficheiro fica como está), lista as apps instaladas e extrai o ícone de uma app
para PNG (pasta icons/ ao lado do buttons.json, servida em /user-icons/).
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading

MAX_BUTTONS = 24
MAX_TARGETS = 5
TARGET_TYPES = ("app", "url", "cli_terminal")
ICON_PX = 128

_ID_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_ICON_RE = re.compile(r"^/(icons|user-icons)/([a-z0-9_-]{1,40})\.png(\?v=\d{1,12})?$")
_APP_DIRS = ("/Applications", "/Applications/Utilities", os.path.expanduser("~/Applications"),
             "/System/Applications", "/System/Applications/Utilities")
_LOCK = threading.Lock()

# Desenha o ícone que o Finder mostra para a app (funciona também com Assets.car)
_ICON_JXA = r"""
ObjC.import('AppKit');
function run(argv) {
  var img = $.NSWorkspace.sharedWorkspace.iconForFile(argv[0]);
  var size = parseInt(argv[2], 10);
  var rep = $.NSBitmapImageRep.alloc.initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel(null, size, size, 8, 4, true, false, $.NSCalibratedRGBColorSpace, 0, 0);
  $.NSGraphicsContext.saveGraphicsState;
  $.NSGraphicsContext.setCurrentContext($.NSGraphicsContext.graphicsContextWithBitmapImageRep(rep));
  img.drawInRectFromRectOperationFraction($.NSMakeRect(0, 0, size, size), $.NSZeroRect, $.NSCompositingOperationCopy, 1.0);
  $.NSGraphicsContext.restoreGraphicsState;
  var data = rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $());
  return data.writeToFileAtomically(argv[1], true) ? "ok" : "fail";
}
"""


def user_icons_dir(config_dir):
    return os.path.join(config_dir, "icons")


def list_apps():
    """Nomes das apps instaladas (sem .app), ordenados, sem repetidos."""
    names = set()
    for d in _APP_DIRS:
        try:
            for n in os.listdir(d):
                if n.endswith(".app") and not n.startswith("."):
                    names.add(n[:-4])
        except OSError:
            continue
    return sorted(names, key=str.lower)


def app_path(name):
    if not isinstance(name, str) or not name or "/" in name or name.startswith("."):
        return None
    for d in _APP_DIRS:
        p = os.path.join(d, name + ".app")
        if os.path.isdir(p):
            return p
    return None


def extract_icon(name, dest):
    """Grava em `dest` o ícone da app `name` como PNG 128 px. Devolve True se conseguiu."""
    p = app_path(name)
    if not p:
        return False
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest), prefix=".icon-", suffix=".png")
    os.close(fd)
    try:
        res = subprocess.run(["osascript", "-l", "JavaScript", "-e", _ICON_JXA, p, tmp, str(ICON_PX)],
                             capture_output=True, text=True, timeout=10)
        if res.returncode != 0 or res.stdout.strip() != "ok" or os.path.getsize(tmp) < 100:
            return False
        os.replace(tmp, dest)
        return True
    except Exception:
        return False
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def icon_png(name):
    """Bytes PNG do ícone da app (pré-visualização no editor) ou None."""
    d = tempfile.mkdtemp(prefix="deck-icon-")
    try:
        dest = os.path.join(d, "icon.png")
        if extract_icon(name, dest):
            with open(dest, "rb") as f:
                return f.read()
        return None
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _slug(label):
    s = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    return s[:24] or "botao"


def _clean_text(v, field, lo, hi):
    if not isinstance(v, str):
        raise ValueError(f"{field} inválido")
    v = v.strip()
    if not (lo <= len(v) <= hi):
        raise ValueError(f"{field}: entre {lo} e {hi} caracteres")
    if any(ord(c) < 32 for c in v):
        raise ValueError(f"{field} tem caracteres inválidos")
    return v


def _clean_target(t, label):
    if not isinstance(t, dict) or t.get("type") not in TARGET_TYPES:
        raise ValueError(f"{label}: tipo de ação inválido")
    kind = t["type"]
    if kind == "app":
        v = _clean_text(t.get("target"), f"{label}: nome da app", 1, 80)
        if "/" in v:
            raise ValueError(f"{label}: escreva só o nome da app (sem pastas)")
    elif kind == "url":
        v = _clean_text(t.get("target"), f"{label}: link", 1, 2000)
        if not re.match(r"^https?://", v, re.I):
            raise ValueError(f"{label}: o link tem de começar por http:// ou https://")
    else:
        v = _clean_text(t.get("target"), f"{label}: comando", 1, 300)
        if '"' in v or "\\" in v:
            raise ValueError(f"{label}: o comando não pode ter aspas nem \\")
    return {"type": kind, "target": v}


def clean_buttons(items, reserved_ids, static_icons_dir, config_dir):
    """Valida a lista vinda do editor. Devolve (botões limpos, ícones de app a extrair)."""
    if not isinstance(items, list):
        raise ValueError("Lista de botões inválida")
    if len(items) > MAX_BUTTONS:
        raise ValueError(f"No máximo {MAX_BUTTONS} botões")
    out, used, to_extract = [], set(reserved_ids), []
    for i, b in enumerate(items):
        if not isinstance(b, dict):
            raise ValueError("Botão inválido")
        label = _clean_text(b.get("label"), f"Nome do botão {i + 1}", 1, 24)
        targets = b.get("targets")
        if not isinstance(targets, list) or not (1 <= len(targets) <= MAX_TARGETS):
            raise ValueError(f"{label}: indique o que o botão abre")
        targets = [_clean_target(t, label) for t in targets]

        bid = b.get("id")
        if not (isinstance(bid, str) and _ID_RE.match(bid)) or bid in used:
            base = _slug(label)
            bid, n = base, 2
            while bid in used:
                bid, n = f"{base}_{n}", n + 1
        used.add(bid)

        color = b.get("color") or "#2563eb"
        if not isinstance(color, str) or not _COLOR_RE.match(color):
            raise ValueError(f"{label}: cor inválida")
        badge = b.get("badge") or label[:2].upper()
        badge = _clean_text(badge, f"{label}: letras", 1, 3)

        item = {"id": bid, "label": label}
        sub = b.get("sublabel")
        if isinstance(sub, str) and sub.strip():
            item["sublabel"] = _clean_text(sub, f"{label}: legenda", 1, 24)
        item["badge"] = badge

        icon = b.get("icon") or ""
        if not isinstance(icon, str):
            raise ValueError(f"{label}: ícone inválido")
        if icon.startswith("app:"):
            app = icon[4:]
            if not any(t["type"] == "app" and t["target"] == app for t in targets):
                raise ValueError(f"{label}: o ícone tem de ser de uma das apps do botão")
            to_extract.append((bid, app))
            item["icon"] = None  # preenchido depois de extrair
        elif icon:
            m = _ICON_RE.match(icon)
            base_dir = static_icons_dir if m and m.group(1) == "icons" else user_icons_dir(config_dir)
            if not m or not os.path.isfile(os.path.join(base_dir, m.group(2) + ".png")):
                raise ValueError(f"{label}: ícone não encontrado")
            item["icon"] = icon
        item["color"] = color
        if len(targets) == 1:
            item.update(targets[0])
        else:
            item["type"] = "multi"
            item["targets"] = targets
        out.append(item)
    return out, to_extract


def save_buttons(config_path, items, static_icons_dir):
    """Valida, extrai ícones novos e grava os botões no buttons.json. Devolve os botões gravados."""
    config_dir = os.path.dirname(config_path)
    with _LOCK:
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        reserved = {q.get("id") for q in cfg.get("quick_actions", []) if isinstance(q, dict)}
        buttons, to_extract = clean_buttons(items, reserved, static_icons_dir, config_dir)

        if to_extract:
            icons_dir = user_icons_dir(config_dir)
            os.makedirs(icons_dir, exist_ok=True)
            stamp = str(int(os.path.getmtime(config_path) * 1000) % 10**12)
            by_id = {b["id"]: b for b in buttons}
            for bid, app in to_extract:
                ok = extract_icon(app, os.path.join(icons_dir, bid + ".png"))
                if ok:
                    by_id[bid]["icon"] = f"/user-icons/{bid}.png?v={stamp}"
                else:
                    by_id[bid].pop("icon", None)
        for b in buttons:
            if b.get("icon") is None:
                b.pop("icon", None)

        cfg["buttons"] = buttons
        shutil.copyfile(config_path, config_path + ".bak")
        fd, tmp = tempfile.mkstemp(dir=config_dir, prefix=".buttons-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(tmp, config_path)
        except Exception:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise
        _remove_orphan_icons(config_dir, buttons)
        return buttons


def _remove_orphan_icons(config_dir, buttons):
    d = user_icons_dir(config_dir)
    keep = set()
    for b in buttons:
        m = _ICON_RE.match(b.get("icon") or "")
        if m and m.group(1) == "user-icons":
            keep.add(m.group(2) + ".png")
    try:
        for n in os.listdir(d):
            if n.endswith(".png") and n not in keep:
                os.remove(os.path.join(d, n))
    except OSError:
        pass


def editor_view(buttons):
    """Botões no formato do editor: cada um com a lista `targets` (1 ou mais)."""
    out = []
    for b in buttons:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "multi":
            targets = [{"type": t.get("type"), "target": t.get("target", "")}
                       for t in b.get("targets", []) if isinstance(t, dict)]
        else:
            targets = [{"type": b.get("type"), "target": b.get("target", "")}]
        out.append({"id": b.get("id"), "label": b.get("label", ""), "sublabel": b.get("sublabel", ""),
                    "badge": b.get("badge", ""), "color": b.get("color", "#2563eb"),
                    "icon": b.get("icon", ""), "targets": targets})
    return out
