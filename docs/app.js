// Moteur BotPL v2 (Elo + Poisson Dixon-Coles + proxy tirs cadres)
// Parite exacte avec bot.py

const DC_RHO = -0.10;
const SOT_POIDS = 0.25;
const ELO_REGRESSION = 0.15;
const POIDS_ELO = 0.40;
const POISSON_DEMI_VIE = 365;
const POISSON_PRUDENCE = 6;
const DATA_URL = "./data/PL_matchs_2023_2026.csv";
const CAL_URL = "./data/PL_calendrier.csv";

function parseISODate(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return Date.UTC(y, m - 1, d);
}

function formatFR(iso) {
  const [y, m, d] = iso.split("-");
  return `${d}/${m}/${y}`;
}

function formatShortFR(iso) {
  const [, m, d] = iso.split("-");
  return `${d}/${m}`;
}

function todayISO() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function parseCSV(text) {
  const lines = text.replace(/^\uFEFF/, "").trim().split(/\r?\n/);
  if (lines.length < 2) return [];
  const headers = lines[0].split(",").map((h) => h.trim());
  const idx = (name) => headers.indexOf(name);
  const iSeason = idx("Season");
  const iDate = idx("Date");
  const iH = idx("HomeTeam");
  const iA = idx("AwayTeam");
  const iFTHG = idx("FTHG");
  const iFTAG = idx("FTAG");
  const iHST = idx("HST");
  const iAST = idx("AST");

  const rows = [];
  for (let i = 1; i < lines.length; i++) {
    if (!lines[i].trim()) continue;
    const cols = lines[i].split(",");
    const dStr = (cols[iDate] || "").trim();
    const h = (cols[iH] || "").trim();
    const a = (cols[iA] || "").trim();
    if (!dStr || !h || !a) continue;
    const hstRaw = iHST >= 0 ? (cols[iHST] || "").trim() : "";
    const astRaw = iAST >= 0 ? (cols[iAST] || "").trim() : "";
    rows.push({
      dateStr: dStr,
      dateMs: parseISODate(dStr),
      season: (cols[iSeason] || "").trim(),
      h,
      a,
      bh: parseInt(cols[iFTHG], 10),
      ba: parseInt(cols[iFTAG], 10),
      hst: hstRaw === "" ? null : parseFloat(hstRaw),
      ast: astRaw === "" ? null : parseFloat(astRaw),
    });
  }
  rows.sort((x, y) =>
    x.dateStr !== y.dateStr
      ? x.dateStr.localeCompare(y.dateStr)
      : x.h !== y.h
      ? x.h.localeCompare(y.h)
      : x.a.localeCompare(y.a)
  );
  return rows;
}

function parseCalendrier(text) {
  const lines = text.replace(/^\uFEFF/, "").trim().split(/\r?\n/);
  if (lines.length < 2) return [];
  const headers = lines[0].split(",").map((h) => h.trim());
  const iDate = headers.indexOf("Date");
  const iTime = headers.indexOf("Time");
  const iH = headers.indexOf("HomeTeam");
  const iA = headers.indexOf("AwayTeam");
  const rows = [];
  for (let i = 1; i < lines.length; i++) {
    if (!lines[i].trim()) continue;
    const cols = lines[i].split(",");
    const dateStr = (cols[iDate] || "").trim();
    const h = (cols[iH] || "").trim();
    const a = (cols[iA] || "").trim();
    if (!dateStr || !h || !a) continue;
    rows.push({
      dateStr,
      time: iTime >= 0 ? (cols[iTime] || "").trim() : "",
      h,
      a,
    });
  }
  rows.sort((x, y) =>
    x.dateStr !== y.dateStr
      ? x.dateStr.localeCompare(y.dateStr)
      : x.time !== y.time
      ? x.time.localeCompare(y.time)
      : x.h.localeCompare(y.h)
  );
  return rows;
}

class Elo {
  constructor(k = 20, avantage = 60, nouveau = 1420, regression = 0.0) {
    this.k = k;
    this.av = avantage;
    this.nouveau = nouveau;
    this.regression = regression;
    this.n = new Map();
    this.derniereSaison = null;
  }

  changerSaison(saison) {
    if (
      this.derniereSaison !== null &&
      saison !== this.derniereSaison &&
      this.regression > 0 &&
      this.n.size > 0
    ) {
      let sum = 0;
      for (const v of this.n.values()) sum += v;
      const moy = sum / this.n.size;
      for (const [e, r] of this.n.entries()) {
        this.n.set(e, r * (1.0 - this.regression) + moy * this.regression);
      }
    }
    this.derniereSaison = saison;
  }

  note(e, debut = false) {
    return this.n.has(e) ? this.n.get(e) : debut ? 1500.0 : this.nouveau;
  }

  apprendre(h, a, bh, ba, debut, saison = null) {
    if (saison !== null) this.changerSaison(saison);
    const rh = this.note(h, debut);
    const ra = this.note(a, debut);
    const attendu = 1.0 / (1.0 + Math.pow(10.0, (ra - rh - this.av) / 400.0));
    const reel = bh > ba ? 1.0 : bh < ba ? 0.0 : 0.5;
    const gain = this.k * (reel - attendu) * Math.sqrt(Math.max(1, Math.abs(bh - ba)));
    this.n.set(h, rh + gain);
    this.n.set(a, ra - gain);
  }

  probas(h, a) {
    const e = 1.0 / (1.0 + Math.pow(10.0, (this.note(a) - this.note(h) - this.av) / 400.0));
    const nul = 0.30 * (1.0 - Math.pow(Math.abs(2.0 * e - 1.0), 2));
    const v = Math.min(Math.max(e - nul / 2.0, 0.02), 0.96);
    const d = Math.max(1.0 - v - nul, 0.02);
    const s = v + nul + d;
    return [v / s, nul / s, d / s];
  }
}

function dixonColesTau(i, j, lh, la, rho) {
  if (rho === 0.0) return 1.0;
  if (i === 0 && j === 0) return 1.0 - lh * la * rho;
  if (i === 0 && j === 1) return 1.0 + lh * rho;
  if (i === 1 && j === 0) return 1.0 + la * rho;
  if (i === 1 && j === 1) return 1.0 - rho;
  return 1.0;
}

function factorial(n) {
  let r = 1;
  for (let i = 2; i <= n; i++) r *= i;
  return r;
}

const FACT = Array.from({ length: 11 }, (_, i) => factorial(i));

function poissonFit(passes, dateMs, demiVie = POISSON_DEMI_VIE, prudence = POISSON_PRUDENCE, sotW = SOT_POIDS) {
  const MS_PER_DAY = 86400000;
  const w = passes.map((m) => Math.pow(0.5, Math.max(0, (dateMs - m.dateMs) / MS_PER_DAY) / demiVie));
  let sw = 0;
  let mhNum = 0;
  let maNum = 0;
  const eqSet = new Set();

  for (let idx = 0; idx < passes.length; idx++) {
    const x = w[idx];
    const m = passes[idx];
    sw += x;
    mhNum += x * m.bh;
    maNum += x * m.ba;
    eqSet.add(m.h);
    eqSet.add(m.a);
  }
  const mh = mhNum / sw;
  const ma = maNum / sw;
  const eq = Array.from(eqSet);

  let bhEff = passes.map((m) => m.bh);
  let baEff = passes.map((m) => m.ba);

  if (sotW > 0.0) {
    let sh = 0, sa = 0, gh = 0, ga = 0;
    for (let idx = 0; idx < passes.length; idx++) {
      const m = passes[idx];
      if (m.hst !== null && m.ast !== null) {
        const x = w[idx];
        sh += x * m.hst;
        sa += x * m.ast;
        gh += x * m.bh;
        ga += x * m.ba;
      }
    }
    if (sh > 0 && sa > 0) {
      const echH = gh / sh;
      const echA = ga / sa;
      bhEff = passes.map((m) => (m.hst !== null ? (1.0 - sotW) * m.bh + sotW * m.hst * echH : m.bh));
      baEff = passes.map((m) => (m.ast !== null ? (1.0 - sotW) * m.ba + sotW * m.ast * echA : m.ba));
    }
  }

  let att = new Map(eq.map((e) => [e, 1.0]));
  let dfn = new Map(eq.map((e) => [e, 1.0]));

  for (let it = 0; it < 15; it++) {
    const numA = new Map(eq.map((e) => [e, prudence]));
    const denA = new Map(eq.map((e) => [e, prudence]));
    for (let idx = 0; idx < passes.length; idx++) {
      const x = w[idx];
      const m = passes[idx];
      numA.set(m.h, numA.get(m.h) + x * bhEff[idx]);
      denA.set(m.h, denA.get(m.h) + x * mh * dfn.get(m.a));
      numA.set(m.a, numA.get(m.a) + x * baEff[idx]);
      denA.set(m.a, denA.get(m.a) + x * ma * dfn.get(m.h));
    }
    att = new Map(eq.map((e) => [e, numA.get(e) / denA.get(e)]));

    const numD = new Map(eq.map((e) => [e, prudence]));
    const denD = new Map(eq.map((e) => [e, prudence]));
    for (let idx = 0; idx < passes.length; idx++) {
      const x = w[idx];
      const m = passes[idx];
      numD.set(m.a, numD.get(m.a) + x * bhEff[idx]);
      denD.set(m.a, denD.get(m.a) + x * mh * att.get(m.h));
      numD.set(m.h, numD.get(m.h) + x * baEff[idx]);
      denD.set(m.h, denD.get(m.h) + x * ma * att.get(m.a));
    }
    dfn = new Map(eq.map((e) => [e, numD.get(e) / denD.get(e)]));
  }

  return { mh, ma, att, dfn };
}

function poissonProbas(mod, h, a, rho = DC_RHO) {
  const lh = mod.mh * (mod.att.has(h) ? mod.att.get(h) : 0.8) * (mod.dfn.has(a) ? mod.dfn.get(a) : 1.2);
  const la = mod.ma * (mod.att.has(a) ? mod.att.get(a) : 0.8) * (mod.dfn.has(h) ? mod.dfn.get(h) : 1.2);
  const ph = Array.from({ length: 11 }, (_, i) => Math.exp(-lh) * Math.pow(lh, i) / FACT[i]);
  const pa = Array.from({ length: 11 }, (_, j) => Math.exp(-la) * Math.pow(la, j) / FACT[j]);

  let s = 0, v = 0, n = 0, p25 = 0;
  const cells = [];

  for (let i = 0; i <= 10; i++) {
    for (let j = 0; j <= 10; j++) {
      let p = ph[i] * pa[j] * dixonColesTau(i, j, lh, la, rho);
      if (p < 0) p = 0;
      s += p;
      if (i > j) v += p;
      else if (i === j) n += p;
      if (i + j > 2) p25 += p;
      cells.push({ i, j, p });
    }
  }
  cells.sort((x, y) => y.p - x.p);
  const topScores = cells.slice(0, 3).map((c) => ({ i: c.i, j: c.j, p: c.p / s }));
  const vn = v / s;
  const nn = n / s;
  return {
    probas: [vn, nn, Math.max(0, 1 - vn - nn)],
    lh,
    la,
    plus25: p25 / s,
    score: [topScores[0].i, topScores[0].j],
    topScores,
  };
}

function calculerPrediction(matchs, h, a, dateStr) {
  if (!matchs.length) throw new Error("Aucun match disponible.");
  const dateMs = parseISODate(dateStr);
  const derniereBase = matchs[matchs.length - 1].dateStr;
  const modeHistorique = dateStr <= derniereBase;
  const subset = modeHistorique ? matchs.filter((m) => m.dateStr < dateStr) : matchs;

  if (subset.length < 20) {
    throw new Error(`Pas assez de matchs avant le ${formatFR(dateStr)} (base à partir du ${formatFR(matchs[0].dateStr)}).`);
  }

  const elo = new Elo(20, 60, 1420, ELO_REGRESSION);
  const premiere = subset[0].season;
  for (const m of subset) {
    elo.apprendre(m.h, m.a, m.bh, m.ba, m.season === premiere, m.season);
  }

  const mod = poissonFit(subset, dateMs);
  const pRes = poissonProbas(mod, h, a, DC_RHO);
  const pe = elo.probas(h, a);
  const pp = pRes.probas;
  const mix = [
    POIDS_ELO * pe[0] + (1 - POIDS_ELO) * pp[0],
    POIDS_ELO * pe[1] + (1 - POIDS_ELO) * pp[1],
    POIDS_ELO * pe[2] + (1 - POIDS_ELO) * pp[2],
  ];

  return {
    home: h,
    away: a,
    dateStr,
    derniereDate: subset[subset.length - 1].dateStr,
    nbMatchs: subset.length,
    modeHistorique,
    mix,
    elo: pe,
    poisson: pp,
    lh: pRes.lh,
    la: pRes.la,
    plus25: pRes.plus25,
    score: pRes.score,
    topScores: pRes.topScores,
    eloHome: elo.note(h),
    eloAway: elo.note(a),
    eloMap: elo.n,
  };
}

// ---------- UI ----------
let allMatches = [];
let allFixtures = [];
let currentTeams = [];
let deferredPrompt = null;

const elStatus = document.getElementById("data-status");
const elHome = document.getElementById("select-home");
const elAway = document.getElementById("select-away");
const elDate = document.getElementById("input-date");
const elForm = document.getElementById("form-prono");
const elSwap = document.getElementById("btn-swap");
const elToday = document.getElementById("btn-today");
const elInstall = document.getElementById("btn-install");
const elDayBox = document.getElementById("day-matches-box");
const elDayTitle = document.getElementById("day-matches-title");
const elDayList = document.getElementById("day-matches-list");

const elResMatch = document.getElementById("res-match");
const elResMsg = document.getElementById("res-message");
const elResBody = document.getElementById("res-body");
const elResActual = document.getElementById("res-actual");
const elBarHome = document.getElementById("bar-home");
const elBarDraw = document.getElementById("bar-draw");
const elBarAway = document.getElementById("bar-away");
const elLblHome = document.getElementById("lbl-home");
const elLblAway = document.getElementById("lbl-away");
const elPctHome = document.getElementById("pct-home");
const elPctDraw = document.getElementById("pct-draw");
const elPctAway = document.getElementById("pct-away");
const elXg = document.getElementById("stat-xg");
const elScore = document.getElementById("stat-score");
const elO25 = document.getElementById("stat-o25");
const elTopScoresBox = document.getElementById("top-scores-box");
const elTopScoresList = document.getElementById("top-scores-list");
const elMeta = document.getElementById("res-meta");
const elEloBody = document.querySelector("#elo-table tbody");

function pct(v) {
  return `${Math.round(v * 100)}%`;
}

function escapeAttr(s) {
  return s.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function getTeamsForDate(dateStr) {
  const sameSeason = allMatches.filter((m) => m.season === (allMatches.find((x) => x.dateStr >= dateStr) || allMatches[allMatches.length - 1]).season);
  const set = new Set(sameSeason.map((m) => m.h));
  for (const t of currentTeams) set.add(t);
  return Array.from(set).sort((a, b) => a.localeCompare(b));
}

function getMatchesForDate(dateStr) {
  const map = new Map();
  // 1) Matchs deja joues a cette date (avec score reel)
  for (const m of allMatches) {
    if (m.dateStr === dateStr) {
      map.set(`${m.h}|${m.a}`, {
        dateStr: m.dateStr,
        h: m.h,
        a: m.a,
        badge: `${m.bh}-${m.ba}`,
        played: true,
        bh: m.bh,
        ba: m.ba,
      });
    }
  }
  // 2) Matchs programmes dans le calendrier a cette date
  for (const f of allFixtures) {
    if (f.dateStr === dateStr && !map.has(`${f.h}|${f.a}`)) {
      map.set(`${f.h}|${f.a}`, {
        dateStr: f.dateStr,
        h: f.h,
        a: f.a,
        badge: f.time || "À jouer",
        played: false,
      });
    }
  }
  return Array.from(map.values());
}

function getUpcomingFixtures(fromDateStr, limit = 10) {
  const upcoming = allFixtures.filter((f) => f.dateStr >= fromDateStr);
  const source = upcoming.length ? upcoming : allFixtures.slice(-limit);
  return source.slice(0, limit).map((f) => ({
    dateStr: f.dateStr,
    h: f.h,
    a: f.a,
    badge: `${formatShortFR(f.dateStr)}${f.time ? " • " + f.time : ""}`,
    played: false,
  }));
}

function populateSelectsForDate(dateStr, dayMatches, preserveSelection = true) {
  const prevHome = elHome.value;
  const prevAway = elAway.value;
  const allTeams = getTeamsForDate(dateStr);
  const dayTeamSet = new Set();
  for (const m of dayMatches) {
    dayTeamSet.add(m.h);
    dayTeamSet.add(m.a);
  }
  const dayTeams = Array.from(dayTeamSet).sort((a, b) => a.localeCompare(b));
  const otherTeams = allTeams.filter((t) => !dayTeamSet.has(t));

  let html = "";
  if (dayTeams.length) {
    html += `<optgroup label="Matchs du ${formatFR(dateStr)}">`;
    html += dayTeams.map((t) => `<option value="${escapeAttr(t)}">${escapeAttr(t)}</option>`).join("");
    html += `</optgroup>`;
    html += `<optgroup label="Toutes les équipes">`;
    html += otherTeams.map((t) => `<option value="${escapeAttr(t)}">${escapeAttr(t)}</option>`).join("");
    html += `</optgroup>`;
  } else {
    html = allTeams.map((t) => `<option value="${escapeAttr(t)}">${escapeAttr(t)}</option>`).join("");
  }

  elHome.innerHTML = html;
  elAway.innerHTML = html;

  if (preserveSelection && prevHome && allTeams.includes(prevHome) && prevAway && allTeams.includes(prevAway) && !dayMatches.length) {
    elHome.value = prevHome;
    elAway.value = prevAway;
  } else if (dayMatches.length) {
    elHome.value = dayMatches[0].h;
    elAway.value = dayMatches[0].a;
  } else if (allTeams.length > 1) {
    elHome.value = allTeams[0];
    elAway.value = allTeams[1];
  }
}

function highlightActiveChip() {
  const h = elHome.value;
  const a = elAway.value;
  const d = elDate.value;
  for (const btn of elDayList.querySelectorAll(".match-chip")) {
    const active = btn.dataset.h === h && btn.dataset.a === a && btn.dataset.date === d;
    btn.classList.toggle("active", active);
  }
}

function renderDayMatches(dateStr, autoSelectFirst = false) {
  const dayMatches = getMatchesForDate(dateStr);
  populateSelectsForDate(dateStr, dayMatches, !autoSelectFirst);

  let items = dayMatches;
  let title = `Matchs du ${formatFR(dateStr)} (${dayMatches.length})`;
  if (!items.length) {
    items = getUpcomingFixtures(dateStr, 10);
    if (items.length) {
      title = `Aucun match le ${formatFR(dateStr)} • Matchs du calendrier`;
    }
  }

  if (!items.length) {
    elDayBox.hidden = true;
    elDayList.innerHTML = "";
    return;
  }

  elDayBox.hidden = false;
  elDayTitle.textContent = title;
  elDayList.innerHTML = items
    .map(
      (m) =>
        `<button type="button" class="match-chip" data-date="${escapeAttr(m.dateStr)}" data-h="${escapeAttr(m.h)}" data-a="${escapeAttr(m.a)}">
          <span class="match-chip-teams">${escapeAttr(m.h)} - ${escapeAttr(m.a)}</span>
          <span class="match-chip-badge">${escapeAttr(m.badge)}</span>
        </button>`
    )
    .join("");

  for (const btn of elDayList.querySelectorAll(".match-chip")) {
    btn.addEventListener("click", () => {
      const targetDate = btn.dataset.date;
      if (targetDate !== elDate.value) {
        elDate.value = targetDate;
        populateSelectsForDate(targetDate, getMatchesForDate(targetDate), false);
        updateRankingForDate(targetDate);
      }
      elHome.value = btn.dataset.h;
      elAway.value = btn.dataset.a;
      highlightActiveChip();
      runPrediction();
    });
  }

  highlightActiveChip();
}

function renderRanking(eloMap) {
  const sorted = Array.from(eloMap.entries())
    .filter(([team]) => currentTeams.includes(team))
    .sort((a, b) => b[1] - a[1]);
  elEloBody.innerHTML = sorted
    .map(
      ([team, rating], idx) =>
        `<tr><td>${idx + 1}</td><td>${escapeAttr(team)}</td><td class="num">${Math.round(rating)}</td></tr>`
    )
    .join("");
}

function updateRankingForDate(dateStr) {
  if (!allMatches.length || !dateStr) return;
  const derniere = allMatches[allMatches.length - 1].dateStr;
  const subset = dateStr <= derniere ? allMatches.filter((m) => m.dateStr < dateStr) : allMatches;
  if (!subset.length) {
    elEloBody.innerHTML = "";
    return;
  }
  const elo = new Elo(20, 60, 1420, ELO_REGRESSION);
  const prem = subset[0].season;
  for (const m of subset) elo.apprendre(m.h, m.a, m.bh, m.ba, m.season === prem, m.season);
  renderRanking(elo.n);
}

function showError(title, msg) {
  elResMatch.textContent = title;
  elResMsg.textContent = msg;
  elResMsg.hidden = false;
  elResBody.hidden = true;
  elResActual.hidden = true;
  elTopScoresBox.hidden = true;
}

function runPrediction() {
  const h = elHome.value;
  const a = elAway.value;
  const d = elDate.value || todayISO();
  if (!allMatches.length) {
    showError("Données indisponibles", "Impossible de calculer sans le fichier des matchs.");
    return;
  }
  if (!h || !a) {
    showError("Sélection incomplète", "Veuillez choisir deux équipes.");
    return;
  }
  if (h === a) {
    showError("Sélection invalide", "Choisissez deux équipes différentes.");
    return;
  }
  try {
    const r = calculerPrediction(allMatches, h, a, d);
    elResMatch.textContent = `${r.home} - ${r.away} (${formatFR(r.dateStr)})`;
    elResMsg.hidden = true;
    elResBody.hidden = false;

    const played = allMatches.find((m) => m.dateStr === r.dateStr && m.h === r.home && m.a === r.away);
    if (played) {
      elResActual.textContent = `Score réel enregistré : ${played.bh} - ${played.ba}`;
      elResActual.hidden = false;
    } else {
      elResActual.hidden = true;
    }

    elBarHome.style.width = `${(r.mix[0] * 100).toFixed(2)}%`;
    elBarDraw.style.width = `${(r.mix[1] * 100).toFixed(2)}%`;
    elBarAway.style.width = `${(r.mix[2] * 100).toFixed(2)}%`;

    elLblHome.textContent = r.home;
    elLblAway.textContent = r.away;
    elPctHome.textContent = pct(r.mix[0]);
    elPctDraw.textContent = pct(r.mix[1]);
    elPctAway.textContent = pct(r.mix[2]);

    elXg.textContent = `${r.lh.toFixed(1)} - ${r.la.toFixed(1)}`;
    elScore.textContent = `${r.score[0]}-${r.score[1]} (${pct(r.topScores[0].p)})`;
    elO25.textContent = pct(r.plus25);

    elTopScoresBox.hidden = false;
    elTopScoresList.innerHTML = r.topScores
      .map((ts) => `<div class="score-pill"><strong>${ts.i}-${ts.j}</strong><span>${pct(ts.p)}</span></div>`)
      .join("");

    const mode = r.modeHistorique
      ? `Mode historique (${r.nbMatchs} matchs avant le ${formatFR(r.dateStr)})`
      : `Base complète (${r.nbMatchs} matchs jusqu'au ${formatFR(r.derniereDate)})`;
    elMeta.textContent =
      `${mode} • Elo ${Math.round(r.eloHome)} vs ${Math.round(r.eloAway)} • ` +
      `Poisson DC+SoT ${pct(r.poisson[0])}/${pct(r.poisson[1])}/${pct(r.poisson[2])}`;

    renderRanking(r.eloMap);
    highlightActiveChip();
  } catch (err) {
    showError("Erreur de prédiction", err.message);
  }
}

async function init() {
  elDate.value = todayISO();

  try {
    const [resData, resCal] = await Promise.all([
      fetch(DATA_URL, { cache: "no-store" }),
      fetch(CAL_URL, { cache: "no-store" }).catch(() => null),
    ]);
    if (!resData.ok) throw new Error(`HTTP ${resData.status}`);
    allMatches = parseCSV(await resData.text());
    if (!allMatches.length) throw new Error("Fichier CSV vide.");

    if (resCal && resCal.ok) {
      allFixtures = parseCalendrier(await resCal.text());
    }

    const last = allMatches[allMatches.length - 1];
    const teamSet = new Set(allMatches.filter((m) => m.season === last.season).map((m) => m.h));
    currentTeams = Array.from(teamSet).sort((x, y) => x.localeCompare(y));

    const calTxt = allFixtures.length ? ` • ${allFixtures.length} matchs au calendrier` : "";
    elStatus.textContent = `${allMatches.length} matchs • Données jusqu'au ${formatFR(last.dateStr)}${calTxt}`;

    renderDayMatches(elDate.value, true);
    updateRankingForDate(elDate.value);
  } catch (err) {
    elStatus.textContent = `Erreur de chargement des données (${err.message}).`;
    elStatus.classList.add("error");
  }

  elForm.addEventListener("submit", (e) => {
    e.preventDefault();
    runPrediction();
  });

  elHome.addEventListener("change", highlightActiveChip);
  elAway.addEventListener("change", highlightActiveChip);

  elSwap.addEventListener("click", () => {
    const tmp = elHome.value;
    elHome.value = elAway.value;
    elAway.value = tmp;
    highlightActiveChip();
  });

  elToday.addEventListener("click", () => {
    elDate.value = todayISO();
    renderDayMatches(elDate.value, true);
    updateRankingForDate(elDate.value);
  });

  elDate.addEventListener("change", () => {
    if (!elDate.value) return;
    renderDayMatches(elDate.value, true);
    updateRankingForDate(elDate.value);
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("./sw.js").catch(() => {});
  }

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferredPrompt = e;
    elInstall.hidden = false;
  });

  elInstall.addEventListener("click", async () => {
    if (!deferredPrompt) return;
    deferredPrompt.prompt();
    await deferredPrompt.userChoice;
    deferredPrompt = null;
    elInstall.hidden = true;
  });
}

if (typeof window !== "undefined") {
  init();
}
