"""Kendi grafiğimiz için günlük OHLCV: TÜM hisseler (screener evreni, ~620) → charts/<HISSE>.json (+ charts/_index.json).
Neden ayrı dosya: candles.json yalnız en likit ~148 hisse ve 130 gün (modeller için); grafik tüm hisseler ve daha uzun geçmiş ister.
Boyut: sütunlu, tamsayı (kuruş), kapanış farkı + mum gövdesine göre fitil ofsetleri; hacim 3-4 anlamlı hane. Tarayıcı yalnız seçili hissenin dosyasını yükler.
CI: günde bir kez (research.yml, kapanıştan sonra ~15-20 dk); 15 dakikalık döngüde çalışmaz. Mevcut dosyayla birleştirir (büyür, MAX_BARS ile sınırlı),
çekilemeyen hissenin eski dosyası korunur. Kullanım: python chart_data.py [--if-stale] [--limit N] [--out klasör]"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
INIT_BARS = 520       # ilk çekim (~2 yıl)
MAX_BARS = 760        # dosyada tutulan en çok bar (~3 yıl)
MIN_BARS = 20
BUDGET_S = int(os.environ.get("CHART_BUDGET_S", "4200"))   # toplam süre bütçesi (aşılırsa kalanlar ertesi güne)


def _tr_now():
    try:
        from fetcher import TZ
        return datetime.now(TZ)
    except Exception:
        return datetime.now()


def encode(dates, o, h, l, c, v):
    """Tarih ekseni dışında, tek hissenin barlarını (aynı uzunlukta listeler) sıkıştırır. Eksik bar yok varsayılır (çağıran doldurur)."""
    lo = min(min(l), min(c))
    k = 100 if lo >= 2 else 1000
    ic = [int(round(x * k)) for x in c]
    io = [int(round(x * k)) for x in o]
    ih = [int(round(x * k)) for x in h]
    il = [int(round(x * k)) for x in l]
    vmax = max(v) if v else 0
    vu = 1
    while vmax / vu >= 1e5:
        vu *= 10
    return {"k": k, "vu": vu, "c": [ic[0]] + [ic[i] - ic[i - 1] for i in range(1, len(ic))],
            "o": [io[i] - ic[i] for i in range(len(ic))],
            "h": [max(0, ih[i] - max(io[i], ic[i])) for i in range(len(ic))],
            "l": [max(0, min(io[i], ic[i]) - il[i]) for i in range(len(ic))],
            "v": [int(round(x / vu)) for x in v]}


def decode(d):
    k, vu = d["k"], d["vu"]
    c, acc = [], 0
    for i, x in enumerate(d["c"]):
        acc = x if i == 0 else acc + x
        c.append(acc)
    o = [c[i] + d["o"][i] for i in range(len(c))]
    h = [max(o[i], c[i]) + d["h"][i] for i in range(len(c))]
    l = [min(o[i], c[i]) - d["l"][i] for i in range(len(c))]
    return ([x / k for x in o], [x / k for x in h], [x / k for x in l], [x / k for x in c], [x * vu for x in d["v"]])


def build_file(axis, rows):
    """rows: {tarih: (o,h,l,c,v)}. axis: sıralı tarih listesi. Hissenin ilk-son tarihi arasındaki eksik günler (işlem durması) düz mumla doldurulur."""
    have = [i for i, d in enumerate(axis) if d in rows]
    if len(have) < MIN_BARS:
        return None
    i0, i1 = have[0], have[-1]
    o, h, l, c, v = [], [], [], [], []
    for i in range(i0, i1 + 1):
        r = rows.get(axis[i])
        if r is None:
            p = c[-1]
            r = (p, p, p, p, 0)
        for arr, x in zip((o, h, l, c, v), r):
            arr.append(x)
    out = encode(None, o, h, l, c, v)
    out["d0"] = i0
    return out


def _load_old(path, axis_old):
    """Eski dosyayı {tarih: (o,h,l,c,v)} olarak aç (ekseni eski _index'ten)."""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        o, h, l, c, v = decode(d)
        return {axis_old[d["d0"] + i]: (o[i], h[i], l[i], c[i], v[i]) for i in range(len(c))}
    except Exception:
        return {}


def fetch_df(tv, name, n, retries=3):
    from tvDatafeed import Interval
    for _ in range(retries):
        try:
            df = tv.get_hist(name, "BIST", interval=Interval.in_daily, n_bars=n)
            if df is not None and len(df) > 0:
                return df
        except Exception:
            pass
        time.sleep(1.0)
    return None


def df_rows(df, drop_today_partial):
    rows = {}
    now = _tr_now()
    for ts, r in zip(df.index, df[["open", "high", "low", "close", "volume"]].to_numpy()):
        d = str(ts)[:10]
        if drop_today_partial and d == now.date().isoformat():
            continue
        if any(x != x for x in r[:4]) or r[3] <= 0:
            continue
        o, h, l, c, v = (float(x) for x in r)
        rows[d] = (o, max(h, o, c), min(l, o, c), c, 0.0 if v != v else v)
    return rows


def last_done_day():
    now = _tr_now()
    d = now.date()
    if not (now.weekday() < 5 and now.hour * 60 + now.minute >= 18 * 60 + 45):
        d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--if-stale", action="store_true")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--out", default=str(HERE / "charts"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    idx_path = out / "_index.json"
    old_idx = {}
    if idx_path.exists():
        try:
            old_idx = json.loads(idx_path.read_text(encoding="utf-8"))
        except Exception:
            old_idx = {}
    if a.if_stale and old_idx.get("dates") and old_idx["dates"][-1] >= last_done_day() and old_idx.get("complete"):
        print("charts/ güncel, atlandı.")
        return
    from fetcher import fetch_snapshot
    from tvDatafeed import TvDatafeed
    snap = fetch_snapshot()["stocks"]
    names = [s["name"] for s in sorted(snap, key=lambda s: -(s.get("close") or 0) * (s.get("volume") or 0)) if s.get("name") and s.get("close")]
    names = list(dict.fromkeys(names))[: a.limit]
    t0 = time.time()
    now = _tr_now()
    partial = now.hour * 60 + now.minute < 18 * 60 + 45 or now.weekday() >= 5   # seans içindeki yarım bar dosyaya girmesin
    tv = TvDatafeed()
    xdf = fetch_df(tv, "XU100", INIT_BARS + 40)
    if xdf is None:
        sys.exit("XU100 alınamadı")
    xrows = df_rows(xdf, partial)
    new_dates = sorted(xrows)
    old_axis = old_idx.get("dates", [])
    axis = sorted(set(old_axis) | set(new_dates))[-(MAX_BARS + 40):]
    pos0 = {d: i for i, d in enumerate(axis)}
    res_idx = {}       # hisse -> [d0, n, son tarih]
    done = fail = 0
    for k, nm in enumerate(["XU100"] + names):
        if time.time() - t0 > BUDGET_S:
            print(f"süre bütçesi doldu ({BUDGET_S} sn); kalanlar yarına.", flush=True)
            break
        path = out / f"{nm}.json"
        rows = _load_old(path, old_axis) if (old_axis and path.exists()) else {}
        if nm == "XU100":
            fresh = xrows
        else:
            if rows and max(rows) >= new_dates[-1]:   # bu çalışmada/bugün zaten güncel (yarım kalan çalışmayı sürdürür): ağ çağrısı yok
                df, fresh = None, {}
            else:
                df = fetch_df(tv, nm, 40 if rows else INIT_BARS)
            if df is None and not (rows and max(rows) >= new_dates[-1]):
                fail += 1
                if k % 10 == 0:
                    tv = TvDatafeed()
                continue   # çekilemedi: eski dosya (varsa) kalır; indeks kaydı aşağıda dosyadan yeniden kurulur
            if df is not None:
                fresh = df_rows(df, partial)
        # düzeltme (bölünme/bedelsiz) kontrolü: örtüşen günlerde kapanış tutmuyorsa eski geçmişi at, baştan al
        if rows and fresh:
            common = [d for d in fresh if d in rows]
            if common and any(abs(rows[d][3] / fresh[d][3] - 1) > 0.002 for d in common[-10:]):
                rows = {}
                if nm != "XU100":
                    df = fetch_df(tv, nm, INIT_BARS)
                    fresh = df_rows(df, partial) if df is not None else fresh
        rows.update(fresh)
        keep = sorted(rows)[-MAX_BARS:]
        rows = {d: rows[d] for d in keep}
        f = build_file(axis, rows) if keep else None
        if f is None:
            continue
        path.write_text(json.dumps(f, separators=(",", ":")), encoding="utf-8")
        res_idx[nm] = [f["d0"], len(f["c"]), axis[f["d0"] + len(f["c"]) - 1]]
        done += 1
        if k % 25 == 0:
            print(f"[{k}/{len(names)}] {nm} ... {time.time() - t0:.0f}s", flush=True)
            tv = TvDatafeed()
    # tüm dosyaların d0'ı yeni eksene göre yazıldı; eksen kaydı: eski eksenle kaydedilmiş atlananlar için d0 yeniden hesaplanır
    for nm, rec in list(res_idx.items()):
        if rec is None:
            res_idx.pop(nm)
    shift = {}
    for p in out.glob("*.json"):
        nm = p.stem
        if nm.startswith("_") or nm in res_idx:
            continue
        try:   # bu çalışmada güncellenmeyen (süre/hata) dosya: eski eksenle yazılmıştı → yeni eksende karşılığını bul
            d = json.loads(p.read_text(encoding="utf-8"))
            ds = old_axis[d["d0"]]
            if ds in pos0:
                d["d0"] = pos0[ds]
                p.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
                res_idx[nm] = [d["d0"], len(d["c"]), axis[min(len(axis) - 1, d["d0"] + len(d["c"]) - 1)]]
        except Exception:
            pass
    complete = (done + fail) >= len(names) and fail <= max(5, len(names) // 10)
    idx = {"generated": now.strftime("%Y-%m-%d %H:%M"), "dates": axis, "complete": bool(complete), "stocks": res_idx}
    idx_path.write_text(json.dumps(idx, separators=(",", ":")), encoding="utf-8")
    tot = sum(p.stat().st_size for p in out.glob("*.json"))
    print(f"charts: {len(res_idx)} dosya (bu çalışmada {done} yenilendi, {fail} çekilemedi), {len(axis)} gün, toplam {tot / 1e6:.1f} MB, {time.time() - t0:.0f} sn")


if __name__ == "__main__":
    main()
