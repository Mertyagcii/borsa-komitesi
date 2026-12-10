/* yarin_plani.js: olasılık konisinden eşik olasılıkları (coneProb) ve satır biçimi. run_tests.py çağırır. */
const {timingLine, priceScenario, coneProb, probLine, tavanScenario, onsetScenario, evText, scoreboard, composeShort, sbBrief} = require("../yarin_plani.js");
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
const s4 = scoreboard({picks: {picks: []}, tLive: {days: [{res: Array.from({length: 40}, (_, i) => ["A" + i, 0.3, i < 12 ? 1 : 0])}]}, oLive: {days: [{res: Array.from({length: 40}, (_, i) => ["B" + i, 0.3, i < 4 ? 1 : 0])}]}, flive: {h: {5: {origins: 3, c80: 0.6}}}});
if (!s4.find(r => r.id === "tavan_devam" && r.v === "kalibre") || !s4.find(r => r.id === "tavan_onset" && r.v === "fazla iddialı") || !(s4.find(r => r.id === "aralik5").v || "").startsWith("yetersiz")) errs.push("kalibrasyon hükümleri hatalı: " + JSON.stringify(s4.map(r => [r.id, r.v])));
const s5 = scoreboard({picks: {picks: mk(40, 2).map(p => ({...p, r: {5: -1 + 0.0, 10: -1}, b: {5: -3, 10: -3}}))}});
if (!s5.find(r => r.id === "komite5" && /MUTLAK ZARAR/.test(r.v))) errs.push("göreli üstün ama mutlak zararda: bu ifade çıkmalı: " + JSON.stringify(s5.map(r => [r.id, r.v])));
const yl = {days: [{d: "d", mk: 0, res: Array.from({length: 120}, (_, i) => ["Z" + i, 0.5, 0.9, 0.9, i < 100 ? 1 : -9])}]};
const s6 = scoreboard({picks: {picks: []}, yLive: yl});
if (!(s6.find(r => r.id === "yon_d") || {}).v || !/tutuyor|kalibre/.test(s6.find(r => r.id === "yon_d").v) || !s6.find(r => r.id === "yon_f") || !s6.find(r => r.id === "yon_a")) errs.push("yön motoru karne satırları hatalı: " + JSON.stringify(s6.map(r => [r.id, r.v])));
if (scoreboard({}).length !== 0) errs.push("boş kaynakta satır olmamalı");
/* kısa e-posta: iddia + ölçülmüş gerçeklik; gruplama (tutan / tutmayan / bekleyen) */
const sbx = [{id: "uzak_dur", v: "tutuyor (kanıt var)", real: 0.6, ex: 1.4, n: 900}, {id: "komite10", v: "tutmuyor", ex: -1.9, n: 575}, {id: "tavan_devam", v: "fazla iddialı", real: 0.26, pred: 0.38, ex: -0.12, n: 53}, {id: "aralik5", v: "yetersiz örnek (şimdilik dar eğilimi)", real: 0.68, ex: -0.12, n: 4}];
const br = sbBrief(sbx);
if (br.good.length !== 1 || !/Uzak dur.*isabet %60/.test(br.good[0]) || br.bad.length !== 2 || !/gerçek %26 \/ iddia %38/.test(br.bad.join(";")) || br.wait.length !== 1 || !/kapsama %68 \/ hedef %80/.test(br.wait[0])) errs.push("sbBrief gruplaması hatalı: " + JSON.stringify(br));
const sh = composeShort({nxt: {name: "Salı", tr: "08.12.2026"}, rg: {label: "Ayı", trend: "bear", last: 10888}, buys: [{n: "AAA", amount: 40000, stop: 5.5}], sells: [], near: [{n: "BBB", d: 3.2}], cm: {AAA: {s: -1}}, yMod: {claims: {D: [{thr: 0.85, real: 0.874}], F: [{thr: 0.8, real: 0.862}]}}, yTod: {}, safe: [{n: "CCC", pF: 0.94, pD: 0.92, pA: 0.5}],
  cands: [{n: "DDD", p: 0.6}], lock: 0.25, oc: [{n: "EEE", p: 0.37, tl: 20}], ob: {trHit: 11, trMiss: -5, tr: 0.2}, tavanLive: {n: 53, real: 0.26, pred: 0.38}, onsetLive: null, sb: sbx, open: [{text: "x".repeat(200)}], closedNow: [], listLine: "FFF, GGG"});
if (!/AL AAA ≈ 40\.000 TL \(stop 5,50\) ⚠ komite karşı/.test(sh) || !/CCC: ±%8 içinde %94 · %5'ten fazla düşmez %92/.test(sh) || !/zayıf, model fazla iddialı/.test(sh) || !/canlı gerçekleşen %26 \(iddia %38, n=53\)/.test(sh) || !/EEE %37⚠/.test(sh) || !/yön iddiası YOK/.test(sh) || !/canlı sonuç henüz yok/.test(sh) || sh.length > 2500 || /NaN|undefined/.test(sh)) errs.push("kısa e-posta bileşimi hatalı: " + sh);
if (/x{100}/.test(sh)) errs.push("uzun sorun metni kırpılmalı");
const shd = composeShort({nxt: {name: "Salı", tr: "08.12.2026"}, rg: {label: "Ayı", trend: "bear", last: 1}, buys: [], sells: [], near: [], yMod: null, yTod: null, safe: [], cands: [], oc: [], sb: [], open: [], closedNow: [], listLine: "",
  ders: {tersler: [{label: "Tavan devamı (yarın)", gun: "2026-12-07", yanilanSayi: 3, yanilan: [{n: "AAA", p: 0.67, ret: -3.2}, {n: "BBB", p: 0.5, ret: null}]}], ozet: [{text: "Tavan devamı (yarın): oynaklık = ATR>%15 diliminde iddia %60, gerçekleşen %8", gun: 3}]}});
if (!/Ters giden senaryolar/.test(shd) || !/3 güvenli iddia tutmadı: AAA %67 → −%3, BBB %50/.test(shd) || !/3 gündür/.test(shd) || /NaN|undefined/.test(shd)) errs.push("ters giden senaryolar bölümü hatalı: " + shd);
const shn = composeShort({nxt: {name: "Salı", tr: "08.12.2026"}, rg: {label: "Ayı", trend: "bear", last: 1}, buys: [], sells: [], near: [], yMod: null, yTod: null, safe: [], cands: [], oc: [], sb: [], open: [], closedNow: [], listLine: "", ders: {tersler: [], ozet: []}});
if (!/Anlamlı sapma yok/.test(shn)) errs.push("ders boşken 'anlamlı sapma yok' yazmalı");
const line = probLine(f, 5), none = probLine(null, 5);
if (!/↑ %52 \/ ↓ %48/.test(line) || !/ortak yön oranı/.test(line) || !/≥\+%5: %\d+/.test(line) || /NaN/.test(line)) errs.push("olasılık satırı biçimi hatalı: " + line);
if (!/olasılık konisi yok/.test(none)) errs.push("konisi olmayan hissede açıklama yazılmalı");
{ // emir için olasılıklı fiyat senaryosu: fiyatlar koniden türer, ≈yazı-tura yön için uyarı yazılır, eksik veri satır üretmez
  const cone = coneProb(f), ps = priceScenario({n: "AAA", stop: 95}, cone, 100), expLo = (100 * (1 + f[0] / 100)).toFixed(2).replace(".", ","), expHi = (100 * (1 + f[4] / 100)).toFixed(2).replace(".", ",");
  if (!ps || !ps.includes("AAA 5 işlem günü") || !/↑ %52 \/ ↓ %48/.test(ps) || !/yön avantajı kanıtsız/.test(ps) || !ps.includes(expLo + "–" + expHi + " TL") || !/stop 95,00 \(−%5,0\)/.test(ps) || /NaN|undefined/.test(ps)) errs.push("fiyat senaryosu hatalı: " + ps);
  const strong = priceScenario({n: "BBB"}, {...cone, up: 0.7, down: 0.3}, 50);
  if (/yön avantajı kanıtsız/.test(strong) || !/↑ %70/.test(strong)) errs.push("güçlü yön olasılığında 'kanıtsız' uyarısı yazılmamalı: " + strong);
  const nocone = priceScenario({n: "CCC"}, null, 100);
  if (!nocone || !/CCC 5 işlem günü: olasılık konisi yok/.test(nocone) || /NaN|undefined/.test(nocone)) errs.push("konisi olmayan hissede sessiz geçilmemeli, 'koni yok' açıklaması yazılmalı: " + nocone);
  if (priceScenario({n: "CCC"}, cone, null) !== null) errs.push("fiyat yoksa satır üretilmemeli");
}
{ // gün içi eğilim: giriş zamanlaması satırı ve canlı karne satırları
  const dec = Array.from({length: 10}, (_, i) => ({q: i, n: 1000, up: 0.38 + i * 0.012, avg: -0.5 + i * 0.08}));
  const gun = {n: 100, model: {wf: {base: 0.435}, deciles: dec}, rows: [{n: "ZAY", p: 0.376, rk: 3}, {n: "ORT", p: 0.42, rk: 50}, {n: "GUC", p: 0.55, rk: 98}]};
  const tz = timingLine({n: "ZAY"}, gun), to = timingLine({n: "ORT"}, gun), tg = timingLine({n: "GUC"}, gun);
  if (!/ZAY giriş zamanlaması/.test(tz) || !/yükseliş %38/.test(tz) || !/3\/100\. sıra, dilim 1\/10/.test(tz) || !/kapanışa yakın almayı düşün/.test(tz) || /NaN|undefined/.test(tz)) errs.push("zayıf dilim satırı hatalı: " + tz);
  if (!/nötr/.test(to) || /kapanışa yakın/.test(to)) errs.push("orta dilimde uyarı olmamalı: " + to);
  if (!/açılış girişi uygun/.test(tg) || /kapanışa yakın/.test(tg)) errs.push("üst dilimde 'açılış uygun' yazmalı: " + tg);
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
console.log(JSON.stringify({errs}));
process.exit(errs.length ? 1 : 0);