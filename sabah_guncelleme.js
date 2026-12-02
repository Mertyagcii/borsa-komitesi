#!/usr/bin/env node
/* Açılış öncesi güncelleme (hafta içi 08:30-10:00 TR, günde bir kez): dünkü "yarının planı" yazıldığından beri gelen haberleri (KAP/aracı kurum/Reuters başlıkları; news.json her çalışmada yenilenir,
   gece de ~30 dakikada bir) plandaki hisselerde (Zaman Modeli emirleri, eldeki pozisyonlar, haftalık/günlük liste, tavan adayları) arar ve ayrı bir bildirim olarak gönderir.
   Neden: plan seanstan hemen sonra yazılır; gece açıklanan KAP bildirimi açılışı etkileyebilir. Bu betik değişiklikleri açılıştan önce haber verir.
   SINIRLAR: haber yalnız likit ~100-150 hisse için çekilir (küçük/tavan hisselerinde çoğu zaman veri yok); kaynak Google Haberler üzerinden (KAP API'sine erişilemiyor, gecikme dakikalar-saatler);
   sınıflandırma anahtar kelimelidir (guards.js KAP_EVENTS). Zaman Modeli'nin açılış emirleri 10:15 sonrasında Şüpheci Denetçi ile haberlere göre ayrıca yeniden denetlenir.
   Kullanım: node sabah_guncelleme.js [site] [--force] [--dry]   Eğitim amaçlıdır. */
const fs = require("fs"), path = require("path");
const WD = ["Pazar", "Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi"];
const GROUPS = [["zaman", "Zaman Modeli emri"], ["pozisyon", "eldeki pozisyon"], ["haftalik", "haftalık liste"], ["gunluk", "günlük liste"], ["tavan", "tavan adayı"]];
const trunc = (s, n) => (s || "").length > n ? s.slice(0, n - 1) + "…" : (s || "");

/* saf biçimleme (test edilir): found = {HİSSE: {events: [{label, dir, sev, t, kap}], heads: [{t, p}]}}, covered = haberi çekilen hisse sayısı */
function compose(plan, found, covered, dateIso) {
  const d = new Date(dateIso + "T12:00:00Z"), where = {};
  for (const [g, label] of GROUPS) for (const n of (plan.names[g] || [])) (where[n] = where[n] || []).push(label);
  const action = e => e.sev || e.dir < 0 ? "açılışta alma/yeniden değerlendir (olumsuz ya da ağır gelişme)" : e.dir > 0 ? "olumlu: açılışta yukarı boşluk olabilir, kovalamayın" : "yönü başlıktan okunamadı, bildirimi inceleyin";
  const hit = [], quiet = [];
  for (const n of Object.keys(where)) {
    const f = found[n];
    if (f && (f.events.length || f.heads.length)) hit.push(n); else quiet.push(n);
  }
  const L = [`🌅 **AÇILIŞ ÖNCESİ GÜNCELLEME: ${WD[d.getUTCDay()]} ${dateIso.slice(8, 10)}.${dateIso.slice(5, 7)}.${dateIso.slice(0, 4)}** (dünkü plan yazıldığından beri)`,
    `Haber kapsamı: yalnız likit ${covered} hisse (Google Haberler üzerinden KAP/aracı kurum/Reuters; gecikme dakikalar-saatler). Küçük hisselerde ve tavan adaylarında haber verisi çoğu zaman yoktur: "yeni gelişme yok" demek "gelişme yok" demek değildir.`];
  const sev = n => (found[n].events.some(e => e.sev || e.dir < 0) ? 0 : found[n].events.length ? 1 : 2);
  hit.sort((a, b) => sev(a) - sev(b));
  if (hit.length) {
    L.push("", "⚠ **Yeni gelişme olan plan hisseleri**");
    for (const n of hit) {
      const f = found[n];
      L.push(`- **${n}** (${where[n].join(", ")})`);
      f.events.slice(0, 2).forEach(e => L.push(`  · ${e.kap ? "KAP" : "haber"} · ${e.label}${e.sev ? " (AĞIR)" : ""}: "${trunc(e.t, 110)}" → ${action(e)}`));
      if (!f.events.length) f.heads.slice(0, 2).forEach(h => L.push(`  · yeni başlık (sınıflanmadı): "${trunc(h.t, 110)}"`));
    }
  } else L.push("", "✅ Plandaki hisselerde yeni sınıflandırılmış gelişme yok.");
  if (hit.length && quiet.length) L.push("", `Yeni haber görünmeyen plan hisseleri: ${quiet.slice(0, 18).join(", ")}${quiet.length > 18 ? " …" : ""}`);
  L.push("", "Zaman Modeli'nin açılış emirleri 10:15 sonrasında Şüpheci Denetçi tarafından haberlere göre yeniden denetlenir. Eğitim amaçlıdır, yatırım tavsiyesi değildir.");
  return L.join("\n");
}

function main() {
  const {load, istanbul} = require("./corectx");
  const args = process.argv.slice(2), SITE = args.find(a => !a.startsWith("--")) || "site", FORCE = args.includes("--force"), DRY = args.includes("--dry");
  const now = istanbul();
  let state = {}; try { state = JSON.parse(fs.readFileSync("plan_state.json", "utf8")); } catch (e) { /* yok */ }
  if (!FORCE) {
    if (["Sat", "Sun"].includes(now.wd) || now.min < 8 * 60 + 30 || now.min >= 10 * 60) return console.log("sabah_guncelleme: pencere dışı (hafta içi 08:30-10:00), atlandı");
    if (state.morning === now.date) return console.log("sabah_guncelleme: bugün zaten gönderildi");
    if (!state.plan || state.plan.for !== now.date) return console.log("sabah_guncelleme: bugün için yazılmış plan yok (dün plan çıkmadı ya da tatil), atlandı");
  }
  if (!state.plan) return console.log("sabah_guncelleme: plan yok");
  const C = load(SITE); if (!C) return console.log("sabah_guncelleme: veri yok");
  C.run(fs.readFileSync(path.join(__dirname, "guards.js"), "utf8")); // KAP sınıflandırıcısı (kapEvents) guards.js'te; corectx yalnız core.js'i yükler
  const names = [...new Set(Object.values(state.plan.names).flat())], since = state.plan.at;
  const found = C.run(`(() => {
    const names = ${JSON.stringify(names)}, since = ${since}, out = {};
    for (const n of names) {
      const ev = kapEvents(n, Date.now(), 3).filter(e => e.ts > since).map(e => ({label: e.label, dir: e.dir, sev: e.sev, t: e.t, kap: e.kap}));
      const nw = NEWS && NEWS[n] && NEWS[n].items ? NEWS[n].items.filter(i => i.ts > since).map(i => ({t: i.t, p: i.p})) : [];
      out[n] = {events: ev, heads: nw};
    }
    return {out, covered: NEWS ? Object.keys(NEWS).length : 0};
  })()`);
  const text = compose(state.plan, found.out, found.covered, now.date);
  if (DRY) return console.log(text);
  fs.writeFileSync("sabah.txt", text);
  state.morning = now.date; fs.writeFileSync("plan_state.json", JSON.stringify(state));
  const n = Object.values(found.out).filter(f => f.events.length || f.heads.length).length;
  console.log(`sabah_guncelleme: ${now.date} ${names.length} hisse tarandı, yeni gelişme olan: ${n}`);
}
if (require.main === module) main(); else module.exports = {compose};
