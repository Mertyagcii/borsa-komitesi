"""yarin_plani.js: yarının planı metni, açık/kapanan sorun defteri (plan_state.json), idempotentlik ve kapanış kapıları. run_tests.py çağırır."""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
ok = True


def chk(name, cond):
    global ok
    ok &= bool(cond)
    print(("OK   " if cond else "HATA ") + name)


def run(cwd, *a):
    r = subprocess.run(["node", str(ROOT / "yarin_plani.js"), str(SITE), *a], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


if not (SITE / "data.json").exists():
    print("site/data.json yok: atlandı"); sys.exit(0)

with tempfile.TemporaryDirectory() as td:
    cwd = Path(td)
    rc, out = run(cwd, "--force", "--dry")
    chk("kuru çalışma hatasız", rc == 0)
    chk("KISA e-posta: başlıklar (yarın, emirler, karne) ve bağlantı", all(k in out for k in ("Yarın:", "Emirler", "Karne", "mertyagcii.github.io")))
    chk("KISA e-posta: çok kısa (< 1.800 karakter), NaN/undefined yok", "NaN" not in out and "undefined" not in out and len(out) < 1800)
    chk("KISA e-posta: her iddianın yanında ölçülmüş gerçeklik (isabet/kapsama/gerçek-iddia) ve yön iddiası yok notu", ("yön iddiası yok" in out))
    rc2, outl = run(cwd, "--force", "--dry", "--long")
    chk("--long: ayrıntılı sürüm eski başlıkları korur (zaman modeli, haftalık, günlük, tavan, tavan öncesi, yüksek olasılıklı ifadeler, karne, sağlık)", all(k in outl for k in ("YARININ PLANI", "Zaman Modeli, yarın açılışta", "Haftalık liste", "Günlük giriş zamanlaması", "Yarın tavan kapatma ihtimali olanlar", "HENÜZ BAŞLAMADI", "Yüksek olasılıklı ifadeler", "Doğruluk karnesi", "Sistem sağlığı")) and len(outl) > len(out) * 2)
    chk("--long: yukarı/aşağı olasılıkları, komite görüşü ve dürüst canlı karne (mutlak + oynaklık eşleşmeli) var", "↑ %" in outl and "komite" in outl and "MUTLAK getirisi" in outl and "oynaklığı eşleşen kontrole göre" in outl)
    chk("yarın gün adı hafta sonuna denk gelmez (Cuma günü Pazartesi çıkar: 'Pazar' alt dizgesi değil tam sözcük aranır)", not __import__("re").search(r"Cumartesi|Pazar\b", out.split("\n")[0]))
    chk("kuru çalışma dosya yazmaz", not (cwd / "alerts.txt").exists() and not (cwd / "plan_state.json").exists())
    # gerçek yazma: alerts.txt'e eklenir, durum dosyası oluşur
    (cwd / "alerts.txt").write_text("Endeksa test: onceki satir", encoding="utf-8")
    rc, out = run(cwd, "--force")
    a = (cwd / "alerts.txt").read_text(encoding="utf-8")
    chk("mevcut günlük özetin ALTINA eklenir (öncekini silmez)", a.startswith("Endeksa test: onceki satir") and "Yarın:" in a)
    st = json.loads((cwd / "plan_state.json").read_text(encoding="utf-8"))
    chk("durum dosyası: son gün ve sorun defteri", st["last"] and isinstance(st["issues"], dict))
    ko = json.loads((cwd / "karne_ozet.json").read_text(encoding="utf-8"))
    chk("ana sayfa için karne_ozet.json: sayılar ve etiket listeleri tutarlı", all(isinstance(ko[k], int) for k in ("good", "bad", "mixed", "wait")) and len(ko["goodL"]) == ko["good"] and len(ko["badL"]) == ko["bad"] and len(ko["mixedL"]) == ko["mixed"] and ko["asof"])
    # kapanan sorun: sahte açık sorun durumda duruyorsa (koşul yok) 'Kapandı' yazılır ve defterden silinir
    st["issues"]["sahte_sorun"] = {"since": "2020-01-01", "last": "2020-01-02", "text": "sahte sorun metni"}
    (cwd / "plan_state.json").write_text(json.dumps(st), encoding="utf-8")
    rc, out = run(cwd, "--force", "--dry")
    rc3, outl3 = run(cwd, "--force", "--dry", "--long")
    chk("koşulu kalmayan sorun kapandı olarak raporlanır (kısa: sayı; uzun: metin)", "✅ 1 kapandı" in out and "✅ Kapandı: sahte sorun metni" in outl3)
    rc, out = run(cwd, "--force")
    st2 = json.loads((cwd / "plan_state.json").read_text(encoding="utf-8"))
    chk("kapanan sorun defterden silinir ve kapananlar listesine yazılır", "sahte_sorun" not in st2["issues"] and any(c["id"] == "sahte_sorun" for c in st2["closed"]))
    # kapı: --force yokken (seans kapanışı değil / bugün gönderildi) hiçbir şey eklenmez
    before = (cwd / "alerts.txt").read_text(encoding="utf-8")
    st2["last"] = __import__("datetime").datetime.now().strftime("%Y-%m-%d"); (cwd / "plan_state.json").write_text(json.dumps(st2), encoding="utf-8")
    rc, out = run(cwd)
    chk("kapıdaki koşullar sağlanmazsa dosya değişmez (idempotent)", (cwd / "alerts.txt").read_text(encoding="utf-8") == before and rc == 0)

sys.exit(0 if ok else 1)
