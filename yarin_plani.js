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

/* Olasılık konisinden (forecast.json: f = [q10,q25,q50,q75,q90 (%), P(>%10 kayıp), P(>%10 kazanç), P(yukarı)]) eşik olasılıkları: parçalı doğrusal KDF (monoton), uçlarda kuyruk sabitlenir.
   Olasılıklar TÜM hisselerde aynı yön oranından ve hissenin kendi oynaklığından gelir; hisseye özel yön iddiası değildir. */
function coneProb(f) {
  if (!f || f.length < 8) return null;
  const pts = [[-10, f[5]], [f[0], 0.10], [f[1], 0.25], [f[2], 0.50], [f[3], 0.75], [f[4], 0.90], [10, 1 - f[6]]].sort((a, b) => a[0] - b[0]);
  for (let i = 1; i < pts.length; i++) pts[i][1] = Math.max(pts[i][1], pts[i - 1][1]);   // monotonluk
  const cdf = x => { if (x <= pts[0][0]) return pts[0][1]; if (x >= pts[pts.length - 1][0]) return pts[pts.length - 1][1];
    for (let i = 1; i < pts.length; i++) if (x <= pts[i][0]) { const [x0, y0] = pts[i - 1], [x1, y1] = pts[i]; return x1 === x0 ? y1 : y0 + (y1 - y0) * (x - x0) / (x1 - x0); } return 1; };
  return {up: f[7], down: 1 - f[7], gt5: 1 - cdf(5), lt5: cdf(-5), lt10: f[5], gt10: f[6], lo: f[0], hi: f[4], med: f[2]};
}
const sp = (v, d = 1) => (v > 0 ? "+" : v < 0 ? "−" : "") + "%" + fmt(Math.abs(v), d);
const probLine = (f, h) => { const c = coneProb(f); if (!c) return `    ↑↓ olasılık konisi yok (fiyat geçmişi kısa ya da tahmin evreninde değil): yukarı/aşağı olasılığı hesaplanamadı`; const up = Math.round(c.up * 100); return `    ↑ %${up} / ↓ %${100 - up} (${h}g, ortak yön oranı: hisseye özel değil) · ≥+%5: %${fmt(c.gt5 * 100)} · ≤−%5: %${fmt(c.lt5 * 100)} · %10+ kayıp: %${fmt(c.lt10 * 100)} · %80 aralık ${sp(c.lo)} … ${sp(c.hi)}`; };
const EV_LAB = {bedelsiz: "bedelsiz haberi", ihale: "ihale/sözleşme haberi", ozel_durum: "özel durum açıklaması", devre_kesici: "devre kesici", pay_ihrac: "pay ihracı", temettu: "temettü", geri_alim: "geri alım", bilanco: "bilanço", dava: "dava/ceza", pay_satis: "pay satışı", bedelli: "bedelli artırım", tedbir: "tedbir/işlem yasağı"};
const evText = ev => ev && ev.length ? ev.map(i => EV_LAB[i] || i).join(", ") : null;
/* Yarınki tavan (tavan_model.json bandı): alınabilirlik ve senaryo. Alış emri açılıştan önce verilir; kilit açılışta tavanda başlarsa emir DOLMAZ. */
const tavanScenario = (r, b) => !b ? null : `    senaryo: tavan kapatma ${pc(r.p)} (bu bantta gerçekleşen ${pc(b.ci[0])}–${pc(b.ci[1])}); açılışta tavan kilidi ${pc(b.lock)} (emir dolmaz); açılış boşluğu ort. ${sp(b.gap, 1)}, açılıştan kapanışa ort. ${sp(b.oc, 1)}; tavan KAPATAMAZSA ortalama ${sp(b.cc_miss, 1)}, taban ${pc(b.taban)}`;
/* Tavan ÖNCESİ (3 işlem günü): tavan_onset.json bandından senaryo. 'tr' = ertesi açılıştan 3. gün kapanışına ortalama (kilitsizler, maliyet hariç). */
const onsetScenario = (r, b) => !b ? null : `    senaryo: 3 işlem günü içinde tavan ${pc(r.p)} (bu bantta gerçekleşen ${pc(b.ci[0])}–${pc(b.ci[1])}); gelirse günü: 1.gün %${fmt(b.d1 * 100)} / 2.gün %${fmt(b.d2 * 100)} / 3.gün %${fmt(b.d3 * 100)}; gelirse açılıştan 3. gün kapanışa ort. ${sp(b.trHit, 1)}, gelmezse ${sp(b.trMiss, 1)} (en kötü %10 dilim ${sp(b.p10, 1)}); bu banttaki "aç-al, 3 gün tut" ortalaması ${sp(b.tr, 1)}, kazanan %${fmt(b.win * 100)}`;
const cmText = c => c ? `komite ${c.l} (${c.s})${c.s <= -1 ? " ⚠ KARŞI" : ""}` : null;

function nextTradingDay(date) { // resmi tatil takvimi tutulmaz: hafta sonunu atlar
  const d = new Date(date + "T12:00:00Z"); do { d.setUTCDate(d.getUTCDate() + 1); } while ([0, 6].includes(d.getUTCDay()));
  return {iso: d.toISOString().slice(0, 10), name: WD[d.getUTCDay()], tr: d.toISOString().slice(8, 10) + "." + d.toISOString().slice(5, 7) + "." + d.toISOString().slice(0, 4)};
}

/* ---- sistem sağlığı: her denetim {id, text} döndürür (sorun varsa) ---- */
function healthChecks(ctx) {
  const out = [], {health, tavanToday, tavanModel, tavanLive, forecast, flive, lastTrade, liveSum} = ctx;
  /* haftalık adaylar: mutlak getiri negatif ve "piyasayı yenme" oynaklık eşleşmeli ölçüde kayboluyorsa avantaj büyük ölçüde düşük oynaklıktandır (CIMSA vakası) */
  const lh = liveSum && liveSum.haftalik10; if (lh && lh.n >= 60 && lh.abs < 0) out.push({id: "haftalik_mutlak_negatif", text: `Haftalık adaylar canlıda MUTLAK kaybettirdi (10 gün ort. ${fmt(lh.abs, 1)}%, yükselen %${fmt(lh.up)}); "piyasayı yendi" genel ortalamaya göre +${fmt(lh.gen, 1)}%, oynaklık eşleşmeli kontrole göre ${lh.mat > 0 ? "+" : ""}${fmt(lh.mat, 1)}% (isabet %${fmt(lh.matHit)}): avantajın büyük kısmı düşük oynaklıktan`});
  if (health && health.label !== "İYİ") out.push({id: "veri_sagligi", text: `Veri sağlığı ${health.label} (puan ${health.score})${(health.issues || []).length ? ": " + health.issues.slice(0, 2).join("; ") : ""}`});
  for (const h of ["5", "21"]) { const m = forecast && forecast.horizons && forecast.horizons[h]; if (m && m.cov80Recent3m != null && m.cov80Recent3m < 0.72) out.push({id: "aralik_son_donem_" + h, text: `${h} günlük aralık kapsaması son 3 ayda %${fmt(m.cov80Recent3m * 100)} (hedef %80; uyarlamalı kalibrasyon açık, izleniyor)`}); }
  const w = flive && flive.h && flive.h["5"]; if (w && w.origins >= 3 && w.c80 != null && w.c80 < 0.70) out.push({id: "canli_aralik_dar", text: `Canlı haftalık aralık karnesi %${fmt(w.c80 * 100)} (${w.origins} başlangıç; hedef %80). Not: eski yöntemle kaydedilenler; yeni kayıtlar uyarlamalı yöntemle`});
  if (tavanModel && !tavanToday) out.push({id: "tavan_gunluk_yok", text: "Tavan günlük tahmini üretilmedi (tavan_today.json yok)"});
  else if (tavanToday && lastTrade && tavanToday.asof < lastTrade) out.push({id: "tavan_bayat", text: `Tavan tahmini bayat: ${tavanToday.asof} (son işlem günü ${lastTrade})`});
  if (tavanModel && tavanModel.dataTo) { const age = (Date.parse(now.date) - Date.parse(tavanModel.dataTo)) / 864e5; if (age > 21) out.push({id: "tavan_model_eski", text: `Tavan modelinin eğitim verisi ${fmt(age)} gün eski (${tavanModel.dataTo}); haftalık yenileme çalışmadı`}); }
  const days = (tavanLive && tavanLive.days || []).filter(d => d.res && d.res.length), all = days.flatMap(d => d.res);
  for (const [lo, hi] of [[0.1, 0.2], [0.2, 0.4], [0.4, 1.01]]) { const xs = all.filter(x => x[1] >= lo && x[1] < hi); if (xs.length >= 30) { const real = xs.reduce((a, x) => a + x[2], 0) / xs.length, pred = xs.reduce((a, x) => a + x[1], 0) / xs.length; if (Math.abs(real - pred) > 0.15) out.push({id: `tavan_kalibrasyon_${lo}`, text: `Tavan kalibrasyonu bozuk: %${fmt(lo * 100)}–${fmt(Math.min(hi, 1) * 100)} bandında tahmin ${pc(pred)}, gerçekleşen ${pc(real)} (${xs.length} gözlem)`}); } }
  /* tavan ÖNCESİ model: tazelik ve canlı kalibrasyon (3 günlük pencere sonuçları) */
  const {onsetToday, onsetModel, onsetLive} = ctx;
  if (onsetModel && !onsetToday) out.push({id: "onset_gunluk_yok", text: "Tavan öncesi günlük tahmin üretilmedi (tavan_onset_today.json yok)"});
  else if (onsetToday && lastTrade && onsetToday.asof < lastTrade) out.push({id: "onset_bayat", text: `Tavan öncesi tahmin bayat: ${onsetToday.asof} (son işlem günü ${lastTrade})`});
  if (onsetModel && onsetModel.dataTo) { const age = (Date.parse(now.date) - Date.parse(onsetModel.dataTo)) / 864e5; if (age > 21) out.push({id: "onset_model_eski", text: `Tavan öncesi modelin eğitim verisi ${fmt(age)} gün eski (${onsetModel.dataTo})`}); }
  const oall = ((onsetLive && onsetLive.days) || []).filter(d => d.res && d.res.length).flatMap(d => d.res);
  for (const [lo, hi] of [[0.12, 0.22], [0.22, 1.01]]) { const xs = oall.filter(x => x[1] >= lo && x[1] < hi); if (xs.length >= 40) { const real = xs.filter(x => x[2] > 0).length / xs.length, pred = xs.reduce((a, x) => a + x[1], 0) / xs.length; if (Math.abs(real - pred) > 0.10) out.push({id: `onset_kalibrasyon_${lo}`, text: `Tavan öncesi kalibrasyon bozuk: %${fmt(lo * 100)}–${fmt(Math.min(hi, 1) * 100)} bandında tahmin ${pc(pred)}, gerçekleşen ${pc(real)} (${xs.length} gözlem)`}); } }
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

/* ---- Doğruluk karnesi: tüm tahmin ailelerinin CANLI (kayıttan sonra gerçekleşen) sonucu tek tabloda. Hüküm kuralı sabittir (örnek < 30: yetersiz; fazla getiri > +0,3 puan ve piyasayı yenme >= %52: tutuyor;
   < −0,3 puan: tutmuyor; arası: ayırt etmiyor). Dönem rejimi ve örnek büyüklüğü her satırda yazılır: kısa ve tek rejimli örnekten kalıcı sonuç çıkarılmaz. ---- */
/* ---- Kısa e-posta: her iddia YANINDA ölçülmüş gerçeklik payıyla; kanıtsız iddia (yön) yalnız "kanıt yok" notuyla. Ayrıntı sitede (Planlar). ---- */
const SB_LAB = {komite5: "Komite 5g", komite10: "Komite 10g", simons10: "Simons 10g", buffett10: "Buffett 10g", livermore10: "Livermore 10g", uzak_dur: "\"Uzak dur\" etiketi", haber5: "Haber olayları 5g", haber10: "Haber olayları 10g", aralik5: "5g fiyat aralığı", tavan_devam: "Tavan devamı", tavan_onset: "Tavan öncesi", yon_d: "Risk iddiası (≥%85)", yon_f: "Aralık iddiası (≥%80)", yon_a: "Piyasayı yenme olasılığı en yüksek 5", gunici_dusuk: "Gün içi zayıf görünüm (p≤%40)", gunici_fark: "Gün içi en güçlü 5 − en zayıf 5"};
function sbBrief(sb) {
  const good = [], bad = [], wait = [], gv = v => v === "tutuyor" || v === "tutuyor (kanıt var)" || v === "kalibre" || v === "tutuyor (hedef üstü, kalibre)";
  for (const r of sb) {
    const lab = SB_LAB[r.id] || r.text, m = r.real != null && r.pred != null ? `gerçek %${fmt(r.real * 100)} / iddia %${fmt(r.pred * 100)}` : r.id === "aralik5" ? `kapsama %${fmt(r.real * 100)} / hedef %80` : r.id === "uzak_dur" ? `isabet %${fmt(r.real * 100)}` : `${r.ex > 0 ? "+" : "−"}${fmt(Math.abs(r.ex), 1)} puan`;
    (r.v === "yetersiz örnek" || /^yetersiz/.test(r.v) ? wait : gv(r.v) ? good : bad).push(`${lab} (${m}, n=${r.n})`);
  }
  return {good, bad, wait};
}
/* Emir için olasılıklı fiyat senaryosu (5 işlem günü): yükseliş olasılığı, medyan ve %80 aralık FİYAT olarak, eşik olasılıkları, stop mesafesi.
   Yön olasılığı tüm hisselerde ortak yön oranından geldiği için 45-55 bandında "yön avantajı kanıtsız" yazılır: kullanıcı sayıyı fikir sanmasın. */
function priceScenario(o, cone, px) {
  if (!px) return null;
  if (!cone) return `  ↳ ${o.n} 5 işlem günü: olasılık konisi yok (tahmin evreninde değil ya da fiyat geçmişi kısa): yükseliş olasılığı ve fiyat aralığı hesaplanamadı`;
  const P = x => fmt(px * (1 + x / 100), 2), up = Math.round(cone.up * 100), weak = up >= 45 && up <= 55;
  const stop = o.stop ? ` · stop ${fmt(o.stop, 2)} (${sp((o.stop / px - 1) * 100, 1)})` : "";
  return `  ↳ ${o.n} 5 işlem günü: ↑ %${up} / ↓ %${100 - up}${weak ? " (yön avantajı kanıtsız, yazı-tura düzeyi)" : ""} · medyan ${P(cone.med)} TL · %80 aralık ${P(cone.lo)}–${P(cone.hi)} TL (${sp(cone.lo, 1)} … ${sp(cone.hi, 1)}) · ≥+%5: %${fmt(cone.gt5 * 100)} · ≤−%5: %${fmt(cone.lt5 * 100)}${stop}`;
}
/* Giriş zamanlaması (gunici_model): ertesi gün AÇILIŞTAN KAPANIŞA yükseliş olasılığı ve geçmişte bu dilimdeki gerçek sonuç. Temel oran ~%43 (açılış kapanıştan ortalamada pahalı).
   Güç uçlarda: en zayıf dilimde açılıştan almak ortalamada kaybettirdi; öneri sadece GİRİŞ ZAMANI (kapanışa yakın almayı düşün), yön iddiası değildir. */
function timingLine(o, gun) {
  const r = gun && gun.rows && gun.rows.find(x => x.n === o.n), m = gun && gun.model;
  if (!r || !m || !m.deciles) return null;
  const q = Math.min(9, Math.floor((r.rk - 1) / gun.n * 10)), d = m.deciles[q] || {}, up = Math.round(r.p * 100), base = Math.round(((m.wf && m.wf.base) || 0.435) * 100);
  const tag = q <= 1 ? " · ⚠ gün içi zayıf görünüm: açılışta almak yerine kapanışa yakın almayı düşün" : q >= 8 ? " · açılış girişi uygun görünüyor" : " · nötr";
  return `  ↳ ${o.n} giriş zamanlaması (yarın açılış→kapanış): yükseliş %${up} (temel %${base}; evrende ${r.rk}/${gun.n}. sıra, dilim ${q + 1}/10, 1 = en zayıf) · geçmişte bu dilimde yükseliş %${fmt(d.up * 100)}, ort. ${sp(d.avg, 2)}${tag}`;
}
function composeShort(c) {
  const S = [], pc0 = v => v == null ? "–" : "%" + fmt(v * 100);
  S.push(`📅 **Yarının planı: ${c.nxt.name} ${c.nxt.tr}** · piyasa: ${c.rg.label || "?"}${c.rg.last ? ` (BIST 100 ${fmt(c.rg.last)})` : ""}${c.rg.trend === "bear" ? " · pozisyon küçük, stop hazır" : ""}`);
  const ord = c.buys.map(o => `AL ${o.n} ≈ ${fmt(o.amount)} TL${o.stop ? ` (stop ${fmt(o.stop, 2)})` : ""}${c.cm && c.cm[o.n] && c.cm[o.n].s <= -1 ? " ⚠ komite karşı" : ""}`).concat(c.sells.map(o => `SAT ${o.n}`));
  S.push(`**Açılış emirleri** (sanal Zaman Modeli portföyü; öneri değil, kanıt zayıf): ${ord.length ? ord.join(" · ") : "yok"}${c.near.length ? ` · stopa yakın: ${c.near.map(x => `${x.n} %${fmt(x.d, 1)}`).join(", ")}` : ""}`);
  (c.buys || []).forEach(o => { const l = priceScenario(o, c.cone && c.cone[o.n], c.px && c.px[o.n]); if (l) S.push(l); const tl = timingLine(o, c.gun); if (tl) S.push(tl); });
  if (c.yMod && c.yTod) {
    const d85 = ((c.yMod.claims || {}).D || []).find(x => x.thr === 0.85), f80 = ((c.yMod.claims || {}).F || []).find(x => x.thr === 0.80);
    S.push(`**Kanıtlı ifadeler** (5 işlem günü; yön değil, kayıp/aralık) · geçmiş isabet: düşmez %${fmt(d85 ? d85.real * 100 : null)}, ±%8 içinde %${fmt(f80 ? f80.real * 100 : null)}`);
    c.safe.forEach(r => S.push(`- ${r.n}: ±%8 içinde ${pc0(r.pF)} · %5'ten fazla düşmez ${pc0(r.pD)} (piyasayı yenme ${pc0(r.pA)})`));
  }
  const tl = c.tavanLive, ol = c.onsetLive;
  S.push(`**Tavan** (kanıt: ${tl && tl.real != null && tl.n >= 30 && tl.real < tl.pred - 0.07 ? "zayıf, model fazla iddialı" : "sınırlı"})`);
  if (c.cands.length) S.push(`- Yarın tavan kapatma (seri sürenler): ${c.cands.map(r => `${r.n} ${pc0(r.p)}`).join(", ")} · açılışta kilit riski ${c.lock != null ? pc0(c.lock) : "–"} (emir dolmaz)${tl && tl.n ? ` · canlı gerçekleşen ${pc0(tl.real)} (iddia ${pc0(tl.pred)}, n=${tl.n})` : ""}`);
  if (c.oc.length) S.push(`- 3 günde başlayabilir (seri yok): ${c.oc.map(r => `${r.n} ${pc0(r.p)}${r.tl < 30 ? "⚠" : ""}`).join(", ")} · gelirse ort. ${c.ob ? sp(c.ob.trHit, 0) : "–"}, gelmezse ${c.ob ? sp(c.ob.trMiss, 0) : "–"}; aç-al-3g-tut ort. ${c.ob ? sp(c.ob.tr, 1) : "–"} (kumar profili)${ol && ol.n ? ` · canlı gerçekleşen ${pc0(ol.real)} (iddia ${pc0(ol.pred)}, n=${ol.n})` : " · canlı sonuç henüz yok"}`);
  if (c.listLine) S.push(`**Haftalık/günlük liste** (yön iddiası YOK): ${c.listLine}`);
  const b = sbBrief(c.sb);
  S.push("**📊 Canlı karne** (iddia → ölçülen gerçeklik)");
  if (b.good.length) S.push(`✅ Tutan: ${b.good.join("; ")}`);
  if (b.bad.length) S.push(`⚠ Tutmayan/zayıf: ${b.bad.join("; ")}`);
  if (b.wait.length) S.push(`⏳ Sonuç bekleyen: ${b.wait.join("; ")}`);
  S.push(c.open.length ? `**🛠 Sistem:** ${c.open.length} açık sorun · ${c.open.slice(0, 2).map(s => { const x = s.text.length > 85 ? s.text.slice(0, 85).replace(/\s+\S*$/, "") + "…" : s.text; return x; }).join(" | ")}${c.closedNow.length ? ` · ✅ ${c.closedNow.length} kapandı` : ""}` : `**🛠 Sistem:** açık sorun yok${c.closedNow.length ? ` · ✅ ${c.closedNow.length} kapandı` : ""}`);
  /* ters giden senaryolar: ders.py (ders_defteri.json) otomatik neden analizi */
  const dd = c.ders;
  if (dd) {
    const ln = [];
    for (const t of (dd.tersler || []).slice(0, 2)) ln.push(`- ${t.label} (${t.gun} tahmini): ${t.yanilanSayi} güvenli iddia tutmadı: ${t.yanilan.slice(0, 4).map(y => `${y.n} %${fmt(y.p * 100)}${y.ret != null ? " → " + sp(y.ret, 0) : ""}`).join(", ")}`);
    for (const o of (dd.ozet || []).slice(0, 3)) ln.push(`- ${o.text}${o.gun > 1 ? ` · ${o.gun} gündür` : ""}`);
    S.push("**🔎 Ters giden senaryolar ve olası nedeni** (otomatik sapma analizi: iddia ↔ gerçek, dilim bazında)");
    S.push(ln.length ? ln.join("\n") : "- Anlamlı sapma yok ya da henüz yeterli sonuçlanmış örnek yok (n ≥ 20 dilim aranır).");
  }
  S.push("Ayrıntı: https://mertyagcii.github.io/borsa-komitesi/#plan (Tavan, Güvenli İfadeler, Ders Defteri, Tahmin Karnesi)");
  return S.join("\n");
}
function scoreboard(src) {
  const {picks, seal, flive, tLive, oLive, news, yLive} = src, rows = [], sg = (v, d = 1) => (v > 0 ? "+" : v < 0 ? "−" : "") + fmt(Math.abs(v), d);
  const verdict = (n, ex, win, abs) => n < 30 ? "yetersiz örnek" : ex > 0.3 && win >= 52 ? (abs != null && abs < 0 ? "göreli üstün ama MUTLAK ZARARDA" : "tutuyor") : ex < -0.3 ? "tutmuyor" : "ayırt etmiyor";
  const excess = (list, h) => { const xs = list.filter(p => p.r && p.b && p.r[h] != null && p.b[h] != null); if (!xs.length) return null; const ex = xs.reduce((a, p) => a + p.r[h] - p.b[h], 0) / xs.length, win = xs.filter(p => p.r[h] > p.b[h]).length / xs.length * 100, mk = xs.reduce((a, p) => a + p.b[h], 0) / xs.length, abs = xs.reduce((a, p) => a + p.r[h], 0) / xs.length; return {n: xs.length, days: new Set(xs.map(p => p.d)).size, ex, win, mk, abs}; };
  const all = (picks && picks.picks) || [];
  for (const [src2, label] of [["komite", "Komite alış önerileri"], ["simons", "Simons önerileri"], ["buffett", "Buffett önerileri"], ["livermore", "Livermore önerileri"]]) {
    const l = all.filter(p => p.src === src2);
    for (const h of ["5", "10"]) { const e = excess(l, h); if (e && (src2 === "komite" || h === "10")) rows.push({id: `${src2}${h}`, text: `${label} (${h}g)`, line: `${e.n} gözlem/${e.days} gün · mutlak ${sg(e.abs)}% · piyasa ${sg(e.mk)}% · fazla ${sg(e.ex)} puan · piyasayı yenme %${fmt(e.win)}`, v: verdict(e.n, e.ex, e.win, e.abs), ex: e.ex, n: e.n}); }
  }
  const sr = seal && seal.h && seal.h["5"] && seal.h["5"].rows && seal.h["5"].rows["UZAK DUR"];
  if (sr && sr.n) rows.push({id: "uzak_dur", text: "\"UZAK DUR\" etiketi (5g, kaçınma sinyali)", line: `${sr.n} gözlem (bağımsız ≈ ${sr.nEff}) · piyasaya göre ortalama ${sg(sr.mean)} puan · gerçekten piyasanın altında kalma %${fmt(sr.rate * 100)}${sr.ci ? ` (%95: ${fmt(sr.ci[0] * 100)}–${fmt(sr.ci[1] * 100)})` : ""}`, v: sr.verdict === "pozitif kanıt" ? "tutuyor (kanıt var)" : sr.verdict, ex: -sr.mean, n: sr.n, real: sr.rate});
  if (news && news.events) for (const h of ["5", "10"]) { const xs = news.events.filter(e => e.r && e.b && e.r[h] != null && e.b[h] != null); if (xs.length >= 30) { const ex = xs.reduce((a, e) => a + e.r[h] - e.b[h], 0) / xs.length, win = xs.filter(e => e.r[h] > e.b[h]).length / xs.length * 100; rows.push({id: `haber${h}`, text: `Haber/KAP olayları (${h}g, ~150 likit hisse)`, line: `${xs.length} olay · piyasaya göre fazla ${sg(ex)} puan · yenme %${fmt(win)}`, v: verdict(xs.length, ex, win), ex, n: xs.length}); } }
  const f5 = flive && flive.h && flive.h["5"]; if (f5 && f5.c80 != null) rows.push({id: "aralik5", text: "5 günlük %80 fiyat aralığı", line: `${f5.origins} başlangıç · kapsama %${fmt(f5.c80 * 100)} (hedef %80)`, v: f5.origins < 8 ? "yetersiz örnek (şimdilik dar eğilimi)" : Math.abs(f5.c80 - 0.8) <= 0.07 ? "kalibre" : f5.c80 < 0.8 ? "aralık dar" : "aralık geniş", ex: f5.c80 - 0.8, n: f5.origins, real: f5.c80, pred: 0.8});
  const cal = (live, hitOf, lo, label, id) => { const xs = ((live && live.days) || []).filter(d => d.res && d.res.length).flatMap(d => d.res).filter(x => x[1] >= lo); if (!xs.length) return; const real = xs.filter(hitOf).length / xs.length, pred = xs.reduce((a, x) => a + x[1], 0) / xs.length; rows.push({id, text: label, line: `${xs.length} gözlem · tahmin %${fmt(pred * 100)} · gerçekleşen %${fmt(real * 100)}`, v: xs.length < 30 ? "yetersiz örnek" : Math.abs(real - pred) <= 0.07 ? "kalibre" : real < pred ? "fazla iddialı" : "fazla çekingen", ex: real - pred, n: xs.length, real, pred}); };
  /* yön/risk motoru (yon_live.json: [ad, pA, pD, pF, 5g getiri %]; e.mk = evren ortalaması): iddia kalibrasyonu ve piyasayı yenme olasılığı en yüksek 5'in canlı sonucu */
  { const rd = ((yLive && yLive.days) || []).filter(d => d.res && d.res.length), flat = rd.flatMap(d => d.res.filter(x => x[4] != null).map(x => ({a: x[1], d: x[2], f: x[3], r: x[4], mk: d.mk, day: d.d})));
    const claim = (key, pick, lo, label, id) => { const xs = flat.filter(x => x[key] >= lo); if (!xs.length) return; const real = xs.filter(pick).length / xs.length, pred = xs.reduce((a, x) => a + x[key], 0) / xs.length; rows.push({id, text: label, line: `${xs.length} gözlem/${new Set(xs.map(x => x.day)).size} gün · tahmin %${fmt(pred * 100)} · gerçekleşen %${fmt(real * 100)} (hedef %80)`, v: xs.length < 100 ? "yetersiz örnek" : real >= 0.8 && Math.abs(real - pred) <= 0.07 ? "tutuyor (hedef üstü, kalibre)" : Math.abs(real - pred) <= 0.07 ? "kalibre ama hedef altı" : real < pred ? "fazla iddialı" : "fazla çekingen", ex: real - pred, n: xs.length, real, pred}); };
    claim("d", x => x.r > -5, 0.85, "Risk iddiası: 5g'de %5'ten fazla düşmez (p ≥ %85)", "yon_d"); claim("f", x => Math.abs(x.r) <= 8, 0.80, "Aralık iddiası: 5g sonunda ±%8 içinde (p ≥ %80)", "yon_f");
    const top = rd.map(d => d.res.filter(x => x[4] != null).sort((a, b) => b[1] - a[1]).slice(0, 5).map(x => ({r: x[4], mk: d.mk}))).flat();
    if (top.length) { const ab = top.reduce((a, x) => a + x.r, 0) / top.length, ex = top.reduce((a, x) => a + x.r - x.mk, 0) / top.length, win = top.filter(x => x.r > x.mk).length / top.length * 100; rows.push({id: "yon_a", text: "Piyasayı yenme olasılığı en yüksek 5 hisse (günlük, 5g)", line: `${top.length} gözlem · mutlak ${sg(ab)}% · piyasaya göre fazla ${sg(ex)} puan · yenme %${fmt(win)}`, v: verdict(top.length, ex, win, ab), ex, n: top.length}); } }
  /* gün içi eğilim (gunici_live.json: [ad, p = ertesi gün açılış->kapanış YÜKSELİŞ olasılığı, getiri %|null]); temel oran ~%43, güç uçlarda */
  { const rd = ((src.gLive && src.gLive.days) || []).filter(d => d.res && d.res.length), flat = rd.flatMap(d => d.res.filter(x => x[2] != null).map(x => ({p: x[1], r: x[2], day: d.d}))), lowx = flat.filter(x => x.p <= 0.40);
    if (lowx.length) { const real = lowx.filter(x => x.r > 0).length / lowx.length, pred = lowx.reduce((a, x) => a + x.p, 0) / lowx.length; rows.push({id: "gunici_dusuk", text: "Gün içi zayıf görünüm (p ≤ %40)", line: `${lowx.length} gözlem/${new Set(lowx.map(x => x.day)).size} gün · tahmin %${fmt(pred * 100)} yükseliş · gerçekleşen %${fmt(real * 100)} · ort. ${sg(lowx.reduce((a, x) => a + x.r, 0) / lowx.length, 2)}%`, v: lowx.length < 30 ? "yetersiz örnek" : Math.abs(real - pred) <= 0.07 ? "kalibre" : real < pred ? "fazla iddialı" : "fazla çekingen", ex: real - pred, n: lowx.length, real, pred}); }
    const per = rd.map(d => { const xs = d.res.filter(x => x[2] != null).sort((a, b) => a[1] - b[1]); return xs.length >= 20 ? {lo: xs.slice(0, 5), hi: xs.slice(-5)} : null; }).filter(Boolean);
    if (per.length) { const lo = per.flatMap(d => d.lo.map(x => x[2])), hi = per.flatMap(d => d.hi.map(x => x[2])), avg = a => a.reduce((s, x) => s + x, 0) / a.length, diff = avg(hi) - avg(lo), win = a => a.filter(x => x > 0).length / a.length * 100;
      rows.push({id: "gunici_fark", text: "Gün içi en güçlü 5 − en zayıf 5 (günlük, açılıştan kapanışa)", line: `${per.length} gün · güçlü 5 ort. ${sg(avg(hi), 2)}% (yükseliş %${fmt(win(hi))}) · zayıf 5 ort. ${sg(avg(lo), 2)}% (yükseliş %${fmt(win(lo))}) · fark ${sg(diff, 2)} puan`, v: per.length < 10 ? "yetersiz örnek" : diff > 0.2 && win(hi) > win(lo) ? "tutuyor" : diff < -0.2 ? "tutmuyor" : "ayırt etmiyor", ex: diff, n: lo.length + hi.length}); } }
  cal(tLive, x => x[2] > 0, 0.2, "Tavan devamı (yarın, olasılık ≥ %20)", "tavan_devam");
  cal(oLive, x => x[2] > 0, 0.12, "Tavan öncesi (3 gün, olasılık ≥ %12)", "tavan_onset");
  return rows;
}

function main() {
  const picks = read("picks.json", {picks: []}), port = read("portfolios.json", null), afterClose = !["Sat", "Sun"].includes(now.wd) && now.min >= 18 * 60 + 45;
  if (!FORCE) {
    if (!afterClose) return console.log("yarin_plani: seans kapanışı değil, atlandı");
    if (state.last === now.date) return console.log("yarin_plani: bugün zaten gönderildi");
    if (!picks.picks.some(p => p.d === now.date)) return console.log("yarin_plani: komite kaydı henüz yok (signals.js çalışmadı ya da piyasa kapalıydı), atlandı");
    if (!port || port.lastDate !== now.date) return console.log("yarin_plani: portföy motoru bugünü işlemedi, atlandı");
  }
  const C = load(SITE); if (!C) return console.log("yarin_plani: veri yok, atlandı");
  const z = port && port.p && port.p.zaman || {orders: [], pos: []}, nxt = nextTradingDay(now.date);
  const buys = (z.orders || []).filter(o => o.side === "buy"), sells = (z.orders || []).filter(o => o.side === "sell");
  const slogDays = (read("scan_log.json", {days: []}) || {}).days || [], mlogDays = (read("mtf_log.json", {days: []}) || {}).days || [];
  const P = C.run(`(() => {
    const cmOf = s => { try { const r = committee(s); return {l: r.label, s: r.score}; } catch (e) { return null; } };
    const sc = id => runScan(id, scanDefaults(id), {}).list.slice(0, 5).map(s => { const p = scanPlan(s); return {n: s.name, px: s.close, w: s.mtf && s.mtf.w, d: s.mtf && s.mtf.d, stop: p.stop, target: p.target, stopPct: p.stopPct, cm: cmOf(s)}; });
    const rg = REGIME || {}, ix = rg.idx || {}, cm = {};
    const px = {}; ${JSON.stringify(buys.map(o => o.n))}.forEach(n => { const s = UNIVERSE.find(x => x.name === n); if (s) { cm[n] = cmOf(s); px[n] = s.close; } });
    const live = scanLive(${JSON.stringify(slogDays)}, ${JSON.stringify(mlogDays)}, ["haftalik", "gunluk"], [5, 10]);
    return {regime: {label: rg.label, trend: rg.trend, last: ix.last, m50: ix.m50, m200: ix.m200}, haftalik: sc("haftalik"), gunluk: sc("gunluk"), health: dataHealth(5), cm, px, live};
  })()`);
  const fc = read("forecast.json", null), coneOf = (n, h) => fc && fc.s && fc.s[n] && fc.s[n].f ? fc.s[n].f[String(h)] : null;
  const mean = a => a && a.length ? a.reduce((x, y) => x + y, 0) / a.length : null, hitPct = a => a && a.length ? a.filter(v => v > 0).length / a.length * 100 : null;
  const liveSum = (id, h) => { const L = P.live; return {n: (L.outA[id][h] || []).length, abs: mean(L.outA[id][h]), up: hitPct(L.outA[id][h]), gen: mean(L.out[id][h]), mat: mean(L.outM[id][h]), matHit: hitPct(L.outM[id][h])}; };
  P.liveSum = {haftalik5: liveSum("haftalik", 5), haftalik10: liveSum("haftalik", 10), gunluk5: liveSum("gunluk", 5)};
  const near = (z.pos || []).filter(x => x.stop && x.lastClose).map(x => ({n: x.n, d: (x.lastClose / x.stop - 1) * 100, stop: x.stop})).sort((a, b) => a.d - b.d).slice(0, 3);
  const tToday = read("tavan_today.json", null), tModel = read("tavan_model.json", null), tLive = read("tavan_live.json", {days: []}), forecast = read("forecast.json", null), flive = read("forecast_live.json", null);
  const lastTrade = (read("history.json", {}) || {}).index && read("history.json", {}).index.last;
  const band = p => ((tModel && tModel.bands) || []).find(b => p >= b.lo && p < b.hi) || null;
  // dünkü tavan tahminlerimizin sonucu (son skorlanmış gün)
  const scored = (tLive.days || []).filter(d => d.res && d.res.length).slice(-1)[0];
  let tavanKarne = "";
  if (scored) { const hi = scored.res.filter(x => x[1] >= 0.2), hit = hi.filter(x => x[2]).length, all = scored.res.filter(x => x[2]).length; tavanKarne = `Önceki tahminimizin sonucu (${scored.next}): %20+ olasılıklı ${hi.length} adaydan ${hit}'i tavan kapattı${hi.length ? ` (ort. tahmin ${pc(hi.reduce((a, x) => a + x[1], 0) / hi.length)})` : ""}; kayıtlı ${scored.res.length} adaydan toplam ${all} tavan.`; }

  const oToday = read("tavan_onset_today.json", null), oModel = read("tavan_onset.json", null), oLive = read("tavan_onset_live.json", {days: []});
  const obandOf = p => ((oModel && oModel.bands) || []).find(b => p >= b.lo && p < b.hi) || null;
  let onsetKarne = "";
  { const rd = (oLive.days || []).filter(d => d.res && d.res.length), last = rd[rd.length - 1];
    if (last) { const hi = last.res.filter(x => x[1] >= 0.12), hit = hi.filter(x => x[2] > 0).length; onsetKarne = `Tavan öncesi karne, son sonuçlanan pencere (${last.d} → ${last.to}): %12+ olasılıklı ${hi.length} adaydan ${hit}'i 3 günde tavan kapattı${hi.length ? ` (ort. tahmin ${pc(hi.reduce((a, x) => a + x[1], 0) / hi.length)})` : ""}.`; }
    const all = rd.flatMap(d => d.res), n = all.filter(x => x[1] >= 0.12);
    if (n.length >= 20) onsetKarne += ` Toplam ${rd.length} pencere: %12+ olasılıklı ${n.length} gözlemde gerçekleşen ${pc(n.filter(x => x[2] > 0).length / n.length)} (tahmin ${pc(n.reduce((a, x) => a + x[1], 0) / n.length)}).`; }
  const L = [];
  L.push(`📅 **YARININ PLANI: ${nxt.name} ${nxt.tr}** (bugünün kapanışına göre; tatil değilse)`);
  const rg = P.regime; L.push(`**Piyasa:** ${rg.label || "?"} rejimi${rg.last ? ` · BIST 100 ${fmt(rg.last)} (SMA50 ${fmt(rg.m50)}, SMA200 ${fmt(rg.m200)})` : ""}. ${rg.trend === "bear" ? "Ayı rejiminde skor avantajı piyasaya göredir; pozisyon küçük, stop hazır." : ""}`);
  L.push("", "**1) Zaman Modeli, yarın açılışta**");
  if (buys.length || sells.length) { buys.forEach(o => { L.push(`- AL ${o.n}: tutar ≈ ${fmt(o.amount)} TL${o.stop ? `, stop ${fmt(o.stop, 2)}` : ""} · ${cmText(P.cm[o.n]) || "komite görüşü yok"}`, `    neden: ${(o.reason || "").slice(0, 150)}`); const pl = probLine(coneOf(o.n, 5), 5); L.push(pl); }); sells.forEach(o => L.push(`- SAT ${o.n}: ${(o.reason || "").slice(0, 120)}`)); }
  else L.push("- Bekleyen emir yok.");
  if (near.length) L.push(`- Stopa en yakın pozisyonlar: ${near.map(x => `${x.n} (stopa %${fmt(x.d, 1)}, stop ${fmt(x.stop, 2)})`).join("; ")}`);
  L.push("", "**2) Haftalık liste** (ana liste; kanıt: sınırlı olumlu, stopsuz işlem yapma)");
  const lsLine = (name, x) => x.n ? `${name}: ${x.n} gözlem · adayların MUTLAK getirisi ${x.abs > 0 ? "+" : ""}%${fmt(x.abs, 1)} (yükselen %${fmt(x.up)}) · genel ortalamaya göre fazla ${x.gen > 0 ? "+" : ""}%${fmt(x.gen, 1)} · **oynaklığı eşleşen kontrole göre ${x.mat > 0 ? "+" : ""}%${fmt(x.mat, 1)}** (isabet %${fmt(x.matHit)})` : null;
  const hl = lsLine("Canlı 5g", P.liveSum.haftalik5), hl10 = lsLine("Canlı 10g", P.liveSum.haftalik10);
  if (hl) L.push(`- ${hl}`); if (hl10) L.push(`- ${hl10}`);
  if (hl || hl10) L.push("- Okuma: \"piyasayı yendi\" tek başına yanıltır; düşen piyasada düşük oynaklıklı hisse daha az düştüğü için yener ama yine para kaybettirir. Dürüst ölçü kalın yazılan eşleşmeli satırdır.");
  P.haftalik.forEach(s => { L.push(`- ${s.n}: ${fmt(s.px, 2)} · skor H${fmt(s.w)} · stop ${fmt(s.stop, 2)} (−%${fmt(s.stopPct, 1)}) · hedef ${fmt(s.target, 2)} · ${cmText(s.cm) || "komite görüşü yok"}`); L.push(probLine(coneOf(s.n, 5), 5)); });
  if (!P.haftalik.length) L.push("- Listeye giren hisse yok.");
  L.push("", "**3) Günlük giriş zamanlaması** (zayıf kanıt; yalnız haftalık zemini sağlam hisselerde)");
  const gl = lsLine("Canlı 5g", P.liveSum.gunluk5); if (gl) L.push(`- ${gl}`);
  P.gunluk.forEach(s => { L.push(`- ${s.n}: ${fmt(s.px, 2)} · G${fmt(s.d)} / H${fmt(s.w)} · stop ${fmt(s.stop, 2)} · ${cmText(s.cm) || "komite görüşü yok"}`); L.push(probLine(coneOf(s.n, 1), 1)); });
  if (!P.gunluk.length) L.push("- Aday yok.");
  L.push("", "**4) Yarın tavan kapatma ihtimali olanlar** (tavan serisi SÜRENLER; olasılık kapanışa göre ölçülmüş; emir açılıştan önce verilir, kilit açılışta tavanda başlarsa dolmaz)");
  const cands = tToday && tToday.rows ? tToday.rows.filter(r => r.p >= 0.10).slice(0, 5) : [];
  if (!tToday) L.push("- Günlük tavan tahmini üretilmedi.");
  else if (!cands.length) L.push("- %10 üstü olasılıklı aday yok.");
  else { let pb = null; cands.forEach(r => { const b = band(r.p); L.push(`- ${r.n}: **${pc(r.p)}**${r.streak ? ` · ${r.streak}. gün seri` : ""} · fiyat ${fmt(r.px, 2)} · günlük işlem ≈ ${fmt(r.tl, 0)} mn TL${r.tl < 30 ? " ⚠ dar tahta" : ""}`); if (b && b !== pb) { L.push(tavanScenario(r, b).replace("    senaryo:", "    senaryo (bu olasılık bandındaki tüm hisseler için):")); pb = b; } }); }
  if (tavanKarne) L.push(`- ${tavanKarne}`);
  L.push("- Tavan devamı olasılığı gerçek (en üst bantta %59), ama açılıştan alanın ortalama getirisi ≈ 0: kazanç açılış boşluğunda, kilit açılışta emir dolmuyor.");
  L.push("", "**5) Tavan serisi HENÜZ BAŞLAMADI, başlayabilir** (son 5 günde tavan yok; önümüzdeki 3 işlem günü içinde tavan olasılığı)");
  const oc = (oToday && oToday.rows || []).filter(r => r.p >= 0.12).slice(0, 6);
  if (!oModel || !oToday) L.push("- Tavan öncesi tahmin üretilmedi (model ya da günlük dosya yok).");
  else if (!oc.length) L.push("- %12 üstü olasılıklı aday yok.");
  else { let pb = null; oc.forEach(r => { const b = obandOf(r.p), ev = evText(r.ev); L.push(`- ${r.n}: **${pc(r.p)}** (3g${r.rk ? `, evrende ${r.rk}/${oToday.n}. sıra` : ""}) · fiyat ${fmt(r.px, 2)} · oynaklık (ATR) %${fmt(r.atr, 0)} · son 60g ${r.cnt60} tavan, son tavan ${r.since >= 60 ? "60+" : r.since} gün önce · işlem ≈ ${fmt(r.tl, 0)} mn TL${r.tl < 30 ? " ⚠ dar tahta" : ""}${ev ? ` · tetik: ${ev}` : ""}`); if (b && b !== pb) { L.push(onsetScenario(r, b).replace("    senaryo:", "    senaryo (bu olasılık bandındaki tüm hisseler için):")); pb = b; } }); }
  if (oModel) L.push(`- Dürüst okuma: model "hangi hisse tavana YATKIN" bilgisini ayırır (ileri doğrulamada ${oModel.top1pct ? "en üst %1'de isabet " + pc(oModel.top1pct.hit) + ", taban oran " + pc(oModel.baseRate) : "ayrım var"}); ancak tavanın NE ZAMAN geleceğini ve haber tetiğini fiyat verisi vermez. Ertesi açılıştan alıp 3 gün tutmanın geçmiş ortalaması ${oModel.trade ? sp(oModel.trade.all, 1) + " (günlük ilk 5: " + sp(oModel.trade.daily5, 1) + ")" : "≈ 0"}: kâr vaadi değildir, kayıp da büyük olabilir.`);
  if (onsetKarne) L.push(`- ${onsetKarne}`);

  const yMod = read("yon_model.json", null), yTod = read("yon_today.json", null), yLive = read("yon_live.json", {days: []});
  L.push("", "**6) Yüksek olasılıklı ifadeler** (yön DEĞİL: 5 işlem günü sonunda kayıp ve aralık; ileri doğrulamalı, kalibre)");
  if (!yMod || !yTod) L.push("- Beklenti/risk motoru henüz üretilmedi (model ya da günlük dosya yok).");
  else {
    const cl = (t, thr) => ((yMod.claims || {})[t] || []).find(c => c.thr === thr), d85 = cl("D", 0.85), f80 = cl("F", 0.80);
    L.push(`- Geçmiş isabet (örneklem dışı): "5g'de %5'ten fazla düşmez" p ≥ %85 iddialarında ${d85 ? pc(d85.real, 1) + " (" + fmt(d85.n) + " iddia)" : "–"}; "5g sonunda ±%8 içinde" p ≥ %80 iddialarında ${f80 ? pc(f80.real, 1) + " (" + fmt(f80.n) + " iddia)" : "–"}. Tek hissenin yönü ise şans düzeyindedir (AUC 0,50): bu yüzden yön iddiası yapmıyoruz.`);
    const safe = yTod.rows.slice().sort((a, b) => b.pD - a.pD || b.pF - a.pF).filter(r => r.tl >= 30).slice(0, 6);
    safe.forEach(r => L.push(`- ${r.n}: 5g sonunda ±%8 içinde **${pc(r.pF)}** · %5'ten fazla düşmeme **${pc(r.pD)}** · piyasayı yenme ${pc(r.pA)} · oynaklık (ATR) %${fmt(r.atr, 1)} · fiyat ${fmt(r.px, 2)}`));
    const best = yTod.rows.slice(0, 5);
    L.push(`- Piyasayı yenme olasılığı en yüksek 5 (göreli beklenti): ${best.map(r => `${r.n} ${pc(r.pA)}`).join(", ")}.${yMod.top5 ? ` İleri doğrulamada bu tür günlük ilk 5: ortalama ${sp(yMod.top5.abs, 1)} (maliyet sonrası), piyasayı yenme %${fmt(yMod.top5.beat * 100)}; ikinci yarıda ${yMod.top5half && yMod.top5half[1] ? sp(yMod.top5half[1].abs, 1) : "–"}.` : ""} Mutlak getiri garantisi yok: düşen piyasada zararda kalabilir.`);
  }
  // doğruluk karnesi: tüm tahmin ailelerinin canlı sonucu (+ günlük iz, plan_state.sb)
  const gToday = read("gunici_today.json", null), gMod = read("gunici_model.json", null), gLive = read("gunici_live.json", {days: []});
  const gun = gToday && gMod && gToday.asof === lastTrade ? {rows: gToday.rows, n: gToday.n, model: gMod} : null;   // yalnız bugünün (kapanış günü) puanı kullanılır
  const sb = scoreboard({picks, seal: read("seal_card.json", null), flive, tLive, oLive, news: read("news_log.json", null), yLive, gLive});
  L.push("", "**📊 Doğruluk karnesi (canlı sonuçlar; kayıt tarihinden sonra gerçekleşenler)**");
  if (!sb.length) L.push("- Sonuçlanmış canlı kayıt yok.");
  sb.forEach(r => L.push(`- ${r.v === "tutuyor" || r.v === "tutuyor (kanıt var)" || r.v === "kalibre" ? "✅" : r.v === "yetersiz örnek" ? "⏳" : "⚠"} ${r.text}: ${r.line} → **${r.v}**`));
  if (sb.length) L.push("- Okuma: dönem tek bir düşüş rejimi ve bağımsız pencere sayısı az; \"tutuyor/tutmuyor\" kalıcı hüküm değil, sabit kuralla (fazla getiri ±0,3 puan, örnek ≥ 30) verilen günlük durumdur. Ortak payda: bu dönemde oynak/spekülatif hisseler tavan loterisiyle öne çıktı, skor liderleri geride kaldı; kaçınma sinyali (\"uzak dur\") yön sinyallerinden daha güvenilir.");
  state.sb = state.sb || {}; state.sb[now.date] = Object.fromEntries(sb.map(r => [r.id, [r.n, Math.round(r.ex * 100) / 100]])); { const ks = Object.keys(state.sb).sort(); ks.slice(0, Math.max(0, ks.length - 90)).forEach(k => delete state.sb[k]); }

  // sistem sağlığı ve açık sorunlar
  const found = healthChecks({health: P.health, tavanToday: tToday, tavanModel: tModel, tavanLive: tLive, forecast, flive, lastTrade, liveSum: P.liveSum, onsetToday: oToday, onsetModel: oModel, onsetLive: oLive});
  const closedNow = updateIssues(found);
  L.push("", "**🛠 Sistem sağlığı**");
  const open = Object.entries(state.issues);
  if (!open.length) L.push("- Otomatik denetimlerde açık sorun yok.");
  else open.forEach(([id, s]) => L.push(`- ⚠ ${s.text} · ${daysOpen(s.since)}. gündür açık`));
  closedNow.forEach(c => L.push(`- ✅ Kapandı: ${c.text} (${c.since} → ${c.closed})`));
  L.push("", `Ayrıntı ve senaryolar: https://mertyagcii.github.io/borsa-komitesi/#plan`);
  const calAgg = (live, hit, lo) => { const xs = ((live && live.days) || []).filter(d => d.res && d.res.length).flatMap(d => d.res).filter(x => x[1] >= lo); return xs.length ? {n: xs.length, real: xs.filter(hit).length / xs.length, pred: xs.reduce((a, x) => a + x[1], 0) / xs.length} : null; };
  const lsT = P.liveSum.haftalik10, safeRows = yTod && yTod.rows ? yTod.rows.slice().sort((a, b) => b.pD - a.pD || b.pF - a.pF).filter(r => r.tl >= 30).slice(0, 4) : [];
  const shortText = composeShort({nxt, rg: P.regime, buys, sells, near, cm: P.cm, px: P.px, gun, cone: Object.fromEntries(buys.map(o => [o.n, coneProb(coneOf(o.n, 5))])), yMod, yTod, safe: safeRows, cands: cands.slice(0, 3), lock: cands[0] && band(cands[0].p) ? band(cands[0].p).lock : null, oc: oc.slice(0, 3), ob: oc[0] ? obandOf(oc[0].p) : null,
    tavanLive: calAgg(tLive, x => x[2] > 0, 0.2), onsetLive: calAgg(oLive, x => x[2] > 0, 0.12), sb, open: open.map(([id, s]) => ({id, text: s.text})), closedNow, ders: read("ders_defteri.json", null),
    listLine: [...P.haftalik.slice(0, 3).map(s => s.n), ...P.gunluk.slice(0, 2).map(s => s.n)].filter((v, i, a) => a.indexOf(v) === i).join(", ") + (lsT && lsT.n ? ` · canlı 10g: mutlak ${sp(lsT.abs, 1)}, oynaklıkla eşleşmiş kontrole göre ${sp(lsT.mat, 1)}` : "")});
  let text = args.includes("--long") ? L.join("\n") : shortText;
  if (text.length > 14000) text = text.slice(0, 13950) + "\n… (devamı sitede)";   // GitHub yorumu uzun olabilir; Telegram'da notify.js 3800'lük parçalara böler
  if (DRY) return console.log(text);
  const prev = fs.existsSync("alerts.txt") ? fs.readFileSync("alerts.txt", "utf8").trim() : "";
  fs.writeFileSync("alerts.txt", (prev ? prev + "\n\n" : `Borsa Komitesi ${now.date}\n\n`) + text);
  /* açılış öncesi güncelleme (sabah_guncelleme.js) bu plana göre yeni haberleri arar: plandaki ve eldeki hisseler, plan yazıldığı an */
  state.plan = {for: nxt.iso, at: Math.floor(Date.now() / 1000), names: {zaman: [...new Set(buys.concat(sells).map(o => o.n))], pozisyon: (z.pos || []).map(x => x.n), haftalik: P.haftalik.map(s => s.n), gunluk: P.gunluk.map(s => s.n), tavan: cands.map(r => r.n).concat(oc.map(r => r.n))}};
  state.last = now.date; fs.writeFileSync("plan_state.json", JSON.stringify(state));
  console.log(`yarin_plani: ${now.date} → ${nxt.iso} planı eklendi (${text.length} karakter), açık sorun ${open.length}, kapanan ${closedNow.length}`);
}
if (require.main === module) main(); else module.exports = {timingLine, priceScenario, coneProb, probLine, tavanScenario, onsetScenario, evText, scoreboard, composeShort, sbBrief};   // testler saf işlevleri içe aktarır
