"""
Export all trades from a running CryptoBot Pro server to CSV (and JSON).

Usage:
    python export_trades.py --base https://86.50.20.202 --user admin
    (password is prompted; or set BOT_PASSWORD / BOT_TOKEN env vars)

The server's certificate is checked, because your password is sent to it. For a
server with a self-signed certificate, pass its certificate file (--cert server.crt),
or use --insecure on a network you trust.
"""
import argparse
import csv
import getpass
import json
import os
import sys

import requests
import urllib3

FIELDS = [
    "id", "symbol", "side", "strategy", "entry_price", "exit_price", "quantity",
    "profit_loss", "profit_loss_percent", "stop_loss_price", "take_profit_price",
    "status", "is_paper_trade", "opened_at", "closed_at", "exit_reason", "notes",
]


def get_token(s, base, user, verify):
    token = os.getenv("BOT_TOKEN")
    if token:
        return token
    password = os.getenv("BOT_PASSWORD") or getpass.getpass(f"Password for {user}: ")
    r = s.post(f"{base}/api/auth/login", json={"username": user, "password": password}, verify=verify, timeout=30)
    if r.status_code == 404:  # auth router may be mounted without /api
        r = s.post(f"{base}/auth/login", json={"username": user, "password": password}, verify=verify, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://86.50.20.202")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--status", help="OPEN / CLOSED filter (optional)")
    ap.add_argument("--out", default="trades")
    ap.add_argument("--cert", help="certificate file of a server with a self-signed certificate")
    ap.add_argument("--insecure", action="store_true", help="do not check the certificate")
    a = ap.parse_args()
    base = a.base.rstrip("/")
    verify = False if a.insecure else (a.cert or True)
    if a.insecure:
        urllib3.disable_warnings()

    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {get_token(s, base, a.user, verify)}"

    trades, offset = [], 0
    while True:
        params = {"limit": 500, "offset": offset}
        if a.status:
            params["status"] = a.status
        r = s.get(f"{base}/api/trades", params=params, verify=verify, timeout=60)
        r.raise_for_status()
        page = r.json()
        trades += page
        if len(page) < 500:
            break
        offset += 500

    with open(f"{a.out}.json", "w") as f:
        json.dump(trades, f, indent=2)
    with open(f"{a.out}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(trades)

    closed = [t for t in trades if t.get("profit_loss") is not None]
    wins = sum(1 for t in closed if t["profit_loss"] > 0)
    print(f"Saved {len(trades)} trades -> {a.out}.csv / {a.out}.json")
    if closed:
        print(f"Closed: {len(closed)}  win rate: {wins/len(closed):.1%}  "
              f"total P&L: {sum(t['profit_loss'] for t in closed):.2f}")


if __name__ == "__main__":
    sys.exit(main())
