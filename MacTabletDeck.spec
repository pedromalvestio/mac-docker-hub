# -*- mode: python ; coding: utf-8 -*-
a = Analysis(
    ["menubar_app.py"],
    pathex=[],
    binaries=[("temp_sensor", "."), ("media_key", ".")],
    datas=[("static", "static"), ("assets", "assets"), ("buttons.json", ".")],
    hiddenimports=["rumps", "objc", "AppKit", "Foundation", "PyObjCTools"],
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
