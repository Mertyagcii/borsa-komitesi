#!/usr/bin/env node
/* Yarının planı + sistem sağlığı (kapanıştan sonra günde bir kez): günlük özet bildirimine (alerts.txt → GitHub bildirimi/e-posta ve Telegram) eklenir.
   İçerik: piyasa rejimi, Zaman Modeli'nin yarın açılıştaki emirleri ve stopa yakın pozisyonlar, haftalık ve günlük adaylar (stop/hedefle), tavan adayları ve dünkü tavan tahminlerinin sonucu.
   SİSTEM SAĞLIĞI: otomatik denetimler (veri sağlığı, aralık kapsaması, tavan kalibrasyonu ve tazeliği, canlı tahmin karnesi) çalışır; tetiklenen sorunlar plan_state.json'da AÇIK tutulur,
   her bildirimde "kaç gündür açık" ile listelenir ve koşul düzelince "kapandı" olarak yazılır. Böylece hata sessizce kaybolmaz.
   Kullanım: node yarin_plani.js [site] [--force] [--dry]  (--dry: dosya yazmaz, metni basar)   Eğitim amaçlıdır. */
const fs = require("fs"), path = require("path"), {load, istanbul} = require("./corectx");
const args = process.argv.slice(2), SITE = args.find(a => !a.startsWith("--")) || "site", FORCE = args.includes("--force"), DRY = args.includes("--dry");
const read = (f, d) => { for (const p of [path.join(SITE, f), f]) { try { return JSON.parse(fs.readFileSync(p, "utf8")); } catch (e) { /* sıradaki */ } } return d; };
const now = istanbul(), fmt = (v, d = 0) => v == null || !isFinite(v) ? "–" : Number(v).toLocaleString("tr-TR", {minimumFractionDigits: d, maximumFractionDigits: d});
const pc = (v, d = 0) => v == null ? "–" : "%" + fmt(v * 100, d);
const state = read("plan_state.json", null) || {last: null, issues: {}, closed: []};
const WD = ["Pazar", "Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi"];

function nextTradingDay(date) { // resmi tatil takvimi tutulmaz: hafta sonunu atlar
  const d = new Date(date + "T12:00:00Z"); do { d.setUTCDate(d.getUTCDate() + 1); } while ([0, 6].includes(d.getUTCDay()));
  return {iso: d.toISOString().slice(0, 10), name: WD[d.getUTCDay()], tr: d.toISOString().slice(8, 10) + "." + d.toISOString().slice(5, 7) + "." + d.toISOString().slice(0, 4)};
}

/* ---- sistem sağlığı: her denetim {id, text} döndürür (sorun varsa) ---- */
function healthChecks(ctx) {
  const out = [], {health, tavanToday, tavanModel, tavanLive, forecast, flive, lastTrade} = ctx;
  if (health && health.label !== "İYİ") out.push({id: "veri_sagligi", text: `Veri sağlığı ${health.label} (puan ${health.score})${(health.issues || []).length ? ": " + health.issues.slice(0, 2).join("; ") : ""}`});
  for (const h of ["5", "21"]) { const m = forecast && forecast.horizons && forecast.horizons[h]; if (m && m.cov80Recent3m != null && m.cov80Recent3m < 0.72) out.push({id: "aralik_son_donem_" + h, text: `${h} günlük aralık kapsaması son 3 ayda %${fmt(m.cov80Recent3m * 100)} (hedef %80; uyarlamalı kalibrasyon açık, izleniyor)`}); }
  const w = flive && flive.h && flive.h["5"]; if (w && w.origins >= 3 && w.c80 != null && w.c80 < 0.70) out.push({id: "canli_aralik_dar", text: `Canlı haftalık aralık karnesi %${fmt(w.c80 * 100)} (${w.origins} başlangıç; hedef %80). Not: eski yöntemle kaydedilenler; yeni kayıtlar uyarlamalı yöntemle`});
  if (tavanModel && !tavanToday) out.push({id: "tavan_gunluk_yok", text: "Tavan günlük tahmini üretilmedi (tavan_today.json yok)"});
  else if (tavanToday && lastTrade && tavanToday.asof < lastTrade) out.push({id: "tavan_bayat", text: `Tavan tahmini bayat: ${tavanToday.asof} (son işlem günü ${lastTrade})`});
  if (tavanModel && tavanModel.dataTo) { const age = (Date.parse(now.date) - Date.parse(tavanModel.dataTo)) / 864e5; if (age > 21) out.push({id: "tavan_model_eski", text: `Tavan modelinin eğitim verisi ${fmt(age)} gün eski (${tavanModel.dataTo}); haftalık yenileme çalışmadı`}); }
  const days = (tavanLive && tavanLive.days || []).filter(d => d.res && d.res.length), all = days.flatMap(d => d.res);
  for (const [lo, hi] of [[0.1, 0.2], [0.2, 0.4], [0.4, 1.01]]) { const xs = all.filter(x => x[1] >= lo && x[1] < hi); if (xs.length >= 30) { const real = xs.reduce((a, x) => a + x[2], 0) / xs.length, pred = xs.reduce((a, x) => a + x[1], 0) / xs.length; if (Math.abs(real - pred) > 0.15) out.push({id: `tavan_kalibrasyon_${lo}`, text: `Tavan kalibrasyonu bozuk: %${fmt(lo * 100)}–${fmt(Math.min(hi, 1) * 100)} bandında tahmin ${pc(pred)}, gerçekleşen ${pc(real)} (${xs.length} gözlem)`}); } }
  return out;
}
function updateIssues(found) { // açık/kapanan sorun defteri
  const ids = new Set(found.map(f => f.id)), closedNow = [];
  for (const f of found) { const s = state.issues[f.id] = state.issues[f.id] || {since: now.date}; s.last = now.date; s.text = f.text; }
  for (const id of Object.keys(state.issues)) if (!ids.has(id)) { const s = state.issues[id]; closedNow.push({id, text: s.text, since: s.since, closed: now.date}); delete state.issues[id]; }
  state.closed = [...closedNow, ...(state.closed || [])].slice(0, 15);
  return closedNow;
}
const daysOpen = since => Math.round((Date.parse(now.date) - Date.parse(since)) / 864e5) + 1;

function main() {
  const picks = read("picks.json", {picks: []}), port = read("portfolios.json", null), afterClose = !["Sat", "Sun"].includes(now.wd) && now.min >= 18 * 60 + 45;
  if (!FORCE) {
    if (!afterClose) return console.log("yarin_plani: seans kapanışı değil, atlandı");
    if (state.last === now.date) return console.log("yarin_plani: bugün zaten gönderildi");
    if (!picks.picks.some(p => p.d === now.date)) return console.log("yarin_plani: komite kaydı henüz yok (signals.js çalışmadı ya da piyasa kapalıydı), atlandı");
    if (!port || port.lastDate !== now.date) return console.log("yarin_plani: portföy motoru bugünü işlemedi, atlandı");
  }
  const C = load(SITE); if (!C) return console.log("yarin_plani: veri yok, atlandı");
  const P = C.run(`(() => {
    const sc = id => runScan(id, scanDefaults(id), {}).list.slice(0, 5).map(s => { const p = scanPlan(s); return {n: s.name, px: s.close, w: s.mtf && s.mtf.w, d: s.mtf && s.mtf.d, stop: p.stop, target: p.target, stopPct: p.stopPct}; });
    const rg = REGIME || {}, ix = rg.idx || {};
    return {regime: {label: rg.label, trend: rg.trend, last: ix.last, m50: ix.m50, m200: ix.m200}, haftalik: sc("haftalik"), gunluk: sc("gunluk"), health: dataHealth(5)};
  })()`);
  const z = port && port.p && port.p.zaman || {orders: [], pos: []}, nxt = nextTradingDay(now.date);
  const buys = (z.orders || []).filter(o => o.side === "buy"), sells = (z.orders || []).filter(o => o.side === "sell");
  const near = (z.pos || []).filter(x => x.stop && x.lastClose).map(x => ({n: x.n, d: (x.lastClose / x.stop - 1) * 100, stop: x.stop})).sort((a, b) => a.d - b.d).slice(0, 3);
  const tToday = read("tavan_today.json", null), tModel = read("tavan_model.json", null), tLive = read("tavan_live.json", {days: []}), forecast = read("forecast.json", null), flive = read("forecast_live.json", null);
  const lastTrade = (read("history.json", {}) || {}).index && read("history.json", {}).index.last;
  const band = p => ((tModel && tModel.bands) || []).find(b => p >= b.lo && p < b.hi) || null;
  // dünkü tavan tahminlerimizin sonucu (son skorlanmış gün)
  const scored = (tLive.days || []).filter(d => d.res && d.res.length).slice(-1)[0];
  let tavanKarne = "";
  if (scored) { const hi = scored.res.filter(x => x[1] >= 0.2), hit = hi.filter(x => x[2]).length, all = scored.res.filter(x => x[2]).length; tavanKarne = `Önceki tahminimizin sonucu (${scored.next}): %20+ olasılıklı ${hi.length} adaydan ${hit}'i tavan kapattı${hi.length ? ` (ort. tahmin ${pc(hi.reduce((a, x) => a + x[1], 0) / hi.length)})` : ""}; kayıtlı ${scored.res.length} adaydan toplam ${all} tavan.`; }

  const L = [];
  L.push(`📅 **YARININ PLANI: ${nxt.name} ${nxt.tr}** (bugünün kapanışına göre; tatil değilse)`);
  const rg = P.regime; L.push(`**Piyasa:** ${rg.label || "?"} rejimi${rg.last ? ` · BIST 100 ${fmt(rg.last)} (SMA50 ${fmt(rg.m50)}, SMA200 ${fmt(rg.m200)})` : ""}. ${rg.trend === "bear" ? "Ayı rejiminde skor avantajı piyasaya göredir; pozisyon küçük, stop hazır." : ""}`);
  L.push("", "**1) Zaman Modeli, yarın açılışta**");
  if (buys.length || sells.length) { buys.forEach(o => L.push(`- AL ${o.n}: tutar ≈ ${fmt(o.amount)} TL${o.stop ? `, stop ${fmt(o.stop, 2)}` : ""} (${(o.reason || "").slice(0, 90)})`)); sells.forEach(o => L.push(`- SAT ${o.n}: ${(o.reason || "").slice(0, 90)}`)); }
  else L.push("- Bekleyen emir yok.");
  if (near.length) L.push(`- Stopa en yakın pozisyonlar: ${near.map(x => `${x.n} (stopa %${fmt(x.d, 1)}, stop ${fmt(x.stop, 2)})`).join("; ")}`);
  L.push("", "**2) Haftalık liste** (ana liste; kanıt: sınırlı olumlu, stopsuz işlem yapma)");
  L.push(...(P.haftalik.length ? P.haftalik.map(s => `- ${s.n}: ${fmt(s.px, 2)} · skor H${fmt(s.w)} · stop ${fmt(s.stop, 2)} (−%${fmt(s.stopPct, 1)}) · hedef ${fmt(s.target, 2)}`) : ["- Listeye giren hisse yok."]));
  L.push("", "**3) Günlük giriş zamanlaması** (zayıf kanıt; yalnız haftalık zemini sağlam hisselerde)");
  L.push(...(P.gunluk.length ? P.gunluk.map(s => `- ${s.n}: ${fmt(s.px, 2)} · G${fmt(s.d)} / H${fmt(s.w)} · stop ${fmt(s.stop, 2)}`) : ["- Aday yok."]));
  L.push("", "**4) Tavan adayları** (bir sonraki seans; olasılık, kapanışa göre ölçülmüş; kâr kanıtı yok)");
  const cands = tToday && tToday.rows ? tToday.rows.filter(r => r.p >= 0.10).slice(0, 5) : [];
  if (!tToday) L.push("- Günlük tavan tahmini üretilmedi.");
  else if (!cands.length) L.push("- %10 üstü olasılıklı aday yok.");
  else cands.forEach(r => { const b = band(r.p); L.push(`- ${r.n}: **${pc(r.p)}** (geçmişte bu bantta ${b ? pc(b.ci[0]) + "–" + pc(b.ci[1]) : "–"})${r.streak ? ` · ${r.streak}. gün seri` : ""} · fiyat ${fmt(r.px, 2)}${b ? ` · açılış kilidi ${pc(b.lock)}, taban riski ${pc(b.taban)}` : ""}`); });
  if (tavanKarne) L.push(`- ${tavanKarne}`);
  L.push("- Tavanda alınamaz; açılıştan almak ortalamada avantaj bırakmıyor (bkz. Planlar → Tavan).");

  // sistem sağlığı ve açık sorunlar
  const found = healthChecks({health: P.health, tavanToday: tToday, tavanModel: tModel, tavanLive: tLive, forecast, flive, lastTrade});
  const closedNow = updateIssues(found);
  L.push("", "**🛠 Sistem sağlığı**");
  const open = Object.entries(state.issues);
  if (!open.length) L.push("- Otomatik denetimlerde açık sorun yok.");
  else open.forEach(([id, s]) => L.push(`- ⚠ ${s.text} · ${daysOpen(s.since)}. gündür açık`));
  closedNow.forEach(c => L.push(`- ✅ Kapandı: ${c.text} (${c.since} → ${c.closed})`));
  L.push("", `Ayrıntı ve senaryolar: https://mertyagcii.github.io/borsa-komitesi/#plan`);
  let text = L.join("\n");
  if (text.length > 3300) text = text.slice(0, 3250) + "\n… (devamı sitede)";
  if (DRY) return console.log(text);
  const prev = fs.existsSync("alerts.txt") ? fs.readFileSync("alerts.txt", "utf8").trim() : "";
  fs.writeFileSync("alerts.txt", (prev ? prev + "\n\n" : `Borsa Komitesi ${now.date}\n\n`) + text);
  /* açılış öncesi güncelleme (sabah_guncelleme.js) bu plana göre yeni haberleri arar: plandaki ve eldeki hisseler, plan yazıldığı an */
  state.plan = {for: nxt.iso, at: Math.floor(Date.now() / 1000), names: {zaman: [...new Set(buys.concat(sells).map(o => o.n))], pozisyon: (z.pos || []).map(x => x.n), haftalik: P.haftalik.map(s => s.n), gunluk: P.gunluk.map(s => s.n), tavan: cands.map(r => r.n)}};
  state.last = now.date; fs.writeFileSync("plan_state.json", JSON.stringify(state));
  console.log(`yarin_plani: ${now.date} → ${nxt.iso} planı eklendi (${text.length} karakter), açık sorun ${open.length}, kapanan ${closedNow.length}`);
}
main();
