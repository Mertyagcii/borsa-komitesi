"""Veri Polisi: veri ve tahmin hattının kendi kendini denetimi → veri_polisi.json (Şeffaflık Panosu'nda görünür).

Her gün araştırma iş akışında çalışır. Sessiz hataları (düzeltilmemiş bölünme, donmuş fiyat, bayat dosya, tahmin karnesinin hedeften sapması) görünür kılar.
Her denetim: {id, durum: "tamam" | "uyarı" | "bilinen sınır", ad, ayrıntı}. 'bilinen sınır' bir hata değil, dürüstçe duyurulan yapısal eksiktir (örn. hayatta kalma yanlılığı).
Kullanım: python veri_polisi.py"""
import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).parent
TR = timezone(timedelta(hours=3))
JUMP = 0.115


def rd(name):
    p = HERE / name
    try:
        return json.loads(p.read_text(encoding="utf-8-sig")) if p.exists() else None
    except Exception:
        return None


def durum_kodu(d):
    """Durum yazımını tek biçime indirir: kod ASCII ('uyari'), ekran metni Türkçe ('uyarı'). Eski/yeni çıktılar ('uyarı' ya da 'uyari') aynı okunur."""
    return str(d).replace("ı", "i") if d else d


def bdays_between(d0, d1):
    n, d = 0, d0
    while d < d1:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def survivorship_gap(long):
    """Hayatta kalma yanlılığının ÜST SINIR göstergesi: bugünkü evrenin eşit ağırlıklı yıllık getirisi − BIST 100 yıllık getirisi (endeks geçmiş üyeleri içerir, evren içermez).
    Fark yalnızca yanlılık değildir (eşit ağırlık / küçük hisse etkisini de içerir); gerçek yanlılık bundan küçüktür. Dönüş: (ew %, endeks %, fark puan, yıl) ya da None."""
    try:
        st = [[(x if x else float("nan")) for x in s["c"]] for s in long["stocks"].values()]
        idx = long["index"]
        n = len(idx) - 1
        ew, ir = [], []
        for t in range(1, n + 1):
            r = [c[t] / c[t - 1] - 1 for c in st if c[t - 1] == c[t - 1] and c[t] == c[t] and c[t - 1] > 0]
            if len(r) < 20 or not (idx[t - 1] and idx[t]):
                continue
            ew.append(sum(r) / len(r))
            ir.append(idx[t] / idx[t - 1] - 1)
        yrs = len(ew) / 252
        if yrs < 3:
            return None
        g = lambda x: (math.prod(1 + v for v in x) ** (1 / yrs) - 1) * 100
        a, b = g(ew), g(ir)
        return round(a, 1), round(b, 1), round(a - b, 1), round(yrs, 1)
    except Exception:
        return None


def guard_stats(ai, field="x5"):
    """Koruma katmanı kararları: grup (onay/ret/…) başına karar GÜNLERİ bazında kümelenmiş ortalama fazla getiri. {grup: (n, gün, ortalama, günlük ortalamalar)}"""
    grp = {}
    for e in (ai or {}).get("dec", []):
        if e.get(field) is None:
            continue
        grp.setdefault(e["res"] + ("*" if e.get("shadow") else ""), {}).setdefault(e["d"], []).append(e[field])
    out = {}
    for g, byday in grp.items():
        days = [sum(v) / len(v) for v in byday.values()]
        out[g] = (sum(len(v) for v in byday.values()), len(days), sum(days) / len(days), days)
    return out


def welch_t(a, b):
    if len(a) < 2 or len(b) < 2:
        return None
    va = sum((x - sum(a) / len(a)) ** 2 for x in a) / (len(a) - 1)
    vb = sum((x - sum(b) / len(b)) ** 2 for x in b) / (len(b) - 1)
    se = math.sqrt(va / len(a) + vb / len(b))
    return (sum(a) / len(a) - sum(b) / len(b)) / se if se > 0 else None


def checks(oh, long, fc, live, today=None, ports=None, macro=None, kapi=None, oz=None, tavan=None):
    today = today or datetime.now(TR).date()
    out = []

    def add(i, ad, durum, ayr):
        out.append({"id": i, "ad": ad, "durum": durum, "ayrinti": ayr})

    if not oh:
        add("fiyat_dosyasi", "Fiyat geçmişi dosyası", "uyarı", "ohlcv.json okunamadı")
        return out
    last = date.fromisoformat(oh["dates"][-1])
    lag = bdays_between(last, today)
    add("fiyat_tazelik", "Fiyat geçmişi taze mi", "tamam" if lag <= 3 else "uyarı", f"son bar {last.isoformat()} ({lag} iş günü önce)")
    # donmuş seri: son 8 işlem gününde tamamen aynı kapanış (likit hissede olmaz; veri kaynağı takılmış olabilir)
    frozen = [n for n, s in oh["stocks"].items() if len([x for x in s["c"][-8:] if x]) == 8 and len({x for x in s["c"][-8:]}) == 1]
    add("donmus_seri", "Donmuş fiyat serisi", "tamam" if len(frozen) <= 3 else "uyarı", f"{len(frozen)} hissede 8 gün üst üste aynı kapanış" + (": " + ", ".join(frozen[:6]) if frozen else ""))
    # son 60 günde limit dışı sıçrama
    jumps = []
    for n, s in oh["stocks"].items():
        c = s["c"][-61:]
        for i in range(1, len(c)):
            if c[i] and c[i - 1] and c[i - 1] > 0 and abs(c[i] / c[i - 1] - 1) > JUMP:
                jumps.append(n)
                break
    add("sicrama", "Düzeltilmemiş bölünme / hatalı fiyat şüphesi (son 60 gün)", "tamam" if not jumps else "uyarı",
        "günlük ±%11,5'i aşan hareket yok (BIST limiti ±%10)" if not jumps else f"{len(jumps)} hissede limit dışı sıçrama: {', '.join(jumps[:8])} (bölünme/bedelsiz düzeltmesi ya da veri hatası olabilir)")
    if long:
        lj = long.get("audit", {}).get("jumps", [])
        age = (today - datetime.strptime(long["generated"], "%Y-%m-%d %H:%M").date()).days
        add("uzun_veri", "Uzun geçmiş (≈10 yıl) dosyası", "tamam" if age <= 35 else "uyarı", f"{len(long['dates'])} gün, {long['dates'][0]} → {long['dates'][-1]}; {age} gün önce yenilendi; {len(lj)} şüpheli sıçrama")
        if lj:
            neg = all(j["r"] < 0 for j in lj)
            add("uzun_sicrama", "Uzun geçmişte limit dışı günler", "bilinen sınır" if neg and len(lj) <= 20 else "uyarı",
                ("hepsi düşüş (çoğu temettü çıkış günü: getiriler fiyat getirisidir, temettü dahil değil): " if neg else "") + "; ".join(f"{j['n']} {j['d']} {j['r']:+.0f}%" for j in lj[:6]) + (" …" if len(lj) > 6 else ""))
    else:
        add("uzun_veri", "Uzun geçmiş (≈10 yıl) dosyası", "uyarı", "yok: tahmin ve araştırmalar yalnız ~3 yıllık veriyle çalışıyor")
    if fc:
        newest = max(oh["dates"][-1], long["dates"][-1] if long else "")
        flag = fc["to"] >= newest
        add("tahmin_tazelik", "Gelecek Görünümü güncel mi", "tamam" if flag else "uyarı", f"tahmin son bar {fc['to']}; en yeni fiyat verisi {newest}")
    else:
        add("tahmin_tazelik", "Gelecek Görünümü güncel mi", "uyarı", "forecast.json yok")
    if live and live.get("h"):
        bad, info = [], []
        olculemedi = []
        for h, x in live["h"].items():
            if h in ("126", "252") and x.get("c80") is not None and x.get("origins", 0) * 5 / int(h) < 30:   # haftalık başlangıçlar; bağımsız pencere = başlangıç×5/ufuk: < 30 ise kapsama ölçülemedi (hüküm yok)
                olculemedi.append(h + "g")
                continue
            if x.get("origins", 0) >= 4 and x.get("c80") is not None:
                info.append(f"{h}g: %{round(x['c80'] * 100)}")
                if abs(x["c80"] - 0.80) > 0.10:
                    bad.append(f"{h}g %{round(x['c80'] * 100)}")
        if bad:
            add("tahmin_karne", "Canlı tahmin karnesi hedefte mi", "uyarı", "%80 bant hedeften >10 puan saptı: " + ", ".join(bad))
        elif info:
            add("tahmin_karne", "Canlı tahmin karnesi hedefte mi", "tamam", "ölçülen: " + ", ".join(info) + (f"; ölçülemedi (bağımsız pencere < 30): {', '.join(olculemedi)}" if olculemedi else ""))
        else:
            add("tahmin_karne", "Canlı tahmin karnesi hedefte mi", "tamam", "henüz hüküm için yeterli ölçülmüş hafta yok (en az 4 gerekir)" + (f"; {', '.join(olculemedi)} ölçülemedi (bağımsız pencere < 30)" if olculemedi else ""))
    ai = (ports or {}).get("ai")
    if ai is not None:
        st = guard_stats(ai)
        ret, onay = st.get("ret"), st.get("onay")
        if ret and onay and ret[1] >= 8 and onay[1] >= 8:
            t = welch_t(ret[3], onay[3])
            if t is not None and t >= 1.64 and ret[2] > onay[2]:
                add("supheci_karne", "Şüpheci Denetçi isabeti", "uyarı", f"reddedilen adaylar 5 günde onaylananlardan {ret[2] - onay[2]:+.1f} puan DAHA İYİ (t {t:.1f}, {ret[1]}/{onay[1]} gün): denetçi fazla katı olabilir, eşikleri gevşetin")
            else:
                add("supheci_karne", "Şüpheci Denetçi isabeti", "tamam", f"5 günde endekse göre fazla getiri: reddedilen {ret[2]:+.1f} / onaylanan {onay[2]:+.1f} puan (t {0 if t is None else t:.1f}; ret {ret[1]} gün, onay {onay[1]} gün)")
        else:
            nr = (ret or (0, 0))[1]; no = (onay or (0, 0))[1]
            add("supheci_karne", "Şüpheci Denetçi isabeti", "tamam", f"henüz ölçülmedi: ileri 5 günü dolan karar günü ret {nr}, onay {no} (her biri için en az 8 gerekir)")
    for a in (kapi or {}).get("alarm", []):   # tek tanım model_kapisi.py'de: oran <0,75 uyari, <0,6 / >1,6 alarm (histerezisli); durum HAM orana bağlı, kalibre oran ayr metninde bilgi
        ad = "Canlı bozulma: " + ("tavan modeli" if a["id"].startswith("tavan") else "tavan öncesi modeli")
        dm, onc = durum_kodu(a.get("durum")), durum_kodu(a.get("onceki"))
        if dm in ("uyari", "alarm"):
            add(a["id"], ad, "uyarı", ("ALARM: " if dm == "alarm" else "UYARI: ") + a["ayr"])
        elif dm == "olcum":      # örnek yetersiz: ne yeşil 'tamam' ne de eski alarmı unutmak; önceki uyarı/alarm ise açık kalır
            add(a["id"], ad, "uyarı" if onc in ("uyari", "alarm") else "bilinen sınır", a["ayr"])
        else:
            add(a["id"], ad, "tamam", a["ayr"])
    if tavan is not None:   # tavan_daily.py çıktıları (tavan_today.json / tavan_state.json / tavan_onset_today.json): son fiyat barından >=2 iş günü geride ise günlük puanlama çalışmamış
        try:
            lastbar = date.fromisoformat(oh["dates"][-1])
            geri = []
            for ad_, j in (("tavan_today", tavan.get("today")), ("tavan_state", tavan.get("state")), ("tavan_onset_today", tavan.get("onset"))):
                if not j or not j.get("asof"):
                    geri.append(f"{ad_} yok")
                elif bdays_between(date.fromisoformat(j["asof"]), lastbar) >= 2:
                    geri.append(f"{ad_} {j['asof']}")
            add("tavan_gunluk_tazelik", "Tavan günlük puanlaması güncel mi", "uyarı" if geri else "tamam",
                ("tavan_daily.py çıktısı bayat/eksik (son fiyat barı " + lastbar.isoformat() + "): " + ", ".join(geri) + " — günlük puanlama çalışmamış olabilir") if geri else f"günlük tavan çıktıları son fiyat barıyla uyumlu (son bar {lastbar.isoformat()})")
        except Exception:
            add("tavan_gunluk_tazelik", "Tavan günlük puanlaması güncel mi", "uyarı", "tavan günlük çıktılarının tarihi okunamadı")
    if oz and durum_kodu(oz.get("durum")) in ("tamam", "uyari"):
        add("ozellik_uyumu", "Canlı ve eğitim özellikleri aynı mı", "uyarı" if durum_kodu(oz["durum"]) == "uyari" else "tamam", oz.get("ayr", ""))
    bf = (kapi or {}).get("basarisiz") or []
    if kapi:
        try:    # model_kapisi.json günlük yazılır: 2 günden eskiyse kapı/alarm hattı çalışmamış demektir (alarm durumları bayat)
            kg = (today - datetime.strptime(kapi["generated"], "%Y-%m-%d %H:%M").date()).days
            add("model_kapisi_tazelik", "Model kapısı çıktısı güncel mi", "uyarı" if kg > 2 else "tamam", f"model_kapisi.json {kg} gün önce üretildi" + (" (> 2 gün: kapı/alarm adımı çalışmamış olabilir, alarm durumları bayat)" if kg > 2 else ""))
        except Exception:
            add("model_kapisi_tazelik", "Model kapısı çıktısı güncel mi", "uyarı", "model_kapisi.json 'generated' alanı okunamadı")
        add("egitim_adimlari", "Eğitim adımları çalıştı mı", "uyarı" if bf else "tamam", ("BU ÇALIŞMADA BAŞARISIZ: " + ", ".join(bf) + " (model eski kalmış olabilir)") if bf else "pull_wide, tavan, yön, gün içi ve tavan öncesi adımları hatasız tamamlandı")
        old = []
        for k in kapi.get("kartlar", []):
            try:
                dt = datetime.strptime(k["dataTo"], "%Y-%m-%d").date()
                if bdays_between(dt, (today or date.today())) > 6:
                    old.append(f"{k['model']} ({k['dataTo']})")
            except Exception:
                pass
        add("model_tazelik", "Modeller güncel veriyle mi eğitildi", "uyarı" if old else "tamam", ("6 iş gününden eski veriyle eğitilmiş: " + ", ".join(old)) if old else "tüm modellerin son eğitim verisi 6 iş gününden yeni")
    held = [k for k in (kapi or {}).get("kapi", []) if k["karar"] == "korundu"]
    if kapi:
        add("model_kapisi", "Yeni model kapısı", "uyarı" if held else "tamam", ("YENİ MODEL REDDEDİLDİ, önceki korundu: " + "; ".join(f"{k['model']} ({k['neden']})" for k in held)) if held else "bu çalışmada anlamlı kötüleşen model yok")
    rk = (macro or {}).get("risk")
    if rk:
        sup = rk.get("vol_t") is not None and rk["vol_t"] >= 1.64 and rk.get("vol_fark", 0) > 0
        add("makro_kalkan", "Makro Kalkan dayanağı", "tamam" if sup else "bilinen sınır",
            f"2+ risk bayrağında BIST 100'ün sonraki 20 gün oynaklığı {rk.get('2+', {}).get('vol20', '?')}% (az bayrakta {rk.get('0-1', {}).get('vol20', '?')}%; t {rk.get('vol_t')}): " + ("risk artışı kanıtlı, kalkan etkin" if sup else "risk artışı KANITLANMADI: kalkan izleme modunda, alımı değiştirmez; kanıt oluşunca kendiliğinden devreye girer"))
    sg = survivorship_gap(long) if long else None
    add("hayatta_kalma", "Hayatta kalma yanlılığı", "bilinen sınır", "evren bugünün likit hisseleri; düşüp çıkarılan hisseler yok, mutlak getiriler iyimser olabilir (göreli sonuçlar daha az etkilenir)"
        + (f". Üst sınır göstergesi: evrenin eşit ağırlıklı getirisi (son {sg[3]} yıl) yıllık %{sg[0]}, BIST 100 %{sg[1]} (fark {sg[2]:+.1f} puan/yıl; bu fark kısmen eşit ağırlık/küçük hisse etkisidir, gerçek yanlılık bundan küçüktür). Mutlak getirilerin iyimser olabileceğini unutmayın; göreli sıralama sonuçları daha az etkilenir" if sg else ""))
    add("rejim_cesitliligi", "Rejim çeşitliliği", "tamam" if long else "bilinen sınır", "≈10 yıl: 2018 krizi, 2020, 2021 faiz indirimi, 2023 seçim dahil" if long else "yalnız ~3 yıl, tek rejim")
    return out


def main():
    oh, long, fc, live = rd("ohlcv.json"), rd("ohlcv_long.json"), rd("forecast.json"), rd("forecast_live.json")
    kapi = rd("model_kapisi.json")
    try:    # model_kapisi.py compare'dan SONRA çalışan adımların (ozellik_denetimi vb.) hataları da cache/basarisiz.txt'e yazılır: kapı JSON'una girmemiş olanları ekle
        bf = HERE / "cache" / "basarisiz.txt"
        if kapi is not None and bf.exists():
            kapi["basarisiz"] = sorted(set(kapi.get("basarisiz") or []) | {x.strip() for x in bf.read_text(encoding="utf-8").splitlines() if x.strip()})
    except Exception:
        pass
    cs = checks(oh, long, fc, live, ports=rd("portfolios.json"), macro=rd("macro_research.json"), kapi=kapi, oz=rd("ozellik_denetimi.json"),
                tavan={"today": rd("tavan_today.json"), "state": rd("tavan_state.json"), "onset": rd("tavan_onset_today.json")})
    warn = [c for c in cs if c["durum"] == "uyarı"]
    res = {"generated": datetime.now(TR).strftime("%Y-%m-%d %H:%M"), "durum": "uyarı" if warn else "tamam", "uyari": len(warn), "checks": cs}
    (HERE / "veri_polisi.json").write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("durum:", res["durum"], "| uyarı:", len(warn))
    for c in cs:
        print(" ", c["durum"].ljust(14), c["ad"], "-", c["ayrinti"])


if __name__ == "__main__":
    main()
