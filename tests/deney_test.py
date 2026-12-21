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
sys.exit(1 if bad else 0)
