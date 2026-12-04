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
    chk("plan başlıkları var (yarın, zaman modeli, haftalık, günlük, tavan, sistem sağlığı)", all(k in out for k in ("YARININ PLANI", "Zaman Modeli, yarın açılışta", "Haftalık liste", "Günlük giriş zamanlaması", "Yarın tavan kapatma ihtimali olanlar", "HENÜZ BAŞLAMADI", "Yüksek olasılıklı ifadeler", "Doğruluk karnesi", "Sistem sağlığı")))
    chk("metinde NaN/undefined yok ve uzunluk makul (GitHub yorumu; Telegram parçalanır)", "NaN" not in out and "undefined" not in out and len(out) < 14100)
    chk("yukarı/aşağı olasılıkları, komite görüşü ve dürüst canlı karne (mutlak + oynaklık eşleşmeli) var", "↑ %" in out and "komite" in out and "MUTLAK getirisi" in out and "oynaklığı eşleşen kontrole göre" in out)
    chk("yarın gün adı hafta sonuna denk gelmez (Cuma günü Pazartesi çıkar: 'Pazar' alt dizgesi değil tam sözcük aranır)", not __import__("re").search(r"Cumartesi|Pazar\b", out.split("\n")[0]))
    chk("kuru çalışma dosya yazmaz", not (cwd / "alerts.txt").exists() and not (cwd / "plan_state.json").exists())
    # gerçek yazma: alerts.txt'e eklenir, durum dosyası oluşur
    (cwd / "alerts.txt").write_text("Borsa Komitesi test: onceki satir", encoding="utf-8")
    rc, out = run(cwd, "--force")
    a = (cwd / "alerts.txt").read_text(encoding="utf-8")
    chk("mevcut günlük özetin ALTINA eklenir (öncekini silmez)", a.startswith("Borsa Komitesi test: onceki satir") and "YARININ PLANI" in a)
    st = json.loads((cwd / "plan_state.json").read_text(encoding="utf-8"))
    chk("durum dosyası: son gün ve sorun defteri", st["last"] and isinstance(st["issues"], dict))
    # kapanan sorun: sahte açık sorun durumda duruyorsa (koşul yok) 'Kapandı' yazılır ve defterden silinir
    st["issues"]["sahte_sorun"] = {"since": "2020-01-01", "last": "2020-01-02", "text": "sahte sorun metni"}
    (cwd / "plan_state.json").write_text(json.dumps(st), encoding="utf-8")
    rc, out = run(cwd, "--force", "--dry")
    chk("koşulu kalmayan sorun 'Kapandı' olarak raporlanır", "✅ Kapandı: sahte sorun metni" in out)
    rc, out = run(cwd, "--force")
    st2 = json.loads((cwd / "plan_state.json").read_text(encoding="utf-8"))
    chk("kapanan sorun defterden silinir ve kapananlar listesine yazılır", "sahte_sorun" not in st2["issues"] and any(c["id"] == "sahte_sorun" for c in st2["closed"]))
    # kapı: --force yokken (seans kapanışı değil / bugün gönderildi) hiçbir şey eklenmez
    before = (cwd / "alerts.txt").read_text(encoding="utf-8")
    st2["last"] = __import__("datetime").datetime.now().strftime("%Y-%m-%d"); (cwd / "plan_state.json").write_text(json.dumps(st2), encoding="utf-8")
    rc, out = run(cwd)
    chk("kapıdaki koşullar sağlanmazsa dosya değişmez (idempotent)", (cwd / "alerts.txt").read_text(encoding="utf-8") == before and rc == 0)

sys.exit(0 if ok else 1)
