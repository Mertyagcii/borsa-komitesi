/* sabah_guncelleme.js: açılış öncesi güncelleme metni (saf biçimleme, sentetik). run_tests.py çağırır (node tests/sabah_test.js). */
const {compose} = require("../sabah_guncelleme.js");
const errs = [];
const plan = {for: "2026-12-03", at: 1, names: {zaman: ["AAA"], pozisyon: ["BBB", "AAA"], haftalik: ["CCC", "DDD"], gunluk: [], tavan: ["EEE"]}};
const found = {
  AAA: {events: [{label: "Tedbir/işlem yasağı/iflas türü", dir: -1, sev: true, t: "AAA hakkında işlem yasağı kararı", kap: true}], heads: []},
  BBB: {events: [], heads: []},
  CCC: {events: [{label: "Temettü", dir: 1, sev: false, t: "CCC temettü dağıtım kararı", kap: true}], heads: []},
  DDD: {events: [], heads: [{t: "DDD ile ilgili genel haber başlığı", p: "reuters"}]},
  EEE: {events: [], heads: []}};
const t = compose(plan, found, 120, "2026-12-03");
if (!/AÇILIŞ ÖNCESİ GÜNCELLEME: Perşembe 03\.12\.2026/.test(t)) errs.push("başlık/gün adı hatalı");
if (!/\*\*AAA\*\* \(Zaman Modeli emri, eldeki pozisyon\)/.test(t)) errs.push("hisse birden çok gruptan geliyorsa hepsi yazılmalı");
if (!/AĞIR\)?: "AAA hakkında işlem yasağı/.test(t) || !/açılışta alma\/yeniden değerlendir/.test(t)) errs.push("ağır olumsuz olay için uyarı ve aksiyon yok");
if (!/olumlu: açılışta yukarı boşluk/.test(t) || !/kovalamayın/.test(t)) errs.push("olumlu olay için boşluk uyarısı yok");
if (!/yeni başlık \(sınıflanmadı\)/.test(t)) errs.push("sınıflanmayan yeni başlık gösterilmeli");
if (t.indexOf("**AAA**") > t.indexOf("**CCC**")) errs.push("olumsuz/ağır olay olumludan önce sıralanmalı");
if (!/Yeni haber görünmeyen plan hisseleri: .*BBB.*EEE|Yeni haber görünmeyen plan hisseleri: .*EEE.*BBB/.test(t)) errs.push("haber görünmeyen hisseler listelenmeli");
if (!/yalnız likit 120 hisse/.test(t) || !/demek değildir/.test(t)) errs.push("haber kapsamı sınırı açıkça yazılmalı");
if (/NaN|undefined/.test(t)) errs.push("NaN/undefined");
const q = compose(plan, {AAA: {events: [], heads: []}}, 100, "2026-12-03");
if (!/Plandaki hisselerde yeni sınıflandırılmış gelişme yok/.test(q) || /Yeni gelişme olan plan hisseleri/.test(q)) errs.push("gelişme yokken sakin mesaj verilmeli");
console.log(JSON.stringify({errs}));
process.exit(errs.length ? 1 : 0);
