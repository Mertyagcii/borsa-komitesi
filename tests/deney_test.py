import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import deney_kosucu as D

bad = []
def chk(ad, ok):
    print(("OK   " if ok else "HATA ") + ad)
    if not ok: bad.append(ad)

chk("BH: tek küçük p anlamlı", D.bh([0.001, 0.9, 0.8]) == [True, False, False])
chk("BH: çok sayıda sınırda p, çoklu test düzeltmesiyle reddedilir", D.bh([0.04] + [0.5] * 19) == [False] * 20)
chk("BH: boş liste", D.bh([]) == [])
chk("karar: anlamlı + kazanç + iki yarı aynı yön = umut var", D.karar({"dAuc": 0.01, "p": 0.01, "isaret": True}, True) == "umut var")
chk("karar: anlamlı ama tek yarıda geçerli = belirsiz (sahte umut yok)", D.karar({"dAuc": 0.01, "p": 0.01, "isaret": False}, True) == "belirsiz")
chk("karar: kazanç yok = işe yaramaz", D.karar({"dAuc": 0.0005, "p": 0.3, "isaret": False}, False) == "işe yaramaz")
chk("karar: ölçülemedi", D.karar({"dAuc": None, "p": 1.0, "isaret": False}, False) == "ölçülemedi")
chk("deney dosyaları yüklenir", len(D.load_experiments()) >= 3)
import json, tempfile
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    row = lambda i, d, p: {"d": d, "id": i, "hipotez": "h", "n": 1000, "aucTaban": 0.7, "dAuc": 0.01, "dSkill": 0.0, "p": p, "isaret": True}
    # tek ölçümle p=0,03 (3 deneyde) anlamlı; geçmişte 30 ek deneme birikmişse aynı p kümülatif aileyle artık anlamlı değil
    az = {"rows": [row("e1", "2026-01-01", 0.03), row("e2", "2026-01-01", 0.9), row("e3", "2026-01-01", 0.8)]}
    D.rapor(az, root=td)
    chk("kümülatif BH: az deneme varken p=0,03 'umut var'", json.loads((td / "deney_raporu.json").read_text(encoding="utf-8"))["deneyler"][0]["karar"] == "umut var")
    cok = {"rows": [row(f"x{i}", "2025-12-%02d" % (i % 28 + 1), 0.5) for i in range(30)] + az["rows"]}
    D.rapor(cok, root=td)
    rp = json.loads((td / "deney_raporu.json").read_text(encoding="utf-8"))
    chk("kümülatif BH: 30 geçmiş deneme eklenince aynı p=0,03 artık 'umut var' değil; aileN raporlanır", next(x for x in rp["deneyler"] if x["id"] == "e1")["karar"] != "umut var" and rp["aileN"] == 33)
    D.rapor({"rows": []}, root=td)
    chk("boş defter: hata vermez", json.loads((td / "deney_raporu.json").read_text(encoding="utf-8"))["ozet"] == "Henüz deney yok.")
sys.exit(1 if bad else 0)
