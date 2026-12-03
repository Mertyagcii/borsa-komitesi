#!/usr/bin/env node
/* Tavan tetik kaydı (kapanış sonrası günde bir kez; tavan_daily.py'dan ÖNCE çalışır): haber/KAP başlıklarından son 2 günün olay türlerini (bedelsiz, ihale, özel durum, devre kesici ...)
   hisse bazında tavan_olay_today.json'a yazar ve tavan_olay_log.json'a ekler. Neden: tavan serisi başlamadan önceki tetikleyicinin (KAP) fiyat/hacim verisinde görünmediği ölçüldü; geçmiş KAP
   verisi yok, bu yüzden tetik CANLI biriktirilir ve tavan öncesi karnesinde olaylı/olaysız isabet oranı karşılaştırılır (tavan_daily.py rows[].ev, tavan_onset_live.json).
   Kapsam: NEWS yalnız ~150 likit hisse (Google Haberler); kural tabanlı anahtar kelime sınıflandırma (guards.js KAP_EVENTS). Kullanım: node tavan_olay.js [site] [--force] */
const fs = require("fs"), path = require("path");

function main() {
  const {load} = require("./corectx");
  const args = process.argv.slice(2), SITE = args.find(a => !a.startsWith("--")) || "site";
  let hist = null; try { hist = JSON.parse(fs.readFileSync(path.join(SITE, "history.json"), "utf8")); } catch (e) { /* yok */ }
  const day = hist && hist.index && hist.index.last;
  if (!day) return console.log("tavan_olay: history yok, atlandı");
  const C = load(SITE); if (!C) return console.log("tavan_olay: veri yok");
  C.run(fs.readFileSync(path.join(__dirname, "guards.js"), "utf8"));
  const res = C.run(`(() => { const out = {}; let covered = 0;
    for (const n of Object.keys(NEWS || {})) { covered++; const ev = kapEvents(n, Date.now(), 2).map(e => ({id: e.id, dir: e.dir, kap: e.kap, t: String(e.t).slice(0, 90)})); if (ev.length) out[n] = ev; }
    return {out, covered}; })()`);
  let log = {days: []}; try { log = JSON.parse(fs.readFileSync("tavan_olay_log.json", "utf8")); } catch (e) { /* yok */ }
  const slim = {}; for (const [n, ev] of Object.entries(res.out)) slim[n] = [...new Set(ev.map(e => e.id))];
  log.days = (log.days || []).filter(d => d.d !== day).concat([{d: day, covered: res.covered, ev: slim}]).slice(-250);
  fs.writeFileSync("tavan_olay_log.json", JSON.stringify(log));
  fs.writeFileSync("tavan_olay_today.json", JSON.stringify({asof: day, covered: res.covered, ev: res.out}));
  if (path.resolve(SITE) !== path.resolve(".")) for (const f of ["tavan_olay_today.json"]) fs.copyFileSync(f, path.join(SITE, f));
  console.log(`tavan_olay: ${day} kapsam ${res.covered} hisse, olaylı ${Object.keys(res.out).length}`);
}
if (require.main === module) main();
