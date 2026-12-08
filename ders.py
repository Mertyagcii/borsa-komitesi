"""Ders defteri: TERS GİDEN tahminlerin otomatik, matematiksel neden analizi (her kapanıştan sonra, yon_daily.py'dan sonra; saniyeler).
Mantık: canlı kayıtlar (tavan_live / tavan_onset_live / yon_live + komite kararları picks.json) gerçekle sonuçlandıktan sonra her tahmin ailesi için
  1) genel kalibrasyon: iddia edilen olasılık ile gerçekleşen oran (z = (gerçek-iddia)/standart hata),
  2) DİLİMLER: olasılık bandı, tavan serisi, oynaklık (ATR%), işlem hacmi (mn TL), o günkü piyasa tavan sayısı, (komitede) skor/oynaklık/haftalık skor;
     iddianın en çok saptığı dilimler = "neden" adayları (n >= 20 ve |z| >= 2),
  3) en son sonuçlanan günün EN GÜVENLE YANILAN tahminleri (hangi hisse, ne bekleniyordu, ne oldu).
Bulgular ders_defteri.json'a, tekrar sayısıyla (kaç gündür aynı dilim sapıyor) yazılır; e-postada özetlenir (yarin_plani.js). Bu dosya bir ÖĞRENME KAYDIDIR:
eğitim kodunu otomatik değiştirmez; sapma tekrarlandıkça düzeltme (kırpma, evren sınırı, özellik) bu kayda dayanarak yapılır.
Kullanım: python ders.py [site_dir] [--root KLASÖR]. Eğitim amaçlıdır."""
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent
TR = timezone(timedelta(hours=3))
MIN_N = 20
Z_FLAG = 2.0


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return default


BANDS_P = [(0, 0.06, "p<%6"), (0.06, 0.12, "p %6-12"), (0.12, 0.22, "p %12-22"), (0.22, 0.4, "p %22-40"), (0.4, 0.6, "p %40-60"), (0.6, 0.8, "p %60-80"), (0.8, 1.01, "p ≥%80")]
SLICES = {
    "streak": ("tavan serisi", [(0, 0, "seri yok"), (1, 1, "1. gün"), (2, 3, "2-3. gün"), (4, 99, "4+ gün")]),
    "atr": ("oynaklık (ATR%)", [(0, 4, "ATR<%4"), (4, 8, "ATR %4-8"), (8, 15, "ATR %8-15"), (15, 999, "ATR>%15")]),
    "tl": ("işlem hacmi", [(0, 10, "<10 mn TL"), (10, 50, "10-50 mn TL"), (50, 200, "50-200 mn TL"), (200, 1e9, ">200 mn TL")]),
    "mt": ("piyasada o gün tavan sayısı", [(0, 10, "tavan ≤10"), (11, 20, "tavan 11-20"), (21, 999, "tavan >20")]),
    "cnt60": ("son 60g tavan sayısı", [(0, 0, "hiç yok"), (1, 3, "1-3"), (4, 9, "4-9"), (10, 99, "10+")]),
}


def calib_slice(items, label, lo=None, hi=None):
    n = len(items)
    if n == 0:
        return None
    pred = sum(i["p"] for i in items) / n
    k = sum(i["y"] for i in items)
    real = k / n
    se = math.sqrt(max(pred * (1 - pred), 1e-4) / n)
    return {"s": label, "n": n, "pred": round(pred, 4), "real": round(real, 4), "z": round((real - pred) / se, 2)}


def analyze_calibration(items, feats):
    """items: [{p, y, <özellikler>}]. Dönüş: genel + dilimler + bulgular (n>=MIN_N ve |z|>=Z_FLAG)."""
    if not items:
        return None
    gen = calib_slice(items, "tümü")
    sl = []
    for lo, hi, lab in BANDS_P:
        s = calib_slice([i for i in items if lo <= i["p"] < hi], lab)
        if s:
            s["kind"] = "olasılık bandı"; sl.append(s)
    for key in feats:
        name, bins = SLICES[key]
        for lo, hi, lab in bins:
            s = calib_slice([i for i in items if i.get(key) is not None and lo <= i[key] <= hi], lab)
            if s:
                s["kind"] = name; sl.append(s)
    flags = [s for s in sl if s["n"] >= MIN_N and abs(s["z"]) >= Z_FLAG]
    flags.sort(key=lambda s: -abs(s["z"]))
    return {"genel": gen, "dilimler": sl, "bulgular": flags}


def analyze_value(items, label_key, bins_by):
    """Getiri aileleri (komite): items: [{ex, abs, <özellik>}]; dilim başına ortalama fazla getiri ve t."""
    if not items:
        return None
    def st(xs, lab):
        n = len(xs)
        if n < 5:
            return None
        m = sum(x["ex"] for x in xs) / n
        sd = math.sqrt(sum((x["ex"] - m) ** 2 for x in xs) / max(n - 1, 1)) or 1e-9
        return {"s": lab, "n": n, "ex": round(m, 2), "abs": round(sum(x["abs"] for x in xs) / n, 2), "yen": round(sum(1 for x in xs if x["ex"] > 0) / n, 3), "t": round(m / (sd / math.sqrt(n)), 2)}
    out = [dict(st(items, "tümü") or {}, kind="genel")]
    for key, (name, bins) in bins_by.items():
        for lo, hi, lab in bins:
            s = st([i for i in items if i.get(key) is not None and lo <= i[key] <= hi], lab)
            if s:
                s["kind"] = name; out.append(s)
    flags = [s for s in out if s.get("n", 0) >= MIN_N and abs(s.get("t", 0)) >= Z_FLAG and s.get("kind") != "genel"]
    flags.sort(key=lambda s: -abs(s["t"]))
    return {"genel": out[0], "dilimler": out[1:], "bulgular": flags}


def resolved(live):
    return [e for e in (live or {}).get("days", []) if e.get("res")]


def fam_tavan_devam(live):
    items, last = [], None
    for e in resolved(live):
        mt = (e.get("ctx") or {}).get("mt")
        for r in e["res"]:
            it = {"p": r[1], "y": 1 if r[2] else 0, "mt": mt}
            if len(r) >= 7:
                it.update({"ret": r[3], "streak": r[4], "atr": r[5], "tl": r[6]})
            it["n"] = r[0]
            items.append(it)
        last = e
    return items, last


def fam_onset(live):
    items, last = [], None
    for e in resolved(live):
        mt = (e.get("ctx") or {}).get("mt")
        for r in e["res"]:
            it = {"p": r[1], "y": 1 if r[2] else 0, "mt": mt, "n": r[0], "ret": r[3]}
            if len(r) >= 8:
                it.update({"atr": r[4], "tl": r[5], "cnt60": r[6]})
            items.append(it)
        last = e
    return items, last


def fam_yon(live, which):
    items, last = [], None
    for e in resolved(live):
        mk = e.get("mk") or 0.0
        for r in e["res"]:
            if r[4] is None:
                continue
            p = r[{"A": 1, "D": 2, "F": 3}[which]]
            y = (r[4] - mk > 0) if which == "A" else (r[4] > -5) if which == "D" else (abs(r[4]) <= 8)
            it = {"p": p, "y": 1 if y else 0, "n": r[0], "ret": r[4]}
            if len(r) >= 7:
                it.update({"atr": r[5], "tl": r[6]})
            items.append(it)
        last = e
    return items, last


def fam_komite(picks, mtf, h="5"):
    atr, wsc = {}, {}
    for d in (mtf or {}).get("days", []):
        for r in d.get("r", []):
            if len(r) > 7:
                atr[(d["d"], r[0])] = r[7]; wsc[(d["d"], r[0])] = r[2]
    items = []
    for p in (picks or {}).get("picks", []):
        if p.get("src") != "komite" or not p.get("r") or not p.get("b") or p["r"].get(h) is None or p["b"].get(h) is None:
            continue
        k = (p["d"], p["n"])
        pos = sum(1 for v in (p.get("v") or []) if v > 0)
        items.append({"ex": p["r"][h] - p["b"][h], "abs": p["r"][h], "sc": p.get("sc"), "atr": atr.get(k), "wsc": wsc.get(k), "pos": pos})
    return items


KOM_BINS = {"sc": ("komite skoru", [(-9, -1, "skor ≤ -1"), (0, 0, "skor 0"), (1, 1, "skor 1"), (2, 99, "skor ≥ 2")]),
            "atr": ("oynaklık (ATR%)", [(0, 3, "ATR<%3"), (3, 5, "ATR %3-5"), (5, 8, "ATR %5-8"), (8, 999, "ATR>%8")]),
            "wsc": ("haftalık skor", [(0, 40, "haftalık<40"), (40, 70, "haftalık 40-70"), (70, 90, "haftalık 70-90"), (90, 101, "haftalık ≥90")]),
            "pos": ("olumlu ajan oyu sayısı", [(0, 0, "0 olumlu"), (1, 1, "1 olumlu"), (2, 2, "2 olumlu"), (3, 5, "3+ olumlu")])}


def misses(items, key, thr, why):
    """Son gün: en güvenle yanılan (p yüksek, y=0) ya da (iddia: yanlış) örnekler."""
    xs = [i for i in items if key(i) and i["p"] >= thr]
    xs.sort(key=lambda i: -i["p"])
    return xs


def finding_text(fam_label, s, kind="cal"):
    if kind == "cal":
        yon = "fazla iddialı" if s["z"] < 0 else "fazla çekingen"
        return f"{fam_label}: {s['kind']} = {s['s']} diliminde iddia %{s['pred'] * 100:.0f}, gerçekleşen %{s['real'] * 100:.0f} (n={s['n']}, z={s['z']:+.1f}) → {yon}"
    return f"{fam_label}: {s['kind']} = {s['s']} diliminde piyasaya göre {s['ex']:+.1f} puan (n={s['n']}, t={s['t']:+.1f}, yenme %{s['yen'] * 100:.0f})"


def run(site, root=HERE, now=None):
    now = now or datetime.now(TR)
    tl = jload(root / "tavan_live.json"); ol = jload(root / "tavan_onset_live.json"); yl = jload(root / "yon_live.json")
    picks = jload(root / "picks.json"); mtf = jload(root / "mtf_log.json")
    fams, tersler, ozet = {}, [], []
    spec = [("tavan_devam", "Tavan devamı (yarın)", fam_tavan_devam(tl), ["streak", "atr", "tl", "mt"], 0.4, lambda i: i["y"] == 0),
            ("tavan_onset", "Tavan öncesi (3 gün)", fam_onset(ol), ["atr", "tl", "cnt60", "mt"], 0.3, lambda i: i["y"] == 0),
            ("yon_d", "Risk iddiası (5g'de %5'ten fazla düşmez)", fam_yon(yl, "D"), ["atr", "tl"], 0.85, lambda i: i["y"] == 0),
            ("yon_f", "Aralık iddiası (±%8 içinde)", fam_yon(yl, "F"), ["atr", "tl"], 0.8, lambda i: i["y"] == 0),
            ("yon_a", "Piyasayı yenme olasılığı", fam_yon(yl, "A"), ["atr", "tl"], 0.6, lambda i: i["y"] == 0)]
    for fid, label, (items, last), feats, thr, wrong in spec:
        an = analyze_calibration(items, feats)
        if not an:
            continue
        an["label"] = label
        fams[fid] = an
        for s in an["bulgular"][:3]:
            ozet.append({"fam": fid, "text": finding_text(label, s), "z": s["z"], "n": s["n"], "kind": s["kind"], "s": s["s"]})
        if last:
            ld = last
            top = []
            for r in ld["res"]:
                if fid == "tavan_devam":
                    p, y, ret = r[1], 1 if r[2] else 0, (r[3] if len(r) >= 7 else None)
                elif fid == "tavan_onset":
                    p, y, ret = r[1], 1 if r[2] else 0, r[3]
                else:
                    if r[4] is None:
                        continue
                    p = r[{"yon_a": 1, "yon_d": 2, "yon_f": 3}[fid]]
                    y = (1 if r[4] - (ld.get("mk") or 0) > 0 else 0) if fid == "yon_a" else (1 if r[4] > -5 else 0) if fid == "yon_d" else (1 if abs(r[4]) <= 8 else 0)
                    ret = r[4]
                if p >= thr and y == 0:
                    top.append({"n": r[0], "p": p, "ret": ret})
            top.sort(key=lambda x: -x["p"])
            if top:
                tersler.append({"fam": fid, "label": label, "gun": ld.get("d"), "sonuc": ld.get("next") or ld.get("to"), "n": len([r for r in ld["res"]]), "yanilan": top[:6], "yanilanSayi": len(top)})
    kom = analyze_value(fam_komite(picks, mtf, "5"), "ex", KOM_BINS)
    if kom:
        kom["label"] = "Komite alış önerileri (5g, piyasaya göre)"
        fams["komite5"] = kom
        for s in kom["bulgular"][:3]:
            ozet.append({"fam": "komite5", "text": finding_text(kom["label"], s, "val"), "z": s["t"], "n": s["n"], "kind": s["kind"], "s": s["s"]})
    # tekrar sayısı: aynı bulgu kaç gündür görülüyor
    prev = jload(root / "ders_defteri.json") or {}
    seen = {f"{o['fam']}|{o['kind']}|{o['s']}": o for o in (prev.get("ozet") or [])}
    today = now.strftime("%Y-%m-%d")
    for o in ozet:
        k = f"{o['fam']}|{o['kind']}|{o['s']}"
        old = seen.get(k)
        o["ilk"] = old["ilk"] if old else today
        o["gun"] = (old["gun"] + (0 if (prev.get("asof") == today) else 1)) if old else 1
    ozet.sort(key=lambda o: (-o["gun"], -abs(o["z"])))
    gecmis = (prev.get("gecmis") or [])
    snap = {"d": today, "f": {fid: [f["genel"]["n"], f["genel"].get("pred"), f["genel"].get("real")] for fid, f in fams.items() if fid != "komite5" and f.get("genel")}}
    gecmis = [g for g in gecmis if g["d"] != today] + [snap]
    out = {"asof": today, "generated": now.strftime("%Y-%m-%d %H:%M"), "families": fams, "tersler": tersler, "ozet": ozet[:8], "gecmis": gecmis[-90:],
           "not": "Sapma analizi: iddia edilen olasılık ile canlı gerçekleşen oran; dilim = hisseleri özelliğe göre gruplayıp aynı karşılaştırma (|z| >= 2 ve n >= 20). Neden-sonuç kanıtı değil, sapmanın nerede yoğunlaştığının ölçümüdür; tekrarlanan sapma düzeltme adayıdır."}
    (root / "ders_defteri.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sd = Path(site)
    if sd.resolve() != root.resolve():
        (sd / "ders_defteri.json").write_text((root / "ders_defteri.json").read_text(encoding="utf-8"), encoding="utf-8")
    print("ders:", today, "| aileler", list(fams), "| bulgu", len(ozet), "| en çok tekrarlayan:", [o["text"][:70] for o in ozet[:2]])
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    root = Path(a[a.index("--root") + 1]) if "--root" in a else HERE
    sys.exit(run(a[0] if a and not a[0].startswith("--") else "site", root=root))
