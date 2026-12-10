"""TradingView'den günlük fiyat geçmişi çeker (tvdatafeed) ve gerçek geri test istatistikleri üretir.

Sinyaller (Bollinger 20,2 alt bandı):
  A = kapanış alt banda değdi/altına indi
  B = A ve kapanış SMA50 altında   (Livermore'un "düşen bıçağı")
  C = A ve kapanış SMA50 üstünde
Her sinyalden sonra 5/10/20 işlem günü getirisi ölçülür; art arda gelen sinyaller 5 gün seyreltilir.
Notlar: işlem maliyeti yok, hayatta kalan (bugün listede olan) hisseler üzerinden, geçmiş geleceği garanti etmez.
"""
import argparse
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from fetcher import TZ, liquid_names

HERE = Path(__file__).parent
OUT = HERE / "history.json"
HORIZONS = (5, 10, 20)
N_BARS = 800
KEEP_CLOSES = 170
CANDLE_BARS = 130


def make_candles(frames: dict, axis_idx) -> dict:
    """Mum grafiği için son CANDLE_BARS günün açılış/yüksek/düşük/kapanış ve HACİM (v, lot) değerleri (ortak tarih ekseni; eksik gün None). Hacim gün içi eğilim modelinin özellikleri içindir."""
    axis = [str(d)[:10] for d in list(axis_idx)[-CANDLE_BARS:]]
    pos = {d: i for i, d in enumerate(axis)}
    out = {"dates": axis, "stocks": {}}
    for nm, df in frames.items():
        o, h, l, c, v = ([None] * len(axis) for _ in range(5))
        vol = df["volume"].to_numpy() if "volume" in df.columns else [np.nan] * len(df)
        for d, row, vv in zip(df.index, df[["open", "high", "low", "close"]].to_numpy(), vol):
            i = pos.get(str(d)[:10])
            if i is not None and not np.isnan(row).any():
                o[i], h[i], l[i], c[i] = (round(float(x), 3) for x in row)
                v[i] = None if vv is None or np.isnan(vv) else round(float(vv))
        if sum(x is not None for x in c) >= CANDLE_BARS // 2:
            out["stocks"][nm] = {"o": o, "h": h, "l": l, "c": c, "v": v}
    return out


def write_candles(candles) -> None:
    if candles and len(candles.get("stocks", {})) >= 20:
        (HERE / "candles.json").write_text(json.dumps(candles, separators=(",", ":")), encoding="utf-8")


def get_hist(tv, name: str, retries: int = 4):
    from tvDatafeed import Interval
    for _ in range(retries):
        try:
            df = tv.get_hist(name, "BIST", interval=Interval.in_daily, n_bars=N_BARS)
            if df is not None:
                return df if len(df) > 80 else None  # yeni halka arz: yetersiz geçmiş, tekrar denemeye değmez
        except Exception:
            pass
        time.sleep(1.0)
    return None


def signals(close: pd.Series) -> dict[str, list[int]]:
    ma = close.rolling(20).mean()
    sd = close.rolling(20).std(ddof=0)
    lower = ma - 2 * sd
    sma50 = close.rolling(50).mean()
    raw = (close <= lower) & sma50.notna()
    idx, last = [], -99
    for i in np.flatnonzero(raw.to_numpy()):
        if i - last > 5:  # art arda sinyalleri seyrelt
            idx.append(int(i))
            last = i
    below = [i for i in idx if close.iloc[i] < sma50.iloc[i]]
    above = [i for i in idx if close.iloc[i] >= sma50.iloc[i]]
    return {"A": idx, "B": below, "C": above}


def forward_returns(close: pd.Series, idx: list[int]) -> dict[int, list[float]]:
    arr = close.to_numpy()
    return {h: [arr[i + h] / arr[i] - 1 for i in idx if i + h < len(arr)] for h in HORIZONS}


def summarize(rets: dict[int, list[float]], n_signals: int) -> dict:
    out = {"n": n_signals}
    for h, r in rets.items():
        if r:
            a = np.array(r) * 100
            w, l = a[a > 0], a[a <= 0]
            out[f"h{h}"] = {"win": round(float((a > 0).mean() * 100), 1), "mean": round(float(a.mean()), 2),
                            "med": round(float(np.median(a)), 2), "p10": round(float(np.percentile(a, 10)), 2), "n": len(a),
                            "aw": round(float(w.mean()), 2) if len(w) else 0.0, "al": round(float(l.mean()), 2) if len(l) else 0.0}
    return out


def build(names: list[str], log=print) -> dict:
    from tvDatafeed import Interval, TvDatafeed
    tv = TvDatafeed()
    stocks, pool = {}, {"A": {h: [] for h in HORIZONS}, "B": {h: [] for h in HORIZONS}, "C": {h: [] for h in HORIZONS}}
    pool_n = {"A": 0, "B": 0, "C": 0}
    base = {h: [] for h in HORIZONS}
    ser, frames = {}, {}
    for k, name in enumerate(names, 1):
        df = get_hist(tv, name)
        if df is None:
            log(f"[{k}/{len(names)}] {name}: veri yok/yetersiz geçmiş")
            if k % 10 == 0:
                tv = TvDatafeed()  # bağlantı koptuysa yeniden bağlan
            continue
        ser[name] = (df.index, df["close"].astype(float).to_numpy(), df["volume"].astype(float).to_numpy())
        frames[name] = df.tail(CANDLE_BARS + 5)
        close = df["close"].astype(float).reset_index(drop=True)
        lr = np.log(close).diff().dropna()
        sig = signals(close)
        rets_a = forward_returns(close, sig["A"])
        stocks[name] = {
            "sigma60": round(float(lr.tail(60).std()), 5),
            "sigma250": round(float(lr.tail(250).std()), 5),
            "ac1": round(float(lr.tail(250).autocorr(lag=1)), 3),
            "dd250": round(float((close.tail(250) / close.tail(250).cummax() - 1).min() * 100), 1),
            "last": str(df.index[-1])[:10],
            "closes": [round(float(x), 3) for x in close.tail(KEEP_CLOSES)],
            "bt": summarize(rets_a, len(sig["A"])),
        }
        arr = close.to_numpy()
        for h in HORIZONS:  # koşulsuz taban: her gün alınsaydı (enflasyonlu nominal yükselişi ayıklamak için)
            base[h].append(arr[h:] / arr[:-h] - 1)
        for key in "ABC":
            pool_n[key] += len(sig[key])
            for h, r in forward_returns(close, sig[key]).items():
                pool[key][h] += r
        if k % 25 == 0:
            log(f"[{k}/{len(names)}] ...")
    index = None
    for sym in ("XU100", "XU030", "XUTUM"):
        idf = get_hist(tv, sym)
        if idf is not None:
            index = {"name": sym, "last": str(idf.index[-1])[:10], "closes": [round(float(x), 2) for x in idf["close"].tail(260)], "dates": [str(d)[:10] for d in idf.index[-260:]]}  # tarihler kaynaktan: kapanışlardan tarih çıkarımı yapan kod 1 bar kayabilir (Yahoo ile 260 barın 17sinde ölçüldü, hepsi 130 günlük mum penceresinin dışında)
            break
    # backtest atölyesi için sıkıştırılmış fiyat/hacim serisi (ortak tarih ekseni: endeks)
    axis = [str(d)[:10] for d in idf.index] if index and idf is not None else sorted({str(d)[:10] for v in ser.values() for d in v[0]})
    pos = {d: i for i, d in enumerate(axis)}
    ohlcv = {"dates": axis, "stocks": {}, "index": [round(float(x), 2) for x in idf["close"].tolist()] if index and idf is not None else None}
    for nm, (ix, cl, vo) in ser.items():
        c = [None] * len(axis); v = [None] * len(axis)
        for d, a, b2 in zip(ix, cl, vo):
            i = pos.get(str(d)[:10])
            if i is not None:
                c[i] = round(float(a), 3); v[i] = int(round(float(b2) / 1000))
        ohlcv["stocks"][nm] = {"c": c, "v": v}
    candles = make_candles(frames, idf.index if index and idf is not None else sorted({str(d)[:10] for v in ser.values() for d in v[0]}))
    macro = {}
    # makro kalkan girdileri: son değer ve 5/20 günlük değişim (fiyatlarda %, faizlerde puan farkı)
    for key, sym, ex, pp in (("rf10", "TR10Y", "TVC", True), ("rf2", "TR02Y", "TVC", True), ("us10y", "US10Y", "TVC", True), ("usdtry", "USDTRY", "FX_IDC", False),
                             ("brent", "UKOIL", "TVC", False), ("vix", "VIX", "TVC", False), ("dxy", "DXY", "TVC", False), ("gold", "GOLD", "TVC", False)):
        try:
            mdf = tv.get_hist(sym, ex, interval=Interval.in_daily, n_bars=30)
            if mdf is not None and len(mdf) >= 3:
                c = mdf["close"].astype(float)
                macro[key] = round(float(c.iloc[-1]), 3)
                for d in (5, 20):
                    if len(c) > d:
                        macro[f"{key}_d{d}"] = round(float(c.iloc[-1] - c.iloc[-1 - d]) if pp else float((c.iloc[-1] / c.iloc[-1 - d] - 1) * 100), 3)
                macro["date"] = str(mdf.index[-1])[:10]
        except Exception:
            pass
    now = datetime.now(TZ)
    pooled = {key: summarize(pool[key], pool_n[key]) for key in "ABC"}
    pooled["base"] = summarize({h: np.concatenate(v).tolist() if v else [] for h, v in base.items()}, 0)
    return {
        "ts": int(time.time()), "generated": now.strftime("%Y-%m-%d %H:%M"),
        "bars": N_BARS, "pooled": pooled, "index": index, "macro": macro, "_ohlcv": ohlcv, "_candles": candles,
        "stocks": stocks,
    }


def write_ohlcv(ohlcv, dest=None) -> None:
    """Backtest verisi haftada bir yenilenir (depo şişmesin); mevcut dosya eksikse (≥%10 daha az hisse) hemen yenilenir.
    Yaş, dosyanın İÇİNDEKİ son bar tarihinden hesaplanır (mtime GitHub Actions'ta hep 'şimdi' olduğundan dosya 2 hafta bayat kalmıştı).
    dest: yerel sunucu için depo dışı klasör (izlenen dosyayı kirletmesin)."""
    if not ohlcv:
        return
    of = Path(dest or HERE) / "ohlcv.json"
    fresh = not of.exists()
    if not fresh:
        try:
            old = json.loads(of.read_text(encoding="utf-8"))
            d0, d1 = datetime.fromisoformat(old["dates"][-1]), datetime.fromisoformat(ohlcv["dates"][-1])
            fresh = (d1 - d0).days >= 6 or len(ohlcv["stocks"]) > len(old.get("stocks", {})) * 1.1
        except Exception:
            fresh = True
    if fresh:
        of.parent.mkdir(parents=True, exist_ok=True)
        of.write_text(json.dumps(ohlcv, separators=(",", ":")), encoding="utf-8")


def is_stale(path=None) -> bool:
    """Günde bir kez, piyasa kapandıktan sonra (18:45 TR) yenile."""
    src = Path(path or OUT)
    if not src.exists():
        return True
    try:
        data = json.loads(src.read_text(encoding="utf-8"))
        age_h = (time.time() - data["ts"]) / 3600
        idx_last = (data.get("index") or {}).get("last")
    except Exception:
        return True
    now = datetime.now(TZ)
    after_close = now.hour * 60 + now.minute >= 18 * 60 + 45
    trading_day = now.weekday() < 5
    # kapanıştan sonra, endeksin son çubuğu bugünden eskiyse (bugünün kapanışı henüz yok) yenile; 3 saatte bir en fazla
    new_bar = after_close and trading_day and idx_last is not None and idx_last < now.date().isoformat() and age_h > 3
    # telafi: zincir kopup bir kapanış kaçırıldıysa (örn. 3 Aralık: akşam çalışması yoktu) ertesi sabah da son TAMAMLANMIŞ iş gününün çubuğu eksikse yenile
    d, last_done = now.date(), None
    if after_close and trading_day:
        last_done = d
    else:
        d = d - timedelta(days=1)
        while d.weekday() >= 5:
            d -= timedelta(days=1)
        last_done = d
    catch_up = idx_last is not None and idx_last < last_done.isoformat() and age_h > 3
    return age_h > 72 or (age_h > 23 and after_close and trading_day) or new_bar or catch_up


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--if-stale", action="store_true", help="Sadece eskiyse yenile")
    p.add_argument("--limit", type=int, default=None, help="Test için hisse sayısı")
    args = p.parse_args()
    if args.if_stale and not is_stale():
        print("history.json güncel, atlandı.")
        return
    from fetcher import fetch_snapshot
    names = liquid_names(fetch_snapshot()["stocks"])[: args.limit]
    print(f"{len(names)} hisse için geçmiş çekiliyor...")
    data = build(names, log=lambda m: print(m, flush=True))
    if len(data["stocks"]) < max(1, len(names) // 2):
        sys.exit("Çok az hisse için veri alınabildi; history.json güncellenmedi.")
    if OUT.exists():  # önceki kayıt çok daha doluysa (geçici bağlantı sorunu) üzerine yazma
        try:
            prev = len(json.loads(OUT.read_text(encoding="utf-8")).get("stocks", {}))
            if len(data["stocks"]) < 0.8 * prev:
                sys.exit(f"Yeni veri eksik ({len(data['stocks'])} < önceki {prev}); history.json korundu, sonra tekrar denenecek.")
        except SystemExit:
            raise
        except Exception:
            pass
    ohlcv = data.pop("_ohlcv", None)
    write_ohlcv(ohlcv)
    write_candles(data.pop("_candles", None))
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"history.json yazıldı: {len(data['stocks'])} hisse")


if __name__ == "__main__":
    main()
