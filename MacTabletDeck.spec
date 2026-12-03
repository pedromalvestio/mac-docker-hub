# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

_cal_datas = []
_cal_hidden = []
for _pkg in ("icalendar", "recurring_ical_events", "x_wr_timezone", "tzdata", "dateutil"):
    try:
        _cal_datas += collect_data_files(_pkg)
        _cal_hidden += collect_submodules(_pkg)
    except Exception:
        pass

a = Analysis(
    ["menubar_app.py"],
    pathex=[],
    binaries=[("temp_sensor", "."), ("media_key", ".")],
    datas=[("static", "static"), ("assets", "assets"), ("buttons.json", ".")] + _cal_datas,
    hiddenimports=["rumps", "objc", "AppKit", "Foundation", "PyObjCTools", "calendar_ics", "zoneinfo"] + _cal_hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MacTabletDeck",
          debug=False, strip=False, upx=False, console=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="MacTabletDeck")
app = BUNDLE(
    coll,
    name="Mac Tablet Deck.app",
    icon="assets/AppIcon.icns",
    bundle_identifier="local.mactabletdeck",
    info_plist={
        "LSUIElement": True,
        "CFBundleName": "Mac Tablet Deck",
        "CFBundleDisplayName": "Mac Tablet Deck",
        "CFBundleShortVersionString": "0.1.0",
        "NSAppleEventsUsageDescription": "O Mac Tablet Deck controla Spotify, Música, Chrome e Terminal a partir do tablet.",
        "NSHighResolutionCapable": True,
    },
)
