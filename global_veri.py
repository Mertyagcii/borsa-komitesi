"""Küresel piyasa günlükleri (ücretsiz, anahtarsız): VIX, S&P 500, Dolar endeksi, altın, Brent, gelişen piyasalar (EEM), USDTRY -> global_gunluk.json.
Kaynak: Yahoo Finance grafik uç noktası. Kırılgan olabilir (limit/engel): hata verirse mevcut dosya korunur, hat durmaz. Yalnız DENEY hattı kullanır (deneyler/e004); canlı tahmine bağlı değildir.
Tazelik: Veri Polisi bu dosyanın son tarihine bakar."""
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

HERE = Path(__file__).parent
OUT = HERE / "global_gunluk.json"
TR = timezone(timedelta(hours=3))
SYMS = {"vix": "^VIX", "spx": "^GSPC", "dxy": "DX-Y.NYB", "gold": "GC=F", "brent": "BZ=F", "eem": "EEM", "usdtry": "USDTRY=X"}
UA = {"User-Agent": "Mozilla/5.0 (compatible; EndeksaEgitim/1.0)"}


def fetch(sym, rng="3y"):
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}", params={"range": rng, "interval": "1d"}, headers=UA, timeout=30)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    ts, cl = res["timestamp"], res["indicators"]["quote"][0]["close"]
    rows = [(datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d"), round(c, 4)) for t, c in zip(ts, cl) if c is not None]
    return {"d": [a for a, _ in rows], "c": [b for _, b in rows]}


def main():
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"s": {}}
    got = 0
    for k, sym in SYMS.items():
        try:
            old["s"][k] = fetch(sym); got += 1
        except Exception as e:
            print(k, "alınamadı:", str(e)[:100])
        time.sleep(1)
    if got:
        old["generated"] = datetime.now(TR).strftime("%Y-%m-%d %H:%M")
        OUT.write_text(json.dumps(old, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{got}/{len(SYMS)} seri alındı")
    return 0


if __name__ == "__main__":
    sys.exit(main())
