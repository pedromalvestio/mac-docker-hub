#!/bin/zsh
set -e
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt -r requirements-build.txt

[ -f temp_sensor ] || clang -O2 -framework IOKit -framework CoreFoundation temp_sensor.c -o temp_sensor
[ -f media_key ] || clang -O2 -framework Cocoa media_key.m -o media_key
[ -f assets/AppIcon.icns ] || .venv/bin/python tools/make_app_icon.py

.venv/bin/pyinstaller --noconfirm --clean MacTabletDeck.spec

APP="dist/Mac Tablet Deck.app"
codesign --force --deep -s - "$APP"

mkdir -p "$HOME/Applications"
rm -rf "$HOME/Applications/Mac Tablet Deck.app"
ditto "$APP" "$HOME/Applications/Mac Tablet Deck.app"

echo ""
echo "Instalado em: $HOME/Applications/Mac Tablet Deck.app"
echo "Abrir: open \"$HOME/Applications/Mac Tablet Deck.app\" (ou pelo Spotlight)"
