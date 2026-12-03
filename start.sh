#!/bin/zsh
cd "$(dirname "$0")"

if [ ! -f "./temp_sensor" ]; then
  clang -O2 -framework IOKit -framework CoreFoundation temp_sensor.c -o temp_sensor
fi

if [ ! -f "./media_key" ]; then
  clang -O2 -framework Cocoa media_key.m -o media_key
fi

exec python3 server.py
