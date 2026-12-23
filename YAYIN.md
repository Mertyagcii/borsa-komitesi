# TradingOfis (Endeksa) — yayın ve işleyiş

Yayın: `main` dalına yapılan her push siteyi otomatik günceller (GitHub Actions → Pages, ~10 dk). Canlı: https://mertyagcii.github.io/borsa-komitesi/ (push sonrası Ctrl+F5).

## Zamanlanmış akışlar (.github/workflows)
- **pages.yml** — 15 dakikada bir veri yenileme + site yayını; sabah 06:42–09:42 TR başlatma. `zincir.yml` kendini sürdürür. Testler yalnız push'ta çalışır (zamanlanmışta atlanır); başarısız test yayını durdurur.
- **research.yml** — her gün 20:41 TR (borsa kapanışından sonra): `cache/ohlcv_wide.pkl` ile modelleri **günlük** yeniden eğitir (tavan, tavan öncesi, yön, gün içi), önce `model_kapisi.py snapshot`, sonra `compare`: yeni model belirgin kötüyse önceki korunur. Başarısız eğitim adımı `cache/basarisiz.txt`'e yazılır; `veri_polisi.py` bunu raporlar.
- **deney.yml** — her gece 23:30 TR: `deney_kosucu.py` aday özellik deneylerini (deneyler/e*.py) ileri doğrulamayla sınar. Otomatik terfi YOK; sonuç `deney_raporu.json`.
- **bildirim-testi.yml** — Telegram bildirim denemesi.

## Önemli dosyalar
- Site: `template.html` → `build_site.py` → `site/index.html`. Mantık: core.js, engine_core.js, engine.js, signals.js, yarin_plani.js.
- Modeller: `tavan_model.py`, `tavan_onset.py`, `tavan_daily.py` (canlı puanlama + canlı kalibrasyon), yön/gün içi modelleri.
- Denetim: `model_kapisi.py`, `veri_polisi.py`, `ozellik_denetimi.py` (canlı ↔ eğitim özellik uyumu; ret5/ipo yalnız `tanim` bloğunda izlenir), `global_veri.py`.
  - Bozulma alarmı (son 30 gün, yüksek bantta gerçek/iddia oranı): <0,75 uyarı, <0,6 **ya da >1,6** alarm (histerezis 0,85). Durum HAM orana bağlıdır; kullanıcıya gösterilen düzeltilmiş p için `kalibre_oran` (canlı kayıtlarda gün başına `pc`) yalnız bilgi olarak yazılır, kısa metinde "oran X / kalibre Y" görünür.
  - Örnek yetersizse (`olcum`) önceki durum taşınır: "ölçülemedi (önceki: X)"; veri_polisi yeşil yazmaz, önceki uyarı/alarm açık kalır. Kapı verisi yoksa "kapı verisi yok" uyarısı; `model_kapisi.json` 2 günden eskiyse uyarı. Yedek (histerezissiz) hesap kaldırıldı.
  - Model kapısı: kümülatif referans = son 14 günde kabul edilenlerin AUC **medyanı** (en iyisi değil); `gunici_model` (AUC ~0,53) kümülatif kapıdan muaf. Brier becerisi tek alandan (brierSkillCal > brierSkill > brier/brierBase) okunur, alan değişim gününde atlanır; `tavan_onset` brier alanları `tavan_model` ile aynı ayrımda.
  - `tavan_state.json` 60 günden kısaysa `tavan_daily.py` eksik geçmişi `cache/ohlcv_wide.pkl`'den (eğitimle aynı tavan tanımı) tamamlar (cnt60 açığı). Not: pages.yml ortamında önbellek yok, bu yüzden tamamlama yalnız önbelleği olan ortamda çalışır; 23 Aralık 2026'da tavan_state.json yerelde tek seferlik 60 güne tamamlandı (backfill alanı kayıtlı). Canlı düzeltmede dilim küçültmesi tek kez uygulanır.
  - `research.yml` günlük çalışır; kapı/denetim adımlarının hatası `cache/basarisiz.txt`'e yazılır (`pattern_research`/`interaction_research` dahil hiçbir adım `|| true` ile yutulmaz; kaydet adımı `if: always()`, push 4 denemeli), veri_polisi `egitim_adimlari` olarak gösterir.
- Üretilen JSON'lar (model_kapisi, model_gecmis, deney_*, ozellik_denetimi) sitede ayrı sayfa olarak gösterilmez; özet `veri_polisi.json` üzerinden gelir (sade çıktı tercihi).

## Bilinen sınırlar
- Evren bugünün likit hisselerinden seçilir (geçmişte elenenler yok): tavan/getiri modellerinde hayatta kalma yanlılığı olabilir.
- Canlı tavan iddiası geçmiş testten yüksek çıkabilir; olasılıklar sıralama olarak okunmalı. Eğitim amaçlıdır, yatırım tavsiyesi değildir.

## Yerel
`python build_site.py ; python tests/run_tests.py` (hızlı: --quick; ~10–25 dk). Yerelde `python tavan_model.py` vb. çalıştırmak cache/JSON'ları ezer; commit etmeyin.

Telegram uyarısı (isteğe bağlı): GitHub Settings > Secrets > Actions: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID.
