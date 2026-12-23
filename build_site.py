"""Yayın klasörü (site/) üretir: index.html + data.json + news.json (+ history.json varsa).
GitHub Actions bunu 15 dakikada bir çalıştırır."""
import json
import shutil
import time
from pathlib import Path

from fetcher import fetch_snapshot, liquid_names
from news import fetch_news

HERE = Path(__file__).parent
SITE = HERE / "site"

SITE.mkdir(exist_ok=True)
shutil.copy(HERE / "template.html", SITE / "index.html")
for extra in ("core.js", "picks.json", "research.json", "mtf_research.json", "mtf_composite.json", "mtf_walkforward.json", "mtf_log.json", "daytrade_research.json", "overnight_research.json", "limit_research.json", "ipo_research.json", "scan_log.json", "kurul2_research.json", "alarm_log.json", "candles.json", "stress.json", "calendar_research.json", "tech_seal.json", "forecast.json", "forecast_live.json", "veri_polisi.json", "model_kapisi.json", "tech_seal_long.json", "viop.json", "viop_research.json", "newsmood.json", "geo.json", "macro_research.json", "portfolio_backtest.json", "valuation_eval.json", "tavan_model.json", "tavan_today.json", "tavan_live.json", "tavan_onset.json", "tavan_onset_today.json", "tavan_onset_live.json", "tavan_olay_today.json", "yorumcu_notlari.json", "yon_model.json", "gunici_model.json", "gunici_today.json", "gunici_live.json", "gunici_karar.json", "karne_ozet.json", "backfill_log.json", "kiyas_evreni.json", "yon_today.json", "yon_live.json", "ders_defteri.json", "portfolios.json", "snapshots.json", "news_log.json", "research_history.json", "ohlcv.json", "manifest.webmanifest", "sw.js", "icon.svg", "icon-192.png", "icon-512.png"):
    if (HERE / extra).exists():
        shutil.copy(HERE / extra, SITE / extra)
snap = fetch_snapshot()
(SITE / "data.json").write_text(json.dumps(snap, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
# data_meta.json: birkaç bayt. Sayfa dakikada bir BUNA bakar; veri değişmediyse ~515 KB'lık data.json'u yeniden indirmez (açık sekme saatte ~30 MB çekiyordu).
(SITE / "data_meta.json").write_text(json.dumps({"ts": snap.get("ts"), "generated": snap.get("generated")}, separators=(",", ":")), encoding="utf-8")

def watch_names(limit=40):
    """Tavan modellerinin öne çıkardığı (çoğu likit evren dışındaki küçük) hisseler: haber/KAP tetik testi için onların başlıkları da çekilir."""
    out = []
    for f, key in (("tavan_onset_today.json", "rows"), ("tavan_today.json", "rows")):
        try:
            rows = json.loads((HERE / f).read_text(encoding="utf-8")).get(key, [])
            out += [r["n"] for r in rows[:25] if r.get("p", 0) >= 0.10]
        except Exception:
            pass
    return list(dict.fromkeys(out))[:limit]


_names = liquid_names(snap["stocks"])
_extra = [n for n in watch_names() if n not in set(_names)]
news = {"ts": int(time.time()), "news": fetch_news(_names + _extra, time.time())}
(SITE / "news.json").write_text(json.dumps(news, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

try:  # Tarayıcı sayfası için geniş tablo (tüm göstergeler); hata verirse site yine yayınlanır
    from fetcher import fetch_wide
    wide = fetch_wide()
    (SITE / "screener.json").write_text(json.dumps(wide, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"screener.json: {len(wide['names'])} hisse, {len(wide['f'])} alan")
except Exception as e:
    print("screener.json üretilemedi:", e)
shutil.copy(HERE / "fields.json", SITE / "fields.json")
# Kendi grafiğimiz: charts/<HİSSE>.json (chart_data.py, günde bir kez research.yml üretir); tarayıcı yalnız seçilen hissenin dosyasını yükler.
if (HERE / "charts").is_dir():
    shutil.copytree(HERE / "charts", SITE / "charts", dirs_exist_ok=True)

hist = HERE / "history.json"
if hist.exists():
    shutil.copy(hist, SITE / "history.json")
print(f"{len(snap['stocks'])} hisse, {len(news['news'])} hissenin haberi, geçmiş: {hist.exists()}")
