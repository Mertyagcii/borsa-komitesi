// Çekirdek mantık testi (Node): tüm hisselerde komite, masa toplantısı, değerleme, ucuz/pahalı, çok zamanlı skor hatasız ve makul aralıkta olmalı.
// Kullanım: node tests/core_test.js <site-klasörü>
const fs = require("fs"), vm = require("vm"), path = require("path");
const site = process.argv[2] || "site", rd = f => JSON.parse(fs.readFileSync(path.join(site, f), "utf8"));
let stressJ = null; try { stressJ = rd("stress.json"); } catch (e) { /* stres verisi yoksa ilgili testler atlanır */ }
let candlesJ = null; try { candlesJ = rd("candles.json"); } catch (e) { /* mum verisi yoksa seviye testi atlanır */ }
const data = rd("data.json"), hist = rd("history.json"), news = rd("news.json").news || {}, research = rd("research.json"), mtfr = rd("mtf_composite.json"), k2r = rd("kurul2_research.json"), mr = rd("macro_research.json");
const ctx = vm.createContext({console, Intl, Math, Date, __data: data, __hist: hist, __news: news, __research: research, __mtfr: mtfr, __k2: k2r, __mr: mr, __NOW: Date.now(), __candles: candlesJ, __stress: stressJ});
const out = vm.runInContext(`
${fs.readFileSync(path.join(__dirname, "..", "core.js"), "utf8")}
let R = Object.assign({}, DEFAULTS); let HIST = __hist; let NEWS = __news; let current = [];
RESEARCH = __research; MTFR = __mtfr; KUR2 = __k2; MACRO_R = __mr; STRESS = __stress; NOW = __NOW;
const UNI = __data.stocks.map(enrich); UNI.forEach(s => { const a = avgTl(s); if (a > s.tl) s.tl = a; }); /* s.tl = bugünkü birikmiş hacim: seans başında küçüktür; testler saatten bağımsız olsun diye ortalama günlük hacme yükseltilir */ rankUniverse(UNI); computeSectorStats(UNI); REGIME = computeRegime(UNI, HIST);
UNIVERSE = UNI;
current = strengthList(UNI, 25, 5);
const errs = [], stat = {n: UNI.length, committee: 0, meeting: 0, val: 0, mtf: 0, cheap: 0}, cnt = {};
for (const s of UNI) {
  try { if (s.mtf) { stat.mtf++; for (const k of ["d", "w", "m", "b"]) { const v = s.mtf[k]; if (v != null && !(v >= 0 && v <= 100)) errs.push(s.name + " skor aralık dışı " + k + "=" + v); } const t = mtfTier(s); if (t) cnt[t.id] = (cnt[t.id] || 0) + 1; mtfExpect(s); } } catch (e) { errs.push(s.name + " mtf: " + e.message); }
  if (!s.ok || s.tl < 5) continue;
  try { const r = committee(s); stat.committee++; if (!(r.score >= -5 && r.score <= 5)) errs.push(s.name + " komite skoru " + r.score); const m = meeting(s, r); if (!m.lines.length || !m.verdict) errs.push(s.name + " toplantı boş"); stat.meeting++; } catch (e) { errs.push(s.name + " komite: " + e.message); }
  try { const v = valuation(s); stat.val++; if (v.fair != null && !(v.fair > 0)) errs.push(s.name + " adil değer " + v.fair); const c = cheapness(s); if (c) { stat.cheap++; if (!(c.pct >= 0) || ["UCUZ", "PAHALI", "ADİL"].indexOf(c.lab) < 0) errs.push(s.name + " ucuz/pahalı bozuk"); } } catch (e) { errs.push(s.name + " değerleme: " + e.message); }
}
const el = UNI.filter(s => s.ok && s.tl >= 10 && s.eps > 0), ups = el.map(s => valuation(s).upside).filter(x => x != null).sort((a, b) => a - b), md = ups[Math.floor(ups.length / 2)];
if (!(md > -40 && md < 60)) errs.push("adil değer medyan fark makul değil: " + md);
const lead = UNI.find(s => s.mtf && mtfTier(s) && mtfTier(s).id === "uyumlu");
if (lead) { const sm = similarStocks(lead, 5); if (sm.top.length !== 5) errs.push("benzer hisse sayısı " + sm.top.length); }
for (const id of ["haftalik", "gunluk", "aylik", "bebek", "halkaarz"]) {
  const P = scanDefaults(id), r = runScan(id, P, {trace: false});
  for (let i = 1; i < r.steps.length; i++) if (r.steps[i].n_out > r.steps[i].n_in || r.steps[i].n_in !== r.steps[i - 1].n_out) errs.push("tarama huni tutarsız: " + id + " adım " + i);
  if (r.list.length !== r.steps[r.steps.length - 1].n_out) errs.push("tarama listesi son adımla uyuşmuyor: " + id);
  const nm = scanNearMiss(id, P, 10); if (nm.some(o => r.list.includes(o.s))) errs.push("yaklaşanlar listede olmamalı: " + id);
  if (id === "haftalik" && !r.list.every(s => s.mtf.w >= P.wMin && Math.abs(s.change) < 9.5 && s.tl >= P.minTl)) errs.push("haftalık tarama eşiği ihlal");
  if (id === "halkaarz" && !r.list.every(s => { const a = ageDaysOf(s); return a >= P.minAge && a <= P.maxAge; })) errs.push("bebek yaş eşiği ihlal");
  if (r.list[0]) { const tr = scanTrace(id, P, r.list[0]); if (!tr.pass && P.veto !== 1) errs.push("iz ile liste çelişiyor: " + id); }
  if (id === "bebek" && !r.list.every(s => s.de <= P.maxDe && s.nipos8 >= P.minPosQ && s.p6m <= P.maxP6)) errs.push("bebek eşiği ihlal");
  stat["scan_" + id] = r.list.length;
}
// --- genişletilmiş kurul (4 yeni uzman) ---
let k2n = 0, k2lines = 0, k2veto = 0;
for (const s of UNI.filter(x => x.ok && x.tl >= 20).slice(0, 250)) {
  try {
    const r = committee(s), k = r.k2;
    for (const key of PERSONAS2_KEYS) { if (!k[key] || ![-1, 0, 1].includes(k[key].v) || !Array.isArray(k[key].checks) || !k[key].t) errs.push(s.name + " yeni uzman bozuk: " + key); }
    if (r.net2 !== PERSONAS2_KEYS.reduce((a, x) => a + k[x].v, 0)) errs.push(s.name + " net2 tutarsız");
    if (r.veto2) k2veto++;
    const m = meeting(s, r); if (m.lines.some(x => PERSONAS2_KEYS.includes(x.who))) k2lines++; k2n++;
    if (typeof r.score !== "number" || r.score < -5 || r.score > 5) errs.push(s.name + " mevcut komite skoru bozuldu");
  } catch (e) { errs.push(s.name + " k2: " + e.message); }
}
stat.k2 = k2n; stat.k2lines = k2lines; stat.k2veto = k2veto;
if (k2lines < 5) errs.push("yeni uzmanlar toplantıda yeterince konuşmuyor: " + k2lines);
// makro kalkan: sentetik makro verisi
const savedMacro = HIST.macro; HIST.macro = {date: "2026-10-12", rf10: 32, rf2: 30, usdtry_d5: 5, vix: 30, brent_d20: 20, dxy_d20: 3, gold_d20: 8, rf10_d20: 2, us10y_d20: 0.5};
const sh = macroShield(); if (!(sh.count === 7 && sh.level === "Şiddetli" && sh.items.length === 7)) errs.push("makro kalkan sentetik: " + sh.count + "/" + sh.level);
const any = UNI.find(x => x.ok && x.tl >= 20);
R.makroVeto = 0; R.stressVeto = 0; if (macroP(any).veto) errs.push("makro veto kapalıyken veto verdi"); R.stressVeto = 1;
R.makroVeto = 1; R.makroN = 4; if (!macroP(any).veto || !committee(any).veto2) errs.push("makro veto açıkken veto vermedi"); R.makroVeto = 0;
HIST.macro = {date: "2026-10-12", rf10: 32, rf2: 30, usdtry_d5: 0.2, vix: 14, brent_d20: 1, dxy_d20: 0, gold_d20: 0, rf10_d20: 0, us10y_d20: 0}; if (macroShield().count !== 0) errs.push("makro sakin sentetik 0 olmalı");
HIST.macro = savedMacro;
// dış veriler (VİOP, kullanıcı AKD) sentetik
VIOP = {expiry: "2026-10-30", stocks: {}}; VIOP.stocks[any.name] = {fut: 100, basis: 4, excess: 2, vol: 1000, vol_ratio: 1.2};
VIOP_R = {factors: {fazla_prim: {verdict: "kanıt var"}}, stats: {p10: -1, p90: 1}};
let ap0 = akilliP(any); if (!ap0.checks.some(c => c.t.indexOf("VİOP") >= 0) || ap0.viopV !== 1) errs.push("vadeli prim oyu: " + ap0.viopV);
VIOP_R.factors.fazla_prim.verdict = "belirsiz"; ap0 = akilliP(any); if (ap0.viopV !== 0) errs.push("belirsiz vadeli oy vermemeli");
VIOP = null; VIOP_R = null;
AKD_USER = {}; AKD_USER[any.name] = {d: "2026-10-12", bal: -0.12, conc: 0.05, foreign: 31, n: 1}; ap0 = akilliP(any); if (!ap0.checks.some(c => c.t.indexOf("Kullanıcı AKD") >= 0 && c.s === -1)) errs.push("AKD olumsuz işaretlenmedi");
AKD_USER = null;
// psikoloji: panik sentetik
const fake = Object.assign({}, any, {change: -8, rvol: 3.2, rsi: 22, name: "SENTETIK"}); const pp = psikoP(fake); if (!pp.panic) errs.push("panik tespit edilmedi"); if (pp.v !== -1 && KUR2.signals.panik.verdict === "ters kanıt") errs.push("panik oyu −1 olmalı");
// akıllı para: dağıtım sentetik
const fd = Object.assign({}, any, {rvol: 3, change: 0.5, cmf: -0.3}); const ap = akilliP(fd); if (ap.v !== -1) errs.push("dağıtım −1 olmalı");
const dh = dataHealth(5); if (!(dh.score >= 0 && dh.score <= 100)) errs.push("veri sağlığı aralık dışı");
if (!(tierId(80, 90, 70) === "uyumlu" && tierId(10, 85, 10) === "hlider" && tierId(50, 20, 50) === "zayif" && tierId(50, 50, 50) === "notr" && tierId(null, null, null) === null)) errs.push("tierId tanımı bozuk");
// --- Hata Avcısı (Fact-Checker) ---
fcReset();
const liqs = UNI.filter(x => x.ok && x.tl >= 10), lockedReal = liqs.filter(s => factCheck(s, committee(s), {nocache: true}).locked);
stat.fcLocked = lockedReal.length + "/" + liqs.length;
if (lockedReal.length > Math.max(2, liqs.length * 0.03)) errs.push("Hata Avcısı gerçek veride çok fazla kilit (yanlış alarm?): " + lockedReal.map(s => s.name).join(","));
const fcS = liqs.find(s => { if (!(s.close >= 20)) return false; /* ucuz hissede günlük değişim toleransı (fiyat adımı/fiyat) büyür, +6 puanlık sahte değişim sınır içinde kalabilir: test hissesi ≥ 20 TL */ const f = factCheck(s, committee(s), {nocache: true}); return !f.stale && !f.locked && f.checked >= 4; });
if (!fcS) errs.push("Hata Avcısı için ham verisi olan hisse bulunamadı");
else {
  const rr = committee(fcS), orig = {rsi: fcS.rsi, sma50: fcS.sma50, change: fcS.change, close: fcS.close};
  fcS.rsi = (fcS.rsi > 50 ? 12 : 88); let f1 = factCheck(fcS, rr, {nocache: true});
  if (!f1.locked || !f1.issues.some(i => i.field === "rsi" && i.kind === "veri")) errs.push("uydurma RSI yakalanmadı");
  if (!/Düzeltme talebi/.test(f1.request || "")) errs.push("kilitte düzeltme talebi yok");
  fcS.rsi = orig.rsi; fcS.sma50 = orig.sma50 * 1.2; f1 = factCheck(fcS, rr, {nocache: true}); if (!f1.locked || !f1.issues.some(i => i.field === "sma50")) errs.push("uydurma SMA50 yakalanmadı");
  /* günlük değişim iki referans kapanışla (son bar / bir önceki bar) karşılaştırılır; +6 puan bazı hisselerde tesadüfen ikinci referansa denk gelebilir: iki farklı sahte değer denenir, ikisi de geçerse yanlış kilit eksik demektir */
  fcS.sma50 = orig.sma50; fcS.change = orig.change + 6; f1 = factCheck(fcS, rr, {nocache: true}); const f1b = (fcS.change = orig.change + 13, factCheck(fcS, rr, {nocache: true})); if (!f1.locked && !f1b.locked) errs.push("uydurma günlük değişim yakalanmadı");
  fcS.change = orig.change;
  const rawRsi = fcRecalc(fcS).rsi[0], fakeR = Object.assign({}, rr, {l: Object.assign({}, rr.l, {kellogg: Object.assign({}, rr.l.kellogg, {t: "Hacim güçlü, RSI " + Math.round(rawRsi > 50 ? 5 : 95) + " ile aşırı."})})});
  f1 = factCheck(fcS, fakeR, {nocache: true}); if (!f1.locked || !f1.issues.some(i => i.kind === "metin")) errs.push("metindeki uydurma rakam yakalanmadı");
  const okR = Object.assign({}, rr, {l: Object.assign({}, rr.l, {kellogg: Object.assign({}, rr.l.kellogg, {t: "RSI " + Math.round(rawRsi) + " ile normal."})})});
  f1 = factCheck(fcS, okR, {nocache: true}); if (f1.issues.some(i => i.kind === "metin")) errs.push("doğru metin rakamı yanlışlıkla işaretlendi");
  f1 = factCheck(fcS, rr, {nocache: true}); if (f1.locked) errs.push("veri düzelince kilit kalkmadı");
  stat.fcChecked = f1.checked;
}
// --- Alarm motoru ---
const al0 = marketAlarms().length;
const aS = UNI.find(s => s.ok && s.tl >= 30 && s.sma50 > 0 && s.change != null), aOrig = {rvol: aS.rvol, change: aS.change, tl: aS.tl, close: aS.close};
aS.rvol = 6; aS.change = -5; aS.tl = 1e7; let am = marketAlarms(); // tl çok büyük: seans saatlerinde (rvol tam güne ölçeklenir) çok hisse tetiklenir, alarm listesi tl'ye göre ilk 10 ile sınırlıdır; test saatten bağımsız olsun
const av = am.find(a => a.id === "vol:" + aS.name); if (!av || av.sev !== 3) errs.push("hacim patlaması alarmı kritik değil: " + JSON.stringify(av));
aS.change = 4; am = marketAlarms(); if (!am.find(a => a.id === "vol:" + aS.name)) errs.push("hacim patlaması (yükseliş) alarmı yok");
aS.rvol = 1.2; am = marketAlarms(); if (am.find(a => a.id === "vol:" + aS.name)) errs.push("normal hacimde alarm üretildi");
aS.rvol = 1; aS.change = -3; aS.close = aS.sma50 * 0.99; aS.change = (aS.close / (aS.sma50 * 1.02) - 1) * 100; am = marketAlarms(); if (!am.find(a => a.id === "sma50dn:" + aS.name)) errs.push("SMA50 aşağı kırılımı alarmı yok");
Object.assign(aS, aOrig);
const panicSave = UNI.map(s => s.change); UNI.forEach(s => { if (s.ok && s.tl >= 5) s.change = -4; }); am = marketAlarms(); if (!am.some(a => a.id === "breadth" && a.sev === 3)) errs.push("geniş satış alarmı yok"); if (!am.some(a => a.id === "taban" || a.id === "panic")) errs.push("piyasa panik alarmı yok");
UNI.forEach((s, i) => { s.change = panicSave[i]; }); stat.alarms = al0;
const dvS = current.find(s => devil(s, null).veto), dvAlarm = dvS && marketAlarms().find(a => a.id === "veto:" + dvS.name); if (dvS && !dvAlarm) errs.push("Şeytanın Avukatı vetosu alarm üretmedi");
// --- Arşiv ---
const dayA = archiveDay("2026-10-13", __data.ts), mdA = archiveMd(dayA, {alarms: [{t: "11:00", sev: 3, text: "deneme alarmı"}], scorecard: "skor kartı", portfolios: "portföy"});
if (dayA.stocks.length !== current.length) errs.push("arşiv aday sayısı tutarsız");
for (const k of ["# Endeksa Seans Raporu", "Baş Denetçi", "Hata Avcısı", "Monte Carlo", "Masa tartışması", "Geri test skor kartı", "Gün içi alarmlar", "deneme alarmı"]) if (mdA.indexOf(k) < 0) errs.push("arşivde eksik bölüm: " + k);
if (!/^\| .* \| .* \|/m.test(mdA)) errs.push("arşiv özet tablosu yok");
const lk = current.find(s => { const c = committee(s); return c && factCheck(s, c).stale === false; }) || current[0], lkRsi = lk.rsi; lk.rsi = lkRsi > 50 ? 5 : 95; fcReset();
const dayB = archiveDay("2026-10-13", __data.ts), mdB = archiveMd(dayB, {});
if (!dayB.locks.includes(lk.name) || dayB.audit.indexOf("RED") !== 0) errs.push("kilitli hisse arşivde mühürü bozmadı");
if ((mdB.match(/### Masa tartışması/g) || []).length !== (mdA.match(/### Masa tartışması/g) || []).length - 1 && committee(lk) && factCheck(lk, committee(lk)).stale === false) errs.push("kilitli hissenin tartışması arşive girdi");
if (mdB.indexOf("RAPOR KİLİTLİ") < 0) errs.push("arşivde kilit notu yok");
lk.rsi = lkRsi; fcReset();
// --- Hafıza, Boğa/Ayı münazarası, Sektör kıyası ---
const hs = current[0], hr = committee(hs), dbg = debate(hs, hr);
if (!(dbg.al + dbg.tut + dbg.sat === 100 && dbg.al >= 0 && dbg.tut >= 0 && dbg.sat >= 0)) errs.push("ağırlıklı karar yüzdeleri 100 etmiyor: " + dbg.text);
if (!dbg.lines.length || !dbg.label) errs.push("münazara boş");
const seenTxt = new Set(); dbg.lines.forEach(x => { if (seenTxt.has(x.text)) errs.push("münazarada aynı satır tekrarlandı"); seenTxt.add(x.text); });
const nvote = COMMITTEE_BASE + hr.l.buffett.v + hr.l.livermore.v + hr.l.kellogg.v + hr.l.seytan.v; if (hr.score !== nvote) errs.push("komite skoru bozuldu");
// Simons gölge: oyu hesaplanır/kaydedilir ama skoru, etiketi, uzlaşmazlık kontrolünü ve ağırlıklı kararı DEĞİŞTİRMEZ
{
  const sm0 = simons, cand = UNI.filter(x => x.ok && x.tl >= 20).slice(0, 60); let checked = 0;
  for (const x of cand) {
    const base = committee(x), dbB = debate(x, base), seen = {};
    for (const fv of [1, 0, -1]) {
      simons = s => Object.assign({}, sm0(s), {v: fv});
      const r = committee(x), d = debate(x, r);
      if (r.l.simons.v !== fv) errs.push(x.name + ": Simons oyu l.simons içinde görünmüyor");
      if (r.score !== base.score || r.label !== base.label || r.veto !== base.veto || r.l.seytan.v !== base.l.seytan.v) errs.push(x.name + ": Simons oyu (" + fv + ") komite skorunu/etiketini değiştirdi");
      if (d.text !== dbB.text || d.voters.some(v => v.k === "simons")) errs.push(x.name + ": Simons oyu ağırlıklı karara girdi");
      seen[fv] = r.score;
    }
    simons = sm0; checked++;
  }
  simons = sm0;
  if (!checked) errs.push("Simons gölge testi için hisse yok");
}
const alAll = UNI.filter(x => x.ok && x.tl >= 20).slice(0, 120).map(x => debate(x, committee(x)));
if (alAll.some(d => d.al + d.tut + d.sat !== 100)) errs.push("bazı hisselerde ağırlıklı karar 100 etmiyor");
if (alAll.some(d => (d.bull.n === 0 && !d.bull.appointed) || (d.bear.n === 0 && !d.bear.appointed))) errs.push("resen atanan taraf işaretlenmedi");
// hafıza: yok -> satır yok; sentetik geçmiş -> satırlar, çelişen oy gerekçelenir; eşik titremesi ayırt edilir
buildMemory([]); if (memoryLines(hs, hr).lines.length) errs.push("hafıza boşken satır üretildi");
const dPast = new Date(Date.parse(fcToday()) - 7 * 864e5).toISOString().slice(0, 10), flip = [-hr.l.buffett.v || 1, hr.l.simons.v, hr.l.livermore.v, hr.l.kellogg.v, hr.l.seytan.v];
buildMemory([{d: dPast, src: "komite", n: hs.name, e: hs.close * 0.9, sc: 1, v: flip, r: {5: 4}, b: {5: 1}}]);
let ml = memoryLines(hs, hr);
if (!ml.lines.length || !/Hafızaya baktım/.test(ml.lines[0].text)) errs.push("hafıza girişi yok");
if (!ml.flips.some(f => f.k === "buffett" && !f.tiny)) errs.push("gerçek fikir değişimi algılanmadı");
if (!ml.lines.some(l => /Fikrim değişti çünkü/.test(l.text))) errs.push("oy değişimi gerekçelendirilmedi");
if (!ml.lines.some(l => /Sonuç notu/.test(l.text))) errs.push("geçmiş sonuç notu yok");
if (!meeting(hs, hr).lines.some(l => /Hafızaya baktım/.test(l.text))) errs.push("toplantıda hafıza yok");
buildMemory([{d: dPast, src: "komite", n: hs.name, e: hs.close * 0.999, sc: hr.score, v: flip}]);
ml = memoryLines(hs, hr); if (!ml.flips.some(f => f.tiny) || !ml.lines.some(l => /eşik sınırında/.test(l.text))) errs.push("eşik titremesi ayırt edilmedi");
if (!consistencyIssues(hs, hr).some(x => /titremesi/.test(x)) && flip[0] * hr.l.buffett.v < 0) errs.push("gerekçesiz tersine dönüş denetçiye bildirilmedi");
buildMemory([{d: fcToday(), src: "komite", n: hs.name, e: hs.close, sc: 9, v: flip}]); if (memoryLines(hs, hr).lines.length) errs.push("bugünün kaydı hafıza sayıldı");
// öğrenme: 30'dan az örnekte ağırlık 1; 40 örnekte isabet oranına göre
buildMemory([]); if (memWeight("simons") !== 1) errs.push("örneksizken ağırlık 1 olmalı");
const lp = []; for (let i = 0; i < 40; i++) lp.push({d: "2026-01-0" + (1 + i % 9), src: "komite", n: "X" + i, e: 10, sc: 2, v: [0, 1, 0, 0, 0], r: {10: i < 30 ? 5 : -5}, b: {10: 0}});
buildMemory(lp); const wS = memWeight("simons"); if (!(wS > 1.2 && wS <= 1.4) || memWeight("buffett") !== 1) errs.push("öğrenilmiş ağırlık hatalı: " + wS);
const lp2 = lp.map(x => Object.assign({}, x, {r: {10: -5}})); buildMemory(lp2); if (!(memWeight("simons") >= 0.6 && memWeight("simons") < 0.8)) errs.push("kötü isabette ağırlık düşmedi");
buildMemory([]);
// sektör kıyası: sentetik sektör (3 katman ayrımı)
const pg = UNI.filter(x => x.ok && x.tl >= 5 && x.sector === hs.sector);
const pv = peerView(hs); if (pg.length >= 4) { if (!pv || pv.rows.length !== 4 || pv.n !== pg.length) errs.push("sektör kıyası bozuk"); }
const sy = Object.assign({}, UNI.find(x => x.ok && x.tl >= 5), {name: "SYNTH", sector: "SYNSEC", change: -8, p1m: -20, p3m: -25, p6m: -30, mcap: 1e9});
const syPeers = [0, 1, 2, 3].map(i => Object.assign({}, sy, {name: "P" + i, change: -7.5 + i * 0.2, p1m: -19 + i, p3m: -24, p6m: -29, mcap: 2e9 - i}));
const syFlat = [0, 1, 2, 3].map(i => Object.assign({}, sy, {name: "Q" + i, sector: "SYNFLAT", change: 0.2, p1m: 1, p3m: 2, p6m: 3, mcap: 1e9 + i}));
const uniSave = UNIVERSE; UNIVERSE = uniSave.concat([sy], syPeers, syFlat);
let pS = peerView(sy); if (!pS || pS.rows[0].type !== "sektörel" || pS.rows[1].type !== "sektörel") errs.push("sektörel hareket ayırt edilemedi: " + (pS && pS.rows.map(x => x.type)));
const sy2 = Object.assign({}, sy, {sector: "SYNFLAT", name: "SYNTH2"}); UNIVERSE = uniSave.concat([sy2], syFlat); pS = peerView(sy2);
if (!pS || pS.rows[0].type !== "hisseye özel" || pS.rows[1].type !== "hisseye özel") errs.push("hisseye özel hareket ayırt edilemedi: " + (pS && pS.rows.map(x => x.type)));
if (pS.rows[0].rel > -7) errs.push("sektöre göre fark hatalı: " + pS.rows[0].rel);
const pl = peerLines(sy2, committee(any), pS); if (!pl.some(l => /hisseye özel/.test(l.text)) || !pl.some(l => l.who === "seytan")) errs.push("efsaneler hisseye özel düşüşü yorumlamadı");
UNIVERSE = uniSave.concat([sy], syPeers); pS = peerView(sy); const pl2 = peerLines(sy, committee(any), pS); if (!pl2.some(l => /sektörel/.test(l.text))) errs.push("efsaneler sektörel düşüşü yorumlamadı");
UNIVERSE = uniSave;
// Hata Avcısı üretilmiş satırları taramamalı
fcReset(); const gen = factCheck(hs, hr, {nocache: true}); if (gen.issues.some(i => i.kind === "metin")) errs.push("üretilmiş satırlar iddia olarak tarandı");
// --- Arena (isabet tablosu) ---
const wl = wilson(8, 10); if (!(wl[0] > 0.4 && wl[0] < 0.5 && wl[1] > 0.9 && wl[1] <= 1) || wilson(0, 0) !== null) errs.push("Wilson aralığı hatalı: " + wl);
const mkp = (d, n, sc, v, r10, b10, src) => ({d, src: src || "komite", n, e: 10, sc, v, v2: [1, 0, -1, 0], r: r10 == null ? undefined : {10: r10}, b: b10 == null ? undefined : {10: b10}});
const arP = []; for (let i = 0; i < 40; i++) arP.push(mkp("2026-01-" + String(1 + i % 28).padStart(2, "0"), "A" + i, 2, [1, -1, 0, 1, 0], i < 30 ? 6 : -6, 1));   // 1. oy: 40 olumlu (30 tuttu); 2. oy: 40 olumsuz (10 tuttu)
arP.push(mkp("2026-02-01", "Z", 3, [1, 1, 1, 1, 1], null, null));                    // sonucu henüz yok: bekleyen
arP.push(mkp("2026-02-01", "SCR", 0, undefined, 5, 0, "livermore"));                // ekran kaydı
const AS = arenaStats(arP, 10), rowOf = id => AS.rows.find(x => x.id === id);
if (!(rowOf("buffett").n === 40 && rowOf("buffett").hit === 30 && rowOf("buffett").up.n === 40 && rowOf("buffett").pending === 1)) errs.push("arena buffett sayımı hatalı: " + JSON.stringify(rowOf("buffett")));
if (!(rowOf("simons").n === 40 && rowOf("simons").hit === 10 && rowOf("simons").dn.n === 40 && rowOf("simons").status === "anlamlı olarak kötü")) errs.push("arena olumsuz oy isabeti hatalı: " + JSON.stringify(rowOf("simons")));
if (rowOf("buffett").status !== "anlamlı üstünlük") errs.push("arena anlamlılık hatalı: " + rowOf("buffett").status);
if (rowOf("livermore").n !== 0 || rowOf("livermore").pending !== 1 || rowOf("livermore").status !== "yetersiz örnek") errs.push("arena küçük örnek hatalı");
if (!rowOf("ekran:livermore") || rowOf("ekran:livermore").up.hit !== 1) errs.push("arena ekran satırı yok");
if (!rowOf("makro") || rowOf("makro").up.n !== 40) errs.push("arena yeni uzman (v2) oyları sayılmadı");
if (AS.rows[0].id !== "buffett" && AS.rows[0].id !== "makro" && AS.rows[0].id !== "komite") errs.push("arena sıralaması alt sınıra göre değil: " + AS.rows[0].id);
if (arenaStats([], 10).rows.length !== 0 || arenaStats(null, 10).rows.length !== 0) errs.push("arena boş kayıt hatalı");
const AS5 = arenaStats(arP, 5); if (AS5.measured !== 0) errs.push("arena ufku ayrımı hatalı (5g sonucu yokken ölçüm var)");
// --- Yüksek güvenilirlikli sinyal ---
let hcN = 0; for (const x of UNI.filter(y => y.ok && y.tl >= 10).slice(0, 200)) { const rr = committee(x), h = highConfidence(x, rr); if (h.ok) { hcN++; if (rr.score < 3 || rr.veto || rr.veto2 || !/Uyumlu|lider/i.test(h.tier || "")) errs.push("yüksek güvenilirlik koşulları ihlal: " + x.name); } else if (!h.why.length) errs.push("gerekçesiz ret " + x.name); }
const hcv = current.find(x => committee(x).veto), hcRet = hcv && highConfidence(hcv, committee(hcv)); if (hcv && (hcRet.ok || !hcRet.why.some(w => /veto/i.test(w)))) errs.push("veto edilen hisse yüksek güvenilirlik sayıldı");
stat.hc = hcN;
// --- Seviye grafiği verisi ---
if (__candles) {
  const cn = Object.keys(__candles.stocks).find(k => UNI.some(u => u.name === k && u.ok)), cs = UNI.find(u => u.name === cn), LD = levelsData(cs, Object.assign({dates: __candles.dates}, __candles.stocks[cn]));
  if (!LD || LD.c.length < 40) errs.push("seviye verisi üretilemedi");
  else {
    const L = LD.c.length; if (LD.o.length !== L || LD.h.length !== L || LD.sma20.length !== L || LD.z.length !== L) errs.push("seviye serileri uzunluğu tutmuyor");
    if (LD.h.some((v, i) => v < LD.l[i] - 1e-9 || v < Math.max(LD.o[i], LD.c[i]) - 1e-6)) errs.push("mum yüksek/düşük tutarsız");
    const zi = L - 1, m = LD.c.slice(zi - 19, zi + 1), mean = m.reduce((a, b) => a + b, 0) / 20, sd = Math.sqrt(m.reduce((a, b) => a + (b - mean) ** 2, 0) / 20); if (Math.abs(LD.zNow - (LD.c[zi] - mean) / sd) > 1e-9) errs.push("z-skor hesabı hatalı");
    if (!LD.liv.some(x => x.kind === "pivot") && cs.h1m > 0) errs.push("pivot seviyesi yok"); if (LD.liv.some(x => x.kind === "stop" && Math.abs(x.y - cs.h1m * 0.97) > 1e-9)) errs.push("yanılma noktası pivotun %3 altı değil");
    if (!(isFinite(LD.trend.y0) && isFinite(LD.trend.y1))) errs.push("trend çizgisi sonsuz");
    stat.levelBars = L;
  }
  if (levelsData(cs, {dates: [], o: [], h: [], l: [], c: []}) !== null || levelsData(cs, null) !== null) errs.push("boş mum verisi null dönmeli");
}
// --- Haber/KAP duygu katmanı ---
const sT = (a, b) => sentiment(a).score > 0 && sentiment(b).score < 0;
if (!(sT("Şirketin zararı azaldı", "Şirketin zararı arttı") && sT("Şirket kâra geçti", "Şirket zarara geçti") && sT("Net kârı arttı", "Net kârı geriledi") && sT("Temettü dağıtımı onaylandı", "Hakkında soruşturma başlatıldı"))) errs.push("duygu: yön değiştiren kalıplar hatalı");
if (!(sentiment("Konkordato ilan etti").score <= -0.8) || !(sentiment("Rekor kâr açıkladı").score > 0.4)) errs.push("duygu: yoğunluk hatalı");
if (sentiment("Bedelsiz sermaye artırımı yok").score >= sentiment("Bedelsiz sermaye artırımı").score) errs.push("duygu: olumsuzlama (yok) çalışmıyor");
if (Math.abs(sentiment("Hisse günü yatay kapattı").score) > 0.2) errs.push("duygu: nötr başlık puanlandı");
const nowS = NOW / 1000; NEWS["SYNS"] = {ok: true, score: 0, items: [{t: "Rekor kâr açıkladı", ts: nowS - 3600}, {t: "Temettü dağıtımı onaylandı", ts: nowS - 7200}, {t: "Konkordato ilan etti", ts: nowS - 86400 * 2.9}, {t: "Soruşturma başlatıldı", ts: nowS - 86400 * 5}]};
const ssn = stockSentiment("SYNS"); if (!ssn || ssn.n !== 3 || ssn.score <= 0.2 || ssn.label !== "pozitif" || ssn.kap < 2) errs.push("hisse duygusu (yeniliğe göre ağırlık/3 gün sınırı) hatalı: " + JSON.stringify(ssn));
NEWS["SYNS"].items.push({t: "Konkordato ilan etti", ts: nowS - 600}, {t: "İflas başvurusu", ts: nowS - 900}, {t: "Hakkında soruşturma", ts: nowS - 1200}); if (stockSentiment("SYNS").score >= ssn.score) errs.push("yeni olumsuz haberler skoru düşürmedi");
delete NEWS["SYNS"]; if (stockSentiment("YOKTUR") !== null) errs.push("haber yokken null dönmeli");
// --- Bilanço denetimi / hakiki PD/DD ---
const bs0 = UNI.find(x => x.ok && x.tl >= 20 && x.eps > 0 && x.bvps > 0 && x.mcap > 0 && !isFin(x) && x.roe > 0 && x.roe < 80);
const mkB = o => Object.assign({}, bs0, {name: "SYNB"}, o), shares0 = bs0.mcap / bs0.close;
const bCash = balanceAudit(mkB({debt: 1e9, cash: 5e9, ebitda: 2e9})), bDebt = balanceAudit(mkB({debt: bs0.bvps * shares0 * 4, cash: 0, ebitda: bs0.bvps * shares0 * 0.5, fcf: -1e9, cr: 0.7}));
const fl = (b, k) => (b.items.find(x => x.key === k) || {}).flag;
if (fl(bCash, "nd") !== "ok" || fl(bCash, "ndEbitda") !== "ok") errs.push("net nakit 'ok' sayılmadı");
if (fl(bDebt, "ndEq") !== "kötü" || fl(bDebt, "ndEbitda") !== "kötü" || fl(bDebt, "conv") !== "kötü" || bDebt.verdict !== "ZAYIF BİLANÇO") errs.push("aşırı borç yakalanmadı: " + bDebt.verdict);
if (balanceAudit(mkB({roe: 150})).items.find(x => x.key === "roe").flag !== "uyarı") errs.push("olağandışı ROE işaretlenmedi");
if (fl(balanceAudit(mkB({pe: bs0.close / bs0.eps * 2})), "pe") !== "uyarı") errs.push("F/K tutarsızlığı işaretlenmedi");
const bFin = balanceAudit(mkB({sector: "Finance"})); if (isFin(mkB({sector: "Finance"})) && !bFin.items.some(x => x.key === "fin")) errs.push("banka/finans için borç ölçütleri geçersiz sayılmadı");
const hk = balanceAudit(bs0), rjB = roePbValue(bs0, intrinsic(bs0)); if (rjB && hk.pb && Math.abs(hk.ratio - hk.pb / rjB.pbJ) > 1e-9) errs.push("hakiki PD/DD formülü hatalı");
if (!/Bilanço denetimi/.test(buffett(bs0).t) || !buffett(bs0).audit) errs.push("Buffett yorumuna bilanço denetimi eklenmedi");
// Buffett oyu denetimden etkilenmemeli (aynı hissede iki hesap aynı)
if (buffett(bs0).v !== buffett(Object.assign({}, bs0)).v) errs.push("Buffett oyu tutarsız");
// --- Değerleme yeniden kurgusu: bağımsız yöntemler, enflasyonlu büyüme, ROE birimi ---
{
  const infl = macro().infl;
  // 1) büyüme NOMİNALdir: nominal EPS büyümesi enflasyona eşitse reel büyüme sıfır; enflasyonun altı negatif, çok üstü pozitif (sınırlı)
  const ig = e => intrinsic(Object.assign({}, bs0, {epsg: e})).g;
  if (Math.abs(ig(infl * 100)) > 1e-9) errs.push("nominal EPS büyümesi = enflasyon iken reel büyüme sıfır olmalı: " + ig(infl * 100));
  if (!(ig(infl * 100 - 20) < 0 && ig(infl * 100 + 60) > 0 && ig(infl * 100 + 60) <= (R.gMax ?? 4) / 100 + 1e-12 && ig(-190) >= (R.gMin ?? -2) / 100 - 1e-12)) errs.push("reel büyüme işareti/sınırı hatalı");
  // 2) ROE birimi: sanayide raporlanan ROE reel okunur, finansta enflasyon düşülür
  if (Math.abs(roeRealPct(Object.assign({}, bs0, {sector: "Industrials", roe: 20})) - 20) > 1e-9) errs.push("sanayi ROE'si olduğu gibi (reel) okunmalı");
  const rf = roeRealPct(Object.assign({}, bs0, {sector: "Finance", roe: 42}));
  if (Math.abs(rf - ((1.42 / (1 + infl) - 1) * 100)) > 1e-9) errs.push("finans ROE'sinden enflasyon düşülmeli: " + rf);
  const bI = buffett(Object.assign({}, bs0, {sector: "Industrials", roe: 20})), roeChk = bI.checks[1];
  if (roeChk.s !== OK) errs.push("sanayide ROE %20 Buffett reel ROE şartını geçmeli (enflasyon ikinci kez düşülmemeli): " + roeChk.val);
  if (buffett(Object.assign({}, bs0, {sector: "Finance", roe: 20})).checks[1].s !== BAD) errs.push("finansta nominal ROE %20 enflasyonu karşılamıyor: reel ROE şartı kaçmalı");
  // 3) adil değer yalnız bağımsız yöntemlerin ortancası; sektör çarpanları (rel) medyana katılmaz
  const vA = valuation(bs0), absV = vA.methods.filter(x => !x.rel).map(x => x.v).filter(x => x > 0).sort((a, b) => a - b);
  const medA = absV.length ? (absV.length % 2 ? absV[(absV.length - 1) / 2] : (absV[absV.length / 2 - 1] + absV[absV.length / 2]) / 2) : null;
  if (vA.fair !== medA) errs.push("adil değer yalnız bağımsız yöntemlerin ortancası olmalı");
  if (!vA.methods.filter(x => x.rel).every(x => ["pe", "pb", "graham"].indexOf(x.id) >= 0) || vA.methods.some(x => x.id === "sec_eps" || x.id === "sec_roe")) errs.push("sektör kalibreli yöntemler kaldırılmış olmalı; yalnız pe/pb/graham karşılaştırma (rel)");
  // 4) kazancı ve nakit akışı olmayan hissede adil değer HESAPLANAMAZ (sektör PD/DD × defter ile değer uydurulmaz), ucuz/pahalı etiketi yok
  const vN = valuation(Object.assign({}, bs0, {eps: -1, fcf: -1, roe: -5})), cN = cheapness(Object.assign({}, bs0, {eps: -1, fcf: -1, roe: -5}));
  if (vN.fair != null || !vN.why || cN !== null) errs.push("kazancı olmayan hissede model değeri hesaplanamaz olmalı");
  if (!(vN.methods.some(x => x.id === "pb") || true)) errs.push("(bilgi) karşılaştırma yöntemi bulunamadı");
  // 4b) TEK bağımsız yöntemle değer üretilmez (BAHKM vakası: zarardaki şirketin küçük pozitif nakit akışı %14.056 "pahalı" üretiyordu)
  const bahk = Object.assign({}, bs0, {sector: "Industrials", eps: -4.97, roe: -19, epsg: -678, fcf: 7.9e6, mcap: 1.1e10, close: 208, bvps: 26.7}), vB = valuation(bahk);
  if (vB.absN !== 1 || vB.fair != null || !/yalnız 1 bağımsız/.test(vB.why || "") || cheapness(bahk) !== null) errs.push("tek bağımsız yöntemle model değeri üretilmemeli: " + JSON.stringify({a: vB.absN, f: vB.fair, w: vB.why}));
  const two = valuation(Object.assign({}, bs0, {sector: "Industrials", eps: 2, roe: 20, epsg: 30, fcf: 5e9, mcap: 2e10, close: 40, bvps: 10}));
  if (two.absN < 2 || two.fair == null || !(two.lo <= two.fair && two.fair <= two.hi)) errs.push("iki bağımsız yöntemle model değeri üretilmeli ve aralık içinde olmalı");
  // 5) bağımsız yöntem sayısı raporlanır ve sektör çarpanlarını saymaz
  if (vA.absN !== vA.methods.filter(x => !x.rel).length) errs.push("absN bağımsız yöntem sayısı olmalı");
  stat.val_indep = UNI.filter(s => s.ok && s.tl >= 10 && valuation(s).fair != null).length;
  // 6) Değerleme tablosu dereceleri: güçlü şirket yüksek, zayıf şirket düşük derece; finansta mali durum/nakit akışı hesaplanmaz; veri yoksa null
  const strong = stockGrades(Object.assign({}, bs0, {sector: "Industrials", cr: 2.2, de: 0.2, nd: -1e9, ebitda: 5e9, fcf: 4e9, mcap: 3e10, fcfpos4: 4, revg: 80, epsg: 90, eps: 5, roe: 25, nm: 22, nipos8: 8}));
  const weak = stockGrades(Object.assign({}, bs0, {sector: "Industrials", cr: 0.5, de: 3, nd: 8e9, ebitda: 1e9, fcf: -2e9, mcap: 3e10, fcfpos4: 0, revg: 5, epsg: -50, eps: -1, roe: -15, nm: -10, nipos8: 1}));
  if (!["mali", "nakit", "buyume", "karlilik"].every(k => strong[k].lv >= 4 && weak[k].lv <= 2 && strong[k].p > weak[k].p)) errs.push("dereceler güçlü/zayıf şirketi ayırmıyor: " + JSON.stringify({s: strong, w: weak}));
  const bnk = stockGrades(Object.assign({}, bs0, {sector: "Finance", cr: 0.4, de: 1.4, fcf: 2e11, mcap: 5e11, roe: 40, nm: 22, revg: 60, epsg: 70, eps: 9, nipos8: 8}));
  if (bnk.mali.p != null || bnk.nakit.p != null || !/finans/.test(bnk.mali.why) || bnk.karlilik.p == null) errs.push("finansta mali durum/nakit akışı hesaplanmamalı, kârlılık hesaplanmalı");
  const none = stockGrades(Object.assign({}, bs0, {sector: "Industrials", cr: null, de: null, nd: null, ebitda: null, fcf: null, fcfpos4: null, revg: null, epsg: null, eps: null, roe: null, nm: null, nipos8: null}));
  if (!["mali", "nakit", "buyume", "karlilik"].every(k => none[k].p == null && none[k].lab == null)) errs.push("verisi olmayan hissede derece null olmalı");
  const yl0 = yearList(UNI); if (!yl0.every(o => o.grade >= 60 && o.upside >= 15 && o.upside <= 200 && !/GYO$/.test(o.s.name)) || !yl0.every((o, i, a) => i === 0 || a[i - 1].rank >= o.rank)) errs.push("yıllık liste koşulları/sıralaması hatalı");
  if (yearList(UNI, {minGrade: 101}).length !== 0) errs.push("yıllık liste: imkansız derece eşiğinde boş olmalı");
  { /* tarama canlı karnesi: sentetik dünya (düşen piyasa): düşük oynaklıklı aday mutlak negatif ama "genel ortalamaya göre" pozitif; oynaklık eşleşmeli ölçü bunu düzeltir */
    const mkDay = (d, f) => ({d, r: Array.from({length: 100}, (_, i) => ["S" + i, 0, 0, 0, +(100 * f(i)).toFixed(4), "n", 100, i < 50 ? 2 : 6, null, "x"])});
    // t0: hepsi 100; t1: düşük oynaklıklı (atr 2, i<50) -%2, yüksek oynaklıklı (atr 6, i>=50) -%8  → genel ortalama -%5
    const M0 = [mkDay("2026-01-01", () => 1), mkDay("2026-01-02", i => i < 50 ? 0.98 : 0.92)];
    const S0 = [{d: "2026-01-01", s: {haftalik: [["S1", 100], ["S2", 100]], gunluk: [["S60", 100]]}}];
    const L = scanLive(S0, M0, ["haftalik", "gunluk"], [1]);
    const near = (a, b) => Math.abs(a - b) < 1e-6;
    if (!near(L.outA.haftalik[1][0], -2) || !near(L.out.haftalik[1][0], 3) || !near(L.outM.haftalik[1][0], 0)) errs.push("scanLive: düşük oynaklıklı aday: mutlak -2, genel fazla +3, eşleşmeli 0 olmalı: " + JSON.stringify([L.outA.haftalik[1], L.out.haftalik[1], L.outM.haftalik[1]]));
    if (!near(L.outA.gunluk[1][0], -8) || !near(L.out.gunluk[1][0], -3) || !near(L.outM.gunluk[1][0], 0)) errs.push("scanLive: yüksek oynaklıklı aday: mutlak -8, genel fazla -3, eşleşmeli 0 olmalı");
    if (scanLive([{d: "2026-01-01", s: {haftalik: [["S1", 100]]}}], M0.slice(0, 1), ["haftalik"], [1]).outA.haftalik[1].length !== 0) errs.push("scanLive: ufku dolmayan kayıt ölçülmemeli");
    if (scanLive([], [], ["haftalik"], [1]).days !== 0) errs.push("scanLive: boş girdide kırılmamalı");
  }
  if (gradeLab(0).lab !== "Zayıf" || gradeLab(19.9).lab !== "Zayıf" || gradeLab(20).lab !== "Adil" || gradeLab(80).lab !== "Mükemmel" || gradeLab(100).lab !== "Mükemmel" || gradeLab(null) !== null) errs.push("derece sınırları hatalı");
}
// --- Takas filtresi (AKD birikim/dağıtım) ---
const hist3 = [0.15, 0.2, 0.12].map((b, i) => ({d: "2026-10-1" + i, bal: b, conc: 0.1, vol: 1000, sak5: 40 + i * 2})), au3 = {d: "2026-10-12", bal: 0.12, conc: 0.1, n: 3, hist: hist3};
let as1 = akdState(au3, {pw: -2}); if (!as1 || as1.state !== "birikim" || !as1.strong || !/sessiz birikim/.test(as1.div || "") || !/artıyor/.test(as1.cust || "")) errs.push("birikim tespiti hatalı: " + JSON.stringify(as1));
as1 = akdState({hist: hist3.map(x => Object.assign({}, x, {bal: -0.2, sak5: 50 - 2}))}, {pw: 3}); if (!as1 || as1.state !== "dağıtım" || !/yükselirken boşaltma/.test(as1.div || "")) errs.push("dağıtım tespiti hatalı: " + JSON.stringify(as1));
as1 = akdState({hist: hist3.slice(0, 2)}, {pw: 0}); if (!as1 || as1.strong || as1.state !== "olası birikim") errs.push("2 günlük veri 'olası' sayılmalı");
if (akdState({hist: hist3.slice(0, 1)}, {}) !== null || akdState(null, {}) !== null) errs.push("yetersiz AKD null dönmeli");
const nz = Object.assign({}, any, {cmf: 0, rvol: 1, change: 0, name: "SYNAKD"}); AKD_USER = {SYNAKD: au3}; AKD_VOTE = false; const v0 = akilliP(nz).v; AKD_VOTE = true; const v1 = akilliP(nz).v;
if (!(v0 === 0 && v1 === 1)) errs.push("takas filtresi oya katılma anahtarı hatalı: " + v0 + "→" + v1);
AKD_USER = {SYNAKD: {hist: hist3.map(x => Object.assign({}, x, {bal: -0.2}))}}; if (akilliP(nz).v !== -1) errs.push("dağıtım oyu (-1) üretmedi"); AKD_VOTE = false; AKD_USER = null;
// --- Monte Carlo (10.000 senaryo) ---
const mcS = UNI.find(x => x.ok && x.tl >= 20 && sigmaOf(x)); mcCache = {}; const m1 = monteCarlo(mcS);
if (m1.n !== 10000 || m1.finals.length !== 10000 || !isFinite(m1.sharpe0) || !(m1.cvar5 <= m1.p05 + 1e-9) || !(m1.p05 <= m1.p50 && m1.p50 <= m1.p95) || !(m1.sd > 0)) errs.push("Monte Carlo istatistikleri hatalı");
mcCache = {}; if (monteCarlo(mcS).probStop !== m1.probStop) errs.push("Monte Carlo deterministik değil");
const mm1 = mcMatrix(mcS); if (!mm1 || mm1.cells.length !== 4 || mm1.cells[0].length !== 3) errs.push("risk/ödül matrisi boyutu hatalı");
else {
  for (const row of mm1.cells) for (const c of row) { if (c.pT + c.pS > 1 + 1e-9 || c.pN < -1e-9 || Math.abs(c.ev - (c.pT * c.T - c.pS * c.S)) > 1e-9) errs.push("matris hücresi tutarsız"); }
  for (let b = 0; b < 3; b++) for (let a = 1; a < 4; a++) if (mm1.cells[a][b].pT > mm1.cells[a - 1][b].pT + 1e-9) errs.push("hedef yükseldikçe isabet olasılığı artmamalı");
  for (let a = 0; a < 4; a++) for (let b = 1; b < 3; b++) if (mm1.cells[a][b].pS > mm1.cells[a][b - 1].pS + 1e-9) errs.push("stop genişledikçe stop olasılığı artmamalı");
}
const sh1 = mcSharpe(mcS, 1), sh2 = mcSharpe(mcS, 3); if (!(sh2.sharpe > sh1.sharpe) || !(sh2.ir > sh1.ir)) errs.push("Sharpe beklentiyle artmıyor"); if (mcSharpe(mcS, null) !== null) errs.push("beklenti yokken Sharpe null olmalı");
const simAny = UNI.filter(x => x.ok && x.tl >= 20).map(x => simons(x)).find(x => x.mcs); if (simAny && !/Sharpe/.test(simAny.plan)) errs.push("Simons planında Monte Carlo Sharpe yok");
if (!/CVaR/.test(committee(mcS).l.seytan.plan)) errs.push("Şeytanın Avukatı planında CVaR yok");
stat.mcN = m1.n;
// --- Rejime duyarlı dinamik ağırlık ---
const regMap = {}, rp = []; for (let i = 0; i < 40; i++) { const dB = "2026-03-" + String(1 + i % 28).padStart(2, "0") + "b" + i, dR = "2026-04-" + String(1 + i % 28).padStart(2, "0") + "r" + i; regMap[dB] = {trend: "bull"}; regMap[dR] = {trend: "bear"};
  rp.push({d: dB, src: "komite", n: "B" + i, e: 10, sc: 1, v: [0, 1, 0, 0, 0], r: {10: i < 30 ? 5 : -5}, b: {10: 0}}); rp.push({d: dR, src: "komite", n: "R" + i, e: 10, sc: 1, v: [0, 1, 0, 0, 0], r: {10: i < 10 ? 5 : -5}, b: {10: 0}}); }
buildMemory(rp, regMap); const regSave = REGIME;
REGIME = {trend: "bull", label: "Boğa", a50: 60}; const wBull = memWeights().simons; REGIME = {trend: "bear", label: "Ayı", a50: 30}; const wBear = memWeights().simons; REGIME = {trend: "mixed", label: "Geçiş", a50: 50}; const wMix = memWeights().simons; REGIME = regSave;
if (!(wBull.src === "rejim" && wBull.w > 1.3 && wBear.src === "rejim" && wBear.w < 0.7 && wMix.src === "genel" && Math.abs(wMix.w - 1) < 1e-9)) errs.push("rejime duyarlı ağırlık hatalı: " + JSON.stringify([wBull, wBear, wMix]));
const br = arenaByRegime(rp, 10, regMap); if (!(br.bull.top && br.bull.top.id === "simons" && br.bear.top === null && br.mixed.top === null)) errs.push("rejime göre en iyi ajan hatalı: " + JSON.stringify([br.bull.top, br.bear.top]));
buildMemory([], {}); if (memWeights().simons.src !== "eşit") errs.push("örneksizken eşit ağırlık beklenir");
// --- Arşivde yeni bölümler ---
const dayN = archiveDay("2026-10-13", __data.ts), mdN = archiveMd(dayN, {});
for (const k of ["Bilanço denetimi", "Risk/ödül matrisi", "Dinamik ağırlıklar", "CVaR", "senaryo)"]) if (mdN.indexOf(k) < 0) errs.push("arşivde eksik: " + k);
// --- KAP / aracı kurum akışı ---
const nS = NOW / 1000; NEWS["SYNK"] = {ok: true, score: 0, items: [
  {t: "Temettü Ödemesi", ts: nS - 3600, p: "kap", src: "KAP", rel: 1}, {t: "Özel Durum Açıklaması (Genel)", ts: nS - 86400, p: "kap", src: "KAP", rel: 1},
  {t: "Sektör raporu - Otomotiv (Deniz Yatırım)", ts: nS - 7200, p: "matriks", src: "Matriks", rel: 2}, {t: "Piyasalarda bugün (İş Yatırım)", ts: nS - 3000, p: "matriks", src: "Matriks", rel: 12},
  {t: "Otomotiv Sektörü (OYAK Yatırım)", ts: nS - 86400 * 3, p: "matriks", src: "Matriks", rel: 1}, {t: "Eski rapor (Gedik Yatırım)", ts: nS - 86400 * 20, p: "matriks", src: "Matriks", rel: 1}, {t: "Petrol fiyatları düştü", ts: nS - 100, p: "reuters", src: "Reuters", rel: 1}]};
const nb = newsBreakdown("SYNK");
if (!nb || nb.kap.length !== 2 || nb.brokers.length !== 3 || nb.kurumlar.length !== 3 || nb.specific.length !== 2 || nb.other.length !== 1) errs.push("KAP/kurum ayrıştırma hatalı: " + JSON.stringify(nb && [nb.kap.length, nb.brokers.length, nb.kurumlar, nb.specific.length, nb.other.length]));
if (nb && nb.brokers.some(b => b.kurum.indexOf("Gedik") >= 0)) errs.push("10 günden eski kurum yazısı sayıldı");
if (nb && !nb.brokers.find(b => b.kurum === "İş Yatırım").specific === false) errs.push("çok sembollü rapor 'doğrudan' sayıldı");
if (stockSentiment("SYNK").kap < 2) errs.push("duygu katmanı KAP sağlayıcısını saymadı");
delete NEWS["SYNK"]; if (newsBreakdown("YOKTUR") !== null) errs.push("haber yokken null dönmeli");
// --- Kaliteli ama düşüşte ---
const qdAll = qualityDipList(UNI), qdLoose = qualityDipList(UNI, {minQual: 0});
stat.qd = qdAll.length + "/" + qdLoose.length;
if (qdLoose.length < qdAll.length) errs.push("kalite eşiği düşürülünce liste küçüldü");
for (const x of qdAll) { const s = x.s;
  if (!(s.smaDist < 0) || !(x.qual >= 55) || x.audit === "ZAYIF BİLANÇO" || !(s.eps > 0) || !(avgTl(s) >= 20) || s.p1m <= -60 || s.dist52 <= -70 || !((s.p1m <= -8) || (s.dist52 <= -25))) errs.push("kaliteli-düşüşte koşulu ihlal: " + s.name); }
for (let i = 1; i < qdAll.length; i++) if (qdAll[i].rank > qdAll[i - 1].rank + 1e-9) errs.push("kaliteli-düşüşte sıralaması bozuk");
const qSrc = UNI.find(x => x.ok && avgTl(x) >= 20 && x.eps > 0 && buffett(x).checks[0].s === OK && buffett(x).quality >= 55 && buffett(x).audit.verdict !== "ZAYIF BİLANÇO" && x.p1m > -60 && x.dist52 > -70);
if (qSrc) {
  const sv = {p: qSrc.p1m, sm: qSrc.smaDist, d: qSrc.dist52, c: qSrc.close, sma: qSrc.sma50};
  qSrc.sma50 = qSrc.close * 1.1; qSrc.smaDist = -9.1; qSrc.p1m = -15; if (!qualityDip(qSrc)) errs.push("kaliteli düşüştekini yakalamadı");
  qSrc.p1m = -2; qSrc.dist52 = -5; if (qualityDip(qSrc)) errs.push("düşüşte olmayanı listeledi");
  qSrc.p1m = -75; qSrc.dist52 = -80; if (qualityDip(qSrc)) errs.push("bedelsiz/bölünme kaynaklı sahte düşüşü elemedi");
  qSrc.p1m = -15; qSrc.dist52 = -30; qSrc.smaDist = 3; if (qualityDip(qSrc)) errs.push("SMA50 üstündekini listeledi");
  qSrc.p1m = sv.p; qSrc.smaDist = sv.sm; qSrc.dist52 = sv.d; qSrc.sma50 = sv.sma;
}
// --- Yorumcu notları karnesi ---
const OH = {dates: [], stocks: {AAA: {c: []}, BBB: {c: []}}, index: []}; for (let i = 0; i < 60; i++) { OH.dates.push("2026-01-" + String(1 + i).padStart(2, "0")); OH.index.push(100 + i * 0.1); OH.stocks.AAA.c.push(100 + i * 1.0); OH.stocks.BBB.c.push(100 - i * 0.5); }
OH.dates = Array.from({length: 60}, (_, i) => new Date(Date.UTC(2026, 0, 1 + i)).toISOString().slice(0, 10));
const ce = (n, dir, date) => ({id: n + dir + date, who: "Ali", n, dir, date, src: "X"});
const e1 = commentEval(ce("AAA", "al", "2026-01-05"), OH, 5), e2 = commentEval(ce("AAA", "sat", "2026-01-05"), OH, 5), e3 = commentEval(ce("BBB", "sat", "2026-01-05"), OH, 5);
if (!(e1.hit === true && e1.signed > 0 && e2.hit === false && e2.signed < 0 && e3.hit === true)) errs.push("yorum değerlendirme yönü hatalı: " + JSON.stringify([e1, e2, e3]));
if (commentEval(ce("AAA", "al", "2026-02-25"), OH, 20).pending !== true) errs.push("ufku dolmamış yorum bekleyen olmalı");
if (commentEval(ce("AAA", "izle", "2026-01-05"), OH, 5) !== null || commentEval(ce("ZZZ", "al", "2026-01-05"), OH, 5) !== null) errs.push("izle/yok hisse null dönmeli");
if (commentEval(ce("AAA", "al", "2025-12-01"), OH, 5) !== null) errs.push("veri öncesi tarih null dönmeli");
const ents = []; for (let i = 0; i < 40; i++) ents.push({id: "a" + i, who: "Doğru", n: "AAA", dir: "al", date: "2026-01-" + String(2 + (i % 20)).padStart(2, "0"), src: "X"}); for (let i = 0; i < 40; i++) ents.push({id: "b" + i, who: "Yanlış", n: "AAA", dir: "sat", date: "2026-01-" + String(2 + (i % 20)).padStart(2, "0"), src: "TradingView fikri"}); ents.push({id: "c1", who: "Az", n: "AAA", dir: "al", date: "2026-01-03", src: "X"});
const cs = commentStats(ents, OH, 5), rw = w => cs.rows.find(x => x.who === w);
if (!(rw("Doğru").rate === 1 && rw("Doğru").status === "anlamlı üstünlük" && rw("Yanlış").rate === 0 && rw("Yanlış").status === "anlamlı olarak kötü" && rw("Az").status === "yetersiz örnek" && cs.rows[0].who === "Doğru")) errs.push("yorumcu karnesi hatalı: " + JSON.stringify(cs.rows.map(r => [r.who, r.n, r.rate, r.status])));
const cc = commentConsensus(ents, "AAA"); if (!(cc.n === 81 && cc.al === 41 && cc.sat === 40) || commentConsensus(ents, "YOK") !== null) errs.push("yorumcu mutabakatı hatalı");
// --- Kara kuğu stres testi ---
if (STRESS) {
  const stk = Object.keys(STRESS.stocks).find(k => UNI.some(u => u.name === k && u.ok)), stS = UNI.find(u => u.name === stk), sx = stressOf(stS), bb = STRESS.stocks[stk], mm = STRESS.meta;
  const expBist = bb.bmd * -5, expKur = bb.bm2 * Math.min(0, mm.km * 10) + bb.bf * 10, expFaiz = bb.bm2 * Math.min(0, mm.ky * 3) + bb.by * 3, expSwan = bb.bmd * -10 + bb.bf * 8 + bb.by * 4;
  if (!sx || Math.abs(sx.loss.bist5 - expBist) > 1e-9 || Math.abs(sx.loss.kur10 - expKur) > 1e-9 || Math.abs(sx.loss.faiz3 - expFaiz) > 1e-9 || Math.abs(sx.loss.swan - expSwan) > 1e-9) errs.push("stres kayıp formülü hatalı");
  const synS = Object.assign({}, any, {name: "SYNSTRESS", debt: null, ebitda: null}), setB = o => { STRESS.stocks.SYNSTRESS = Object.assign({bm: 1, bm2: 1, bmd: 1, bf: 0, by: 0, r2: 0.5, n: 800}, o); };
  setB({}); if (!stressOf(synS).ok) errs.push("zararsız hisse stres testini geçemedi");
  setB({bmd: 2.5}); let sf = stressOf(synS); if (sf.ok || !sf.fail.includes("bist5") || !sf.fail.includes("swan")) errs.push("yüksek düşüş betası yakalanmadı");
  setB({bf: -2}); sf = stressOf(synS); if (sf.ok || !sf.fail.includes("kur10")) errs.push("kur duyarlılığı yakalanmadı: " + JSON.stringify(sf.loss));
  setB({by: -4}); sf = stressOf(synS); if (sf.ok || !sf.fail.includes("faiz3")) errs.push("faiz duyarlılığı yakalanmadı");
  setB({bmd: 2.5}); mcCache = {}; R.stressVeto = 1; let dv1 = devil(synS, null); if (!dv1.veto || !dv1.severe.some(x => /kara kuğu/.test(x)) || !/GEÇEMEDİ/.test(dv1.plan)) errs.push("Şeytanın Avukatı stres testini geçemeyen hisseyi reddetmedi");
  R.stressVeto = 0; mcCache = {}; const dv0 = devil(synS, null); if (dv0.severe.some(x => /kara kuğu/.test(x))) errs.push("stressVeto=0 iken red verdi"); R.stressVeto = 1;
  if (stressOf(Object.assign({}, any, {name: "YOKTUR", debt: null, ebitda: null})) !== null) errs.push("verisi olmayan hisse için null beklenir");
  delete STRESS.stocks.SYNSTRESS; mcCache = {};
  const failN = UNI.filter(u => u.ok && stressOf(u) && !stressOf(u).ok).length, haveN = UNI.filter(u => u.ok && stressOf(u)).length; stat.stress = failN + "/" + haveN;
  if (haveN > 20 && failN > haveN * 0.3) errs.push("stres testi çok fazla hisseyi reddediyor: " + failN + "/" + haveN);
  if (!(mm.calibration && Math.abs(mm.calibration.pred - mm.calibration.real) < 1.5)) errs.push("stres modeli çöküş günlerinde kalibre değil: " + JSON.stringify(mm.calibration));
}
// --- Kelly ve izleyen stop ---
const fp0 = mcFirstPassage(mcS, 12, 6, 0), fp1 = mcFirstPassage(mcS, 12, 6, Math.max(0.01, 1.5 * sigmaOf(mcS).v)); // sürüklenme hissenin oynaklığına göre ölçeklenir: sabit %1, çok oynak hissede güçlü sayılmaz (test veriye bağımlı olmasın)
if (!fp0 || Math.abs(fp0.pT / (fp0.pT + fp0.pS) - 1 / 3) > 0.07) errs.push("kenarsız ilk-geçiş olasılığı 1/3'e yakın değil: " + fp0.pT / (fp0.pT + fp0.pS));
if (!(fp1.pT / (fp1.pT + fp1.pS) > 0.6)) errs.push("pozitif sürüklenmede hedef olasılığı artmadı"); if (Math.abs(fp1.pT + fp1.pS + fp1.pN - 1) > 1e-9) errs.push("ilk-geçiş olasılıkları 1 etmiyor");
const tsA = {entry: 100, stop0: 94, peak: 105, atr: 2, k: 2.5, S: 6}, tsB = Object.assign({}, tsA, {peak: 106}), tsC = Object.assign({}, tsA, {peak: 120}), tsD = Object.assign({}, tsA, {peak: 130});
if (trailingStop(tsA) !== 94 || trailingStop(tsB) !== 101 || trailingStop(tsC) !== 115 || !(trailingStop(tsD) > trailingStop(tsC))) errs.push("izleyen stop hesabı hatalı: " + [trailingStop(tsA), trailingStop(tsB), trailingStop(tsC)]);
if (trailingStop(Object.assign({}, tsA, {peak: 107, atr: 10})) !== 100) errs.push("izleyen stop girişin altına düşmemeli (başa baş koruması)");
let nEdge = 0, nNo = 0; for (const x of UNI.filter(y => y.ok && y.tl >= 20 && y.atr).slice(0, 150)) { const kp = kellyPlan(x, 100000); if (!kp) continue;
  if (!(kp.S >= 3 && kp.S <= 15) || Math.abs(kp.T - 2 * kp.S) > 1e-9 || kp.f < 0 || kp.f > 0.2 + 1e-9 || kp.f > kp.fRisk + 1e-9 || kp.f > Math.max(0, kp.half) + 1e-9) errs.push("Kelly sınırları ihlal: " + x.name);
  if (kp.kelly <= 0 && (kp.f !== 0 || kp.edge)) errs.push("kenar yokken pozisyon önerildi: " + x.name); if (kp.edge) { nEdge++; if (!(kp.amount > 0) || kp.ladder.some((l, i) => l.stop < kp.stop0 - 1e-9 || (i && l.stop < kp.ladder[i - 1].stop - 1e-9)) || kp.ladder[0].stop < x.close - bistTick(x.close) - 1e-9) errs.push("izleyen stop merdiveni hatalı: " + x.name); } else nNo++;
  if (Math.abs(kp.pT + kp.pS + kp.pN - 1) > 1e-9) errs.push("Kelly olasılıkları tutarsız"); }
stat.kelly = nEdge + "/" + (nEdge + nNo); if (nEdge + nNo < 20) errs.push("Kelly planı çok az hissede üretildi");
// --- +500 baz puan faiz yükü, döviz açık pozisyonu, Makro Risk Uzmanı onayı ---
if (STRESS) {
  const synD = Object.assign({}, any, {name: "SYNDEBT", sector: "Industrial Services", debt: 1e10, cash: 0, ebitda: 1e9, close: 10, mcap: 1e9, bvps: 5}), setD = o => { STRESS.stocks.SYNDEBT = Object.assign({bm: 1, bm2: 1, bmd: 1, bf: 0, by: 0, r2: 0.5, n: 800}, o); };
  setD({}); let sd = stressOf(synD); if (!sd.debt || Math.abs(sd.debt.burden - 0.5) > 1e-9 || !sd.fail.includes("borc500") || sd.ok) errs.push("+500 bp faiz yükü hatalı: " + JSON.stringify(sd.debt));
  const lowDebt = Object.assign({}, synD, {debt: 4e9}); sd = stressOf(lowDebt); if (!sd.debt || sd.debt.fail || Math.abs(sd.debt.burden - 0.2) > 1e-9) errs.push("düşük borç yükü geçmeli: " + JSON.stringify(sd.debt));
  if (stressOf(Object.assign({}, synD, {debt: null, name: "YOKX"})) !== null) errs.push("borç ve regresyon yoksa null beklenir");
  const noEb = Object.assign({}, synD, {ebitda: -5, name: "SYNDEBT2"}); if (stressOf(noEb) && stressOf(noEb).debt) errs.push("FAVÖK ≤ 0 iken faiz yükü hesaplanmamalı");
  const finS = Object.assign({}, synD, {sector: "Finance", name: "SYNFIN"}); if (isFin(finS)) { const sf = stressOf(finS); if (sf && sf.debt) errs.push("banka/finans için borç testi uygulanmamalı"); }
  setD({bf: -0.4}); sd = stressOf(Object.assign({}, lowDebt, {debt: 6e8, ebitda: 1e9, cash: 0})); if (!sd.fxOpen || !sd.fxOpen.fail || !sd.fail.includes("kurborc")) errs.push("döviz açık pozisyonu vekili yakalanmadı: " + JSON.stringify(sd.fxOpen));
  setD({bf: -0.4}); sd = stressOf(Object.assign({}, lowDebt, {debt: 1e8, ebitda: 1e9, cash: 5e7})); if (sd.fxOpen && sd.fxOpen.fail) errs.push("düşük borçlu şirket döviz riski sayılmamalı");
  setD({bf: 0.5}); sd = stressOf(Object.assign({}, lowDebt, {debt: 6e8, ebitda: 1e9, cash: 0})); if (sd.fxOpen && sd.fxOpen.fail) errs.push("ihracatçı (pozitif kur duyarlılığı) döviz açığı sayılmamalı");
  setD({}); R.stressVeto = 1; mcCache = {}; const mk = macroP(synD); if (!(mk.veto === true && mk.v === -1 && /ONAY VERMİYORUM/.test(mk.t) && mk.checks.some(c => c.s === BAD && /stres/i.test(c.t)))) errs.push("Makro Risk Uzmanı stres testini geçemeyene onay vermedi");
  const cm = committee(synD); if (!(cm.k2.makro.v === -1 && cm.veto2 === true && cm.l.seytan.veto)) errs.push("komitede stres: Şeytanın Avukatı vetosu ve makro itirazı birlikte beklenir");
  R.stressVeto = 0; mcCache = {}; if (macroP(synD).veto === true) errs.push("stressVeto=0 iken makro onayı kapatılmamalı"); R.stressVeto = 1; mcCache = {};
  const hcS = highConfidence(synD, committee(synD)); if (hcS.ok) errs.push("stres testini geçemeyen hisse yüksek güvenilirlikli sayıldı");
  delete STRESS.stocks.SYNDEBT; mcCache = {};
}
// --- Kelly: kullanıcı olasılığı, kar al, kademe yuvarlama ---
const kx = UNI.find(y => y.ok && y.tl >= 20 && y.atr && kellyPlan(y, 100000)), kU = kellyPlan(kx, 100000, 0.85), kL = kellyPlan(kx, 100000, 0.3), kM = kellyPlan(kx, 100000);
if (!(Math.abs(kU.kelly - (0.85 - 0.15 / 2)) < 1e-9 && kU.pUser === 0.85 && kU.f <= 0.2 + 1e-9 && kU.f <= kU.fRisk + 1e-9 && kU.warn && /çok üstünde/.test(kU.warn))) errs.push("kullanıcı olasılıklı Kelly hatalı: " + JSON.stringify([kU.kelly, kU.f, kU.warn]));
if (!(kL.kelly < 0 && kL.f === 0 && !kL.edge && /pozisyon önerilmez/.test(kL.text))) errs.push("düşük olasılıkta pozisyon önerilmemeli");
if (kM.pUser !== null || kM.warn) errs.push("model olasılığında uyarı/override olmamalı");
if (!(kM.tbl.length === 5 && kM.tbl.every((r, i) => i === 0 || r.kelly > kM.tbl[i - 1].kelly - 1e-12) && kM.tbl[0].kelly < 0 && kM.tbl[4].f > 0)) errs.push("olasılık-Kelly tablosu hatalı");
const onTick = v => Math.abs(v / bistTick(v) - Math.round(v / bistTick(v))) < 1e-6; if (![kM.stop0, kM.target, ...kM.tp.map(x => x.px), ...kM.ladder.map(x => x.peak)].every(onTick)) errs.push("fiyatlar kademeye yuvarlanmamış: " + [kM.stop0, kM.target, kM.tp.map(x => x.px)]);
if (!(kM.tp.length === 2 && kM.tp[0].px < kM.tp[1].px && kM.tp[0].px > kx.close && Math.abs(kM.tp[0].frac - 1 / 3) < 1e-9 && kM.stop0 < kx.close && kM.target >= kM.tp[1].px - bistTick(kM.target))) errs.push("kar al merdiveni hatalı");
if (!(tickRound(33.337, "down") === 33.32 && tickRound(33.337, "up") === 33.34 && tickRound(100.04, "down") === 100 && tickRound(100.04, "up") === 100.1 && tickRound(7.234, "round") === 7.23)) errs.push("kademe yuvarlama hatalı: " + [tickRound(33.337, "down"), tickRound(33.337, "up"), tickRound(100.04, "down"), tickRound(100.04, "up")]);
// --- Akıllı Para + derinlik (sahte kırılımı engelleme) ---
const synDP = Object.assign({}, any, {name: "SYNDP", cmf: 0.3, rvol: 1.2, change: 1, close: 110, sma50: 100, sma200: 90, sma20: 105}); const dBlk = {block: ["fiyatın %2 üstünde satış duvarı"], text: "Tahta: şüpheli (deneme).", spoof: false, suspect: true, walls: [], flags: [], verdict: "ŞÜPHELİ DERİNLİK"}; DEPTH_USER = null; DEPTH_GATE = false; const ap0d = akilliP(synDP);
if (ap0d.v === 1) { DEPTH_USER = {SYNDP: dBlk}; DEPTH_GATE = false; const apI = akilliP(synDP); if (apI.v !== 1 || !apI.checks.some(c => /Tahta derinliği/.test(c.t) && c.s === BAD)) errs.push("kapı kapalıyken derinlik yalnızca bilgi olmalı");
  DEPTH_GATE = true; const apG = akilliP(synDP); if (apG.v !== 0) errs.push("derinlik kapısı Akıllı Para para-girişi oyunu kapatmadı"); }
else stat.akilliDepthSkipped = 1; DEPTH_USER = null; DEPTH_GATE = false;
// --- Kokpit karar mührü ---
const SEALS = ["KİLİTLİ", "OYNAK", "GÜÇLÜ AL", "AL", "UZAK DUR", "NÖTR"], sealCnt = {};
for (const x of UNI.filter(y => y.ok && y.tl >= 10).slice(0, 260)) { const rr = committee(x), sl = kokpitSeal(x, rr); sealCnt[sl.label] = (sealCnt[sl.label] || 0) + 1;
  if (!SEALS.includes(sl.label) || !sl.why.length || !sl.cls) errs.push("mühür bozuk: " + x.name);
  if (sl.f.locked && sl.label !== "KİLİTLİ") errs.push("kilitli rapor KİLİTLİ mühür almadı: " + x.name);
  if (!sl.f.locked && rr.veto && sl.label !== "OYNAK") errs.push("vetolu hisse OYNAK değil: " + x.name);
  if (!sl.f.locked && !rr.veto && rr.veto2 && sl.label !== "OYNAK") errs.push("uzman itirazlı hisse OYNAK değil: " + x.name);
  if (sl.label === "GÜÇLÜ AL" && !(rr.score >= 3 && !rr.veto && !rr.veto2 && sl.hc.ok)) errs.push("GÜÇLÜ AL koşulları ihlal: " + x.name);
  if (sl.label === "AL" && !(rr.score >= 2 && sl.d.al >= 40)) errs.push("AL koşulları ihlal: " + x.name);
  if (sl.label === "UZAK DUR" && !(rr.score <= -2 || sl.d.sat >= 50)) errs.push("UZAK DUR koşulları ihlal: " + x.name);
  if (sl.d.al + sl.d.tut + sl.d.sat !== 100) errs.push("ağırlıklı karar 100 etmiyor"); }
stat.seals = JSON.stringify(sealCnt); if (Object.keys(sealCnt).length < 3) errs.push("mühür çeşitliliği yok: " + stat.seals);
const lkS = current[0], lkR = lkS.rsi; lkS.rsi = lkR > 50 ? 5 : 95; fcReset(); const lkSeal = kokpitSeal(lkS, committee(lkS)); if (factCheck(lkS, committee(lkS)).stale === false && lkSeal.label !== "KİLİTLİ") errs.push("uydurma RSI KİLİTLİ mührü vermedi"); lkS.rsi = lkR; fcReset();
// --- Mühür karnesi: sentetik, tekrarlanabilir günlük (tohumlu) ---
{
  const rng = sealRng(12345), gauss = () => { let u = 0; for (let i = 0; i < 6; i++) u += rng(); return (u - 3) * 1.41; };
  const mkDays = (nd, drift) => { // drift: AL mührü (si=3) hisselerine günlük ek getiri %; NÖTR (si=5) 0
    const names = Array.from({length: 120}, (_, i) => "S" + i), px = Object.fromEntries(names.map(n => [n, 100])), days = []; let d = new Date("2026-01-05T12:00:00Z");
    for (let k = 0; k < nd; k++) { while ([0, 6].includes(d.getUTCDay())) d.setUTCDate(d.getUTCDate() + 1);
      const mkt = gauss() * 0.6; days.push({d: d.toISOString().slice(0, 10), v: SEAL_VER, r: names.map((n, i) => { const si = i < 30 ? 3 : i < 60 ? 4 : 5; if (k > 0) px[n] *= 1 + (mkt + gauss() * 1.2 + (si === 3 ? drift : 0)) / 100; return [n, Math.round(px[n] * 100) / 100, si, si === 3 ? 3 : si === 4 ? -3 : 0, si === 3 ? 60 : si === 4 ? 10 : 35, 2, 50, si === 3 ? "uyumlu" : si === 4 ? "zayif" : "notr"]; })}); d.setUTCDate(d.getUTCDate() + 1); }
    return days; };
  const cardPos = sealCard(mkDays(70, 0.5)), cardNull = sealCard(mkDays(70, 0)), cardNeg = sealCard(mkDays(70, -0.5)), cardShort = sealCard(mkDays(8, 0.5));
  const al5 = c => c.h[5].rows["AL"];
  if (!(al5(cardPos).verdict === "pozitif kanıt" && al5(cardPos).mean > 0.3)) errs.push("mühür karnesi: gerçek avantaj 'pozitif kanıt' vermedi: " + JSON.stringify(al5(cardPos)));
  if (!(al5(cardNeg).verdict === "ters kanıt" && al5(cardNeg).mean < -0.3)) errs.push("mühür karnesi: gerçek zarar 'ters kanıt' vermedi: " + JSON.stringify(al5(cardNeg)));
  if (!(al5(cardNull).verdict === "kanıt yok" || al5(cardNull).verdict === "yetersiz veri")) errs.push("mühür karnesi: avantajsız mühür şans eseri anlamlı çıktı: " + JSON.stringify(al5(cardNull)));
  if (!(cardShort.h[10] && !cardShort.h[10].rows["AL"]) || !(cardShort.h[5].rows["AL"] ? cardShort.h[5].rows["AL"].verdict === "yetersiz veri" : true)) errs.push("mühür karnesi: kısa kayıtta hüküm verildi");
  const cp = cardPos.h[5].rows; if (!(cp["AL+GÜÇLÜ AL"] && cp["AL+GÜÇLÜ AL"].n === cp["AL"].n)) errs.push("mühür karnesi: AL+GÜÇLÜ AL birleşik kova hatalı");
  if (!(cp["AL"].nEff === Math.floor(cp["AL"].n / 5))) errs.push("mühür karnesi: bağımsız örnek n/h değil");
  // UZAK DUR (si=4) hisselerinde ek getiri yok: yön beklentisi negatif ama kanıt çıkmamalı (ters kanıt şans eseri verilmemeli)
  if (cardNull.h[5].rows["UZAK DUR"] && cardNull.h[5].rows["UZAK DUR"].verdict === "pozitif kanıt") errs.push("mühür karnesi: UZAK DUR şans eseri 'pozitif kanıt' aldı");
  // haftalık skor kurulumu aynı yöntemle ölçülür (mühürden bağımsız)
  { const hp = cardPos.h[5].rows, hn = cardNull.h[5].rows; if (!(hp["H:lider"] && hp["H:uyumlu"] && hp["H:uyumlu"].n === hp["AL"].n && hp["H:lider"].verdict === "pozitif kanıt")) errs.push("mühür karnesi: haftalık lider grubu ölçülmedi/pozitif değil: " + JSON.stringify(hp["H:lider"]));
    if (!(hp["H:zayif"] && hn["H:lider"] && (hn["H:lider"].verdict === "kanıt yok" || hn["H:lider"].verdict === "yetersiz veri"))) errs.push("mühür karnesi: avantajsız dünyada haftalık lider anlamlı çıktı: " + JSON.stringify(hn["H:lider"])); }
  // sıralama gücü (IC): skor ile ileri getiri ilişkisi yalnızca gerçek avantaj varken pozitif kanıt vermeli
  const icP = cardPos.h[5].ic, icN = cardNull.h[5].ic, icG = cardNeg.h[5].ic;
  if (!(icP && icP.sc && icP.sc.mean > 0.1 && icP.sc.verdict === "pozitif kanıt")) errs.push("mühür karnesi: skor↔getiri IC avantajda pozitif değil: " + JSON.stringify(icP && icP.sc));
  if (!(icG.sc.mean < -0.05 && icG.sc.verdict === "ters kanıt")) errs.push("mühür karnesi: ters avantajda IC 'ters kanıt' vermedi: " + JSON.stringify(icG.sc));
  if (!(icN.sc.verdict === "kanıt yok" || icN.sc.verdict === "yetersiz veri") || Math.abs(icN.sc.mean) > 0.08) errs.push("mühür karnesi: avantajsız dünyada IC anlamlı çıktı: " + JSON.stringify(icN.sc));
  if (!(cardShort.h[5].ic.sc.verdict === "yetersiz veri")) errs.push("mühür karnesi: kısa kayıtta IC hüküm verdi");
  // tatil: kayıtlı günlerde boşluk (tatil) varsa ufuk işlem günü sırasıyla sayılır; 3 haftalık kayıp (makul olmayan boşluk) çiftleri atlanır
  { const base = mkDays(40, 0.5), hol = base.filter((x, i) => i !== 20), gapD = base.filter((x, i) => i < 15 || i > 36);
    const ch = sealCard(hol).h[5], cb = sealCard(base).h[5]; if (!(ch.outDays >= cb.outDays - 5 && ch.outDays > 25)) errs.push("mühür karnesi: tek tatil günü kaydı ufku bozdu: " + ch.outDays + " vs " + cb.outDays);
    const cg = sealCard(gapD).h[5]; if (!(cg.outDays <= 12)) errs.push("mühür karnesi: uzun boşluk üzerinden ufuk hesaplandı: " + cg.outDays); }
  const cardV2 = sealCard(mkDays(30, 0.5).map(x => ({...x, v: 99}))); if (cardV2.ndays !== 0) errs.push("mühür karnesi: farklı sürüm kayıtları karıştı");
  // kalibrasyon: AL hisselerinde model %50 diyor; sabit +%1,2/gün çıkan bir dünyada hedef (2R) hep stop'tan önce gelir: gerçek ≫ model
  const calDays = []; { let d = new Date("2026-01-05T12:00:00Z"); for (let k = 0; k < 70; k++) { while ([0, 6].includes(d.getUTCDay())) d.setUTCDate(d.getUTCDate() + 1);
    calDays.push({d: d.toISOString().slice(0, 10), v: SEAL_VER, r: Array.from({length: 120}, (_, i) => ["U" + i, Math.round(100 * Math.pow(1.012, k) * 100) / 100, 5, 0, 40, 2, 50])}); d.setUTCDate(d.getUTCDate() + 1); } }
  const cc = sealCard(calDays).calib; if (!(cc && cc.ok && cc.pReal > 0.95 && Math.abs(cc.bias - (cc.pReal - 0.5)) < 1e-9 && cc.n > 1000)) errs.push("mühür karnesi: kalibrasyon hatalı: " + JSON.stringify(cc && {n: cc.n, ok: cc.ok, pReal: cc.pReal, bias: cc.bias}));
  // kalibrasyon Kelly'ye yansır (yalnızca ok ise); kullanıcı girdisi her zaman önceliklidir
  const ks = UNI.find(x => x.ok && x.atrPct > 0 && x.atr > 0 && x.close > 0), keep = SEALCARD; SEALCARD = null; const k0 = kellyPlan(ks, 100000), kUser = kellyPlan(ks, 100000, 0.6);
  SEALCARD = {calib: {ok: true, bias: -0.1, nEff: 40, n: 800, pPred: 0.5, pReal: 0.4}}; const k1 = kellyPlan(ks, 100000), k1u = kellyPlan(ks, 100000, 0.6);
  SEALCARD = {calib: {ok: false, bias: -0.1, nEff: 5, n: 100}}; const k2c = kellyPlan(ks, 100000); SEALCARD = keep;
  if (k0 && !(k0.pCal == null && k0.pWin === k0.pModel)) errs.push("kelly: kalibrasyon yokken ham model kullanılmadı");
  if (k0 && !(Math.abs(k1.pWin - Math.max(0.01, k0.pModel - 0.1)) < 1e-9 && k1.pCal === k1.pWin)) errs.push("kelly: canlı kalibrasyon uygulanmadı: " + k1.pWin + " vs " + k0.pModel);
  if (k0 && !(k1u.pWin === 0.6 && kUser.pWin === 0.6)) errs.push("kelly: kullanıcı olasılığı kalibrasyonu ezmedi");
  if (k0 && !(k2c.pCal == null && k2c.pWin === k2c.pModel)) errs.push("kelly: yetersiz kalibrasyon uygulandı");
  // otomatik düzeltme: yalnızca 10 günlük 'ters kanıt' AL/GÜÇLÜ AL'i NÖTR'e düşürür; diğer her durumda mühür dokunulmaz
  const mkSl = l => ({label: l, cls: "buy", why: ["x"], d: {}, hc: {}, f: {}}), ev = (v, nEff) => ({h: {10: {rows: {"AL+GÜÇLÜ AL": {verdict: v, mean: -1.2, p: 0.01, nEff: nEff || 40}}}}});
  const g1 = sealGateApply(mkSl("AL"), ev("ters kanıt")), g2 = sealGateApply(mkSl("GÜÇLÜ AL"), ev("ters kanıt")), g3 = sealGateApply(mkSl("AL"), ev("kanıt yok")), g4 = sealGateApply(mkSl("AL"), ev("yetersiz veri")), g5 = sealGateApply(mkSl("OYNAK"), ev("ters kanıt")), g6 = sealGateApply(mkSl("AL"), null);
  if (!(g1.label === "NÖTR" && g1.gated && g1.rawLabel === "AL" && g1.why[0].indexOf("Canlı karne") === 0 && g2.label === "NÖTR")) errs.push("mühür düzeltmesi: ters kanıtta AL düşmedi");
  if (!(g3.label === "AL" && g4.label === "AL" && g5.label === "OYNAK" && g6.label === "AL" && !g3.gated)) errs.push("mühür düzeltmesi: kanıt yokken mühür değişti");
  R.sealGate = 0; const g7 = sealGateApply(mkSl("AL"), ev("ters kanıt")); delete R.sealGate; if (g7.label !== "AL") errs.push("mühür düzeltmesi: R.sealGate = 0 kapatmadı");
  // haftalık lider kuralı: yalnızca (haftalık lider pozitif kanıt) VE (AL grubu pozitif değil) iken haftalık lider OLMAYAN AL düşer
  const evH = (hv, bv) => ({h: {10: {rows: {"H:lider": {verdict: hv, mean: 2.1, p: 0.01, nEff: 40}, "AL+GÜÇLÜ AL": {verdict: bv, mean: 0.1, p: 0.6, nEff: 40}}}}}), mkL = (l, lead) => Object.assign(mkSl(l), {lead});
  const h1 = sealGateApply(mkL("AL", false), evH("pozitif kanıt", "kanıt yok")), h2 = sealGateApply(mkL("AL", true), evH("pozitif kanıt", "kanıt yok")), h3 = sealGateApply(mkL("GÜÇLÜ AL", true), evH("pozitif kanıt", "kanıt yok")), h4 = sealGateApply(mkL("AL", false), evH("pozitif kanıt", "pozitif kanıt")), h5 = sealGateApply(mkL("AL", false), evH("kanıt yok", "kanıt yok")), h6 = sealGateApply(mkL("AL", false), evH("yetersiz veri", "yetersiz veri"));
  if (!(h1.label === "NÖTR" && h1.gated && h1.why[0].indexOf("haftalık lider") > 0)) errs.push("haftalık lider kuralı: lider olmayan AL düşmedi");
  if (!(h2.label === "AL" && h3.label === "GÜÇLÜ AL" && h4.label === "AL" && h5.label === "AL" && h6.label === "AL")) errs.push("haftalık lider kuralı: kanıt/lider koşulu olmadan mühür değişti");
  R.sealGate = 0; const h7 = sealGateApply(mkL("AL", false), evH("pozitif kanıt", "kanıt yok")); delete R.sealGate; if (h7.label !== "AL") errs.push("haftalık lider kuralı: R.sealGate = 0 kapatmadı");
  { const tk = UNI.find(x => x.ok && x.tl >= 10), sk = kokpitSeal(tk, committee(tk), {raw: true}); if (!(typeof sk.lead === "boolean" && (sk.tierId === null || SEAL_TIERS.includes(sk.tierId)))) errs.push("kokpitSeal lead/tierId alanı hatalı"); }
  // kayıt biçimi: gerçek hisse
  const rec = sealRecord(UNI.find(x => x.ok && x.tl >= 10), committee(UNI.find(x => x.ok && x.tl >= 10)));
  if (!(rec.length === 8 && (rec[7] === null || SEAL_TIERS.includes(rec[7])) && typeof rec[0] === "string" && rec[1] > 0 && rec[2] >= 0 && rec[2] < SEAL_NAMES.length && rec[4] >= 0 && rec[4] <= 100)) errs.push("mühür kaydı biçimi bozuk: " + JSON.stringify(rec));
  // arena: örtüşme düzeltmesi (ham sonuçlara dokunmaz)
  const asx = arenaStats(arP, 10), sx = asx.rows.find(x => x.id === "simons"); if (!(sx.nEff === Math.floor(sx.n / 10) && sx.statusEff === "yetersiz örnek" && sx.status === "anlamlı olarak kötü")) errs.push("arena örtüşme düzeltmesi hatalı: " + JSON.stringify([sx.n, sx.nEff, sx.status, sx.statusEff]));
  stat.sealcard = "AL5 pos " + al5(cardPos).mean.toFixed(2) + "/" + al5(cardPos).p + " neg " + al5(cardNeg).mean.toFixed(2) + "/" + al5(cardNeg).p + " null " + al5(cardNull).mean.toFixed(2) + "/" + al5(cardNull).p;
}
// --- Gözlemci kadro: çoklu test, risk karnesi, PIT sıralama gücü, sepet, rejim, takvim ---
{
  // Benjamini-Hochberg ve normal p
  const b1 = bhSurvive([0.001, 0.04, 0.5, 0.8]), b2 = bhSurvive([0.001, 0.01, 0.02, 0.9]), b3 = bhSurvive([]);
  if (!(b1.size === 1 && b1.has(0) && b2.size === 3 && !b2.has(3) && b3.size === 0)) errs.push("BH çoklu test düzeltmesi hatalı: " + [...b1] + " | " + [...b2]);
  if (!(Math.abs(normP2(1.96) - 0.05) < 0.002 && Math.abs(normP2(0) - 1) < 1e-6 && normP2(5) < 1e-5)) errs.push("normP2 hatalı: " + normP2(1.96));
  // Baş İstatistikçi: araştırma denetimi
  const rs0 = RESEARCH; RESEARCH = {signals: [{id: "a", h10: {t: 5}}, {id: "b", h10: {t: 2.1}}].concat(Array.from({length: 18}, (_, i) => ({id: "n" + i, h10: {t: 0.3}}))), factors: []};
  const au = researchAudit(); RESEARCH = rs0;
  if (!(au.tests === 20 && au.naive.length === 2 && au.bh.length === 1 && au.bh[0] === "a" && au.bonf.length === 1 && Math.abs(au.expectedFalse - 1) < 1e-9)) errs.push("researchAudit hatalı: " + JSON.stringify(au));
  // Risk Hakemi: OYNAK (si=1) hisseleri daha oynak/derin düşüyorsa risk öngörüsü doğrulanmalı; aynıysa fark yok; daha sakinse ters
  const rng2 = sealRng(4242), g2 = () => { let u = 0; for (let i = 0; i < 6; i++) u += rng2(); return (u - 3) * 1.41; };
  const mkRisk = (vm, nd) => { const names = Array.from({length: 120}, (_, i) => "R" + i), px = Object.fromEntries(names.map(n => [n, 100])), days = []; let d = new Date("2026-01-05T12:00:00Z");
    for (let k = 0; k < nd; k++) { while ([0, 6].includes(d.getUTCDay())) d.setUTCDate(d.getUTCDate() + 1); const mkt = g2() * 0.6;
      days.push({d: d.toISOString().slice(0, 10), v: SEAL_VER, r: names.map((n, i) => { const si = i < 40 ? 1 : 5; if (k > 0) px[n] *= 1 + (mkt + g2() * (si === 1 ? vm : 1)) / 100; return [n, Math.round(px[n] * 100) / 100, si, 0, 40, 2, 50, null]; })}); d.setUTCDate(d.getUTCDate() + 1); } return days; };
  const rkA = sealCard(mkRisk(2.5, 70)).h[5].rows["OYNAK"], rkB = sealCard(mkRisk(1, 70)).h[5].rows["OYNAK"], rkC = sealCard(mkRisk(0.35, 70)).h[5].rows["OYNAK"];
  if (!(rkA.risk && rkA.risk.mae < -0.5 && rkA.risk.stop > 5 && rkA.risk.verdict === "risk öngörüsü doğrulandı" && rkA.risk.fdr === true)) errs.push("risk karnesi: gerçekten daha riskli grup doğrulanmadı: " + JSON.stringify(rkA.risk));
  if (!(rkB.risk && rkB.risk.verdict === "risk farkı yok")) errs.push("risk karnesi: farksız grup şans eseri anlamlı çıktı: " + JSON.stringify(rkB.risk));
  if (!(rkC.risk && rkC.risk.mae > 0.3 && rkC.risk.verdict === "risk öngörüsü ters (daha az düşüş)")) errs.push("risk karnesi: daha sakin 'riskli' grup ters çıkmadı: " + JSON.stringify(rkC.risk));
  if (!(sealCard(mkRisk(2.5, 9)).h[5].rows["OYNAK"].risk.verdict === "yetersiz veri")) errs.push("risk karnesi: kısa kayıtta hüküm verildi");
  // PIT sıralama gücü (icCard): alan ileri getiriyi gerçekten öngörüyorsa pozitif, rastgeleyse kanıt yok
  const mkPit = (nd) => { const names = Array.from({length: 100}, (_, i) => "P" + i), px = Object.fromEntries(names.map(n => [n, 100])), days = []; let d = new Date("2026-01-05T12:00:00Z");
    for (let k = 0; k < nd; k++) { while ([0, 6].includes(d.getUTCDay())) d.setUTCDate(d.getUTCDate() + 1); const mkt = g2() * 0.6;
      days.push({d: d.toISOString().slice(0, 10), v: 1, r: names.map((n, i) => { if (k > 0) px[n] *= 1 + (mkt + g2() * 1.2 + ((i % 10) - 4.5) * 0.12) / 100; return [n, Math.round(px[n] * 100) / 100, i % 10, Math.round(rng2() * 100)]; })}); d.setUTCDate(d.getUTCDate() + 1); } return days; };
  const ic1 = icCard(mkPit(70), ["sig", "noise"]).h[5];
  if (!(ic1.sig && ic1.sig.mean > 0.1 && ic1.sig.verdict === "pozitif kanıt")) errs.push("icCard: gerçek öngörücü alan pozitif kanıt vermedi: " + JSON.stringify(ic1.sig));
  if (!(ic1.noise && Math.abs(ic1.noise.mean) < 0.08 && (ic1.noise.verdict === "kanıt yok" || ic1.noise.verdict === "yetersiz veri"))) errs.push("icCard: rastgele alan anlamlı çıktı: " + JSON.stringify(ic1.noise));
  if (!(icCard(mkPit(8), ["sig"]).h[5].sig === null || icCard(mkPit(8), ["sig"]).h[5].sig.verdict === "yetersiz veri")) errs.push("icCard: kısa kayıtta hüküm verildi");
  // Portföy Mimarı: aynı sektörden sepet uyarı vermeli; çeşitli sepet vermemeli (veya daha az)
  const bySec = {}; UNI.filter(x => x.ok && x.tl >= 10 && x.sector && retsOf(x.name)).forEach(x => (bySec[x.sector] = bySec[x.sector] || []).push(x));
  const bigSec = Object.entries(bySec).sort((a, b) => b[1].length - a[1].length)[0], same = bigSec[1].slice(0, 6).map(x => x.name), mixed = Object.values(bySec).map(a => a[0].name).slice(0, 6);
  const pa1 = portfolioArchitect(same), pa2 = portfolioArchitect(mixed);
  if (!(pa1 && Math.abs(pa1.secs[0][1] - 1) < 1e-9 && pa1.flags.some(f => f.indexOf("aynı sektörde") > 0) && pa1.effN >= 1 && pa1.effN <= pa1.k + 1e-9)) errs.push("portföy mimarı: aynı sektör sepeti uyarılmadı: " + JSON.stringify(pa1 && [pa1.secs[0], pa1.flags]));
  if (!(pa2 && pa2.secs[0][1] < 0.5 && pa2.hhi < pa1.hhi)) errs.push("portföy mimarı: çeşitli sepet yoğun görüldü");
  if (!(portfolioArchitect(["YOKTUR1"]) === null && portfolioArchitect([same[0]]) === null)) errs.push("portföy mimarı: tek/geçersiz hissede null dönmedi");
  const pw = portfolioArchitect(same, [10, 1, 1, 1, 1, 1]); if (!(pw && pw.effN < pa1.effN)) errs.push("portföy mimarı: ağırlık yoğunlaşması etkin çeşitliliği düşürmedi");
  // Rejim Bekçisi
  const rg0 = REGIME, rs1 = RESEARCH; REGIME = {trend: "bear", label: "Ayı"}; RESEARCH = {signals: [{id: "x", label: "X", verdict: "kanıt var", h10: {bear: 1.2, bear_n: 100}}, {id: "y", label: "Y", verdict: "kanıt var", h10: {bear: -0.4, bear_n: 80}}, {id: "z", label: "Z", verdict: "belirsiz", h10: {bear: 2, bear_n: 90}}], factors: []};
  const rk1 = regimeKeeper(); REGIME = {trend: "mixed", label: "Geçiş"}; const rk2 = regimeKeeper(); REGIME = rg0; RESEARCH = rs1;
  if (!(rk1.ok.length === 1 && rk1.ok[0].id === "x" && rk1.flip.length === 1 && rk1.flip[0].id === "y" && rk2.ok.length === 0 && rk2.text.indexOf("ayrı kanıt yok") > 0)) errs.push("rejim bekçisi hatalı: " + JSON.stringify([rk1, rk2]));
  // Takvim: bağlam + canlı doğrulama
  const cr0 = CALRES, cl0 = CALLOG;
  CALRES = {base: 0.1, tests: [1, 2, 3, 4, 5].map(i => ({id: "wd" + i, label: "g" + i, mean: i === 3 ? -0.4 : 0.1, t: i === 3 ? -3.9 : 0.2, h1: i === 3 ? -0.6 : 0.1, h2: i === 3 ? -0.2 : 0.1, fdr: i === 3})).concat([{id: "mo11", label: "Ay 11", mean: 0.13, t: 0.2, h1: 0.2, h2: 0.03, fdr: false}])};
  CALLOG = null; const c0 = calendarContext("2026-11-04T09:00:00Z");
  CALLOG = {days: Array.from({length: 40}, (_, i) => { const dd = new Date("2026-01-07T12:00:00Z"); dd.setUTCDate(dd.getUTCDate() + 7 * i); return {d: dd.toISOString().slice(0, 10), r: -0.5}; }).concat(Array.from({length: 40}, (_, i) => { const dd = new Date("2026-01-08T12:00:00Z"); dd.setUTCDate(dd.getUTCDate() + 7 * i); return {d: dd.toISOString().slice(0, 10), r: 0.3 + (i % 3) * 0.1}; }))};
  const c1 = calendarContext("2026-11-04T09:00:00Z"), c2 = calendarContext("2026-11-07T09:00:00Z"); CALRES = cr0; CALLOG = cl0;
  if (!(c0 && c0.wd === 3 && c0.tw.id === "wd3" && c0.text.indexOf("Çarşamba") >= 0 && c0.text.indexOf("anlamlı") >= 0 && c0.text.indexOf("canlı doğrulama henüz başlamadı") >= 0)) errs.push("takvim bağlamı hatalı: " + (c0 && c0.text));
  if (!(c1.live && c1.live.n === 40 && c1.live.mean < -0.4 && c1.text.indexOf("canlı doğrulama: 40 Çarşamba") >= 0)) errs.push("takvim canlı doğrulama hatalı: " + (c1 && c1.text));
  if (!(c2.wd === 6 && c2.tw === null && c2.short === "Borsa kapalı gün")) errs.push("takvim hafta sonu hatalı");
  if (calendarContext() !== null) errs.push("takvim verisi yokken null dönmedi");
  // Gözlemci kadro: 6 kişi, hepsi metinli ve oy yok
  { const os = UNI.find(x => x.ok && x.tl >= 10 && x.atrPct > 0), cad = observerCadre(os);
    if (!(cad.length === 6 && ["istat", "risk", "takvim", "analist", "portfoy", "rejim"].every((id, i) => cad[i].id === id) && cad.every(c => c.text.length > 20 && c.text.indexOf("hesaplanamadı") < 0 && ["gözlemci", "aday", "oy hakkı kazandı", "danışman", "yetki sorgulanıyor"].some(s => c.status.indexOf(s) === 0)))) errs.push("gözlemci kadro hatalı: " + JSON.stringify(cad.map(c => [c.id, c.text.slice(0, 60)])));
    const an0 = ANALYST; ANALYST = {d: "x", cols: ["recommendation_mark", "recommendation_buy", "recommendation_sell", "price_target_1y_delta", "float_shares_percent_current"], rows: [[os.name, os.close, 1.4, 7, 0, 35, 20]]};
    const cad2 = observerCadre(os); ANALYST = an0; if (!(cad2[3].text.indexOf("7 al / 0 sat") >= 0 && cad2[3].text.indexOf("düşük") >= 0)) errs.push("analist satırı hatalı: " + cad2[3].text); }
}
// --- Olay çalışması: eşleştirilmiş kontrol ---
{
  const rg = sealRng(99), gz = () => { let u = 0; for (let i = 0; i < 6; i++) u += rg(); return (u - 3) * 1.41; }, evs = [];
  // 40 gün x 4 olay: "Haber" etiketi gerçek +3 puan kontrolün üstünde; "Boyut" etiketi piyasanın +3 üstünde ama kontrolle AYNI (boyut etkisi); "Yok" etiketi hiç fark yok
  for (let d = 0; d < 40; d++) { const day = "2026-02-" + String(1 + (d % 28)).padStart(2, "0") + "-" + d; for (let k = 0; k < 4; k++) { const mkt = gz() * 2, ctl = mkt + 3 + gz() * 0.3;
    evs.push({d: day, n: "A" + k, tags: ["Haber"], r: {5: ctl + 3 + gz()}, b: {5: mkt}, m: {5: ctl}});
    evs.push({d: day, n: "B" + k, tags: ["Boyut"], r: {5: ctl + gz()}, b: {5: mkt}, m: {5: ctl}});
    evs.push({d: day, n: "C" + k, tags: ["Yok"], r: {5: mkt + gz()}, b: {5: mkt}, m: {5: mkt}}); } }
  const es = eventStudy(evs, 5), gr = n => es.find(r => r.tag === n);
  if (!(gr("Haber").mt.mean > 2.5 && gr("Haber").verdict === "pozitif kanıt" && gr("Haber").fdr === true)) errs.push("olay çalışması: gerçek haber etkisi pozitif kanıt vermedi: " + JSON.stringify(gr("Haber")));
  if (!(gr("Boyut").ew.mean > 2.5 && Math.abs(gr("Boyut").mt.mean) < 0.5 && gr("Boyut").verdict === "kanıt yok")) errs.push("olay çalışması: boyut etkisi haber etkisi sanıldı: " + JSON.stringify(gr("Boyut")));
  if (!(Math.abs(gr("Yok").mt.mean) < 0.5 && gr("Yok").verdict === "kanıt yok")) errs.push("olay çalışması: etkisiz haber anlamlı çıktı: " + JSON.stringify(gr("Yok")));
  if (!(eventStudy(evs.slice(0, 6), 5).every(r => r.verdict === "yetersiz veri") && eventStudy([], 5).length === 0 && eventStudy(null, 10).length === 0)) errs.push("olay çalışması: az veride hüküm verdi");
  const noM = evs.map(e => Object.assign({}, e, {m: undefined})), en = eventStudy(noM, 5).find(r => r.tag === "Haber"); if (!(en.mt === null && en.verdict === "yetersiz veri" && en.ew && en.nEw === 160)) errs.push("olay çalışması: kontrolsüz olayda hüküm verildi: " + JSON.stringify(en));
}
// --- Teknik mühür özeti ---
{
  const ts0 = TECHSEAL; TECHSEAL = null; const none = techSealSummary();
  const mkc = (oos, fdr) => ({sel: {mean: 0.1, t: 0.3, days: 30, p: 0.5}, oos: Object.assign({mean: 1.2, t: 3, days: 39, p: 0.003}, oos), full: {t: 3}});
  TECHSEAL = {from: "2023-08-21", to: "2026-10-27", labels: {rs_lider: "Göreli güç lideri", trend: "Trend", rsi30: "RSI<30"}, h: {10: {components: {rs_lider: mkc({fdr: true}), trend: mkc({fdr: true}), rsi30: mkc({fdr: false, mean: -3})}, sign: {ic: {mean: 0.05, n: 39, t: 3}}, ic_rs_only: {mean: 0.07, n: 39, t: 3.8}}}};
  const s1 = techSealSummary(); TECHSEAL.h[10].sign.ic.mean = 0.12; const s2 = techSealSummary(); TECHSEAL.h[10] = null; const s3 = techSealSummary(); TECHSEAL = ts0;
  if (!(none === null && s3 === null)) errs.push("techSealSummary: veri yokken null dönmedi");
  if (!(s1.indexOf("Göreli güç lideri; Trend") > 0 && s1.indexOf("RSI<30;") < 0 && s1.indexOf("göreli gücü anlamlı biçimde geçmiyor") > 0)) errs.push("techSealSummary: ayakta kalanlar/karşılaştırma hatalı: " + s1);
  if (!(s2.indexOf("göreli gücü anlamlı biçimde geçmiyor") < 0)) errs.push("techSealSummary: bileşik daha iyiyken 'geçmiyor' dedi");
}
// --- Terfi motoru, analist oyu, risk notu, geçmiş mühürler ---
{
  const ac0 = ANALYST_CARD, an0 = ANALYST, sc0 = SEALCARD, cr0 = CALRES, cl0 = CALLOG;
  ANALYST_CARD = null; SEALCARD = null; CALRES = null; CALLOG = null; const s0 = observerStatus();
  if (!(s0.analist.state === "gözlemci" && s0.risk.state === "gözlemci" && s0.takvim.state === "gözlemci" && s0.istat.state === "danışman" && s0.portfoy.state === "danışman" && s0.rejim.state === "danışman")) errs.push("terfi motoru: başlangıç durumları hatalı: " + JSON.stringify(Object.fromEntries(Object.entries(s0).map(([k, v]) => [k, v.state]))));
  const mk = (mean, t, nIndep) => ({mean, t, nIndep, days: nIndep * 10, verdict: "x"}), cols = ["recommendation_mark", "recommendation_buy", "recommendation_sell", "price_target_1y_delta", "float_shares_percent_current"];
  ANALYST_CARD = {ndays: 100, cols, h: {10: {recommendation_mark: mk(-0.08, -4.2, 10), recommendation_buy: mk(0.01, 0.4, 10), recommendation_sell: mk(0.0, 0.1, 10), price_target_1y_delta: mk(0.06, 3.6, 10), float_shares_percent_current: mk(0.2, 9, 10)}}};
  const s1 = observerStatus().analist;
  if (!(s1.state === "oy hakkı kazandı" && s1.cols.includes("recommendation_mark") && s1.cols.includes("price_target_1y_delta") && !s1.cols.includes("float_shares_percent_current"))) errs.push("terfi motoru: kanıtlı analist terfi etmedi ya da float sayıldı: " + JSON.stringify(s1));
  ANALYST_CARD.h[10].recommendation_mark = mk(0.08, 4.2, 10); ANALYST_CARD.h[10].price_target_1y_delta = mk(-0.06, -3.6, 10);
  if (!(observerStatus().analist.state === "aday")) errs.push("terfi motoru: ters yönlü kanıt terfi ettirdi ya da aday olmadı");
  ANALYST_CARD.h[10].recommendation_mark = mk(-0.08, -4.2, 5); ANALYST_CARD.h[10].price_target_1y_delta = mk(0.06, 3.6, 5);
  if (!(observerStatus().analist.state === "aday")) errs.push("terfi motoru: az pencerede (5 < 8) terfi etti ya da aday olmadı");
  ANALYST_CARD.h[10].recommendation_mark = mk(-0.08, -2.4, 12); ANALYST_CARD.h[10].price_target_1y_delta = mk(0.01, 0.3, 12);
  if (!(observerStatus().analist.state === "aday")) errs.push("terfi motoru: |t| < 3 iken terfi etti");
  const os = UNI.find(x => x.ok && x.tl >= 10 && x.atrPct > 0), rr = committee(os), d0 = debate(os, rr).voters.length;
  ANALYST_CARD.h[10].recommendation_mark = mk(-0.08, -4.2, 10); ANALYST_CARD.h[10].price_target_1y_delta = mk(0.06, 3.6, 10);
  ANALYST = {d: "x", cols, rows: [[os.name, os.close, 1.3, 8, 0, 40, 30]]}; const lv = analystVote(os), d1 = debate(os, rr);
  if (!(lv && lv.v === 1 && d1.voters.length === d0 + 1 && d1.voters.some(x => x.k === "lynch" && x.v === 1 && x.w === 1))) errs.push("analist oyu: terfi sonrası oy debate'e eklenmedi: " + JSON.stringify(lv));
  ANALYST = {d: "x", cols, rows: [[os.name, os.close, 4.2, 0, 6, -10, 30]]}; const lv2 = analystVote(os); if (!(lv2 && lv2.v === -1)) errs.push("analist oyu: olumsuz veride olumsuz oy yok: " + JSON.stringify(lv2));
  ANALYST = {d: "x", cols, rows: [["BASKA", 1, 1.3, 8, 0, 40, 30]]}; if (analystVote(os) !== null) errs.push("analist oyu: verisi olmayan hissede oy üretildi");
  ANALYST_CARD = null; ANALYST = {d: "x", cols, rows: [[os.name, os.close, 1.3, 8, 0, 40, 30]]}; if (analystVote(os) !== null || debate(os, rr).voters.length !== d0) errs.push("analist oyu: terfi yokken oy üretildi ya da debate değişti");
  ANALYST = an0; ANALYST_CARD = ac0;
  const riskCard = (verdict, fdr, nEff) => ({h: {10: {rows: {"OYNAK": {risk: {mae: -0.9, maeP: 0.01, nEff: nEff || 40, verdict, fdr}}}}}});
  SEALCARD = riskCard("risk öngörüsü doğrulandı", true); const t1 = observerStatus().risk;
  SEALCARD = riskCard("risk öngörüsü ters (daha az düşüş)", true); const t2 = observerStatus().risk;
  SEALCARD = riskCard("risk farkı yok", undefined); const t3 = observerStatus().risk;
  SEALCARD = riskCard("yetersiz veri", undefined, 7); const t4 = observerStatus().risk;
  if (!(t1.state === "oy hakkı kazandı" && t2.state === "yetki sorgulanıyor" && t3.state === "aday" && t4.state === "gözlemci" && t4.progress.have === 7)) errs.push("terfi motoru: Thorp durumları hatalı: " + [t1.state, t2.state, t3.state, t4.state]);
  const mkSl2 = () => ({label: "OYNAK", cls: "risk", why: ["x"], d: {}, hc: {}, f: {}}), ga = sealGateApply(mkSl2(), riskCard("risk öngörüsü ters (daha az düşüş)", true)), gb = sealGateApply(mkSl2(), riskCard("risk öngörüsü doğrulandı", true)), gc = sealGateApply(mkSl2(), riskCard("risk öngörüsü ters (daha az düşüş)", false));
  if (!(ga.label === "OYNAK" && ga.riskDoubt === true && ga.why.length === 2 && gb.label === "OYNAK" && gb.riskOk === true && gc.why.length === 1 && gc.riskDoubt !== true)) errs.push("risk hakemi: mühür notu/etiket hatalı: " + JSON.stringify([ga.label, ga.why.length, gb.riskOk, gc.why.length]));
  SEALCARD = sc0;
  CALRES = {base: 0.1, tests: [{id: "wd3", label: "Çarşamba", mean: -0.4, t: -3.9, h1: -0.6, h2: -0.2, fdr: true}, {id: "wd4", label: "Perşembe", mean: 0.5, t: 4, h1: 0.8, h2: 0.07, fdr: true}]};
  const wedLog = (n, r, m) => ({days: Array.from({length: n}, (_, i) => { const dd = new Date("2026-01-07T12:00:00Z"); dd.setUTCDate(dd.getUTCDate() + 7 * i); return {d: dd.toISOString().slice(0, 10), r}; }).concat(Array.from({length: m == null ? 40 : m}, (_, i) => { const dd = new Date("2026-01-08T12:00:00Z"); dd.setUTCDate(dd.getUTCDate() + 7 * i); return {d: dd.toISOString().slice(0, 10), r: 0.2 + (i % 4) * 0.2}; }))});
  CALLOG = wedLog(35, -0.6); const h1s = observerStatus().takvim; CALLOG = wedLog(12, -0.6, 12); const h2s = observerStatus().takvim; CALLOG = wedLog(35, 0.9); const h3s = observerStatus().takvim; CALLOG = null; const h4s = observerStatus().takvim;
  if (!(h1s.state === "oy hakkı kazandı" && h2s.state === "aday" && h2s.progress.have >= 12 && h4s.state === "gözlemci")) errs.push("terfi motoru: takvim durumları hatalı: " + [h1s.state, h2s.state, h4s.state]);
  if (h3s.state === "oy hakkı kazandı" && h3s.why.indexOf("Çarşamba") >= 0) errs.push("terfi motoru: ters yönlü Çarşamba terfi ettirildi");
  CALRES = cr0; CALLOG = cl0;
  { ANALYST_CARD = null; const cad = observerCadre(os); ANALYST_CARD = ac0; if (!(cad.find(c => c.id === "istat").state === "danışman" && cad.find(c => c.id === "analist").state === "gözlemci" && cad.every(c => c.status && c.state))) errs.push("gözlemci kadro: durum satırlara yansımadı"); }
  const hdays = []; { let dd = new Date("2026-02-02T12:00:00Z"); for (let k = 0; k < 16; k++) { while ([0, 6].includes(dd.getUTCDay())) dd.setUTCDate(dd.getUTCDate() + 1);
    hdays.push({d: dd.toISOString().slice(0, 10), v: SEAL_VER, r: Array.from({length: 80}, (_, i) => ["Q" + i, Math.round(100 * Math.pow(i < 40 ? 1.01 : 0.99, k) * 100) / 100, i < 40 ? 3 : 5, 0, 40, 2, 50, null])}); dd.setUTCDate(dd.getUTCDate() + 1); } }
  const sh = sealHistory(hdays, 8);
  if (!(sh.keep === 8 && Object.keys(sh.stocks).length === 80 && sh.stocks["Q0"].length === 8 && sh.stocks["Q0"][0].length === 4 && sh.generated === hdays[15].d && sh.names === SEAL_NAMES)) errs.push("sealHistory biçimi hatalı");
  const all = sealHistory(hdays, 99).stocks, first = all["Q0"][0], lastq = all["Q0"][15], qd = all["Q50"][0];
  if (!(first[1] === 3 && first[2] > 3 && first[3] > 6 && lastq[2] === null && lastq[3] === null)) errs.push("sealHistory: kazanan hissede sonuçlar hatalı: " + JSON.stringify([first, lastq]));
  if (!(qd[1] === 5 && qd[2] < -3)) errs.push("sealHistory: kaybeden hissede fazla getiri negatif değil: " + JSON.stringify(qd));
  if (!(Object.keys(sealHistory([], 5).stocks).length === 0 && sealHistory(null).generated === null)) errs.push("sealHistory: boş girdi hatalı");
}
// --- Şeffaflık katmanı: karar yolu, güven rozeti, hatalar ---
{
  // karar yolu her hissede kokpitSealRaw ile aynı etiketi vermeli; tam bir bitiş adımı; sıra sabit
  const ORD = ["kilit", "veto", "veto2", "guclu", "al", "uzak", "notr"]; let nPath = 0, badP = [];
  for (const x of UNI.filter(y => y.ok && y.tl >= 10).slice(0, 150)) { const rr = committee(x), pp = sealPath(x, rr), raw = kokpitSealRaw(x, rr).label; nPath++;
    if (pp.label !== raw) badP.push(x.name + ":" + pp.label + "≠" + raw);
    else if (pp.steps.filter(z => z.ends).length !== 1 || !pp.steps[pp.steps.length - 1].ends || pp.steps.some((z, i) => z.id !== ORD[i])) badP.push(x.name + ": adım dizisi bozuk");
    else if (pp.steps.slice(0, -1).some(z => z.pass !== (z.id === "guclu" || z.id === "al" || z.id === "uzak" ? false : true))) badP.push(x.name + ": bitişten önceki adımların durumu hatalı"); }
  if (badP.length) errs.push("karar yolu mühürle uyuşmuyor: " + badP.slice(0, 4).join(" | "));
  stat.sealPath = nPath;
  // teknik bağlam ve güven rozeti
  const ts0 = TECHSEAL, sc0 = SEALCARD;
  const fake = (rl, zs) => ({h: {10: {components: {rs_lider: {oos: {mean: rl, t: 3.4, fdr: true}}, rs_zayif: {oos: {mean: zs, t: -2.8, fdr: true}}, trend: {oos: {mean: 0.9, t: 4.3, fdr: true}}, yakin52: {oos: {mean: 1.2, t: 2.9, fdr: false}}}}}, labels: {}});
  TECHSEAL = null; const none = techContext(UNI[0]); TECHSEAL = fake(2.6, -2.0);
  const leadS = UNI.find(x => x.ok && x.tl >= 5 && mtfTier(x) && (mtfTier(x).id === "uyumlu" || mtfTier(x).id === "hlider")), weakS = UNI.find(x => x.ok && x.tl >= 5 && mtfTier(x) && mtfTier(x).id === "zayif");
  const tcL = leadS ? techContext(leadS) : [], tcW = weakS ? techContext(weakS) : [];
  if (!(Array.isArray(none) && none.length === 0)) errs.push("techContext: veri yokken boş dönmedi");
  if (leadS && !(tcL.some(x => x.id === "rs_lider" && x.dir === 1 && x.ok && x.text.indexOf("+2.60") >= 0 || x.text.indexOf("+2,60") >= 0))) errs.push("techContext: göreli güç lideri bağlamı yok: " + JSON.stringify(tcL.map(x => x.id)));
  if (weakS && !(tcW.some(x => x.id === "rs_zayif" && x.dir === -1 && x.ok))) errs.push("techContext: göreli güç zayıf bağlamı yok");
  if (leadS) {
    const mkS = (label, ev) => ({label, rawLabel: label, ev});
    const cPos = sealConfidence(mkS("AL", {verdict: "pozitif kanıt", mean: 1.1, nEff: 40}), leadS), cNeg = sealConfidence(mkS("AL", {verdict: "ters kanıt", mean: -1.1, nEff: 40}), leadS), cMid = sealConfidence(mkS("AL", {verdict: "kanıt yok", mean: 0.1, nEff: 40}), leadS);
    const cSup = sealConfidence(mkS("AL", {verdict: "yetersiz veri", mean: 0, nEff: 3}), leadS), cCon = sealConfidence(mkS("UZAK DUR", null), leadS), cNon = sealConfidence(mkS("NÖTR", null), leadS);
    TECHSEAL = null; const cNoT = sealConfidence(mkS("AL", null), leadS);
    if (!(cPos.level === "yüksek" && cNeg.level === "düşük" && cMid.level === "orta" && cSup.level === "orta (geriye dönük)" && cCon.level === "düşük" && cNon.level === "ölçülmedi" && cNoT.level === "ölçülmedi" && cNoT.text.indexOf("ölçülmedi") >= 0)) errs.push("sealConfidence düzeyleri hatalı: " + [cPos.level, cNeg.level, cMid.level, cSup.level, cCon.level, cNon.level, cNoT.level]);
    if (!(cPos.basis.length >= 2 && cPos.basis[0].indexOf("Canlı karne (10 iş günü)") === 0)) errs.push("sealConfidence gerekçesi hatalı");
  }
  TECHSEAL = ts0; SEALCARD = sc0;
  // en büyük hatalar
  const wm = worstMisses({names: SEAL_NAMES, stocks: {A: [["2026-10-01", 3, 2, -9.5], ["2026-10-02", 3, 1, 4.0]], B: [["2026-10-01", 4, null, 12.2], ["2026-10-02", 4, -3, null]], C: [["2026-10-01", 5, 20, 20], ["2026-10-02", 3, null, null]], D: [["2026-10-03", 1, -1, 1.5]]}}, 5);
  if (!(wm.n === 4 && wm.hit === 2 && wm.miss === 2 && wm.top[0].name === "B" && wm.top[0].bad === 12.2 && wm.top[1].name === "A" && wm.top[1].ex === -9.5 && wm.top[1].h === 10 && wm.top.length === 2 && !wm.top.some(x => x.name === "D"))) errs.push("worstMisses hatalı (OYNAK yön iddiası sayılmaz): " + JSON.stringify(wm));
  if (!(worstMisses(null).n === 0 && worstMisses({stocks: {}}, 3).top.length === 0)) errs.push("worstMisses boş girdi hatalı");
  const rp = reliabilityPts({calib: {bins: [{lo: 40, hi: 50, n: 30, pred: 0.45, real: 0.5}]}}); if (!(rp.length === 1 && Math.abs(rp[0].x - 45) < 1e-9 && Math.abs(rp[0].y - 50) < 1e-9 && reliabilityPts(null).length === 0)) errs.push("reliabilityPts hatalı");
}
// --- Tahta derinliği ---
const dpBase = (extra) => ({t: "10:30", bids: [{p: 100, q: 1000, o: 20}, {p: 99.9, q: 1200, o: 25}, {p: 99.8, q: 900, o: 18}, {p: 99.7, q: 1100, o: 22}, {p: 99.6, q: 1000, o: 20}].concat(extra && extra.bids || []), asks: [{p: 100.1, q: 900, o: 18}, {p: 100.2, q: 1100, o: 22}, {p: 100.3, q: 1000, o: 20}, {p: 100.4, q: 950, o: 19}, {p: 100.5, q: 1050, o: 21}].concat(extra && extra.asks || [])});
const dA = depthAnalyze(dpBase(), {avgVol: 500000, close: 100}); if (!dA || dA.verdict !== "dengeli" || dA.walls.length || dA.spreadTicks !== 1) errs.push("sağlıklı tahta 'dengeli' çıkmadı: " + JSON.stringify(dA && [dA.verdict, dA.walls.length, dA.spreadTicks]));
const farWall = dpBase(); farWall.bids[4] = {p: 99.6, q: 60000, o: 1}; const dB = depthAnalyze(farWall, {avgVol: 500000, close: 100}); if (!dB || dB.verdict !== "ŞÜPHELİ DERİNLİK" || !dB.walls.some(w => w.side === "alış" && w.dist === 4)) errs.push("uzak büyük/tek emir yakalanmadı: " + JSON.stringify(dB && [dB.verdict, dB.walls]));
const gone = dpBase(); gone.t = "10:45"; const dC = depthAnalyze(gone, {avgVol: 500000, close: 100, prev: farWall}); if (!dC || !dC.spoof || dC.verdict !== "SPOOFING RİSKİ" || !dC.flags.some(f => /kayboldu/.test(f))) errs.push("kaybolan duvar (spoofing) yakalanmadı: " + JSON.stringify(dC && [dC.verdict, dC.flags]));
const hit = dpBase(); hit.t = "10:45"; hit.bids = hit.bids.filter(b => b.p < 99.6).map(b => b); hit.bids.unshift({p: 99.5, q: 800, o: 15}); hit.bids = [{p: 99.5, q: 800, o: 15}, {p: 99.4, q: 900, o: 10}, {p: 99.3, q: 900, o: 10}, {p: 99.2, q: 900, o: 10}]; hit.asks = hit.asks.map(a => ({p: a.p - 0.6, q: a.q, o: a.o}));
const dD = depthAnalyze(hit, {avgVol: 500000, close: 99.6, prev: farWall}); if (dD && dD.spoof) errs.push("fiyat duvara gelip işlem yapılmışsa spoofing denmemeli");
const heavyBid = dpBase(); heavyBid.bids = heavyBid.bids.map(b => ({p: b.p, q: b.q * 10, o: b.o})); const dE = depthAnalyze(heavyBid, {avgVol: 5e6, close: 100}); if (!(dE.imb > 0.3) || dE.verdict !== "alıcı ağırlıklı") errs.push("alıcı ağırlığı hatalı: " + dE.verdict);
const askWallS = dpBase(); askWallS.asks[1] = {p: 100.2, q: 40000, o: 12}; const dF = depthAnalyze(askWallS, {avgVol: 5e6, close: 100}); if (!dF.askWall || !dF.block.some(b => /satış duvarı/.test(b))) errs.push("fiyatın üstündeki satış duvarı bulunamadı");
if (depthAnalyze({bids: [], asks: [{p: 1, q: 1}]}, {}) !== null) errs.push("tek taraflı tahta null dönmeli");
const dgS = any.name; DEPTH_USER = {[dgS]: dF}; DEPTH_GATE = false; if (depthGate(any) !== null) errs.push("kapı kapalıyken null beklenir"); DEPTH_GATE = true; const dg1 = depthGate(any); if (!dg1 || !dg1.block) errs.push("kapı açıkken engel üretilmedi");
let gated = 0; for (const x of UNI.filter(y => y.ok && y.tl >= 10)) { DEPTH_GATE = false; const l0 = livermore(x).v, k0 = kellogg(x).v; if (l0 > 0 || k0 > 0) { DEPTH_USER = {[x.name]: dF}; DEPTH_GATE = true; if ((l0 > 0 && livermore(x).v !== 0) || (k0 > 0 && kellogg(x).v !== 0)) errs.push("derinlik kapısı kırılım oyunu kapatmadı: " + x.name); else gated++; if (gated >= 3) break; } }
stat.depthGated = gated; DEPTH_USER = null; DEPTH_GATE = false;
// --- Sanal işlem performansına bağlı ağırlık ---
const mkNav = (g, n) => Array.from({length: n}, (_, i) => ({d: "2026-02-" + String(1 + i).padStart(2, "0"), v: 100000 * Math.pow(1 + g, i)})), mkBench = n => Array.from({length: n}, (_, i) => ({d: "2026-02-" + String(1 + i).padStart(2, "0"), ew: 100}));
const stP = {p: {buffett: {nav: mkNav(0.005, 25)}, simons: {nav: mkNav(-0.005, 25)}, livermore: {nav: mkNav(0.005, 10)}, kellogg: {nav: mkNav(0.0005, 25)}}, bench: mkBench(25)}, pw = paperWeights(stP);
if (!(pw.buffett.w === 1.3 && pw.simons.w === 0.7 && pw.livermore.w === 1 && /yetersiz/.test(pw.livermore.status) && pw.kellogg.w > 1 && pw.kellogg.w < 1.3 && pw.akilli.w === 1)) errs.push("sanal işlem ağırlığı hatalı: " + JSON.stringify([pw.buffett.w, pw.simons.w, pw.livermore.w, pw.kellogg.w]));
if (!/azaltıldı/.test(pw.simons.status) || !/artırıldı/.test(pw.buffett.status)) errs.push("sanal işlem durum metni hatalı");
buildMemory([], {}); setPaper(stP); const mw = memWeights(); if (!(mw.buffett.w === 1.3 && mw.simons.w === 0.7 && mw.livermore.w === 1 && mw.buffett.paper)) errs.push("memWeights sanal işlem çarpanını uygulamadı: " + JSON.stringify([mw.buffett.w, mw.simons.w]));
const dbB = debate(any, committee(any)), alB = dbB.al; setPaper(null); if (paperWeights(null) && Object.keys(paperWeights(null)).length) errs.push("boş durumda ağırlık üretildi"); if (memWeights().buffett.w !== 1) errs.push("setPaper(null) sonrası eşit ağırlık beklenir");
({stat, tiers: cnt, medianUpside: md, errs: errs.slice(0, 20), nerr: errs.length})
`, ctx);
console.log(JSON.stringify(out));
process.exit(out.nerr ? 1 : 0);
