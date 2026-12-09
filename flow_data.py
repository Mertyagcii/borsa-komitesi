"""Takas / AKD / tahta derinliği verisi için KAYIT ve ÖZELLİK hattı (API bağlanınca hazır; şimdilik CSV bırakma klasörü).

NEDEN: bu veriler Borsa İstanbul lisanslıdır -> HAM VERİ ASLA GitHub'a (herkese açık repo) gitmez. Ham ve türetilmiş veri yalnızca
`private_data/` altında (gitignore'da) tutulur; yalnızca toplulaştırılmış değerlendirme sonucu (flow_eval.json: AUC/t değeri, hisse verisi yok) yayınlanır.
NEDEN ŞİMDİ: model eğitimi için GEÇMİŞ gerekir; canlı veri tek başına yetmez. API bağlanır bağlanmaz her gün arşivlensin, biz beklerken geçmiş birikir.

Kullanım:
  private_data/raw/takas/YYYY-MM-DD.csv     sütunlar: name, holder, pct              (pct = serbest dolaşımdaki pay yüzdesi, günlük kurum/saklama payı)
  private_data/raw/akd/YYYY-MM-DD.csv       sütunlar: name, broker, buy, sell        (lot ya da TL; günlük aracı kurum dağılımı)
  private_data/raw/derinlik/YYYY-MM-DD.csv  sütunlar: name, bid_vol, ask_vol, spread_pct   (kapanışa yakın tahta özeti: ilk 5 kademe toplamı)
  Başlık adları Türkçe/İngilizce eşanlamlılarla kabul edilir (ALIASES). python flow_data.py  -> private_data/flow_features.csv
Türetilen özellikler yalnızca t günü ve öncesindeki veriden hesaplanır (ileriye bakma yok)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
PRIV = HERE / "private_data"
RAW = PRIV / "raw"
OUT = PRIV / "flow_features.csv"
ALIASES = {
    "name": ["name", "hisse", "kod", "sembol", "symbol", "ticker"],
    "holder": ["holder", "kurum", "saklama", "saklamaci", "custodian"],
    "pct": ["pct", "pay", "yuzde", "oran", "share", "pay_yuzdesi"],
    "broker": ["broker", "araci", "araci_kurum", "kurum"],
    "buy": ["buy", "alis", "alıs", "alim", "alış"],
    "sell": ["sell", "satis", "satış", "satim"],
    "bid_vol": ["bid_vol", "alis_hacmi", "alış_hacmi", "bid"],
    "ask_vol": ["ask_vol", "satis_hacmi", "satış_hacmi", "ask"],
    "spread_pct": ["spread_pct", "spread", "makas"],
}
REQ = {"takas": ["name", "holder", "pct"], "akd": ["name", "broker", "buy", "sell"], "derinlik": ["name", "bid_vol", "ask_vol", "spread_pct"]}
FEATURES = {"takas": ["tk_top5", "tk_top5_d5"], "akd": ["akd_net5", "akd_net5_s5", "akd_conc"], "derinlik": ["dp_imb", "dp_spread"]}


def normalize(df, kind):
    """Başlıkları kanonik adlara çevir; eksik zorunlu sütun varsa açık hata (sessizce yanlış yorumlama yok)."""
    low = {c: str(c).strip().lower().replace(" ", "_") for c in df.columns}
    ren = {}
    for canon, al in ALIASES.items():
        for c, l in low.items():
            if l in al and canon in REQ[kind] and canon not in ren.values():
                ren[c] = canon; break
    df = df.rename(columns=ren)
    miss = [c for c in REQ[kind] if c not in df.columns]
    if miss:
        raise ValueError(f"{kind}: eksik sütun {miss} (bulunan: {list(df.columns)})")
    df = df[REQ[kind]].copy()
    df["name"] = df["name"].astype(str).str.strip().str.upper()
    return df


def derive_takas(day):
    """Gün içi: ilk 5 kurumun toplam payı (yoğunlaşma)."""
    g = day.groupby("name").pct.apply(lambda s: s.nlargest(5).sum())
    return g.rename("tk_top5").to_frame()


def derive_akd(day):
    """akd_net5: en çok net alan 5 kurumun net alımı / toplam hacim; akd_conc: alıcı payları HHI (alımın birkaç kurumda toplanması)."""
    d = day.copy(); d["net"] = d.buy - d.sell
    res = {}
    for n, s in d.groupby("name"):
        vol = max(float(s.buy.sum()), 1e-9)
        res[n] = {"akd_net5": float(s.net.clip(lower=0).nlargest(5).sum() / vol), "akd_conc": float(((s.buy / vol) ** 2).sum())}
    return pd.DataFrame.from_dict(res, orient="index") if res else pd.DataFrame(columns=["akd_net5", "akd_conc"])


def derive_derinlik(day):
    d = day.set_index("name")
    tot = (d.bid_vol + d.ask_vol).replace(0, np.nan)
    return pd.DataFrame({"dp_imb": (d.bid_vol - d.ask_vol) / tot, "dp_spread": d.spread_pct})


def load_kind(kind, raw_dir=RAW):
    """Bir veri türünün tüm günlük dosyalarını okur -> {tarih: normalize edilmiş DataFrame}."""
    out = {}
    for f in sorted((Path(raw_dir) / kind).glob("*.csv")) if (Path(raw_dir) / kind).exists() else []:
        try:
            out[pd.Timestamp(f.stem)] = normalize(pd.read_csv(f), kind)
        except Exception as e:            # bozuk dosya tüm hattı durdurmaz; rapor edilir
            print(f"flow_data: {f.name} atlandı: {e}")
    return out


def build_features(days):
    """days = {'takas': {tarih: df}, 'akd': {...}, 'derinlik': {...}} -> uzun tablo (date, name, özellikler). Geçmişe bakan türevler (5g) yalnızca önceki günlerle."""
    frames = []
    if days.get("takas"):
        t = pd.concat([derive_takas(d).assign(date=k) for k, d in days["takas"].items()]).reset_index().rename(columns={"index": "name"}).sort_values(["name", "date"])
        t["tk_top5_d5"] = t.groupby("name").tk_top5.diff(5)
        frames.append(t.set_index(["date", "name"]))
    if days.get("akd"):
        a = pd.concat([derive_akd(d).assign(date=k) for k, d in days["akd"].items()]).reset_index().rename(columns={"index": "name"}).sort_values(["name", "date"])
        a["akd_net5_s5"] = a.groupby("name").akd_net5.transform(lambda s: s.rolling(5, min_periods=3).sum())
        frames.append(a.set_index(["date", "name"]))
    if days.get("derinlik"):
        p = pd.concat([derive_derinlik(d).assign(date=k) for k, d in days["derinlik"].items()]).reset_index().rename(columns={"index": "name"})
        frames.append(p.set_index(["date", "name"]))
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, axis=1).reset_index()


def main():
    days = {k: load_kind(k) for k in REQ}
    n = {k: len(v) for k, v in days.items()}
    if not any(n.values()):
        print(f"flow_data: ham veri yok ({RAW}); API/CSV bağlanınca günlük dosyaları buraya bırakın. Günler: {n}")
        return 0
    feats = build_features(days)
    PRIV.mkdir(parents=True, exist_ok=True)
    feats.to_csv(OUT, index=False)
    print(f"flow_data: {len(feats)} satır, {feats.date.nunique()} gün, günler {n} -> {OUT} (yalnızca yerel; GitHub'a gitmez)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
