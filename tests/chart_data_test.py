"""Grafik verisi (chart_data.py) testi: sıkıştırma gidiş-dönüş, eksik gün düz mumla dolar, küçük fiyatta ölçek, kısa seri atlanır, çıktı küçük. run_tests.py çağırır."""
import json, random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import chart_data as C
ok = True
def chk(name, cond):
    global ok; ok &= bool(cond); print(("OK  " if cond else "HATA"), name)
random.seed(3)
axis = [f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(120)]
rows, p = {}, 50.0
for d in axis:
    o = p; c = round(p * (1 + random.uniform(-.06, .06)), 2); h = round(max(o, c) * 1.012, 2); l = round(min(o, c) * .988, 2)
    rows[d] = (round(o, 2), h, l, c, float(random.randint(1000, 90_000_000))); p = c
gap = axis[40]; held = rows.pop(gap)
f = C.build_file(axis, rows); o, h, l, c, v = C.decode(f)
chk("eksik gün dahil bar sayısı korunur", len(c) == 120 and f["d0"] == 0)
bad = [d for i, d in enumerate(axis) if d in rows and (abs(rows[d][3] - c[i]) > .006 or abs(rows[d][1] - h[i]) > .006 or abs(rows[d][2] - l[i]) > .006 or abs(rows[d][0] - o[i]) > .006)]
chk("fiyatlar kuruş hassasiyetinde geri gelir", not bad)
chk("eksik gün düz mum (önceki kapanış, hacim 0)", c[40] == c[39] and v[40] == 0 and h[40] == l[40])
chk("hacim 3+ anlamlı hane", all(abs(v[i] - rows[d][4]) <= max(rows[d][4] * 0.0011, f["vu"]) for i, d in enumerate(axis) if d in rows))
chk("mum bütünlüğü: düşük ≤ açılış,kapanış ≤ yüksek", all(l[i] <= min(o[i], c[i]) + 1e-9 and h[i] >= max(o[i], c[i]) - 1e-9 for i in range(len(c))))
chk("bar başına ~25 bayttan az", len(json.dumps(f, separators=(",", ":"))) / len(c) < 28)
small = {d: (0.5, 0.52, 0.49, 0.51, 1e6) for d in axis[:30]}; fs = C.build_file(axis, small); chk("1 TL altı fiyatta 3 hane (k=1000)", fs["k"] == 1000 and abs(C.decode(fs)[3][0] - 0.51) < 1e-9)
chk("20 günden kısa seri dosya üretmez", C.build_file(axis, {d: rows[d] for d in axis[:10]}) is None)
off = {d: rows[d] for d in axis[60:100] if d in rows}; fo = C.build_file(axis, off); chk("geç başlayan hissede d0 ekseni doğru", fo["d0"] == 60 and len(fo["c"]) == 40)
sys.exit(0 if ok else 1)