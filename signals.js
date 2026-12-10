#!/usr/bin/env node
/* Günlük kayıtlar (seans kapanışından sonra, hafta içi 18:45 TR):
   1) Komite karnesi: komitenin ve efsane ekranlarının o günkü kararları picks.json'a yazılır; önceki kayıtların 5/10/20 iş günü sonraki
      getirisi piyasa ortalamasıyla (likit 150 hisse) kıyaslanır.
   2) Haber katalizörü sınaması: etiketli haberler (temettü, ihale, bilanço ...) news_log.json'a yazılır; sonraki getirileri ölçülür.
   3) Noktasal temel veri: haftada bir fundamentals/<tarih>.json (kalite/değer faktörlerini ileride test etmek için).
   Kullanım: node signals.js [--site site] [--date YYYY-MM-DD] [--force] */
const fs = require("fs"), vm = require("vm"), path = require("path");

const args = process.argv.slice(2);
const opt = (k, d) => { const i = args.indexOf("--" + k); return i >= 0 ? args[i + 1] : d; };
const SITE = opt("site", "site"), FORCE = args.includes("--force");
const read = (f, d) => { try { return JSON.parse(fs.readFileSync(f, "utf8")); } catch (e) { return d; } };

const data = read(path.join(SITE, "data.json"), null);
if (!data || !data.stocks || !data.stocks.length) { console.log("data.json yok; atlandı."); process.exit(0); }
const hist = read(path.join(SITE, "history.json"), null);
const news = (read(path.join(SITE, "news.json"), {news: {}}) || {}).news || {};
const research = read("research.json", null);
const mtfr = read("mtf_composite.json", null), k2r = read("kurul2_research.json", null), macroR = read("macro_research.json", null), stress = read("stress.json", null);

function istanbul() {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-GB", {timeZone: "Europe/Istanbul", year: "numeric", month: "2-digit", day: "2-digit",
    weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false}).formatToParts(new Date()).map(x => [x.type, x.value]));
  return {date: `${p.year}-${p.month}-${p.day}`, wd: p.weekday, min: (+p.hour % 24) * 60 + +p.minute};
}
const now = istanbul(), date = opt("date", now.date);
const slog = read("scan_log.json", {days: []}), mlog = read("mtf_log.json", {days: []}), store = read("picks.json", {picks: [], updated: null}), snaps = read("snapshots.json", {}), nlog = read("news_log.json", {events: []});
const sealLog = read("seal_log.json", {days: []}), SEAL_KEEP = 130, calLog = read("calendar_log.json", {days: []}), analystLog = read("analyst_log.json", {days: []});
const afterClose = !["Sat", "Sun"].includes(now.wd) && now.min >= 18 * 60 + 45;
/* ---- işlem takvimi + eksik kayıt günlerini mumlardan geriye doldur ----
   candles.json'daki tarihler gerçek BIST işlem takvimidir. Karne ufukları (5/10/20 iş günü) bu takvime göre sayılır; kayıt alınamayan günler
   snapshots.json'a mum kapanışlarından, komşu kayıtla seviye uyumu korunarak (bedelsiz düzeltmesi farkı ölçeklenir) eklenir ve backfill_log.json'a yazılır.
   Mühür günlüğü (seal_log) geriye doldurulmaz: o canlı ileriye dönük kanıttır; eksik gün orada eksik kalır, ufuk takvime göre hesaplanır. */
const candlesDoc = read("candles.json", null), TCAL = candlesDoc && Array.isArray(candlesDoc.dates) ? candlesDoc.dates : [];
const bfLog = read("backfill_log.json", {days: []});
{
  const ks = Object.keys(snaps).sort(); let added = 0;
  if (candlesDoc && ks.length) for (const d of TCAL) {
    if (d <= ks[0] || d >= date || snaps[d]) continue;
    const rd = ks.filter(k => k < d).pop(), ref = snaps[rd], i = TCAL.indexOf(d), ir = TCAL.indexOf(rd); if (!ref || ir < 0) continue;
    const row = {};
    for (const nme of Object.keys(ref)) { const c = candlesDoc.stocks[nme]; const v = c && c.c[i], vr = c && c.c[ir]; if (v > 0 && vr > 0) row[nme] = Math.round(v * (ref[nme] / vr) * 1e4) / 1e4; }
    if (Object.keys(row).length >= 100) { snaps[d] = row; ks.push(d); ks.sort(); added++; if (!bfLog.days.some(x => x.d === d)) bfLog.days.push({d, n: Object.keys(row).length, src: "candles"}); }
  }
  if (added) { for (const k of Object.keys(snaps).sort()) { const v = snaps[k]; delete snaps[k]; snaps[k] = v; } console.log("snapshots: " + added + " eksik işlem günü mumlardan dolduruldu"); }
}

function publish() {
  fs.mkdirSync(SITE, {recursive: true});
  for (const f of ["seal_card.json", "yorumcu_notlari.json", "analyst_now.json", "analyst_card.json", "calendar_log.json", "calendar_research.json", "tech_seal.json", "seal_hist.json"]) { const x = read(f, null); if (x) fs.writeFileSync(path.join(SITE, f), JSON.stringify(x)); } // mühür karnesi; kullanıcının repoya koyduğu yorumcu notları (her cihazda görünür)
  fs.writeFileSync(path.join(SITE, "picks.json"), JSON.stringify(store));
  fs.writeFileSync(path.join(SITE, "news_log.json"), JSON.stringify(nlog));
  fs.writeFileSync(path.join(SITE, "snapshots.json"), JSON.stringify(snaps));
  fs.writeFileSync(path.join(SITE, "mtf_log.json"), JSON.stringify(mlog));
  fs.writeFileSync(path.join(SITE, "scan_log.json"), JSON.stringify(slog));
}
if (!FORCE && (!afterClose || (store.picks.some(p => p.d === date) && sealLog.days.some(x => x.d === date)))) {
  console.log(!afterClose ? "Seans kapanışı değil; kayıt atlandı." : `${date} zaten kaydedildi.`);
  if (fs.existsSync("picks.json")) publish();
  process.exit(0);
}

/* ---- tatil / bayat veri koruması: kapanışlar önceki kayıtla ≥ %95 aynıysa piyasa kapalıydı (resmi tatil) ya da veri tazelenmemiş. Eski fiyatı "yeni gün" diye kaydetmek
   ileri getiri ufuklarını bozar (tatil günü 0 getirili sahte bir gün eklenir). Tatil takvimi sabit yazılmaz: veri kendisi söyler. ---- */
{
  const prevD = Object.keys(snaps).filter(k => k < date).sort().pop(), ps = prevD ? snaps[prevD] : null;
  if (!FORCE && ps) {
    const live = data.stocks.filter(s => s.close > 0 && s.volume).map(s => [s.name, s.close, s.close * s.volume]).sort((a, b) => b[2] - a[2]).slice(0, 150).filter(x => ps[x[0]]);
    const same = live.filter(x => Math.abs(x[1] / ps[x[0]] - 1) < 1e-9).length;
    if (live.length >= 50 && same >= 0.95 * live.length) {
      console.log(`${date}: kapanışlar ${prevD} ile %${Math.round(same / live.length * 100)} aynı (${same}/${live.length}); piyasa kapalı ya da veri tazelenmemiş: kayıt atlandı.`);
      if (fs.existsSync("picks.json")) publish();
      process.exit(0);
    }
  }
}

/* ---- core.js'i bir vm içinde çalıştır (tarayıcıyla aynı mantık) ---- */
const coreSrc = fs.readFileSync(path.join(__dirname, "core.js"), "utf8");
const ctx = vm.createContext({console, Intl, Math, Date, __data: data, __hist: hist, __news: news, __research: research, __mtfr: mtfr, __k2: k2r, __mr: macroR, __stress: stress, __TCAL: TCAL, __NOW: Date.now()});
const FUND_COLS = ["name", "close", "roe", "nm", "gm", "de", "fcf", "mcap", "eps", "bvps", "epsg", "pe", "pb", "dy", "debt", "ebitda", "cash", "p1m", "p6m", "rs", "upside", "fair", "nipos8", "eqg", "nig4", "dbtg", "cr", "revg"];
const out = vm.runInContext(`
${coreSrc}
let R = Object.assign({}, DEFAULTS); let HIST = __hist; let NEWS = __news; let current = [];
RESEARCH = __research; MTFR = __mtfr; KUR2 = __k2; MACRO_R = __mr; STRESS = __stress; NOW = __NOW;
const UNI = __data.stocks.map(enrich); rankUniverse(UNI); computeSectorStats(UNI);
REGIME = computeRegime(UNI, HIST); UNIVERSE = UNI;
current = strengthList(UNI, 25, 5);
const res = current.map(s => [s, committee(s)]);
const sc = personaScreens(UNI, 8, []);
const liquid300 = UNI.filter(s => s.ok && s.tl >= 10).sort((a, b) => b.tl - a.tl).slice(0, 300);
liquid300.forEach(s => { const v = valuation(s); s.upside = v.upside; s.fair = v.fair; }); // noktasal kayıt: adil değer yöntemi ileride test edilebilsin
const events = [];
Object.entries(NEWS).forEach(([n, v]) => { const s = UNI.find(x => x.name === n); if (!s || !s.close) return;
  (v.items || []).forEach(i => { const tg = tagsOf(i.t).map(x => x[0]); if (tg.length && NOW / 1000 - i.ts < 4 * 86400) events.push({k: n + "|" + i.ts, n, ts: i.ts, tags: tg, s: i.s, e: s.close}); }); });
({
  committee: res.map(([s, r]) => ({n: s.name, e: s.close, sc: r.score, v: [r.l.buffett.v, r.l.simons.v, r.l.livermore.v, r.l.kellogg.v, r.l.seytan.v], v2: [r.k2.makro.v, r.k2.akilli.v, r.k2.vol.v, r.k2.psiko.v]})),
  hc: res.map(([s, r]) => [s, r, highConfidence(s, r)]).filter(x => x[2].ok).map(([s, r, h]) => ({n: s.name, d: h.debate, stop: h.stop, tier: h.tier})),
  screens: Object.fromEntries(Object.entries(sc).map(([k, arr]) => [k, arr.map(([s, p]) => ({n: s.name, e: s.close, sc: p.score}))])),
  regime: REGIME && {trend: REGIME.trend, label: REGIME.label, a50: Math.round(REGIME.a50)},
  liquid: UNI.filter(s => s.close > 0 && s.volume).map(s => [s.name, s.close, s.tl]).sort((a, b) => b[2] - a[2]).slice(0, 150).map(([n, c]) => [n, c]),
  fund: liquid300.map(s => ${JSON.stringify(FUND_COLS)}.map(c => { const v = s[c]; return typeof v === "number" ? Math.round(v * 1e4) / 1e4 : v ?? null; })),
  events,
  seals: UNI.filter(s => s.ok && s.tl >= 10 && s.close > 0).sort((a, b) => b.tl - a.tl).slice(0, 300).map(s => { try { return sealRecord(s, committee(s)); } catch (e) { return null; } }).filter(x => x && x[2] >= 0),
  sealEligible: Math.min(300, UNI.filter(s => s.ok && s.tl >= 10 && s.close > 0).length),
  mtf: UNI.filter(s => s.ok && s.mtf && s.mtf.w != null && s.close > 0).map(s => [s.name, s.mtf.d == null ? null : Math.round(s.mtf.d), Math.round(s.mtf.w), s.mtf.m == null ? null : Math.round(s.mtf.m), s.close, tierId(s.mtf.d, s.mtf.w, s.mtf.m), Math.round(s.tl), s.atrPct == null ? null : +s.atrPct.toFixed(1), s.nextEarn ? Math.round((s.nextEarn * 1000 - NOW) / 864e5) : null, s.sector || null]),
  mtfEligible: UNI.filter(s => s.ok && s.tl >= 5).length,
  scans: Object.fromEntries(["haftalik", "gunluk", "aylik", "bebek", "halkaarz"].map(id => [id, runScan(id, scanDefaults(id)).list.slice(0, 60).map(s => [s.name, s.close])])),
})`, ctx);

const nowClose = Object.fromEntries(data.stocks.filter(s => s.close > 0).map(s => [s.name, s.close]));
const todaySnap = Object.fromEntries(out.liquid);
const bdays = (a, b) => { let n = 0; const d = new Date(a + "T12:00:00Z"), e = new Date(b + "T12:00:00Z");
  while (d < e) { d.setUTCDate(d.getUTCDate() + 1); const w = d.getUTCDay(); if (w !== 0 && w !== 6) n++; } return n; };
const r2 = x => Math.round(x * 100) / 100;

/* ---- geçmiş kayıtları değerlendir (karne + haber olayları aynı mantık) ---- */
function evalList(list, dateOf) {
  let n = 0;
  for (const p of list) {
    const d0 = dateOf(p); if (d0 >= date) continue;
    const s0 = snaps[d0], age = (TCAL.includes(d0) && TCAL.includes(date)) ? TCAL.indexOf(date) - TCAL.indexOf(d0) : s0 ? Object.keys(snaps).filter(k => k > d0 && k < date).length + 1 : bdays(d0, date); // kayıtlı işlem günü sayısı (tatiller sayılmaz); bugünün anlığı henüz snaps'te değil
    for (const h of [5, 10, 20]) {
      if (age < h || (p.r && p.r[h] != null) || !nowClose[p.n]) continue;
      p.r = p.r || {}; p.b = p.b || {};
      p.r[h] = r2((nowClose[p.n] / p.e - 1) * 100);
      if (s0) {
        const xs = Object.keys(s0).filter(k => todaySnap[k]).map(k => todaySnap[k] / s0[k] - 1);
        p.b[h] = xs.length ? r2(xs.reduce((a, b) => a + b, 0) / xs.length * 100) : null;
      } else p.b[h] = null;
      n++;
    }
  }
  return n;
}
const evaluated = evalList(store.picks, p => p.d) + evalList(nlog.events, p => p.d);

/* eşleştirilmiş kontrol (haber olayları): haberli hisseler büyük ve likit olduğundan "piyasa ortalamasına göre" kıyas yanıltıcıdır (ayı rejiminde büyükler zaten daha iyi gider).
   Kontrol = o gün likidite sırasında en yakın 10 komşu (o gün hiçbir etiketli haberi OLMAYANLAR); aynı h. işlem günündeki getirileri. Geçmiş olaylar da geriye dönük doldurulur. */
const evNamesByDay = {}; nlog.events.forEach(e => (evNamesByDay[e.d] = evNamesByDay[e.d] || new Set()).add(e.n));
const snapKeys = Object.keys(snaps).sort(); if (!snapKeys.includes(date)) snapKeys.push(date);
function matchedPass(list) {
  let n = 0;
  for (const p of list) {
    if (!p.r) continue; const s0 = snaps[p.d]; if (!s0) continue; const names = Object.keys(s0), i0 = names.indexOf(p.n); if (i0 < 0) continue; // likidite sırası: snapshot anahtar sırası (tl'ye göre azalan)
    const after = snapKeys.filter(k => k > p.d);
    for (const h of Object.keys(p.r)) {
      if (p.r[h] == null || (p.m && p.m[h] !== undefined)) continue;
      const dh = after[+h - 1], sh = dh ? (dh === date ? todaySnap : snaps[dh]) : null; if (!sh) continue;
      const ctrl = [];
      for (let off = 1; ctrl.length < 10 && off < names.length; off++) for (const j of [i0 - off, i0 + off]) { const nm = names[j];
        if (nm && ctrl.length < 10 && !(evNamesByDay[p.d] && evNamesByDay[p.d].has(nm)) && sh[nm] > 0 && s0[nm] > 0) ctrl.push(sh[nm] / s0[nm] - 1); }
      p.m = p.m || {}; p.m[h] = ctrl.length >= 5 ? r2(ctrl.reduce((a, b) => a + b, 0) / ctrl.length * 100) : null; n++;
    }
  }
  return n;
}
const matchedN = matchedPass(nlog.events);

/* ---- bugünün kayıtları ---- */
store.picks = store.picks.filter(p => p.d !== date);
const rec = [];
out.committee.forEach(c => rec.push({d: date, src: "komite", n: c.n, e: c.e, sc: c.sc, v: c.v, v2: c.v2}));
for (const [k, arr] of Object.entries(out.screens)) arr.forEach(c => rec.push({d: date, src: k, n: c.n, e: c.e, sc: c.sc}));
store.picks.push(...rec);
store.regime = Object.assign({}, store.regime, {[date]: out.regime});
store.updated = date;

// haber olayları (aynı habere tek kayıt)
const seen = new Set(nlog.events.map(e => e.k));
let newEv = 0;
for (const ev of out.events) if (!seen.has(ev.k)) { nlog.events.push({k: ev.k, d: date, n: ev.n, ts: ev.ts, tags: ev.tags, s: ev.s, e: ev.e}); newEv++; }
nlog.events = nlog.events.filter(e => bdays(e.d, date) <= 60 || !e.r).slice(-4000);
nlog.updated = date;

/* canlı tahmin karnesi: her gün TÜM skorlu hisselerin [ad, günlük, haftalık, aylık skor, kapanış, kurulum] kaydı.
   Sonuçlar (5/10/20 gün sonrası, piyasa ortalamasına göre) tarayıcıda bu kayıttan hesaplanır: kalibrasyon ve isabet. */
const prevDay = mlog.days.filter(x => x.d < date).slice(-1)[0];
mlog.days = mlog.days.filter(x => x.d !== date);
// veri kalitesi koruması: skorlu hisse sayısı uygun hisselerin %70'inin altındaysa (TradingView eksik veri verdi) o günün kaydı yazılmaz
if (out.mtf.length >= 0.7 * out.mtfEligible && out.mtf.length >= 200) { mlog.days.push({d: date, r: out.mtf}); slog.days = slog.days.filter(x => x.d !== date); slog.days.push({d: date, s: out.scans}); slog.days = slog.days.slice(-160); } else console.log(`Skor kaydı atlandı: ${out.mtf.length}/${out.mtfEligible} hisse (veri eksik).`);
mlog.days = mlog.days.slice(-160);
mlog.updated = date;
const liquidSet = new Set(out.liquid.slice(0, 100).map(x => x[0])), prevT = prevDay ? Object.fromEntries(prevDay.r.map(x => [x[0], x[5]])) : {};
const isLead = t => t === "uyumlu" || t === "hlider";
const newLeaders = out.mtf.filter(x => isLead(x[5]) && !isLead(prevT[x[0]]) && liquidSet.has(x[0]) && prevDay).map(x => x[0]).slice(0, 12);
/* takvim kaydı (Yale Hirsch kadro üyesi): günlük eşit ağırlıklı piyasa getirisi; haftanın günü etkisinin CANLI doğrulaması (core.js calendarLive) */
{
  // günlük eşit ağırlıklı getiri = o işlem günü / bir ÖNCEKİ İŞLEM GÜNÜ (takvimde ardışık çift). Eskiden "son kayıt"a göre hesaplanıyordu; eksik gün varsa getiri çok günü kapsıyordu.
  const sk = Object.keys(snaps).sort(); if (!sk.includes(date)) sk.push(date);
  const prevTD = d => { const i = TCAL.indexOf(d); return i > 0 ? TCAL[i - 1] : sk[sk.indexOf(d) - 1]; };
  for (const d of sk) {
    const pd = prevTD(d), ps = pd ? snaps[pd] : null, cs = d === date ? todaySnap : snaps[d]; if (!ps || !cs) continue;
    const xs = Object.keys(cs).filter(k => ps[k] > 0 && cs[k] > 0).map(k => cs[k] / ps[k] - 1);
    if (xs.length >= 50) { calLog.days = calLog.days.filter(x => x.d !== d); calLog.days.push({d, r: r2(xs.reduce((a, b) => a + b, 0) / xs.length * 100)}); }
  }
  calLog.days.sort((a, b) => a.d < b.d ? -1 : 1);
  calLog.days = calLog.days.slice(-600); calLog.updated = date;
}
snaps[date] = todaySnap;
const keep = Object.keys(snaps).sort().slice(-45);
for (const k of Object.keys(snaps)) if (!keep.includes(k)) delete snaps[k];

// noktasal temel veri: son kayıttan ≥5 gün geçtiyse yaz
fs.mkdirSync("fundamentals", {recursive: true});
const fdates = fs.readdirSync("fundamentals").filter(f => f.endsWith(".json")).map(f => f.slice(0, 10)).sort();
let fundNote = "";
if (!fdates.length || bdays(fdates[fdates.length - 1], date) >= 5) {
  fs.writeFileSync(path.join("fundamentals", date + ".json"), JSON.stringify({d: date, cols: FUND_COLS, rows: out.fund}));
  fundNote = ` | temel veri kaydı: ${out.fund.length} hisse`;
}

/* mühür karnesi: ham mühürler (düzeltme uygulanmadan) kaydedilir ki kanıt, kendi düzeltmesiyle gizlenmesin */
let sealNote = "";
sealLog.days = sealLog.days.filter(x => x.d !== date);
if (out.seals.length >= 0.8 * out.sealEligible && out.seals.length >= 100) sealLog.days.push({d: date, v: 1, r: out.seals}); else sealNote = ` | mühür kaydı atlandı: ${out.seals.length}/${out.sealEligible} hisse (veri eksik)`;
sealLog.days = sealLog.days.slice(-SEAL_KEEP); sealLog.updated = date;
ctx.__sl = sealLog.days;
const card = vm.runInContext("sealCard(__sl)", ctx); card.generated = date;
fs.writeFileSync("seal_log.json", JSON.stringify(sealLog));
fs.writeFileSync("seal_card.json", JSON.stringify(card));
fs.writeFileSync("seal_hist.json", JSON.stringify(vm.runInContext("sealHistory(__sl, 20)", ctx))); // hisse başına geçmiş mühürler ve sonuçları (Kokpit)
if (!sealNote) sealNote = ` | mühür kaydı: ${out.seals.length} hisse, karne ${card.ndays} gün`;

/* analist / serbest dolaşım kaydı (PIT; Peter Lynch kadro üyesi): TradingView geniş tablosundan (CI'da build_site.py üretir). Sonuçlar icCard ile ölçülür; oy yok. */
const AN_COLS = ["recommendation_mark", "recommendation_buy", "recommendation_sell", "price_target_1y_delta", "float_shares_percent_current"];
let anNote = "";
{
  const wide = read(path.join(SITE, "screener.json"), null);
  if (wide && wide.f && wide.names) {
    const wi = Object.fromEntries(wide.names.map((n, i) => [n, i])), rows = [];
    for (const a of out.seals) { const i = wi[a[0]]; if (i == null) continue;
      const v = AN_COLS.map(c => { const x = wide.f[c] ? wide.f[c][i] : null; return typeof x === "number" && isFinite(x) ? Math.round(x * 100) / 100 : null; });
      if (v.some(x => x != null)) rows.push([a[0], a[1], ...v]); }
    if (rows.length >= 50) { analystLog.days = analystLog.days.filter(x => x.d !== date); analystLog.days.push({d: date, v: 1, r: rows}); analystLog.days = analystLog.days.slice(-90); analystLog.updated = date;
      fs.writeFileSync("analyst_now.json", JSON.stringify({d: date, cols: AN_COLS, rows})); anNote = ` | analist/serbest dolaşım kaydı: ${rows.length} hisse`; }
    else anNote = ` | analist kaydı atlandı (${rows.length} satır)`;
  }
  ctx.__al = analystLog.days; const acard = vm.runInContext(`icCard(__al, ${JSON.stringify(AN_COLS)})`, ctx); acard.generated = date;
  fs.writeFileSync("analyst_log.json", JSON.stringify(analystLog)); fs.writeFileSync("analyst_card.json", JSON.stringify(acard));
}
fs.writeFileSync("calendar_log.json", JSON.stringify(calLog));

fs.writeFileSync("picks.json", JSON.stringify(store));
fs.writeFileSync("snapshots.json", JSON.stringify(snaps));
if (bfLog.days.length) fs.writeFileSync("backfill_log.json", JSON.stringify(bfLog));
/* kıyas evreni: karnedeki "piyasa ortalaması" = o kayıt gününde snapshots.json'daki hisselerin EŞİT AĞIRLIKLI ortalaması; her günün listesi snapshots.json'da tarihli durur */
fs.writeFileSync("kiyas_evreni.json", JSON.stringify({asof: date, yontem: "Eşit ağırlıklı: seçim gününde snapshots.json'daki her hissenin h iş günü sonraki kapanışı / seçim günü kapanışı; ortalaması kıyas getirisidir (p.b). Günlük takvim getirisi (calendar_log) bir önceki İŞLEM gününe göre hesaplanır, XU100 değildir.", n: Object.keys(todaySnap).length, hisseler: Object.keys(todaySnap), geriDoldurulanGunler: bfLog.days.map(x => x.d)}));
fs.writeFileSync("news_log.json", JSON.stringify(nlog));
fs.writeFileSync("mtf_log.json", JSON.stringify(mlog));
fs.writeFileSync("scan_log.json", JSON.stringify(slog));
publish();

const hcNames = new Set(out.hc.map(x => x.n)), strong = out.committee.filter(c => c.sc >= 3 && !hcNames.has(c.n)).map(c => c.n);
const alertLines = [];
if (out.hc.length) alertLines.push(`YÜKSEK GÜVENİLİRLİKLİ SİNYAL (masa ≥3, veto yok, haftalık lider, stop riski düşük, rakamlar doğrulandı) → ${out.hc.map(x => `${x.n} (${x.d}${x.stop != null ? `, stop olasılığı %${x.stop}` : ""})`).join("; ")}`);
if (strong.length) alertLines.push(`güçlü aday (ek teyit eksik) → ${strong.join(", ")}`);
/* "yeni lider" yalnız haftalık skordur; komite/mühür karşı çıkıyorsa (örn. CIMSA: lider ama mühür UZAK DUR) bunu AYNI satırda göster, gizleme */
const SEAL_LBL = ["KİLİTLİ", "RİSKLİ", "GÜÇLÜ AL", "AL", "UZAK DUR", "NÖTR"], sealOf = n => { const a = out.seals.find(x => x[0] === n); return a ? {l: SEAL_LBL[a[2]], s: a[3]} : null; };
if (newLeaders.length) alertLines.push(`yeni lider kurulum (haftalık skor; komite/mühür görüşü parantezde) → ${newLeaders.map(n => { const s = sealOf(n); return s ? `${n} (mühür ${s.l}${s.s <= -1 || ["UZAK DUR", "RİSKLİ", "KİLİTLİ"].includes(s.l) ? ", komite KARŞI ⚠" : ""})` : n; }).join(", ")}`);
if (alertLines.length) fs.writeFileSync("alerts.txt", `Borsa Komitesi ${date}: ` + alertLines.join(" | ") + " (yatırım tavsiyesi değildir)");
console.log(`${date}: ${rec.length} kayıt, ${evaluated} sonuç değerlendirildi, ${newEv} yeni haber olayı, güçlü aday: ${strong.length}, yeni lider: ${newLeaders.length}, skor kaydı: ${out.mtf.length} hisse, rejim: ${out.regime && out.regime.label}${fundNote}${sealNote}${anNote}${matchedN ? ` | eşleşen kontrol: ${matchedN}` : ""}`);
