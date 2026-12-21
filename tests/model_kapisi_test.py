import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import model_kapisi as K

bad = []
def chk(ad, ok):
    print(("OK   " if ok else "HATA ") + ad)
    if not ok: bad.append(ad)

old = {"generated": "a", "wf": {"auc": 0.83, "brier": 0.021, "brierBase": 0.0236, "n": 100000}}
chk("kapı: ilk model terfi", K.decide(None, old)[0] == "ilk")
chk("kapı: yeniden eğitilmediyse değişmedi", K.decide(old, dict(old))[0] == "degismedi")
chk("kapı: üretilmediyse değişmedi", K.decide(old, None)[0] == "degismedi")
good = {"generated": "b", "wf": {"auc": 0.81, "brier": 0.0212, "brierBase": 0.0236, "n": 95000}}
chk("kapı: küçük düşüş terfi (veri penceresi kayar)", K.decide(old, good)[0] == "terfi")
worse = {"generated": "b", "wf": {"auc": 0.70, "brier": 0.0236, "brierBase": 0.0236, "n": 100000}}
chk("kapı: AUC 0,05'ten fazla düşerse önceki korunur", K.decide(old, worse)[0] == "korundu")
small = {"generated": "b", "wf": {"auc": 0.83, "brier": 0.021, "brierBase": 0.0236, "n": 30000}}
chk("kapı: örnek %40'tan fazla azalırsa önceki korunur", K.decide(old, small)[0] == "korundu")

def live(pred, hit, ndays=12, per=10):
    return {"days": [{"d": str(i), "res": [["X%d" % j, pred, 1 if j < hit else 0] for j in range(per)]} for i in range(ndays)]}
chk("alarm: az örnekte ölçüm (hüküm yok)", K.drift(live(0.4, 4, ndays=3), 0.2, "t")["durum"] == "olcum")
chk("alarm: iddia/gerçek 0,25 → alarm", K.drift(live(0.4, 1), 0.2, "t")["durum"] == "alarm")
chk("alarm: kalibre → tamam", K.drift(live(0.4, 4), 0.2, "t")["durum"] == "tamam")
chk("alarm: çekingen (oran >1,6) → alarm", K.drift(live(0.2, 5), 0.2, "t")["durum"] == "alarm")
sys.exit(1 if bad else 0)
