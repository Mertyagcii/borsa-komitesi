/* yarin_plani.js: olasılık konisinden eşik olasılıkları (coneProb) ve satır biçimi. run_tests.py çağırır. */
const {timingLine, priceScenario, coneProb, probLine, tavanScenario, onsetScenario, evText, scoreboard, calibVerdict, composeShort, sbBrief, healthChecks} = require("../yarin_plani.js");
const errs = [];
const f = [-5.7, -2.7, 0.3, 3.6, 7.5, 0.028, 0.053, 0.521];   // THYAO haftalık: q10,q25,q50,q75,q90 (%), P(>%10 kayıp), P(>%10 kazanç), P(yukarı)
const c = coneProb(f);
if (!c || Math.abs(c.up - 0.521) > 1e-9 || Math.abs(c.down - 0.479) > 1e-9) errs.push("yukarı/aşağı olasılığı f[7]'den gelmeli");
if (!(c.gt5 > 0.10 && c.gt5 < 0.25)) errs.push("P(>+%5) q75 (+3,6) ile q90 (+7,5) arasında olmalı: 0,10-0,25: " + c.gt5);
if (!(c.lt5 > 0.10 && c.lt5 < 0.25)) errs.push("P(<−%5) q10 (−5,7) ile q25 (−2,7) arasında olmalı: " + c.lt5);
if (!(c.gt5 >= 0 && c.gt5 <= 1 && c.lt5 >= 0 && c.lt5 <= 1)) errs.push("olasılıklar 0-1 dışında");
if (c.lt10 !== 0.028 || c.gt10 !== 0.053) errs.push("%10 kuyruk olasılıkları f[5], f[6] olmalı");
const wide = coneProb([-20, -9, 1, 12, 30, 0.2, 0.3, 0.55]);          // çok oynak hisse: kuyruklar ağır
if (!(wide.gt5 > c.gt5 && wide.lt5 > c.lt5)) errs.push("daha oynak hissede ±%5 olasılıkları daha büyük olmalı");
if (coneProb(null) !== null || coneProb([1, 2]) !== null) errs.push("eksik veride null dönmeli");
const ob = {ci: [0.27, 0.40], d1: 0.4, d2: 0.35, d3: 0.25, trHit: 16.4, trMiss: -4.8, p10: -18.9, tr: 2.2, win: 0.48};
const os = onsetScenario({p: 0.37}, ob), ts = tavanScenario({p: 0.6}, {ci: [0.55, 0.64], lock: 0.25, gap: 4.7, oc: 0.2, cc_miss: -2.6, taban: 0.11});
if (!/3 işlem günü içinde tavan %37/.test(os) || !/1\.gün %40 \/ 2\.gün %35 \/ 3\.gün %25/.test(os) || !/gelirse açılıştan 3\. gün kapanışa ort\. \+%16,4/.test(os) || !/gelmezse −%4,8/.test(os) || !/ortalaması \+%2,2/.test(os) || /NaN|undefined/.test(os)) errs.push("tavan öncesi senaryo metni hatalı: " + os);
if (!/tavan kapatma %60/.test(ts) || !/kilidi %25 \(emir dolmaz\)/.test(ts) || !/KAPATAMAZSA ortalama −%2,6/.test(ts) || /NaN|undefined/.test(ts)) errs.push("yarın-tavan senaryo metni hatalı: " + ts);
if (onsetScenario({p: 0.1}, null) !== null || tavanScenario({p: 0.1}, null) !== null) errs.push("bant yoksa senaryo null olmalı");
if (evText(["bedelsiz", "ihale"]) !== "bedelsiz haberi, ihale/sözleşme haberi" || evText([]) !== null) errs.push("olay etiketi hatalı");
/* doğruluk karnesi: sabit hüküm kuralı */
const mk = (n, ex, src = "komite") => Array.from({length: n}, (_, i) => ({d: "2026-11-" + String(1 + (i % 20)).padStart(2, "0"), src, n: "X" + i, r: {5: 1 + ex, 10: 1 + ex}, b: {5: 1, 10: 1}}));
const s1 = scoreboard({picks: {picks: mk(40, -2)}, seal: null, flive: null, tLive: null, oLive: null, news: null});
if (!s1.find(r => r.id === "komite5" && r.v === "tutmuyor")) errs.push("fazla getiri −2, n=40: 'tutmuyor' olmalı");
const s2 = scoreboard({picks: {picks: mk(40, 2)}});
if (!s2.find(r => r.id === "komite5" && r.v === "tutuyor")) errs.push("fazla getiri +2, yenme %100: 'tutuyor' olmalı");
const s3 = scoreboard({picks: {picks: mk(10, 5)}});
if (!s3.find(r => r.id === "komite5" && r.v === "yetersiz örnek")) errs.push("n=10: 'yetersiz örnek' olmalı");
const dayz = (n, f) => Array.from({length: n}, (_, d) => ({d: "2026-10-" + String(d + 1).padStart(2, "0"), res: Array.from({length: 10}, (_, i) => f(d, i))}));
const s4 = scoreboard({picks: {picks: []}, tLive: {days: dayz(30, (d, i) => ["A" + i, 0.3, i < 3 ? 1 : 0])}, oLive: {days: dayz(30, (d, i) => ["B" + i, 0.3, i < (d % 2 ? 2 : 0) ? 1 : 0])}, flive: {h: {5: {origins: 3, c80: 0.6}}}});
if (!s4.find(r => r.id === "tavan_devam" && r.v === "kalibre") || !s4.find(r => r.id === "tavan_onset" && r.v === "fazla iddialı") || !(s4.find(r => r.id === "aralik5").v || "").startsWith("yetersiz")) errs.push("kalibrasyon hükümleri hatalı: " + JSON.stringify(s4.map(r => [r.id, r.v])));
const s5 = scoreboard({picks: {picks: mk(40, 2).map(p => ({...p, r: {5: -1 + 0.0, 10: -1}, b: {5: -3, 10: -3}}))}});
if (!s5.find(r => r.id === "komite5" && /MUTLAK ZARAR/.test(r.v))) errs.push("göreli üstün ama mutlak zararda: bu ifade çıkmalı: " + JSON.stringify(s5.map(r => [r.id, r.v])));
const yl = {days: Array.from({length: 30}, (_, d) => ({d: "2026-10-" + String(d + 1).padStart(2, "0"), mk: 0, res: Array.from({length: 10}, (_, i) => ["Z" + i, 0.5, 0.9, 0.9, i < 9 ? 1 : -9, 3.0])}))};
const s6 = scoreboard({picks: {picks: []}, yLive: yl});
{ // aynı veri tek güne yığılırsa (1 gün × 300 gözlem) eski satır sayısı kuralı "yeterli" derdi; yeni kural bağımsız GÜNE bakar
  const one = scoreboard({picks: {picks: []}, yLive: {days: [{d: "d", mk: 0, res: Array.from({length: 300}, (_, i) => ["Z" + i, 0.5, 0.9, 0.9, i < 270 ? 1 : -9, 3.0])}]}});
  if (!/^yetersiz örnek \(1 gün\)/.test((one.find(r => r.id === "yon_d") || {}).v || "")) errs.push("tek gün 300 gözlem: yetersiz örnek (1 gün) olmalı: " + JSON.stringify(one.map(r => [r.id, r.v])));
  const it = (n, p, hitFn) => Array.from({length: n * 10}, (_, k) => ({day: "d" + Math.floor(k / 10), p, hit: hitFn(Math.floor(k / 10), k % 10) ? 1 : 0}));
  const a = calibVerdict(it(19, 0.5, () => 1), 1), b = calibVerdict(it(20, 0.5, (d, i) => i < 5), 1), c = calibVerdict(it(40, 0.5, (d, i) => i < 2), 1), e = calibVerdict(it(15, 0.5, (d, i) => i < 5), 5), f = calibVerdict(it(25, 0.5, (d, i) => i < 5), 5);
  if (a.enough || !/^yetersiz örnek \(19 gün\)/.test(a.v)) errs.push("19 gün yetersiz olmalı: " + a.v);
  if (!b.enough || !b.good || !b.ci) errs.push("20 gün, gerçek=iddia: iyi olmalı");
  if (c.good || c.v !== "fazla iddialı") errs.push("gerçek %20 / iddia %50: fazla iddialı olmalı: " + c.v);
  if (e.enough) errs.push("15 gün (5g ufuk, 3 bağımsız pencere): yetersiz olmalı");
  if (!f.enough || Math.abs(f.nEff - 5) > 1e-9) errs.push("25 gün / 5g ufuk: 5 bağımsız pencere, yeterli olmalı");
  const lowp = calibVerdict(it(30, 0.05, (d, i) => d % 2 === 0 && i === 0 ? 1 : 0), 1);   // iddia %5, gerçek %5: göreli tolerans (≥0,03) içinde
  if (!lowp.good || Math.abs(lowp.tol - 0.03) > 1e-12) errs.push("küçük olasılıkta tolerans 0,03 taban olmalı");
  if (Math.abs(calibVerdict(it(30, 0.8, () => 1), 1).tol - 0.2) > 1e-12) errs.push("büyük olasılıkta tolerans 0,25·iddia = 0,20 olmalı");
}
if (!(s6.find(r => r.id === "yon_d") || {}).v || !/tutuyor|kalibre/.test(s6.find(r => r.id === "yon_d").v) || !s6.find(r => r.id === "yon_f") || !s6.find(r => r.id === "yon_a")) errs.push("yön motoru karne satırları hatalı: " + JSON.stringify(s6.map(r => [r.id, r.v])));
if (scoreboard({}).length !== 0) errs.push("boş kaynakta satır olmamalı");
{ /* D/F: karne YALNIZ ATR ≤ 6 koşullu iddiayı ölçer; ATR>6 satırlar (ve ATR kaydı olmayan eski satırlar) hükme girmez */
  const mkd = fn => ({days: Array.from({length: 30}, (_, d) => ({d: "2026-10-" + String(d + 1).padStart(2, "0"), mk: 0, res: Array.from({length: 20}, (_, i) => fn(i))}))});
  const mix = scoreboard({picks: {picks: []}, yLive: mkd(i => ["Z" + i, 0.5, 0.9, 0.9, i < 10 ? 1 : -9, i < 10 ? 3.0 : 9.0])}), yd = mix.find(r => r.id === "yon_d");
  if (!yd || yd.n !== 300 || !/ATR≤%6/.test(yd.text) || Math.abs(yd.real - 1) > 1e-9) errs.push("ATR>6 satırlar D iddiasından dışlanmalı (n=300, gerçek %100): " + JSON.stringify(yd));
  const noatr = scoreboard({picks: {picks: []}, yLive: mkd(i => ["Z" + i, 0.5, 0.9, 0.9, 1])});
  if (noatr.find(r => r.id === "yon_d") || noatr.find(r => r.id === "yon_f")) errs.push("ATR kaydı olmayan satırlar D/F karnesine girmemeli");
  const tight = scoreboard({picks: {picks: []}, yMod: {atrTavan: 4}, yLive: mkd(i => ["Z" + i, 0.5, 0.9, 0.9, 1, i < 10 ? 3.0 : 5.0])});
  if ((tight.find(r => r.id === "yon_d") || {}).n !== 300) errs.push("yMod.atrTavan eşiği esas alınmalı (4: yalnız ATR 3'lük 300 satır)");
  /* yon_a: pA eşitliğinde pD (sonra ad) ile deterministik seçim: pD yüksek olanlar kazandıysa en iyi 5 kazanç getirir, kayıt sırası fark etmemeli */
  const tie = ord => ({days: Array.from({length: 25}, (_, d) => ({d: "2026-09-" + String(d + 1).padStart(2, "0"), mk: 0, res: ord(Array.from({length: 12}, (_, i) => ["T" + String(i).padStart(2, "0"), 0.5, 0.5 + i * 0.01, 0.9, i >= 7 ? 5 : -5, 3.0]))}))});
  const ya = scoreboard({picks: {picks: []}, yLive: tie(a => a)}).find(r => r.id === "yon_a"), yb = scoreboard({picks: {picks: []}, yLive: tie(a => a.slice().reverse())}).find(r => r.id === "yon_a");
  if (!ya || !yb || ya.line !== yb.line || !/\+5,0/.test(ya.line) || ya.v === "yetersiz örnek (25 gün)") errs.push("yon_a: pA eşitliğinde pD sıralı seçim, kayıt sırasından bağımsız olmalı: " + JSON.stringify([ya, yb]));
  const few = scoreboard({picks: {picks: []}, yLive: {days: tie(a => a).days.slice(0, 6)}}).find(r => r.id === "yon_a");     // 6 gün × 5 = 30 gözlem eskiden 'yeterli' sayılırdı
  if (!few || !/^yetersiz örnek \(6 gün\)/.test(few.v)) errs.push("yon_a: 6 gün (30 gözlem) yetersiz örnek olmalı: " + JSON.stringify(few));
}
{ /* 126g/252g koni kapsaması: bağımsız pencere (haftalık başlangıç × 5 / ufuk) < 30 ise 'ölçülemedi'; aralik5 < 20 başlangıçta yetersiz */
  const fl = scoreboard({flive: {h: {5: {origins: 15, c80: 0.8}, 126: {origins: 40, c80: 0.9}, 252: {origins: 2000, c80: 0.78}}}}), g = id => fl.find(r => r.id === id);
  if (!/^yetersiz/.test(g("aralik5").v) || !/^ölçülemedi/.test(g("aralik126").v) || g("aralik252").v !== "kalibre") errs.push("aralık karnesi n_eff hükümleri hatalı: " + JSON.stringify(fl.map(r => [r.id, r.v])));
  const bw = sbBrief(fl);
  if (bw.wait.length !== 2 || bw.bad.length !== 0) errs.push("'ölçülemedi' satırları bekleyen grubuna girmeli: " + JSON.stringify(bw));
  const hk = healthChecks({health: null, tavanToday: {asof: "2026-12-21"}, tavanModel: {dataTo: "2000-01-01"}, tavanLive: {days: []}, forecast: null, flive: {h: {5: {origins: 5, c80: 0.4}}}, lastTrade: "2026-12-21", liveSum: null, onsetToday: {asof: "2026-12-21"}, onsetModel: {dataTo: "2000-01-01"}, onsetLive: {days: []}, kapi: {alarm: []}});
  if (hk.some(x => x.id === "canli_aralik_dar")) errs.push("5 başlangıçta 'canlı aralık dar' sorunu açılmamalı (yetersiz örnek)");
}
{ /* tavan karnesi: evren dışı adaylar hükme girmez, ayrı raporlanır */
  const days = Array.from({length: 30}, (_, d) => ({d: "2026-10-" + String(d + 1).padStart(2, "0"), dis: ["D0", "D1"], res: [...Array.from({length: 8}, (_, i) => ["A" + i, 0.3, i < 2 ? 1 : 0]), ["D0", 0.3, 0], ["D1", 0.3, 0]]}));
  const t = scoreboard({tLive: {days}}).find(r => r.id === "tavan_devam");
  if (!t || t.n !== 240 || Math.abs(t.real - 0.25) > 1e-9 || !t.dis || t.dis.n !== 60 || t.dis.real !== 0 || !/evren dışı 60 gözlem/.test(t.line) || t.v !== "kalibre") errs.push("evren içi/dışı ayrımı hatalı: " + JSON.stringify(t));
  const t0 = scoreboard({tLive: {days: days.map(({dis, ...r}) => r)}}).find(r => r.id === "tavan_devam");
  if (!t0 || t0.n !== 300 || t0.dis !== null) errs.push("dis listesi yoksa eski davranış (hepsi evren içi) korunmalı");
}
/* kısa e-posta: iddia + ölçülmüş gerçeklik; gruplama (tutan / tutmayan / bekleyen) */
const sbx = [{id: "uzak_dur", v: "tutuyor (kanıt var)", real: 0.6, ex: 1.4, n: 900}, {id: "komite10", v: "tutmuyor", ex: -1.9, n: 575}, {id: "tavan_devam", v: "fazla iddialı", real: 0.26, pred: 0.38, ex: -0.12, n: 53}, {id: "aralik5", v: "yetersiz örnek (şimdilik dar eğilimi)", real: 0.68, ex: -0.12, n: 4}];
const br = sbBrief([...sbx, {id: "buffett10", v: "ayırt etmiyor", ex: 2, n: 256}, {id: "livermore10", v: "göreli üstün ama MUTLAK ZARARDA", ex: 1.7, n: 120}, {id: "gunici_dusuk", v: "fazla çekingen", real: 0.63, pred: 0.39, ex: 0, n: 30}]);
if (br.mixed.length !== 3 || br.bad.length !== 2 || br.good.length !== 1 || br.wait.length !== 1 || /Buffett|Livermore/.test(br.badL.join()) || !/Buffett 10g|Livermore 10g/.test(br.mixedL.join())) errs.push("sbBrief: ayırt etmiyor / mutlak zarar / çekingen 'tutmuyor' sayılmamalı, 'karışık' olmalı: " + JSON.stringify(br));
const br0 = sbBrief(sbx);
if (br0.good.length !== 1 || !/Uzak dur.*isabet %60/.test(br0.good[0]) || br0.bad.length !== 2 || !/gerçek %26 \/ iddia %38/.test(br0.bad.join(";")) || br0.wait.length !== 1 || !/kapsama %68 \/ hedef %80/.test(br0.wait[0])) errs.push("sbBrief gruplaması hatalı: " + JSON.stringify(br0));
const sh = composeShort({nxt: {name: "Salı", tr: "08.12.2026"}, rg: {label: "Ayı", trend: "bear", last: 10888}, buys: [{n: "AAA", amount: 40000, stop: 5.5}], sells: [], near: [{n: "BBB", d: 3.2}], cm: {AAA: {s: -1}}, yMod: {claims: {D: [{thr: 0.85, real: 0.874}], F: [{thr: 0.8, real: 0.862}]}}, yTod: {}, safe: [{n: "CCC", pF: 0.94, pD: 0.92, pA: 0.5}],
  cands: [{n: "DDD", p: 0.6}], lock: 0.25, oc: [{n: "EEE", p: 0.37, tl: 20}], ob: {trHit: 11, trMiss: -5, tr: 0.2}, tavanLive: {n: 53, real: 0.26, pred: 0.38}, onsetLive: null, sb: sbx, open: [{text: "x".repeat(200)}], closedNow: [], listLine: "FFF, GGG"});
if (!/AL AAA ≈ 40\.000 TL \(stop 5,50\) ⚠ komite karşı/.test(sh) || !/Düşmez.*CCC %92/.test(sh) || !/Tavan adayı.*DDD %60.*canlı gerçek %26 \/ iddia %38 \(n=53\)/.test(sh) || !/EEE %37⚠/.test(sh) || !/yön iddiası yok/.test(sh) || !/canlı sonuç yok/.test(sh) || !/Karne.*✅ "Uzak dur" etiketi.*⚠ Komite 10g, Tavan devamı.*⏳ 1/.test(sh) || sh.length > 1500 || /NaN|undefined/.test(sh)) errs.push("kısa e-posta bileşimi hatalı: " + sh);
if (/x{50}/.test(sh) || /Ters giden|Haftalık\/günlük liste/.test(sh)) errs.push("kısa e-postada uzun sorun metni / ders defteri / liste olmamalı");
const line = probLine(f, 5), none = probLine(null, 5);
if (!/↑ %52 \/ ↓ %48/.test(line) || !/ortak yön oranı/.test(line) || !/≥\+%5: %\d+/.test(line) || /NaN/.test(line)) errs.push("olasılık satırı biçimi hatalı: " + line);
if (!/olasılık konisi yok/.test(none)) errs.push("konisi olmayan hissede açıklama yazılmalı");
{ // emir için olasılıklı fiyat senaryosu: fiyatlar koniden türer, ≈yazı-tura yön için uyarı yazılır, eksik veri satır üretmez
  const cone = coneProb(f), ps = priceScenario({n: "AAA", stop: 95}, cone, 100), expLo = (100 * (1 + f[0] / 100)).toFixed(2).replace(".", ","), expHi = (100 * (1 + f[4] / 100)).toFixed(2).replace(".", ",");
  if (!ps || !ps.includes("AAA 5 işlem günü") || !/↑ %52 \/ ↓ %48/.test(ps) || !/yön kanıtsız/.test(ps) || !ps.includes(expLo + "–" + expHi + " TL") || !/stop 95,00 \(−%5,0\)/.test(ps) || /NaN|undefined/.test(ps)) errs.push("fiyat senaryosu hatalı: " + ps);
  const strong = priceScenario({n: "BBB"}, {...cone, up: 0.7, down: 0.3}, 50);
  if (/yön kanıtsız/.test(strong) || !/↑ %70/.test(strong)) errs.push("güçlü yön olasılığında 'kanıtsız' uyarısı yazılmamalı: " + strong);
  const nocone = priceScenario({n: "CCC"}, null, 100);
  if (!nocone || !/CCC 5 işlem günü: olasılık konisi yok/.test(nocone) || /NaN|undefined/.test(nocone)) errs.push("konisi olmayan hissede sessiz geçilmemeli, 'koni yok' açıklaması yazılmalı: " + nocone);
  if (priceScenario({n: "CCC"}, cone, null) !== null) errs.push("fiyat yoksa satır üretilmemeli");
}
{ // gün içi eğilim: giriş zamanlaması satırı ve canlı karne satırları
  const dec = Array.from({length: 10}, (_, i) => ({q: i, n: 1000, up: 0.38 + i * 0.012, avg: -0.5 + i * 0.08}));
  const gun = {n: 100, model: {wf: {base: 0.435}, deciles: dec}, rows: [{n: "ZAY", p: 0.376, rk: 3}, {n: "ORT", p: 0.42, rk: 50}, {n: "GUC", p: 0.55, rk: 98}]};
  const tz = timingLine({n: "ZAY"}, gun), to = timingLine({n: "ORT"}, gun), tg = timingLine({n: "GUC"}, gun);
  if (!/ZAY giriş: gün içi zayıf/.test(tz) || !/yükseliş %38/.test(tz) || !/kapanışa yakın al/.test(tz) || /NaN|undefined/.test(tz)) errs.push("zayıf dilim satırı hatalı: " + tz);
  if (to !== null) errs.push("orta dilimde satır olmamalı (e-posta kısa kalsın): " + to);
  if (!/açılış uygun/.test(tg) || /kapanışa yakın/.test(tg)) errs.push("üst dilimde 'açılış uygun' yazmalı: " + tg);
  if (timingLine({n: "YOK"}, gun) !== null || timingLine({n: "ZAY"}, null) !== null) errs.push("puanı/model olmayan hissede satır üretilmemeli");
  const mk = (n, p, r) => [n, p, r];
  const days = Array.from({length: 12}, (_, i) => ({d: `2026-12-${String(i + 1).padStart(2, "0")}`, res: [...Array.from({length: 25}, (_, k) => mk("L" + k, 0.38, k % 5 === 0 ? 0.4 : -0.5)), ...Array.from({length: 5}, (_, k) => mk("H" + k, 0.55, 0.3)), mk("X", 0.4, null)]}));
  const sbx = scoreboard({gLive: {days}}), lowr = sbx.find(r => r.id === "gunici_dusuk"), diffr = sbx.find(r => r.id === "gunici_fark");
  if (!lowr || !(lowr.real > 0.15 && lowr.real < 0.25) || Math.abs(lowr.pred - 0.38) > 1e-9 || lowr.v !== "fazla iddialı")        // gerçekleşen %20 < tahmin %38 ⇒ fazla iddialı errs.push("gün içi zayıf görünüm karne satırı hatalı: " + JSON.stringify(lowr));
  if (!diffr || diffr.v !== "tutuyor" || !/fark \+/.test(diffr.line)) errs.push("güçlü-zayıf fark satırı hatalı: " + JSON.stringify(diffr));
  const few = scoreboard({gLive: {days: days.slice(0, 2)}}).find(r => r.id === "gunici_fark");
  if (!few || few.v !== "yetersiz örnek") errs.push("2 günde 'yetersiz örnek' denmeli: " + JSON.stringify(few));
  if (sbx.some(r => /NaN|undefined/.test(r.line))) errs.push("karne satırında NaN/undefined");
}

/* sistem sağlığı: canlı bozulma yalnız model_kapisi.json'dan okunur (yedek hesap yok); olcum önceki alarmı unutturmaz; kapı verisi yoksa uyarı; 21 günlük eski-model kuralı yok */
{
  const hc = kapi => healthChecks({health: null, tavanToday: {asof: "2026-12-21"}, tavanModel: {dataTo: "2000-01-01"}, tavanLive: {days: []}, forecast: null, flive: null, lastTrade: "2026-12-21", liveSum: null, onsetToday: {asof: "2026-12-21"}, onsetModel: {dataTo: "2000-01-01"}, onsetLive: {days: []}, kapi});
  const ids = o => o.map(x => x.id);
  const al = (id, durum, extra) => Object.assign({id, durum, ayr: "ayr-" + id}, extra || {});
  if (!ids(hc(null)).includes("kapi_verisi_yok")) errs.push("kapı verisi yoksa 'kapi_verisi_yok' uyarısı verilmeli");
  const ok = hc({alarm: [al("tavan_bozulma", "tamam"), al("onset_bozulma", "tamam")]});
  if (ok.length) errs.push("tamam durumunda sorun çıkmamalı (eski model kuralları kaldırıldı): " + JSON.stringify(ok));
  const u = hc({alarm: [al("tavan_bozulma", "uyari", {kalibre_oran: 0.9}), al("onset_bozulma", "alarm")]});
  if (!(ids(u).includes("tavan_bozulma") && ids(u).includes("onset_bozulma")) || !/uyarısı/.test(u.find(x => x.id === "tavan_bozulma").text) || !/ALARMI/.test(u.find(x => x.id === "onset_bozulma").text)) errs.push("uyari/alarm sorun olmalı (uyarısı / ALARMI): " + JSON.stringify(u));
  if (!/kalibre oran 0,90/.test(u.find(x => x.id === "tavan_bozulma").text)) errs.push("kalibre oran kısa metinde görünmeli");
  const tr = hc({alarm: [al("tavan_bozulma", "uyarı"), al("onset_bozulma", "tamam")]});
  if (!ids(tr).includes("tavan_bozulma")) errs.push("'uyarı' (Türkçe yazım) da 'uyari' gibi okunmalı");
  const o1 = hc({alarm: [al("tavan_bozulma", "olcum", {onceki: "alarm"}), al("onset_bozulma", "olcum", {onceki: null})]});
  if (!ids(o1).includes("tavan_bozulma") || ids(o1).includes("onset_bozulma") || !/ALARMI sürüyor/.test(o1[0].text)) errs.push("olcum + önceki alarm: sorun açık kalmalı; önceki yoksa sorun yok: " + JSON.stringify(o1));
}
console.log(JSON.stringify({errs}));
process.exit(errs.length ? 1 : 0);