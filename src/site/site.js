/* 28 millions de vies : comportement du site (langue, navigation, graphes). Dépend de d3 et de T (i18n.js). */
"use strict";
const D = JSON.parse(document.getElementById("donnees").textContent);
const CSS = getComputedStyle(document.documentElement);
const C = k => CSS.getPropertyValue("--" + k).trim();
const COUL = { chaud: C("chaud"), chaudC: C("chaud-clair"), froid: C("froid"), froidC: C("froid-clair"), or: C("or"),
               papier: C("papier"), encre: C("encre"), encre2: C("encre-2"), encre3: C("encre-3"), chaudT: C("chaud-texte"), filet: C("filet") };

/* ---------- langue ---------- */
let LANG = (() => {
  const u = new URLSearchParams(location.search).get("lang");
  if (u === "fr" || u === "en") return u;
  try { const m = localStorage.getItem("mdv-lang"); if (m) return m; } catch (e) {}
  return (navigator.language || "fr").toLowerCase().startsWith("fr") ? "fr" : "en";
})();
const F = {};
function formats() {
  const loc = LANG === "fr" ? "fr-FR" : "en-GB";
  const n0 = new Intl.NumberFormat(loc, { maximumFractionDigits: 0 });
  const n1 = new Intl.NumberFormat(loc, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  F.n = v => n0.format(v);
  F.n1 = v => n1.format(v);
  F.s = v => (v > 0 ? "+" : v < 0 ? "−" : "") + n0.format(Math.abs(v));
  F.s1 = v => (v > 0 ? "+" : v < 0 ? "−" : "") + n1.format(Math.abs(v));
  F.pct1 = v => new Intl.NumberFormat(loc, { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(v);
  F.pct = v => new Intl.NumberFormat(loc, { style: "percent", maximumFractionDigits: 0 }).format(v);
  F.date = iso => new Date(iso + "T12:00:00").toLocaleDateString(loc, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  F.jour = iso => new Date(iso + "T12:00:00").toLocaleDateString(loc, { day: "numeric", month: "long", year: "numeric" });
  F.doigt = matchMedia("(hover: none)").matches;   // écran tactile : « touchez » plutôt que « survolez »
  F.court = v => { // 25,7 M / 25.7M
    if (Math.abs(v) >= 1e6) return n1.format(v / 1e6) + (LANG === "fr" ? " M" : "M");
    if (Math.abs(v) >= 1e4) return n0.format(v / 1e3) + (LANG === "fr" ? " k" : "k");
    return n0.format(v);
  };
}
/* typographie : apostrophes courbes ; en français, espaces insécables devant ; : ! ? » % et après «. Les balises HTML sont laissées telles quelles. */
function typo(s) {
  return String(s).split(/(<[^>]*>)/).map((x, i) => {
    if (i % 2) return x;
    x = x.replace(/([\p{L}\d])'(?=[\p{L}\d]|$)/gu, "$1’");
    return LANG === "fr" ? x.replace(/(\d) (?=\d{3}(?!\d))/g, "$1\u202f").replace(/(\d) (?=(?:ans?|km)(?!\p{L}))/gu, "$1\u00a0").replace(/ (?=[;:!?»%])/g, "\u00a0").replace(/« /g, "«\u00a0") : x;
  }).join("");
}
function t(cle, ...args) {
  const v = (T[LANG] && T[LANG][cle] !== undefined) ? T[LANG][cle] : T.fr[cle];
  if (v === undefined) { console.warn("chaîne manquante", cle); return cle; }
  const r = typeof v === "function" ? v(D, F, ...args) : v;
  return typeof r === "string" ? typo(r) : r;
}
const nomRegion = r => LANG === "en" ? (NOMS_REGIONS_EN[r] || r) : r;
const RENDUS = [];
function appliquerLangue(lang, rejouer = true) {
  LANG = lang; formats();
  try { localStorage.setItem("mdv-lang", lang); } catch (e) {}
  document.documentElement.lang = lang;
  document.title = t("titre.page");
  document.getElementById("points").setAttribute("aria-label", t("hero.compteur") + " : " + F.n(D.intro.total));
  document.querySelectorAll("[data-t]").forEach(el => { el.innerHTML = t(el.dataset.t); });
  document.querySelectorAll(".langue button").forEach(b => b.setAttribute("aria-pressed", b.dataset.lang === lang));
  if (rejouer) RENDUS.forEach(r => r());
}
document.querySelectorAll(".langue button").forEach(b => b.addEventListener("click", () => {
  if (b.dataset.lang === LANG) return;
  appliquerLangue(b.dataset.lang);
  const u = new URL(location); u.searchParams.set("lang", LANG); history.replaceState(null, "", u);
}));

/* ---------- bulle d'aide ---------- */
const bulle = document.getElementById("bulle");
let tactile = false, cibleBulle = null;
function montrer(html, ev) {
  bulle.innerHTML = html; bulle.style.opacity = 1;
  const w = bulle.offsetWidth, h = bulle.offsetHeight;
  let x, y;
  if (tactile) { // au doigt : bulle au-dessus du point touché, centrée, jamais hors de l'écran
    x = Math.max(8, Math.min(innerWidth - w - 8, ev.clientX - w / 2));
    y = ev.clientY - h - 24;
    if (y < document.getElementById("barre").offsetHeight + 6) y = Math.min(ev.clientY + 28, innerHeight - h - 8);
  } else {
    x = ev.clientX + 14; y = ev.clientY + 14;
    if (x + w > innerWidth - 8) x = ev.clientX - w - 14;
    if (y + h > innerHeight - 8) y = ev.clientY - h - 14;
  }
  bulle.style.left = x + "px"; bulle.style.top = y + "px";
}
const cacher = () => { bulle.style.opacity = 0; };
/* écrans tactiles : toucher un élément affiche sa bulle (on lui rejoue un « mousemove »),
   toucher ailleurs ou faire défiler la page la referme. */
addEventListener("pointerdown", e => {
  tactile = e.pointerType !== "mouse";
  if (!tactile) return;
  cacher();
  if (cibleBulle) { cibleBulle.dispatchEvent(new MouseEvent("mouseleave")); cibleBulle = null; }
}, true);
addEventListener("pointerup", e => {
  if (e.pointerType === "mouse") return;
  const el = document.elementFromPoint(e.clientX, e.clientY);
  if (!el) return;
  cibleBulle = el;
  el.dispatchEvent(new MouseEvent("mousemove", { clientX: e.clientX, clientY: e.clientY, bubbles: true }));
}, true);
addEventListener("scroll", () => { if (tactile) cacher(); }, { passive: true });

function manque(el, script) { el.innerHTML = `<div class="manque">${t("manque", script)}</div>`; }
function canvasHD(cv, w, h) {
  const r = window.devicePixelRatio || 1;
  cv.width = Math.round(w * r); cv.height = Math.round(h * r);
  cv.style.width = w + "px"; cv.style.height = h + "px";
  const g = cv.getContext("2d"); g.setTransform(r, 0, 0, r, 0, 0); return g;
}

/* ---------- 0. ouverture : compteur et points ---------- */
function compteur() {
  const el = document.getElementById("compteur"), cible = D.intro.total, t0 = performance.now(), duree = 2200;
  const pas = now => {
    const p = Math.min(1, (now - t0) / duree), e = 1 - Math.pow(1 - p, 3);
    el.textContent = F.n(Math.round(cible * e));
    if (p < 1) requestAnimationFrame(pas);
  };
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) el.textContent = F.n(cible); else requestAnimationFrame(pas);
}
const Points = {
  anim: 0, t0: null,
  geom() {
    const cv = document.getElementById("points"), W = cv.parentElement.clientWidth;
    const ans = D.intro.par_an, haut0 = cv.getBoundingClientRect().top + scrollY;
    const H = Math.max(220, Math.min(440, innerHeight - haut0 - 64));
    const bas = 26, haut = H - bas - 30;
    const colW = W / ans.length, gap = Math.max(1, colW * 0.18);
    const dots = ans.map(([a, n]) => Math.round(n / D.intro.unite)), maxD = Math.max(...dots);
    let s = 7;
    for (; s > 1.2; s -= 0.1) {
      const parLigne = Math.max(1, Math.floor((colW - gap) / s));
      if (Math.ceil(maxD / parLigne) * s <= haut) break;
    }
    const parLigne = Math.max(1, Math.floor((colW - gap) / s));
    return { cv, W, H, bas, colW, gap, s, parLigne, dots, ans };
  },
  dessiner(prog, survol = -1) {
    const G = this.G || (this.G = this.geom()), { cv, W, H, bas, colW, gap, s, parLigne, dots, ans } = G;
    const g = this.g || (this.g = canvasHD(cv, W, H));
    g.clearRect(0, 0, W, H);
    const r = Math.max(0.6, s * 0.36);
    ans.forEach(([a, n], i) => {
      const x0 = i * colW + gap / 2 + (colW - gap - parLigne * s) / 2;
      const local = Math.max(0, Math.min(1, (prog * 1.6 - i / ans.length * 0.6)));
      const k = Math.round(dots[i] * (1 - Math.pow(1 - local, 2)));
      let coul = COUL.or, alpha = 0.85;
      if (a < 1972) alpha = 0.35;
      if (a === 2020 || a === 2003) coul = "#f3d39a";
      if (survol === i) { coul = "#ffffff"; alpha = 1; }
      g.fillStyle = coul; g.globalAlpha = alpha;
      for (let j = 0; j < k; j++) {
        const cx = x0 + (j % parLigne) * s + s / 2, cy = H - bas - Math.floor(j / parLigne) * s - s / 2;
        g.beginPath(); g.arc(cx, cy, r, 0, 6.2832); g.fill();
      }
    });
    g.globalAlpha = 1; g.fillStyle = "#8d8578"; g.font = "500 11px Inter, sans-serif"; g.textAlign = "center";
    ans.forEach(([a], i) => {
      const der = i === ans.length - 1;
      if (a % 10 !== 0 && !der) return;
      if (!der && (ans.length - 1 - i) * colW < 34) return;
      g.textAlign = i === 0 ? "left" : der ? "right" : "center";
      g.fillText(a, i === 0 ? i * colW : der ? W : i * colW + colW / 2, H - 8);
    });
    // annotations
    const yTop = H - bas - Math.ceil(Math.max(...dots) / parLigne) * s - 8;
    const note = (annee, texte, cote) => {
      const i = ans.findIndex(d => d[0] === annee); if (i < 0 || prog < 0.9 || W < 640) return;
      const x = i * colW + colW / 2, y = H - bas - Math.ceil(dots[i] / parLigne) * s - 6;
      g.strokeStyle = "#8d8578"; g.lineWidth = 0.8; g.beginPath(); g.moveTo(x, y); g.lineTo(x, yTop - 10); g.stroke();
      g.fillStyle = "#cfc7b9"; g.font = "italic 500 13px Fraunces, serif"; g.textAlign = cote;
      g.fillText(texte, x + (cote === "left" ? -4 : 4), yTop - 15);
    };
    note(2020, t("hero.note2020"), "right");
  },
  lancer() {
    this.G = null; this.g = null;
    if (!D.intro || !D.intro.par_an.length) return;
    const reduit = matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (this.fait || reduit) { this.dessiner(1); this.fait = true; return; }
    cancelAnimationFrame(this.anim); this.t0 = null;
    const pas = now => {
      if (this.t0 === null) this.t0 = now;
      const p = Math.min(1, (now - this.t0) / 2600);
      this.dessiner(p);
      if (p < 1) this.anim = requestAnimationFrame(pas); else this.fait = true;
    };
    this.anim = requestAnimationFrame(pas);
  },
  ecouter() {
    const cv = document.getElementById("points");
    cv.addEventListener("mousemove", ev => {
      if (!this.fait) return;
      const { colW, ans } = this.G, i = Math.floor((ev.offsetX) / colW);
      if (i < 0 || i >= ans.length) return cacher();
      this.dessiner(1, i); montrer(t("hero.bulle", ans[i][0], ans[i][1]), ev);
    });
    cv.addEventListener("mouseleave", () => { cacher(); if (this.fait) this.dessiner(1); });
  }
};

/* ---------- 0. la ligne du fichier ---------- */
const FICHE = [["nom", "DUVAL"], ["sep", "*"], ["prenoms", "MARIE LOUISE JEANNE"], ["sep", "/"], ["blanc", "  "],
  ["sexe", "2"], ["blanc", " "], ["dnaiss", "19240312"], ["blanc", " "], ["lnaiss", "22278"], ["blanc", " "],
  ["cnaiss", "SAINT-BRIEUC"], ["blanc", "   "], ["dmort", "20110907"], ["blanc", " "], ["lmort", "06088"],
  ["blanc", " "], ["acte", "1452"]];
function fiche() {
  const el = document.getElementById("fiche");
  el.innerHTML = `<div class="ligne">${FICHE.map(([k, v]) => ["sep", "blanc"].includes(k) ? `<span>${v}</span>` :
    `<span class="champ" tabindex="0" data-k="${k}">${v}</span>`).join("")}</div><div class="explication" aria-live="polite">${t("fiche.defaut")}</div><div class="note">${t("fiche.note")}</div>`;
  const ex = el.querySelector(".explication");
  el.querySelectorAll(".champ").forEach(s => {
    const on = () => { el.querySelectorAll(".champ").forEach(x => x.classList.toggle("on", x === s)); ex.innerHTML = t("fiche." + s.dataset.k); };
    s.addEventListener("mouseenter", on); s.addEventListener("click", on); s.addEventListener("focus", on);
  });
}
function chiffres() {
  const I = D.intro, el = document.getElementById("chiffres");
  const tuiles = [[F.court(I.total), t("chiffre.total")], [F.n(I.communes), t("chiffre.communes")], [F.n(I.pays), t("chiffre.pays")],
    [F.pct(I.part_etranger), t("chiffre.etranger")], [cap(I.prenom_h), t("chiffre.prenom")], [cap(I.nom), t("chiffre.nom")]];
  el.innerHTML = tuiles.map(([v, l]) => `<div><div class="v">${v}</div><div class="l">${l}</div></div>`).join("");
}
const cap = s => s ? s.toLowerCase().replace(/(^|[\s'-])\p{L}/gu, m => m.toUpperCase()) : "";

/* ---------- 1. soldes annuels par région (V1b) ---------- */
let modeV1b = "p100";
function v1b() {
  const fig = document.getElementById("v1b");
  if (!D.v1b) return manque(fig, "py -3.12 src/V1b_soldes_annuels.py");
  const { annees, regions } = D.v1b;
  fig.innerHTML = `<div class="titre-g">${t("v1b.g.titre")}</div><div class="sous-g">${t("v1b.g.sous")}</div>
    <div class="commandes"><div class="seg"><button data-m="p100">${t("v1b.p100")}</button><button data-m="nombre">${t("v1b.nombre")}</button></div>
    <span class="legende"><span><i style="background:${COUL.chaud}"></i>${t("v1b.recoit")}</span><span><i style="background:${COUL.froid}"></i>${t("v1b.perd")}</span></span></div>
    <div class="groupes-v1b"></div><figcaption>${t("v1b.source")} ${regions.some(r => r.nom === "Outre-mer") ? t("v1b.om") : ""}</figcaption>`;
  fig.querySelectorAll(".seg button").forEach(b => {
    b.setAttribute("aria-pressed", b.dataset.m === modeV1b);
    b.addEventListener("click", () => { modeV1b = b.dataset.m; v1b(); });
  });
  const cle = modeV1b === "p100" ? "p100" : "solde";
  const lim = d3.max(regions, r => d3.max(r[cle], v => Math.abs(v || 0))) || 1;
  const zone = fig.querySelector(".groupes-v1b");
  const grille = zone.appendChild(Object.assign(document.createElement("div"), { className: "multiples" }));
  // deux blocs côte à côte (perdent | attirent, puis basculent | Île-de-France), deux graphes par ligne dans chaque bloc
  const cote = zone.clientWidth >= 900, GAP = 40, BW = cote ? (zone.clientWidth - GAP) / 2 : zone.clientWidth;
  const nc = 2, ecart = BW < 480 ? 12 : 22, W = (BW - ecart * (nc - 1)) / nc, H = 150, m = { t: 34, r: 6, b: 20, l: W < 200 ? 32 : 38 };
  const xt = W < 200 ? 0 : m.l;   // petit écran : titre calé à gauche pour les noms longs
  const x = d3.scaleBand().domain(annees).range([m.l, W - m.r]).paddingInner(0.18);
  const y = d3.scaleLinear().domain([-lim, lim]).nice(4).range([H - m.b, m.t]);
  const fy = modeV1b === "p100" ? (v => F.s(v)) : (v => (v > 0 ? "+" : v < 0 ? "−" : "") + (Math.abs(v) >= 1000 ? F.n(v === 0 ? 0 : Math.abs(v) / 1000).replace(/$/, LANG === "fr" ? "\u00a0k" : "k") : F.n(Math.abs(v))));
  grille.remove();
  [["perd", "attire"], ["bascule", "inverse"]].forEach(paire => {
    const ligne = d3.select(zone).append("div").attr("class", "paire-v1b").style("grid-template-columns", cote ? "1fr 1fr" : "1fr");
  paire.forEach(gp => {
    const rs = regions.filter(r => r.groupe === gp).sort((a, b) => gp === "perd" ? a.fin - b.fin : b.fin - a.fin);
    if (!rs.length) return;
    const bloc = ligne.append("div").attr("class", "groupe-v1b");
    bloc.append("div").attr("class", "groupe-titre").html(`${t("v1b.g." + gp)} <span>${t("v1b.d." + gp)}</span>`);
    const gr = bloc.append("div").attr("class", "multiples").style("grid-template-columns", `repeat(${nc}, minmax(0, 1fr))`).style("gap", `22px ${ecart}px`).node();
  rs.forEach(r => {
    const svg = d3.select(gr).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%");
    svg.append("text").attr("class", "titre-mini").attr("x", xt).attr("y", 13).style("font-size", W < 200 ? "11.5px" : null).text(nomRegion(r.nom));
    if (r.bascule) svg.append("text").attr("class", "note-mini").attr("x", xt).attr("y", 27).text(t("v1b.bascule", r.bascule));
    svg.append("g").attr("class", "axe").selectAll("line").data(y.ticks(4)).join("line")
      .attr("x1", m.l).attr("x2", W - m.r).attr("y1", d => y(d)).attr("y2", d => y(d)).attr("stroke-dasharray", "1 3");
    svg.append("g").selectAll("text").data(y.ticks(4)).join("text").attr("x", m.l - 5).attr("y", d => y(d) + 3.5)
      .attr("text-anchor", "end").attr("font-size", 9.5).text(fy);
    svg.append("g").selectAll("rect").data(annees.filter((a, i) => r[cle][i] != null)).join("rect")
      .attr("x", a => x(a)).attr("width", x.bandwidth())
      .attr("y", a => y(Math.max(0, r[cle][annees.indexOf(a)]))).attr("height", a => Math.abs(y(r[cle][annees.indexOf(a)]) - y(0)))
      .attr("fill", a => r[cle][annees.indexOf(a)] >= 0 ? COUL.chaud : COUL.froid)
      .on("mousemove", (ev, a) => { const i = annees.indexOf(a); montrer(t("v1b.bulle", nomRegion(r.nom), a, { solde: r.solde[i], p100: r.p100[i], e: r.e[i], s: r.s[i] }), ev); })
      .on("mouseleave", cacher);
    const dd = annees.filter((a, i) => r[cle][i] != null), an0 = dd[0], an1 = dd[dd.length - 1], lu = cle === "p100" ? F.s1 : F.s;
    svg.attr("data-resume", `${nomRegion(r.nom)}, ${t("v1b." + modeV1b)}. ${an0}: ${lu(r[cle][annees.indexOf(an0)])}, ${an1}: ${lu(r[cle][annees.indexOf(an1)])}`);
    if (r.bascule) svg.append("line").attr("x1", x(r.bascule) + x.bandwidth() / 2).attr("x2", x(r.bascule) + x.bandwidth() / 2)
      .attr("y1", m.t - 2).attr("y2", H - m.b).attr("stroke", COUL.encre).attr("stroke-width", 0.8).attr("stroke-dasharray", "2 2");
    svg.append("line").attr("class", "zero").attr("x1", m.l).attr("x2", W - m.r).attr("y1", y(0)).attr("y2", y(0));
    svg.append("g").selectAll("text").data(annees.filter(a => a % 20 === 0)).join("text")
      .attr("x", a => x(a) + x.bandwidth() / 2).attr("y", H - 5).attr("text-anchor", "middle").attr("font-size", 9.5).text(a => a);
  });
  });
  });
}

/* ---------- 2. calendrier de la mort (V12) ---------- */
function v12() {
  const fig = document.getElementById("v12");
  if (!D.v12) return manque(fig, "py -3.12 src/V12_calendrier.py");
  const { annees, ratio, deces } = D.v12;
  fig.innerHTML = `<div class="titre-g">${t("v12.g.titre")}</div><div class="sous-g">${t("v12.g.sous")}</div>
    <div class="commandes"><span class="legende" id="v12-leg"></span></div><div class="calendrier"><canvas></canvas><svg></svg></div>
    <figcaption>${t("v12.source")}</figcaption>`;
  const box = fig.querySelector(".calendrier"), W = box.clientWidth;
  const m = { t: 22, r: 40, b: 8, l: 40 };   // à droite : la place des numéros d'épisodes, hors des cases
  const cw = (W - m.l - m.r) / 366, ch = Math.max(5, Math.min(9, cw * 2.6)), H = m.t + m.b + ch * annees.length;
  const g = canvasHD(box.querySelector("canvas"), W, H);
  const coul = d3.scaleDiverging().domain([-0.45, 0, 0.9]).clamp(true)
    .interpolator(d3.piecewise(d3.interpolateRgb, ["#1f4a70", "#5a86ad", "#b4cadc", "#f1ebe0", "#f0b48c", COUL.chaud, "#7d1d06"]));
  for (let i = 0; i < annees.length; i++) for (let j = 0; j < 366; j++) {
    const r = ratio[i][j]; if (!r) continue;
    g.fillStyle = coul(Math.log2(r / 1000));
    g.fillRect(m.l + j * cw, m.t + i * ch, Math.ceil(cw + 0.3), Math.ceil(ch) - (ch > 6 ? 1 : 0));
  }
  const svg = d3.select(box.querySelector("svg")).attr("width", W).attr("height", H)
    .style("position", "absolute").style("left", 0).style("top", 0).style("pointer-events", "none");
  const debut = [1, 32, 60, 91, 121, 152, 182, 213, 244, 274, 305, 335];
  const mois = cw * 30 < 34 ? t("v12.mois").map(x => x[0].toUpperCase()) : t("v12.mois");
  svg.selectAll(".mois").data(mois).join("text").attr("x", (d, k) => m.l + (debut[k] - 1) * cw).attr("y", 13).text(d => d);
  svg.selectAll(".an").data(annees.filter(a => a % 5 === 0)).join("text").attr("x", m.l - 6)
    .attr("y", a => m.t + annees.indexOf(a) * ch + ch * 0.8).attr("text-anchor", "end").text(a => a);
  const eps = (D.v12.episodes || []).filter(e => annees.includes(+e[1].slice(0, 4)));
  const marques = [];
  eps.forEach((e, k) => {
    const an = +e[1].slice(0, 4), d = new Date(e[1] + "T00:00:00Z"), jour = Math.round((d - Date.UTC(an, 0, 1)) / 864e5);
    // étendue de l'épisode : on part de la semaine la plus marquée et on s'arrête quand l'écart retombe sous 40 % du pic
    const i = annees.indexOf(an), ecart = j => { const s = ratio[i].slice(Math.max(0, j - 3), j + 4).filter(v => v); return s.length ? Math.log2(d3.mean(s) / 1000) : 0; };
    const seuil = 0.4 * Math.log2(e[2]), dedans = j => j >= 0 && j < 366 && ratio[i][j] && ecart(j) / seuil >= 1;
    let a = jour, b = jour; while (dedans(a - 1)) a--; while (dedans(b + 1)) b++;
    a = Math.max(0, Math.min(a, jour - 3)); b = Math.min(365, Math.max(b, jour + 3));
    // un simple cadre autour des jours concernés, et le numéro dans la marge, en face de la ligne
    svg.append("rect").attr("x", m.l + a * cw - 1).attr("y", m.t + i * ch - 1).attr("width", (b - a + 1) * cw + 2).attr("height", ch + 1)
      .attr("fill", "none").attr("stroke", COUL.encre).attr("stroke-width", 1.2);
    marques.push({ k: k + 1, i, x: m.l + b * cw });
  });
  // numéros : un par épisode, écartés s'ils se touchent ; deux épisodes la même année se suivent sur la même ligne, dans l'ordre des dates
  const lignes = d3.groups(marques, d => d.i).map(([i, L]) => ({ i, L, y: m.t + i * ch + ch / 2 })).sort((p, q) => p.i - q.i), R = 6.5, bas = H - R;
  lignes.forEach((l, k) => { l.yn = k ? Math.max(l.y, lignes[k - 1].yn + 2 * R + 1) : l.y; });
  for (let k = lignes.length - 1; k >= 0; k--) lignes[k].yn = Math.min(lignes[k].yn, k === lignes.length - 1 ? bas : lignes[k + 1].yn - 2 * R - 1);
  lignes.forEach(l => {
    const x0 = W - m.r + 2;
    svg.append("path").attr("d", `M${x0},${l.y}L${x0 + 8},${l.yn}`).attr("stroke", COUL.encre).attr("stroke-width", 0.8).attr("fill", "none");
    l.L.forEach((d, n) => {
      const x = x0 + 8 + R + n * (2 * R + 1);
      svg.append("circle").attr("cx", x).attr("cy", l.yn).attr("r", R).attr("fill", COUL.encre);
      svg.append("text").attr("x", x).attr("y", l.yn + (d.k > 9 ? 2.7 : 3.4)).attr("text-anchor", "middle").style("font-size", d.k > 9 ? "7.5px" : "9.5px").style("letter-spacing", 0).attr("font-weight", 700).style("fill", COUL.papier).text(d.k);
    });
  });
  fig.querySelector("figcaption").insertAdjacentHTML("beforebegin", eps.length ? `<div class="episodes"><div class="titre-g">${t("v12.liste")}</div><ol>` +
    eps.map(e => `<li><b>${t("v12.ep." + e[0])}</b> <span>${t("v12.semaine", e[2])}</span></li>`).join("") + "</ol></div>" : "");
  // légende
  const lg = d3.select(fig.querySelector("#v12-leg")).html("");
  lg.append("span").text(t("v12.moins"));
  const lw = Math.max(120, Math.min(200, fig.clientWidth - 30));
  const ls = lg.append("svg").attr("width", lw + 20).attr("height", 26).append("g").attr("transform", "translate(10,0)");
  const gr = d3.select(ls.node().parentNode).append("defs").append("linearGradient").attr("id", "v12g");
  d3.range(0, 1.001, 1 / 30).forEach(p => gr.append("stop").attr("offset", p).attr("stop-color", coul(-0.45 + p * 1.35)));   // passe exactement par ×1
  ls.append("rect").attr("x", 0).attr("y", 2).attr("width", lw).attr("height", 9).attr("fill", "url(#v12g)");
  [[0.8, "×0,8"], [1, "×1"], [1.5, "×1,5"]].forEach(([v, l]) => {
    const px = (Math.log2(v) + 0.45) / 1.35 * lw;
    ls.append("text").attr("x", px).attr("y", 24).attr("text-anchor", "middle").attr("font-size", 10).text(LANG === "en" ? l.replace(",", ".") : l);
  });
  lg.append("span").text(t("v12.plus"));
  const cv = box.querySelector("canvas");
  cv.onmousemove = ev => {
    const j = Math.floor((ev.offsetX - m.l) / cw), i = Math.floor((ev.offsetY - m.t) / ch);
    if (i < 0 || i >= annees.length || j < 0 || j >= 366 || !ratio[i][j]) return cacher();
    const date = new Date(Date.UTC(annees[i], 0, 1 + j)).toISOString().slice(0, 10);
    if (+date.slice(0, 4) !== annees[i]) return cacher();
    montrer(t("v12.bulle", date, deces[i][j], ratio[i][j] / 1000), ev);
  };
  cv.onmouseleave = cacher;
}

/* ---------- outils cartographiques : contours encodés -> chemins SVG (Mercator plan) ---------- */
const mercY = lat => Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360));
function decoder(g) {
  if (!g || g._dec) return g && g._dec;
  g._dec = g.f.map(([id, polys]) => [id, polys.map(rings => rings.map(flat => {
    const pts = []; let x = 0, y = 0;
    for (let k = 0; k < flat.length; k += 2) { x += flat[k]; y += flat[k + 1]; pts.push([g.x0 + x / g.q, g.y0 + y / g.q]); }
    return pts;
  }))]);
  return g._dec;
}
function projection(cadre, W) {
  const [[l0, l1], [a0, a1]] = cadre, rad = Math.PI / 180;
  const dx = (l1 - l0) * rad, dy = mercY(a1) - mercY(a0), k = W / dx, H = Math.round(dy * k);
  return { W, H, p: (lon, lat) => [((lon - l0) * rad * k), ((mercY(a1) - mercY(lat)) * k)] };
}
function chemins(g, proj) {
  return decoder(g).map(([id, polys]) => [id, polys.map(rings => rings.map(r =>
    "M" + r.map(([x, y]) => proj.p(x, y).map(v => v.toFixed(1)).join(",")).join("L") + "Z").join("")).join("")]);
}
const CADRE = [[-9.4, 9.8], [41.2, 51.3]];
const ECHELLE = ["#f2ebdf", "#f1d2b4", "#e9a679", COUL.chaud, "#8c2a0c", "#4d1503"];
const vide = "#e9e2d6";
function legendeLog(el, coul, dom, fmt, titre) {
  const w = 220, pad = 18, bloc = d3.select(el).append("div").attr("class", "legende-log");
  if (titre) bloc.append("div").attr("class", "legende-titre").text(titre);
  const svg = bloc.append("svg").attr("width", w + 2 * pad).attr("height", 30);
  const id = "lg" + Math.random().toString(36).slice(2, 7);
  const gr = svg.append("defs").append("linearGradient").attr("id", id);
  d3.range(0, 1.001, 0.1).forEach(p => gr.append("stop").attr("offset", p).attr("stop-color", coul(Math.exp(Math.log(dom[0]) + p * (Math.log(dom[1]) - Math.log(dom[0]))))));
  svg.append("rect").attr("x", pad).attr("y", 2).attr("width", w).attr("height", 8).attr("fill", `url(#${id})`);
  const sc = d3.scaleLog().domain(dom).range([pad, w + pad]);
  let ticks = sc.ticks(5).filter(v => [1, 2, 5].includes(+String(v).replace(/^0\.0*/, "")[0]));
  if (ticks.length > 5) ticks = ticks.filter((v, i) => i % 2 === 0);
  svg.selectAll(".tk").data(ticks.length > 1 ? ticks : dom).join("text").attr("x", sc).attr("y", 24).attr("text-anchor", "middle").attr("font-size", 10).text(fmt);
}
function quantile(arr, q) { const a = arr.filter(v => v > 0).sort((x, y) => x - y); return a.length ? a[Math.min(a.length - 1, Math.floor(q * (a.length - 1)))] : 1; }

/* ---------- 1. carte des diasporas (V1) ---------- */
let etatV1 = { i: null, mode: "p" };
function v1() {
  const fig = document.getElementById("v1");
  if (!D.v1) return manque(fig, "py -3.12 src/51_fond_bv.py");
  const V = D.v1, nom = m => LANG === "en" ? m.en : m.fr;
  if (etatV1.i === null) etatV1.i = Math.max(0, V.menu.findIndex(m => m.fr === "Bretagne"));
  const m = V.menu[etatV1.i];
  const n = new Array(V.libs.length).fill(0);
  for (let k = 0, i = -1; k < m.v.length; k += 2) { i += m.v[k]; n[i] = m.v[k + 1]; }
  const val = n.map((x, i) => !x ? 0 : etatV1.mode === "p" ? (V.deces[i] ? x / V.deces[i] : 0) : x);
  const cats = ["reg", "dep", "dom", "alg", "pays", "autre"];
  const sugg = ["Bretagne", "Aveyron (12)", "Corse", "Algérie française (nés avant 1963)", "Portugal", "Paris intra-muros"]
    .map(l => V.menu.findIndex(x => x.fr === l)).filter(i => i >= 0);
  fig.innerHTML = `<div class="commandes">
      <select class="choix" aria-label="${t("v1.choisir")}">${cats.map(c => `<optgroup label="${t("v1.cat." + c)}">` +
        V.menu.map((x, i) => x.c === c ? `<option value="${i}" ${i === etatV1.i ? "selected" : ""}>${nom(x)}</option>` : "").join("") + "</optgroup>").join("")}</select>
      <div class="seg"><button data-m="p">${t("v1.part")}</button><button data-m="n">${t("v1.nombre")}</button></div></div>
    <div class="puces"><span>${t("v1.essayer")}</span>${sugg.map(i => `<button data-i="${i}" class="${i === etatV1.i ? "on" : ""}">${nom(V.menu[i])}</button>`).join("")}</div>
    <div class="titre-g">${t("v1.g.titre", nom(m))}</div><div class="sous-g">${t(etatV1.mode === "p" ? "v1.g.sous.p" : "v1.g.sous.n")}</div>
    <div class="carte-bloc"><div class="carte"></div><aside class="classement"></aside></div><figcaption>${t("v1.source")}</figcaption>`;
  fig.querySelector(".choix").onchange = e => { etatV1.i = +e.target.value; v1(); };
  fig.querySelectorAll(".puces button").forEach(b => b.onclick = () => { etatV1.i = +b.dataset.i; v1(); });
  fig.querySelectorAll(".seg button").forEach(b => { b.setAttribute("aria-pressed", b.dataset.m === etatV1.mode); b.onclick = () => { etatV1.mode = b.dataset.m; v1(); }; });
  const box = fig.querySelector(".carte"), W = box.clientWidth, proj = projection(V.cadre || CADRE, W);
  if (!V._ch || V._chW !== W) { V._ch = chemins(V.geo, proj); V._chW = W; if (D.deps) { D.deps._chV1 = chemins(D.deps, proj); } }
  const pos = val.filter(v => v > 0), dom = [quantile(pos, 0.02), Math.max(quantile(pos, 0.99), quantile(pos, 0.02) * 1.01)];
  const coul = d3.scaleSequentialLog(d3.piecewise(d3.interpolateRgb, ECHELLE)).domain(dom).clamp(true);
  const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${W} ${proj.H}`).attr("width", "100%");
  svg.append("g").selectAll("path").data(V._ch).join("path").attr("d", d => d[1])
    .attr("fill", (d, i) => val[i] > 0 ? coul(val[i]) : vide).attr("stroke", "#fff").attr("stroke-width", 0.25)
    .on("mousemove", (ev, d) => { const i = V._ch.indexOf(d); montrer(t("v1.bulle", V.libs[i], n[i], V.deces[i] || 1), ev); d3.select(ev.target).attr("stroke", COUL.encre).attr("stroke-width", 1.2).raise(); })
    .on("mouseleave", ev => { cacher(); d3.select(ev.target).attr("stroke", "#fff").attr("stroke-width", 0.25); });
  if (D.deps && D.deps._chV1) svg.append("g").attr("pointer-events", "none").selectAll("path").data(D.deps._chV1).join("path")
    .attr("d", d => d[1]).attr("fill", "none").attr("stroke", "rgba(29,27,24,.45)").attr("stroke-width", 0.5);
  (V.encarts || []).forEach(([nm, cx, cy, h]) => { let [x, y] = proj.p(cx, cy - h / 2 - 0.05); x = Math.max(x, nm.length * 3 + 4);
    svg.append("text").attr("x", x).attr("y", y + 10).attr("text-anchor", "middle").attr("font-size", 10).text(nm); });
  // classement
  const fmtv = v => etatV1.mode === "p" ? F.pct1(v) : F.n(v);
  const top = val.map((v, i) => [v, i]).filter(d => d[0] > 0).sort((a, b) => b[0] - a[0]).slice(0, 10);
  const asideEl = fig.querySelector(".classement");
  const totN = m.tot ?? n.reduce((a, b) => a + b, 0);   // vrai total, bassins de vie masqués compris
  asideEl.innerHTML = `<div class="total">${t("v1.total", totN)}</div><div class="titre-c">${t(etatV1.mode === "p" ? "v1.top" : "v1.top.n")}</div><div class="lignes">` +
    top.map(([v, i]) => `<div class="ligne-c"><span>${V.libs[i]}</span><b>${fmtv(v)}</b><i style="width:${100 * v / top[0][0]}%"></i></div>`).join("") + "</div>";
  replier(asideEl.querySelector(".lignes"), 5);
  legendeLog(asideEl, coul, dom, v => etatV1.mode === "p" ? (v < 0.01 ? F.pct1(v) : F.pct(v)) : F.court(v), etatV1.mode === "p" ? t("v1.part") : t("v1.nombre"));
}

/* ---------- téléphone : listes longues repliées, avec un bouton ---------- */
function replier(liste, n) {
  if (!liste) return;
  if (liste.nextElementSibling && liste.nextElementSibling.classList.contains("voir-plus")) liste.nextElementSibling.remove();
  const L = [...liste.children].filter(e => e.matches("article, .ligne-c"));
  if (innerWidth > 760 || L.length <= n + 1) return;
  const b = Object.assign(document.createElement("button"), { className: "voir-plus", type: "button" });
  const poser = ouvert => { L.forEach((e, i) => { e.hidden = !ouvert && i >= n; }); b.setAttribute("aria-expanded", ouvert); b.textContent = t(ouvert ? "voir.moins" : "voir.plus", L.length); };
  b.onclick = () => poser(b.getAttribute("aria-expanded") !== "true");
  poser(false); liste.after(b);
}

/* ---------- 2. concentration des lieux (V5) ---------- */
function v5() {
  const fig = document.getElementById("v5");
  if (!D.v5) return manque(fig, "py -3.12 src/V5_maternites.py");
  fig.innerHTML = `<div class="titre-g">${t("v5.g.titre")}</div><div class="sous-g">${t("v5.g.sous")}</div><div class="v5"></div><figcaption>${t("v5.source")}</figcaption>`;
  const box = fig.querySelector(".v5"), W = box.clientWidth, H = Math.min(260, Math.max(200, W * 0.4)), m = { t: 12, r: 14, b: 26, l: 46 };
  const N = D.v5.n;
  const x = d3.scaleLinear().domain(d3.extent(N, d => d[0])).range([m.l, W - m.r]);
  const y = d3.scaleLinear().domain([0, d3.max(N, d => d[1]) * 1.05]).nice().range([H - m.b, m.t]);
  const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%");
  svg.append("g").attr("class", "axe").selectAll("line").data(y.ticks(4)).join("line").attr("x1", m.l).attr("x2", W - m.r).attr("y1", y).attr("y2", y).attr("stroke-dasharray", "1 3");
  svg.append("g").selectAll("text").data(y.ticks(4)).join("text").attr("x", m.l - 8).attr("y", d => y(d) + 4).attr("text-anchor", "end").text(F.n);
  svg.append("g").selectAll("text").data(x.ticks(6)).join("text").attr("x", x).attr("y", H - 6).attr("text-anchor", "middle").text(d => d);
  svg.append("path").attr("d", d3.area().x(d => x(d[0])).y0(y(0)).y1(d => y(d[1])).curve(d3.curveMonotoneX)(N)).attr("fill", COUL.froid).attr("opacity", 0.12);
  svg.append("path").attr("d", d3.line().x(d => x(d[0])).y(d => y(d[1])).curve(d3.curveMonotoneX)(N)).attr("fill", "none").attr("stroke", COUL.froid).attr("stroke-width", 2.2);
  svg.append("g").selectAll("rect").data(N).join("rect").attr("x", d => x(d[0] - 0.5)).attr("width", Math.max(1, x(1) - x(0))).attr("y", m.t).attr("height", H - m.t - m.b).attr("fill", "transparent")
    .on("mousemove", (ev, d) => montrer(t("v5.bulle", d[0], d[1], "n"), ev)).on("mouseleave", cacher);
}

/* ---------- 2. anniversaire (V15b) ---------- */
let grpV15 = "tous";
function v15() {
  const fig = document.getElementById("v15");
  if (!D.v15) return manque(fig, "py -3.12 src/V15b_anniversaire_age.py");
  const deux = grpV15 === "deux", CS = deux ? [["h", COUL.froid, "#bcd0e2"], ["f", COUL.chaud, "#f0c9a6"]] : [[grpV15, COUL.chaud, "#f0c9a6"]];
  const C = CS.flatMap(([g]) => D.v15.courbes[g] || []);
  fig.innerHTML = `<div class="titre-g">${t("v15.g.titre")}</div><div class="sous-g">${t("v15.g.sous")}</div>
    <div class="commandes"><div class="seg">${["tous", "h", "f", "deux"].map(g => `<button data-g="${g}" aria-pressed="${g === grpV15}">${t("v15." + g)}</button>`).join("")}</div>
    <span class="legende">${deux ? `<span><i style="background:${COUL.froid}"></i>${t("v15.h")}</span><span><i style="background:${COUL.chaud}"></i>${t("v15.f")}</span>` : `<span><i style="background:${COUL.chaud}"></i>${t("v15.g.titre").split(",")[0]}</span>`}<span><i style="background:#e6d8c6"></i>${t("v15.ic")}</span></span></div>
    <div class="v15"></div><figcaption>${t("v15.source")}</figcaption>`;
  fig.querySelectorAll(".seg button").forEach(b => b.onclick = () => { grpV15 = b.dataset.g; v15(); });
  const box = fig.querySelector(".v15"), W = box.clientWidth, H = Math.min(400, Math.max(260, W * 0.38)), m = { t: 14, r: 16, b: 34, l: 50 };
  const x = d3.scaleLinear().domain(d3.extent(C, d => d[0])).range([m.l, W - m.r]);
  const lo = Math.min(-2, d3.min(C, d => (d[2] - 1) * 100)), hi = Math.max(5, d3.max(C, d => (d[3] - 1) * 100));
  const y = d3.scaleLinear().domain([Math.max(lo, -15), Math.min(hi, 40)]).nice().range([H - m.b, m.t]).clamp(true);
  const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%");
  svg.append("g").attr("class", "axe").selectAll("line").data(y.ticks(6)).join("line").attr("x1", m.l).attr("x2", W - m.r).attr("y1", y).attr("y2", y).attr("stroke-dasharray", "1 3");
  svg.append("g").selectAll("text").data(y.ticks(6)).join("text").attr("x", m.l - 8).attr("y", d => y(d) + 4).attr("text-anchor", "end").text(d => F.s(d) + (LANG === "fr" ? " %" : "%"));
  svg.append("g").selectAll("text").data(x.ticks(W < 560 ? 5 : 10)).join("text").attr("x", x).attr("y", H - 19).attr("text-anchor", "middle").text(d => d);
  svg.append("text").attr("x", W - m.r).attr("y", H - 4).attr("text-anchor", "end").text(t("v15.age"));
  svg.append("line").attr("class", "zero").attr("x1", m.l).attr("x2", W - m.r).attr("y1", y(0)).attr("y2", y(0));
  CS.forEach(([g, c, cl]) => { const S = D.v15.courbes[g] || [];
    svg.append("path").attr("d", d3.area().x(d => x(d[0])).y0(d => y((d[2] - 1) * 100)).y1(d => y((d[3] - 1) * 100)).curve(d3.curveMonotoneX)(S)).attr("fill", cl).attr("opacity", deux ? 0.45 : 0.7); });
  CS.forEach(([g, c]) => { const S = D.v15.courbes[g] || [];
    svg.append("path").attr("d", d3.line().x(d => x(d[0])).y(d => y((d[1] - 1) * 100)).curve(d3.curveMonotoneX)(S)).attr("fill", "none").attr("stroke", c).attr("stroke-width", 2.4); });
  const ages = [...new Set(C.map(d => d[0]))];
  const ref = g => new Map((D.v15.courbes[g] || []).map(d => [d[0], d]));
  const R0 = ref(CS[0][0]), Rh = ref("h"), Rf = ref("f");
  svg.append("g").selectAll("rect").data(ages).join("rect").attr("x", a => x(a - 0.5)).attr("width", Math.max(1, x(1) - x(0))).attr("y", m.t).attr("height", H - m.t - m.b).attr("fill", "transparent")
    .on("mousemove", (ev, a) => { if (deux) montrer(t("v15.bulle2", a, Rh.get(a), Rf.get(a)), ev); else { const d = R0.get(a); if (d) montrer(t("v15.bulle", d[0], d[1], d[2], d[3]), ev); } }).on("mouseleave", cacher);
}

/* ---------- 3. tapez votre nom (M3) ---------- */
const sansAccent = s => (s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toUpperCase().replace(/\s+/g, " ").trim();
let nomM3 = null;
function nomDep(id) { return `${(D.noms_dep || {})[id] || id} (${id})`; }
function m3() {
  const fig = document.getElementById("m3");
  if (!D.m3) return manque(fig, "py -3.12 src/M3_patronymes.py");
  const M = D.m3;
  if (!M._idx) { M._idx = new Map(M.noms.map((n, i) => [n[0], i])); }
  if (nomM3 === null) nomM3 = M.exemples[0];
  const i = M._idx.get(nomM3), N = i === undefined ? null : M.noms[i];
  const ng = M.gens.length, titres = M.gens.map(([a, b], k) => t("m3.gen", a, b, k, ng)).concat([t("m3.deces")]);
  fig.innerHTML = `<div class="commandes"><input class="saisie" list="m3-liste" placeholder="${t("m3.saisir")}" value="${N ? cap(N[0]) : ""}" aria-label="${t("m3.saisir")}">
      <datalist id="m3-liste">${M.noms.map(n => `<option value="${cap(n[0])}">`).join("")}</datalist></div>
    <div class="puces">${M.exemples.map(e => `<button data-n="${e}" class="${e === nomM3 ? "on" : ""}">${cap(e)}</button>`).join("")}</div>
    <div class="fiche-nom"></div><div class="quatre"></div><figcaption>${t("m3.source")}</figcaption>`;
  const inp = fig.querySelector(".saisie");
  inp.oninput = () => { const v = sansAccent(inp.value); if (M._idx.has(v) && v !== nomM3) { nomM3 = v; m3(); m3n(); const n = document.querySelector("#m3 .saisie"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); } };
  inp.onchange = () => { const v = sansAccent(inp.value); if (M._idx.has(v)) { if (v !== nomM3) { nomM3 = v; m3(); m3n(); } } else fig.querySelector(".fiche-nom").innerHTML = `<p class="note-absent">${t("m3.absent", inp.value)}</p>`; };
  fig.querySelectorAll(".puces button").forEach(b => b.onclick = () => { nomM3 = b.dataset.n; m3(); m3n(); });
  if (!N) return;
  const [nm, porteurs, bi0, part, G, lay] = N;
  // un berceau n'est annoncé que si une part nette des anciens porteurs y est née (même seuil que le graphe suivant)
  const premier = bi0 >= 0 ? nomDep(M.deps[bi0]) : null, bi = part >= M.loc ? bi0 : -1, ber = bi >= 0 ? premier : null;
  fig.querySelector(".fiche-nom").innerHTML = `<div class="nom-titre">${cap(nm)}</div><div class="nom-meta">${t("m3.porteurs", porteurs)}</div>
    <p>${ber ? t("m3.berceau", ber, part) : premier ? t("m3.berceau.faible", premier, part) : t("m3.sansberceau")}</p>
    ${ber ? `<ul class="gens">${G.map((g, k) => g[0] < D.seuil ? "" : `<li>${t("m3.tableau", titres[k], g[1], g[3])}</li>`).join("")}</ul>` : ""}`;
  // quatre cartes, même échelle
  const valeurs = lay.map((L, c) => { const v = new Array(M.deps.length).fill(0), nn = new Array(M.deps.length).fill(0);
    for (let k = 0; k < L.length; k += 2) { nn[L[k]] = L[k + 1]; v[L[k]] = M.tot[c][L[k]] ? 1e4 * L[k + 1] / M.tot[c][L[k]] : 0; } return [v, nn]; });
  const tout = valeurs.flatMap(v => v[0]).filter(v => v > 0);
  const dom = [quantile(tout, 0.05), Math.max(quantile(tout, 1), quantile(tout, 0.05) * 1.01)];
  const coul = d3.scaleSequentialLog(d3.piecewise(d3.interpolateRgb, ECHELLE)).domain(dom).clamp(true);
  const zone = fig.querySelector(".quatre");
  const geo = D.deps; if (!geo) return;
  const Wc = Math.floor((zone.clientWidth - 3 * 14) / (zone.clientWidth > 700 ? 4 : 2)), proj = projection(CADRE, Wc);
  if (geo._chW !== Wc) { geo._ch = chemins(geo, proj); geo._chW = Wc; geo._pos = new Map(geo._ch.map((d, k) => [d[0], k])); }
  valeurs.forEach(([v, nn], c) => {
    const div = d3.select(zone).append("div").attr("class", "petite-carte");
    div.append("div").attr("class", "titre-mini-html").text(titres[c]);
    const svg = div.append("svg").attr("viewBox", `0 0 ${Wc} ${proj.H}`).attr("width", "100%");
    svg.selectAll("path").data(geo._ch).join("path").attr("d", d => d[1])
      .attr("fill", d => { const k = M.deps.indexOf(d[0]); return k >= 0 && v[k] > 0 ? coul(v[k]) : vide; })
      .attr("stroke", d => M.deps.indexOf(d[0]) === bi ? COUL.encre : "#fff").attr("stroke-width", d => M.deps.indexOf(d[0]) === bi ? 1.4 : 0.4)
      .on("mousemove", (ev, d) => { const k = M.deps.indexOf(d[0]); montrer(t("m3.bulle", nomDep(d[0]), k >= 0 ? nn[k] : 0, k >= 0 ? v[k] : 0), ev); })
      .on("mouseleave", cacher);
  });
  const lg = d3.select(zone).append("div").attr("class", "petite-carte legende-m3").node();
  legendeLog(lg, coul, dom, v => v < 10 ? F.n1(v) : F.n(v), t("m3.pour"));
}

/* ---------- 3. qui reste, qui part (M3, noms localisés) ---------- */
const COUL_REG = { "Île-de-France": "#55524d", "Hauts-de-France": "#7a6fb0", "Normandie": "#4f8fb8", "Bretagne": "#2c5d88",
  "Pays de la Loire": "#5aa39a", "Centre-Val de Loire": "#a3ae4f", "Grand Est": "#8c6bb1", "Bourgogne-Franche-Comté": "#c27fb0",
  "Nouvelle-Aquitaine": "#d9a441", "Auvergne-Rhône-Alpes": "#6f9e4c", "Occitanie": "#d2552a", "Provence-Alpes-Côte d'Azur": "#e07b91",
  "Corse": "#9e2a12", "Outre-mer": "#1f8a70" };
let regM3n = null;
function m3n() {
  const fig = document.getElementById("m3n");
  if (!D.m3) return manque(fig, "py -3.12 src/M3_patronymes.py");
  const M = D.m3, last = M.gens.length - 1;
  const pts = M.noms.filter(n => n[3] != null && n[3] >= M.loc && n[4][0][0] >= 40 && n[4][last][0] >= 40 && n[4][0][1] != null && n[4][last][1] != null);
  const regDe = d => (D.reg_dep || {})[M.deps[d[2]]] || "";
  const presentes = (D.regions || Object.keys(COUL_REG)).filter(r => pts.some(d => regDe(d) === r));
  fig.innerHTML = `<div class="puces regions-m3n">${presentes.map(r => `<button data-r="${r}" class="${r === regM3n ? "on" : ""}"><i style="background:${COUL_REG[r] || "#999"}"></i>${nomRegion(r)}</button>`).join("")}</div>
    <div class="m3n"></div><figcaption>${t("m3n.autres")}</figcaption>`;
  fig.querySelectorAll(".regions-m3n button").forEach(b => b.onclick = () => { regM3n = regM3n === b.dataset.r ? null : b.dataset.r; m3n(); });
  const box = fig.querySelector(".m3n"), W = Math.min(box.clientWidth, 760), H = Math.min(520, W * 0.75), m = { t: 14, r: 20, b: 44, l: 52 };
  const x0 = Math.max(0, M.loc - 0.05);
  const x = d3.scaleLinear().domain([x0, 1]).range([m.l, W - m.r]), y = d3.scaleLinear().domain([0, 1]).range([H - m.b, m.t]);
  const r = d3.scaleSqrt().domain([0, d3.max(pts, d => d[1]) || 1]).range([1.5, 14]);
  const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%").style("max-width", W + "px");
  svg.append("g").attr("class", "axe").selectAll("line").data(y.ticks(5)).join("line").attr("x1", m.l).attr("x2", W - m.r).attr("y1", y).attr("y2", y).attr("stroke-dasharray", "1 3");
  svg.append("g").selectAll("text").data(y.ticks(5)).join("text").attr("x", m.l - 8).attr("y", d => y(d) + 4).attr("text-anchor", "end").text(F.pct);
  svg.append("g").selectAll("text").data(x.ticks(5)).join("text").attr("x", x).attr("y", H - 26).attr("text-anchor", "middle").text(F.pct);
  svg.append("text").attr("x", W - m.r).attr("y", H - 6).attr("text-anchor", "end").attr("font-weight", 600).text(t("m3n.x") + " →");
  svg.append("text").attr("x", m.l + 4).attr("y", m.t + 10).attr("font-weight", 600).text("↑ " + t("m3n.y"));
  svg.append("line").attr("x1", x(x0)).attr("y1", y(x0)).attr("x2", x(1)).attr("y2", y(1)).attr("stroke", COUL.encre3).attr("stroke-dasharray", "3 3");
  const g = svg.append("g");
  g.selectAll("circle").data(pts.sort((a, b) => b[1] - a[1])).join("circle")
    .attr("cx", d => x(d[4][0][1])).attr("cy", d => y(d[4][last][1])).attr("r", d => r(d[1]))
    .attr("fill", d => COUL_REG[regDe(d)] || "#999").attr("fill-opacity", d => d[0] === nomM3 ? 1 : regM3n && regDe(d) !== regM3n ? 0.06 : 0.45)
    .attr("stroke", d => d[0] === nomM3 ? COUL.encre : COUL_REG[regDe(d)] || "#999").attr("stroke-opacity", d => regM3n && regDe(d) !== regM3n && d[0] !== nomM3 ? 0.1 : 0.9)
    .attr("stroke-width", d => d[0] === nomM3 ? 2 : 0.6)
    .on("mousemove", (ev, d) => montrer(t("m3n.bulle", cap(d[0]), nomDep(M.deps[d[2]]), d[4][0][1], d[4][last][1], d[1]), ev)).on("mouseleave", cacher)
    .on("click", (ev, d) => { nomM3 = d[0]; m3(); m3n(); document.getElementById("m3").scrollIntoView({ behavior: "smooth" }); });
  const lab = (regM3n ? pts.filter(d => regDe(d) === regM3n).slice(0, 8) : pts.slice(0, 10)).concat(pts.filter(d => d[0] === nomM3));
  g.selectAll("text").data(lab).join("text").attr("class", "halo").attr("x", d => x(d[4][0][1])).attr("y", d => y(d[4][last][1]) - r(d[1]) - 3)
    .attr("text-anchor", "middle").attr("font-size", 10.5).attr("font-weight", d => d[0] === nomM3 ? 700 : 500).text(d => cap(d[0]));
  g.selectAll("circle").filter(d => d[0] === nomM3).raise();
}

/* ---------- 3. liste rouge (M3b) ---------- */
const CATS_M3B = [["EX", "#2b2724"], ["CR", "#9e2a12"], ["EN", "#d2552a"], ["VU", "#d9a441"], ["NT", "#8a9a5b"]];
let catM3b = "CR", filtreM3b = "";
function m3b() {
  const fig = document.getElementById("m3b");
  if (!D.m3b) return manque(fig, "py -3.12 src/M3b_noms_disparus.py");
  const B = D.m3b, cats = CATS_M3B.filter(([c]) => B.cats[c]);
  if (!B.cats[catM3b] && cats.length) catM3b = cats[0][0];
  fig.innerHTML = `<div class="tuiles-rouge">${cats.map(([c, col]) => `<button data-c="${c}" class="${c === catM3b ? "on" : ""}" style="--c:${col}">
      <span class="code">${c}</span><span class="lib">${t("m3b.cat." + c)}</span><span class="nb">${t("m3b.noms", (B.tab[c] || [B.cats[c].length])[0])}</span></button>`).join("")}</div>
    <p class="def-rouge" aria-live="polite"></p>
    <div class="commandes"><input class="saisie" autocomplete="off" aria-label="${t("m3b.chercher")}" placeholder="${t("m3b.chercher")}" value="${filtreM3b.replace(/"/g, "&quot;")}"></div>
    <div class="fiches-rouge"></div><figcaption>${t("m3b.source")}</figcaption>`;
  fig.querySelectorAll(".tuiles-rouge button").forEach(b => b.onclick = () => { catM3b = b.dataset.c; filtreM3b = ""; m3b(); });
  const inp = fig.querySelector(".saisie");
  const dessiner = () => {
    // sans recherche : la catégorie choisie ; avec : toutes les catégories, les noms qui commencent par la saisie d'abord
    const q = sansAccent(filtreM3b), couleur = Object.fromEntries(CATS_M3B);
    const rang = r => { const n = sansAccent(r[0]); return n === q ? 0 : n.startsWith(q) ? 1 : 2; };
    const L = (q ? cats.flatMap(([c]) => B.cats[c].filter(r => sansAccent(r[0]).includes(q)).map(r => [c, r])).sort((a, b) => rang(a[1]) - rang(b[1]))
                 : B.cats[catM3b].map(r => [catM3b, r])).slice(0, 12);
    fig.querySelectorAll(".tuiles-rouge button").forEach(b => { const on = !q && b.dataset.c === catM3b; b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); });
    fig.querySelector(".def-rouge").innerHTML = q ? t("m3b.toutes") : t("m3b.def." + catM3b);
    fig.querySelector(".fiches-rouge").innerHTML = L.length ? L.map(([cat, [n, b, mo, v, dep, an, dr]]) => `<article style="--c:${couleur[cat]}">
      <div class="tete"><span class="code">${cat}</span><h4>${cap(n)}</h4></div>
      <div class="meta">${dep && dep !== "99" ? t("m3b.berceau", nomDep(dep)) : ""}</div>
      <div class="meta">${[t("m3b.naiss", b), cat === "NT" ? "" : t("m3b.vivants", cat === "EX" ? 0 : v)].filter(Boolean).join(" · ")}</div>
      ${dr ? `<p>${t("m3b.dernier", dr)}</p>` : ""}</article>`).join("") : `<p>${t("m3b.aucun", d3.max(cats, ([c]) => B.cats[c].length))}</p>`;
    replier(fig.querySelector(".fiches-rouge"), 4);
  };
  inp.oninput = () => { filtreM3b = inp.value; dessiner(); };
  dessiner();
}

/* ---------- 2. où fallait-il naître pour vivre vieux (M5, métropole seulement) ---------- */
let etatM5 = { s: 0, com: null, ech: "bv" };
const CADRE_METRO = [[-5.3, 9.8], [41.2, 51.3]];
function m5() {
  const fig = document.getElementById("m5");
  if (!D.m5) return manque(fig, "py -3.12 src/M5_longevite.py");
  const M = D.m5, s = etatM5.s, ref = M.ref[s] + M.age, col = 2 + s;
  if (!M._lib) { M._lib = new Map(); M.communes.forEach((c, i) => M._lib.set(sansAccent(`${c[0]} (${c[1]})`), i)); }
  const age = v => v == null ? null : v + M.age;
  const deps = M.deps.filter(d => d[col] != null);
  const parDep = new Map(deps.map(d => [d[0], d]));
  const C = etatM5.com == null ? null : M.communes[etatM5.com];
  fig.innerHTML = `<div class="commandes">
      <div class="seg">${["ens", "h", "f"].map((k, i) => `<button data-s="${i}" aria-pressed="${i === s}">${t("m5.s." + k)}</button>`).join("")}</div>
      ${(M.bvs || []).length && ((D.v1 && D.v1.geo) || M.geo) ? `<div class="seg ech">${["bv", "dep"].map(e => `<button data-e="${e}" aria-pressed="${e === etatM5.ech}">${t("m5.ech." + e)}</button>`).join("")}</div>` : ""}
      ${M.communes.length ? `<input class="saisie" list="m5-liste" placeholder="${t("m5.saisir")}" aria-label="${t("m5.saisir")}" value="${C ? `${C[0]} (${C[1]})` : ""}">
      <datalist id="m5-liste">${M.communes.map(c => `<option value="${c[0]} (${c[1]})">`).join("")}</datalist>` : ""}</div>
    <div class="fiche-com"></div>
    <div class="titre-g">${t("m5.g.titre", s, etatM5.ech === "bv" && (M.bvs || []).length && ((D.v1 && D.v1.geo) || M.geo))}</div><div class="sous-g">${t("m5.g.sous")}</div>
    <div class="carte-bloc"><div class="carte"></div><aside class="classement"></aside></div><figcaption>${t("m5.source")}</figcaption>`;
  fig.querySelectorAll(".seg button[data-s]").forEach(b => b.onclick = () => { etatM5.s = +b.dataset.s; m5(); });
  fig.querySelectorAll(".seg button[data-e]").forEach(b => b.onclick = () => { etatM5.ech = b.dataset.e; m5(); });
  const inp = fig.querySelector(".saisie");
  if (inp) {
    const choisir = fin => { const i = M._lib.get(sansAccent(inp.value));
      if (i !== undefined) { if (i !== etatM5.com) { etatM5.com = i; m5(); const n = document.querySelector("#m5 .saisie"); n.focus(); n.setSelectionRange(n.value.length, n.value.length); } }
      else if (fin && inp.value.trim()) fig.querySelector(".fiche-com").innerHTML = `<span class="note-absent">${t("m5.absent", inp.value)}</span>`; };
    inp.oninput = () => choisir(false); inp.onchange = () => choisir(true);
  }
  if (C) {
    const nS = c => s ? c[5 + s] : c[2], fiables = M.communes.filter(c => c[3 + s] != null && nS(c) >= M.rang_min);   // rang : seulement entre communes assez peuplées
    const v = C[3 + s], rang = fiables.includes(C) ? fiables.filter(c => c[3 + s] > v).length + 1 : null, tot = fiables.length;
    fig.querySelector(".fiche-com").innerHTML = t("m5.fiche", C[0], nomDep(C[1]), C[2], age(C[3]), age(C[4]), age(C[5]), age(C[3]) - (M.ref[0] + M.age), rang, tot, s);
  }
  // carte : écart à la moyenne de la métropole, divergente (bleu = plus vieux, orange = moins vieux)
  const box = fig.querySelector(".carte"), W = box.clientWidth, proj = projection(CADRE_METRO, W);
  // échelle de la carte : bassins de vie par défaut (contours de la carte des diasporas, ou les siens), sinon départements
  const geoBV = (D.v1 && D.v1.geo) || M.geo, parBV = new Map((M.bvs || []).filter(b => b[3 + s] != null).map(b => [b[0], b]));
  const enBV = etatM5.ech === "bv" && geoBV && parBV.size > 0;
  const geo = enBV ? geoBV : D.deps;
  if (!geo) { box.innerHTML = `<div class="manque">${t("manque", "py -3.12 src/51_fond_bv.py")}</div>`; }
  else {
    const k = enBV ? "_chM5bv" : "_chM5";
    if (geo[k + "W"] !== W) { geo[k] = chemins(geo, proj).filter(d => !String(d[0]).startsWith("97")); geo[k + "W"] = W; }
    if (enBV && D.deps && D.deps._chM5W !== W) { D.deps._chM5 = chemins(D.deps, proj).filter(d => !String(d[0]).startsWith("97")); D.deps._chM5W = W; }
    const unites = enBV ? parBV : parDep, cv = enBV ? 3 + s : col;
    const ec = [...unites.values()].map(d => d[cv] + M.age - ref), lim = Math.max(0.3, d3.quantile(ec.map(Math.abs).sort(d3.ascending), 0.95) || 0.3);
    const coul = d3.scaleDiverging(d3.piecewise(d3.interpolateRgb, [COUL.chaud, "#f0c9a6", "#f2ebdf", "#bcd0e2", COUL.froid])).domain([-lim, 0, lim]).clamp(true);
    const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${W} ${proj.H}`).attr("width", "100%");
    const sel = C ? C[1] : null, larg = enBV ? 0.25 : 0.5, libsBV = enBV ? new Map(geoBV.f.map((f, i) => [f[0], (geoBV === M.geo ? M.geo.libs : D.v1.libs)[i]])) : null;
    const nomU = d => enBV ? ((unites.get(d[0]) || [])[1] || libsBV.get(d[0]) || d[0]) : nomDep(d[0]);
    const bord = d => !enBV && d[0] === sel;
    svg.append("g").selectAll("path").data(geo[k]).join("path").attr("d", d => d[1])
      .attr("fill", d => { const x = unites.get(d[0]); return x ? coul(x[cv] + M.age - ref) : vide; })
      .attr("stroke", d => bord(d) ? COUL.encre : "#fff").attr("stroke-width", d => bord(d) ? 1.6 : larg)
      .on("mousemove", (ev, d) => { const x = unites.get(d[0]);
        montrer(x ? t("m5.bulle", nomU(d), age(x[cv]), age(x[cv]) - ref, s ? x[(enBV ? 6 : 5) + s] : x[enBV ? 2 : 1], s === 0 ? x[enBV ? 6 : 5] : null) : `<b>${nomU(d)}</b><br><span class="s">${t("m5.peu")}</span>`, ev);
        d3.select(ev.target).attr("stroke", COUL.encre).attr("stroke-width", 1.4).raise(); })
      .on("mouseleave", (ev, d) => { cacher(); d3.select(ev.target).attr("stroke", bord(d) ? COUL.encre : "#fff").attr("stroke-width", bord(d) ? 1.6 : larg); });
    svg.selectAll("path").filter(d => bord(d)).raise();
    if (enBV && D.deps) svg.append("g").attr("pointer-events", "none").selectAll("path").data(D.deps._chM5).join("path").attr("d", d => d[1])
      .attr("fill", "none").attr("stroke", d => d[0] === sel ? COUL.encre : "rgba(29,27,24,.4)").attr("stroke-width", d => d[0] === sel ? 1.8 : 0.5)
      .filter(d => d[0] === sel).raise();
    // légende divergente
    const lg = d3.select(fig.querySelector(".classement")).append("div").attr("class", "legende-div");
    lg.append("div").attr("class", "legende-titre").text(t("m5.legende"));
    const lw = 220, pad = 18, ls = lg.append("svg").attr("width", lw + 2 * pad).attr("height", 30), id = "lgm5";
    const gr = ls.append("defs").append("linearGradient").attr("id", id);
    d3.range(0, 1.001, 0.1).forEach(p => gr.append("stop").attr("offset", p).attr("stop-color", coul(-lim + 2 * lim * p)));
    ls.append("rect").attr("x", pad).attr("y", 2).attr("width", lw).attr("height", 8).attr("fill", `url(#${id})`);
    const sc = d3.scaleLinear().domain([-lim, lim]).range([pad, lw + pad]);
    ls.selectAll(".tk").data(sc.ticks(5)).join("text").attr("x", sc).attr("y", 24).attr("text-anchor", "middle").attr("font-size", 10).text(v => F.s1(v));
  }
  // classement : 10 premiers, 10 derniers
  // même échelle que la carte : bassins de vie (« Libellé (dép.) ») ou départements
  const cc = enBV ? 3 + s : col, depU = d => enBV ? String(d[0]).slice(0, 2) : d[0];
  const nomL = d => enBV ? `${d[1] || d[0]} (${depU(d)})` : nomDep(d[0]);
  const tri = [...(enBV ? parBV.values() : deps)].sort((a, b) => b[cc] - a[cc]), haut = tri.slice(0, 10), bas = tri.slice(-10).reverse();
  const ecMax = d3.max(tri, d => Math.abs(d[cc] + M.age - ref)) || 1;
  const ligne = (d, cl) => { const e = d[cc] + M.age - ref;
    return `<div class="ligne-c ${cl}${C && depU(d) === C[1] ? " sel" : ""}" title="${F.n(s ? d[(enBV ? 6 : 5) + s] : d[enBV ? 2 : 1])} ${t("m5.natifs")}"><span>${nomL(d)}</span><b>${F.n1(age(d[cc]))} <small>${F.s1(e)}</small></b><i style="width:${100 * Math.abs(e) / ecMax}%"></i></div>`; };
  const aside = fig.querySelector(".classement");
  aside.insertAdjacentHTML("afterbegin", `<div class="total">${t("m5.ref", ref, s)}</div>
    <div class="deux-listes"><div><div class="titre-c">${t("m5.top", enBV)}</div><div class="lignes">${haut.map(d => ligne(d, "froid")).join("")}</div></div>
    <div><div class="titre-c">${t("m5.bas", enBV)}</div><div class="lignes">${bas.map(d => ligne(d, "")).join("")}</div></div></div>`);
  aside.querySelectorAll(".lignes").forEach(l => replier(l, 5));
}

/* ---------- 3. encart : les jumeaux du fichier (M4) ---------- */
function m4() {
  const fig = document.getElementById("m4");
  if (!D.m4) return manque(fig, "py -3.12 src/M4_jumeaux.py");
  const J = D.m4, G = J.g;
  const S = [["meme", COUL.chaud, null], ["mixte", COUL.froid, null], ["hasard", COUL.encre3, "4 3"]].filter(x => G[x[0]]);
  fig.innerHTML = `<div class="tuiles-m4">${S.map(([g, c]) => `<div style="--c:${c}"><b>${t("m4.ans", G[g].med)}</b>${t("m4.tuile." + g, G[g].n)}</div>`).join("")}</div>
    <div class="titre-g">${t("m4.g.titre")}</div><div class="sous-g">${t("m4.g.sous")}</div>
    <div class="commandes"><span class="legende">${S.map(([g, c, da]) => `<span><i style="background:${c}${da ? ";opacity:.7" : ""}"></i>${t("m4.l." + g)}</span>`).join("")}</span></div>
    <div class="m4"></div><figcaption>${t("m4.source")}</figcaption>`;
  const box = fig.querySelector(".m4"), W = box.clientWidth, H = Math.min(340, Math.max(230, W * 0.36)), m = { t: 12, r: 14, b: 34, l: 44 };
  const n = J.max, x = d3.scaleLinear().domain([0, n]).range([m.l, W - m.r]);
  const y = d3.scaleLinear().domain([0, d3.max(S, ([g]) => d3.max(G[g].p.slice(0, n - 1))) * 1.08]).nice().range([H - m.b, m.t]);
  const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%");
  svg.append("g").attr("class", "axe").selectAll("line").data(y.ticks(5)).join("line").attr("x1", m.l).attr("x2", W - m.r).attr("y1", y).attr("y2", y).attr("stroke-dasharray", "1 3");
  svg.append("g").selectAll("text").data(y.ticks(5)).join("text").attr("x", m.l - 8).attr("y", d => y(d) + 4).attr("text-anchor", "end").text(d => F.n(d) + (LANG === "fr" ? " %" : "%"));
  svg.append("g").selectAll("text").data(x.ticks(W < 560 ? 5 : 9).filter(v => v < n)).join("text").attr("x", x).attr("y", H - 19).attr("text-anchor", "middle").text(d => d);
  svg.append("text").attr("x", W - m.r).attr("y", H - 4).attr("text-anchor", "end").text(t("m4.axe"));
  svg.append("line").attr("class", "zero").attr("x1", m.l).attr("x2", W - m.r).attr("y1", y(0)).attr("y2", y(0));
  // tranche k = [k, k+1[ : point au milieu ; la dernière tranche (cumul) est laissée hors des courbes
  const pts = g => G[g].p.slice(0, n - 1).map((v, k) => [k + 0.5, v]);
  S.forEach(([g, c, da]) => svg.append("path").attr("d", d3.line().x(d => x(d[0])).y(d => y(d[1])).curve(d3.curveMonotoneX)(pts(g)))
    .attr("fill", "none").attr("stroke", c).attr("stroke-width", da ? 2 : 2.4).attr("stroke-dasharray", da));
  S.forEach(([g, c]) => svg.append("line").attr("x1", x(G[g].med)).attr("x2", x(G[g].med)).attr("y1", y(0)).attr("y2", y(0) + 6).attr("stroke", c).attr("stroke-width", 2));
  svg.append("g").selectAll("rect").data(d3.range(n - 1)).join("rect").attr("x", k => x(k)).attr("width", Math.max(1, x(1) - x(0))).attr("y", m.t).attr("height", H - m.t - m.b).attr("fill", "transparent")
    .on("mousemove", (ev, k) => montrer(t("m4.bulle", k, S.map(([g, c]) => [g, c, G[g].p[k]])), ev)).on("mouseleave", cacher);
}

/* ---------- 4. prénoms (M2) ---------- */
let etatM2 = { c: null, s: "h", p: "" };
function m2() {
  const fig = document.getElementById("m2");
  if (!D.m2 || !D.m2.cohortes.length) return manque(fig, "py -3.12 src/M2_prenoms.py");
  const CO = D.m2.cohortes;
  if (etatM2.c === null) etatM2.c = Math.max(0, CO.findIndex(c => c.de === 1945));
  const c = CO[etatM2.c]; if (!c[etatM2.s]) etatM2.s = c.h ? "h" : "f";
  const S = c[etatM2.s], P = S.p, hi = P[P.length - 1], lo = P[0];
  fig.innerHTML = `<div class="commandes"><div class="seg">${CO.map((x, i) => `<button data-c="${i}" aria-pressed="${i === etatM2.c}">${t("m2.cohorte", x)}</button>`).join("")}</div>
      <div class="seg">${["h", "f"].map(s => `<button data-s="${s}" aria-pressed="${s === etatM2.s}">${t(s === "h" ? "m2.hommes" : "m2.femmes")}</button>`).join("")}</div>
      <input class="saisie" autocomplete="off" aria-label="${t("m2.saisir")}" placeholder="${t("m2.saisir")}" value="${etatM2.p}"></div>
    <p class="chapeau-m2">${t("m2.chapeau", c, etatM2.s, hi, lo)}</p><p class="tien"></p>
    <div class="m2-deux"></div><figcaption>${t("m2.source", c)}</figcaption>
    <div class="titre-g" style="margin-top:48px">${t("m2.nuage.titre", c)}</div><div class="sous-g">${t("m2.nuage.sous")}</div>
    <div class="m2-nuage"></div><figcaption>${t("m2.nuage.source")}</figcaption>`;
  fig.querySelectorAll("[data-c]").forEach(b => b.onclick = () => { etatM2.c = +b.dataset.c; m2(); });
  fig.querySelectorAll("[data-s]").forEach(b => b.onclick = () => { etatM2.s = b.dataset.s; m2(); });
  const inp = fig.querySelector(".saisie"), tien = fig.querySelector(".tien");
  // prénom cherché ; un prénom composé est compté avec le premier (« Jean-Pierre » avec « Jean »)
  const entier = sansAccent(etatM2.p), dans = (i, sx, n) => !!CO[i][sx] && CO[i][sx].p.some(p => sansAccent(p[0]) === n);
  const connu = n => CO.some((x, i) => dans(i, "h", n) || dans(i, "f", n));
  const q = connu(entier) ? entier : entier.split(/[- ]/)[0];
  if (q) {
    const k = P.findIndex(p => sansAccent(p[0]) === q);
    tien.innerHTML = k < 0 ? t("m2.absent", cap(etatM2.p)) : t("m2.tien", P[k][0], c, P[k][1], S.gen, P.length - k, P.length, etatM2.s) + (q !== entier ? " " + t("m2.compose", cap(etatM2.p), P[k][0]) : "");
  }
  inp.onchange = () => {
    etatM2.p = inp.value.trim().replace(/[<>"&]/g, ""); const e = sansAccent(etatM2.p), n = connu(e) ? e : e.split(/[- ]/)[0], autre = etatM2.s === "h" ? "f" : "h";
    // absent ici : on va à l'autre sexe de la même génération, puis aux autres générations
    const essais = [[etatM2.c, etatM2.s], [etatM2.c, autre]].concat(CO.flatMap((x, i) => i === etatM2.c ? [] : [[i, etatM2.s], [i, autre]]));
    const ok = n && essais.find(([i, sx]) => dans(i, sx, n));
    if (ok) [etatM2.c, etatM2.s] = ok;
    m2();
  };
  const zone = fig.querySelector(".m2-deux"), W2 = zone.clientWidth >= 700 ? (zone.clientWidth - 40) / 2 : zone.clientWidth;
  const mx = d3.max(P, p => p[1]);
  [[P.slice(-10).reverse(), "m2.haut", COUL.chaud], [P.slice(0, 10), "m2.bas", COUL.froid]].forEach(([L, k, col]) => {
    const div = d3.select(zone).append("div"); div.append("div").attr("class", "titre-g").text(t(k));
    const H = 24 * L.length + 30, m = { l: 96, r: 50 }, x = d3.scaleLinear().domain([0, mx]).range([m.l, W2 - m.r]);
    const svg = div.append("svg").attr("viewBox", `0 0 ${W2} ${H}`).attr("width", "100%");
    const gx = x(S.gen);
    svg.append("line").attr("x1", gx).attr("x2", gx).attr("y1", 0).attr("y2", H - 18).attr("stroke", COUL.encre).attr("stroke-dasharray", "2 2");
    svg.append("text").attr("x", gx).attr("y", H - 4).attr("text-anchor", "middle").attr("font-size", 10).text(t("m2.moy", S.gen));
    const g = svg.selectAll(".l").data(L).join("g").attr("transform", (d, i) => `translate(0,${i * 24 + 12})`)
      .on("mousemove", (ev, d) => montrer(t("m2.bulle", d[0], d[1], d[2]), ev)).on("mouseleave", cacher);
    g.append("text").attr("x", m.l - 10).attr("y", 4).attr("text-anchor", "end").attr("font-weight", d => q && sansAccent(d[0]) === q ? 700 : 500).style("fill", COUL.encre).text(d => d[0]);
    g.append("line").attr("x1", x(0)).attr("x2", d => x(d[1])).attr("stroke", col).attr("stroke-width", 2);
    g.append("circle").attr("cx", d => x(d[1])).attr("r", 5).attr("fill", col);
    g.append("text").attr("x", d => x(d[1]) + 9).attr("y", 4).attr("class", "halo").text(d => F.pct1(d[1]));
  });
  // nuage : tous les prénoms de la génération, garçons et filles
  const zn = fig.querySelector(".m2-nuage"), W = zn.clientWidth, H = Math.min(680, Math.max(420, W * 0.6)), mg = { t: 10, r: 20, b: 40, l: 54 };
  const tous = ["h", "f"].flatMap(sx => (c[sx] ? c[sx].p.map(p => [p[0], p[1], p[2], sx]) : []));
  // abscisse = % morts avant X ans, ordonnée = naissances (log), comme dans M2 autonome
  const xs = d3.scaleLinear().domain([0, d3.max(tous, d => d[1]) * 1.05]).nice().range([mg.l, W - mg.r]);
  const ys = d3.scaleLog().domain(d3.extent(tous, d => d[2])).nice().range([H - mg.b, mg.t + 16]);
  const sv = d3.select(zn).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("width", "100%");
  const ty = ys.ticks(6).filter(v => [1, 2, 5].includes(+String(v)[0]));
  sv.append("g").attr("class", "axe").selectAll("line").data(ty).join("line").attr("x1", mg.l).attr("x2", W - mg.r).attr("y1", ys).attr("y2", ys).attr("stroke-dasharray", "1 3");
  sv.append("g").selectAll("text").data(ty).join("text").attr("x", mg.l - 8).attr("y", d => ys(d) + 4).attr("text-anchor", "end").text(F.court);
  sv.append("g").selectAll("text").data(xs.ticks(W < 560 ? 5 : 8)).join("text").attr("x", xs).attr("y", H - 20).attr("text-anchor", "middle").text(F.pct);
  sv.append("text").attr("x", W - mg.r).attr("y", H - 4).attr("text-anchor", "end").attr("font-weight", 600).text(t("m2.nuage.y", c) + " →");
  sv.append("text").attr("x", mg.l + 4).attr("y", mg.t + 8).attr("font-weight", 600).text("↑ " + t("m2.nuage.x"));
  const estQ = d => q && sansAccent(d[0]) === q;
  const taille = d => estQ(d) ? 15 : Math.max(9, Math.min(14, 5 + Math.log10(d[2]) * 1.5));
  // moins de prénoms : on place les plus donnés d'abord et on saute ceux qui chevauchent un mot déjà posé
  const poses = [], boites = [];
  [...tous].sort((a, b) => estQ(b) - estQ(a) || b[2] - a[2]).forEach(d => {
    const fs = taille(d), w = d[0].length * fs * 0.56 + 4, h = fs + 2, cx = xs(d[1]), cy = ys(d[2]);
    const bx = [cx - w / 2, cy - h * 0.8, cx + w / 2, cy + h * 0.2];
    if (!estQ(d) && boites.some(o => bx[0] < o[2] && bx[2] > o[0] && bx[1] < o[3] && bx[3] > o[1])) return;
    boites.push(bx); poses.push(d);
  });
  sv.append("g").selectAll("text").data(poses.reverse()).join("text")
    .attr("x", d => xs(d[1])).attr("y", d => ys(d[2])).attr("text-anchor", "middle")
    .attr("font-size", taille).attr("font-weight", d => estQ(d) ? 700 : 500)
    .style("fill", d => d[3] === "h" ? COUL.froid : COUL.chaudT).style("opacity", d => !q || estQ(d) ? 0.9 : 0.4)
    .attr("class", d => estQ(d) ? "halo" : null)
    .text(d => d[0]).on("mousemove", (ev, d) => montrer(t("m2.bulle", d[0], d[1], d[2]), ev)).on("mouseleave", cacher);
}

/* ---------- à propos ---------- */
function apropos() {
  document.getElementById("apropos-dl").innerHTML = ["source", "debut", "couverture", "lieux", "noms", "diffusion", "licence", "credits"]
    .map(k => `<dt>${t("apropos." + k)}</dt><dd>${t("apropos." + k + ".t")}</dd>`).join("");
}

/* ---------- navigation ---------- */
function navigation() {
  const barre = document.getElementById("barre"), liens = [...document.querySelectorAll("#menu a")];
  const sections = liens.map(a => document.querySelector(a.getAttribute("href")));
  const hero = document.getElementById("haut"), prog = document.getElementById("progression");
  const maj = () => {
    const y = scrollY, h = document.documentElement.scrollHeight - innerHeight;
    prog.style.width = (100 * y / Math.max(1, h)) + "%";
    const nuit = hero.getBoundingClientRect().bottom > barre.offsetHeight;
    barre.classList.toggle("sur-nuit", nuit); barre.classList.toggle("posee", !nuit);
    let actif = -1;
    sections.forEach((s, i) => { if (s && s.getBoundingClientRect().top < innerHeight * 0.35) actif = i; });
    liens.forEach((a, i) => a.classList.toggle("actif", i === actif));
    if (actif !== dernier) { // sur téléphone le sommaire défile : on garde le chapitre en cours visible
      dernier = actif;
      const ol = document.getElementById("menu");
      if (actif >= 0 && ol.scrollWidth > ol.clientWidth) ol.scrollTo({ left: liens[actif].parentElement.offsetLeft - 10, behavior: "smooth" });
    }
  };
  let dernier = -1;
  addEventListener("scroll", maj, { passive: true }); maj();
  const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add("vu"); io.unobserve(e.target); } }), { threshold: 0.12 });
  document.querySelectorAll(".revele").forEach(el => io.observe(el));
}

/* ---------- clavier et lecteurs d'écran ----------
   Chaque réglage redessine son graphe : on remet le focus où il était, et on décrit chaque dessin. */
function decrire(fig) {
  const txt = e => e ? e.textContent.trim() : "";
  const general = [txt(fig.querySelector(".titre-g")), txt(fig.querySelector(".sous-g"))].filter(Boolean).join(". ")
    || txt([...document.querySelectorAll("h3")].filter(h => h.compareDocumentPosition(fig) & 4).pop());
  fig.querySelectorAll("svg, canvas").forEach(d => {
    const legende = d.closest(".legende, .legende-log, .legende-div"), carte = d.closest(".petite-carte");
    if (d.tagName === "svg" && d.closest(".calendrier")) { d.setAttribute("aria-hidden", "true"); return; }   // repères du calendrier : la liste dessous les reprend
    const propre = txt(d.querySelector && d.querySelector(".titre-mini")) || txt(carte && carte.querySelector(".titre-mini-html")) || txt(!legende && d.previousElementSibling && d.previousElementSibling.matches(".titre-g") ? d.previousElementSibling : null);
    d.setAttribute("role", "img");
    d.setAttribute("aria-label", legende ? t("legende") : [d.dataset.resume || propre, general].filter((x, i, l) => x && l.indexOf(x) === i).join(". "));
  });
  fig.querySelectorAll(".puces button").forEach(b => b.setAttribute("aria-pressed", b.classList.contains("on")));
}
function accessible(id, rendre) {
  return () => {
    const fig = document.getElementById(id), actif = fig.contains(document.activeElement) ? document.activeElement : null;
    const cle = e => e.tagName + JSON.stringify(e.dataset) + (e.classList[0] === "on" ? "" : e.classList[0] || "");
    const quoi = actif && cle(actif), sel = actif && actif.selectionStart;
    rendre(); decrire(fig);
    if (!quoi) return;
    const e = [...fig.querySelectorAll("button, select, input")].find(x => cle(x) === quoi);
    if (e && e !== document.activeElement) { e.focus({ preventScroll: true }); if (sel != null && e.setSelectionRange) e.setSelectionRange(sel, sel); }
  };
}
v1 = accessible("v1", v1); v1b = accessible("v1b", v1b); v5 = accessible("v5", v5); v12 = accessible("v12", v12); v15 = accessible("v15", v15);
m5 = accessible("m5", m5); m3 = accessible("m3", m3); m3n = accessible("m3n", m3n); m3b = accessible("m3b", m3b); m4 = accessible("m4", m4); m2 = accessible("m2", m2);

/* ---------- démarrage ---------- */
formats();
RENDUS.push(() => { Points.G = null; Points.g = null; Points.dessiner(Points.fait ? 1 : 0); }, fiche, chiffres, v1, v1b, v5, v12, v15, m5, m3, m3n, m3b, m4, m2, apropos,
  () => { document.getElementById("compteur").textContent = F.n(D.intro.total); });
appliquerLangue(LANG, false);
fiche(); chiffres(); apropos(); navigation();
(document.fonts ? document.fonts.ready : Promise.resolve()).then(() => {
  [v1, v1b, v5, v12, v15, m5, m3, m3n, m3b, m4, m2].forEach(f => { try { f(); } catch (e) { console.error(f.name, e); } });
  compteur(); Points.lancer(); Points.ecouter();
});
let tempo, largeur = innerWidth;
addEventListener("resize", () => { if (innerWidth === largeur) return; largeur = innerWidth; clearTimeout(tempo); tempo = setTimeout(() => { Points.G = null; Points.g = null; Points.dessiner(1); Points.fait = true; [v1, v1b, v5, v12, v15, m5, m3, m3n, m3b, m4, m2].forEach(f => { try { f(); } catch (e) { console.error(f.name, e); } }); }, 200); });
