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
# Assina com o certificado local fixo (se existir) para o macOS manter as permissões
# (Acesso total ao disco, Automação) entre builds. Sem ele, usa assinatura ad-hoc.
SIGN_ID="Mac Tablet Deck Local Signing"
if security find-identity -p codesigning 2>/dev/null | grep -q "\"$SIGN_ID\""; then
  codesign --force --deep -s "$SIGN_ID" "$APP"
  echo "Assinado com: $SIGN_ID"
else
  codesign --force --deep -s - "$APP"
  echo "Aviso: certificado '$SIGN_ID' não encontrado; assinatura ad-hoc (as permissões podem ser pedidas de novo)."
fi

INSTALLED="$HOME/Applications/Mac Tablet Deck.app"

# Se o app estiver aberto, fecha-o antes de substituir (senão continua a correr o código antigo)
RUNNING_PIDS=$(pgrep -f "Mac Tablet Deck.app/Contents/MacOS/MacTabletDeck" || true)
if [ -n "$RUNNING_PIDS" ]; then
  echo "A fechar o Mac Tablet Deck em execução..."
  kill $RUNNING_PIDS 2>/dev/null || true
  for i in 1 2 3 4 5 6 7 8 9 10; do
    pgrep -f "Mac Tablet Deck.app/Contents/MacOS/MacTabletDeck" >/dev/null || break
    sleep 0.5
  done
fi

mkdir -p "$HOME/Applications"
rm -rf "$INSTALLED"
ditto "$APP" "$INSTALLED"

if [ -n "$RUNNING_PIDS" ]; then
  open "$INSTALLED"
  echo "Mac Tablet Deck reaberto com a nova versão."
fi

echo ""
echo "Instalado em: $INSTALLED"
echo "Abrir: open \"$HOME/Applications/Mac Tablet Deck.app\" (ou pelo Spotlight)"
