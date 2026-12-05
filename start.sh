#!/data/data/com.termux/files/usr/bin/bash
cd "$(dirname "$0")"
termux-wake-lock
nohup python jarvis.py > jarvis.log 2>&1 &
echo "Jarvis started (log: tail -f jarvis.log)"
