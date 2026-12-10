#!/data/data/com.termux/files/usr/bin/bash

clear
echo "================================"
echo "       NAHID PUBLIC SERVER"
echo "================================"

echo "[+] Starting Flask Server..."

python app.py &
FLASK_PID=$!

sleep 3

echo "[+] Starting Public Tunnel..."
cloudflared tunnel --url http://127.0.0.1:5000

kill $FLASK_PID 2>/dev/null
