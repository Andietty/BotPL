// Moteur BotPL v3 (Elo adaptatif + Poisson Dixon-Coles + proxy tirs cadres / tirs totaux)
// Parite exacte avec bot.py

const DC_RHO = -0.12;
const SOT_POIDS = 0.35;
const SH_POIDS = 0.15;
const ELO_REGRESSION = 0.15;
const POIDS_ELO = 0.35;
const POISSON_DEMI_VIE = 420;
const POISSON_PRUDENCE = 8;
const DRAW_SCALE = 1.18;
const DRAW_FENETRE = 400;
const DRAW_MIN = 0.20;
const DRAW_MAX = 0.42;

const LIGUES = [
  { code: "E0", nom: "Premier League", fichier: "./data/ligues/Premier_League.csv" },
  { code: "SP1", nom: "La Liga", fichier: "./data/ligues/La_Liga.csv" },
  { code: "I1", nom: "Serie A", fichier: "./data/ligues/Serie_A.csv" },
  { code: "D1", nom: "Bundesliga", fichier: "./data/ligues/Bundesliga.csv" },
  { code: "F1", nom: "Ligue 1", fichier: "./data/ligues/Ligue_1.csv" },
];
const CAL_MULTI_URL = "./data/calendrier.csv";
const CAL_PL_URL = "./data/PL_calendrier.csv";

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
  const iHS = idx("HS");
  const iAS = idx("AS");

  const rows = [];
  for (let i = 1; i < lines.length; i++) {
    if (!lines[i].trim()) continue;
    const cols = lines[i].split(",");
    const dStr = (cols[iDate] || "").trim();
    const h = (cols[iH] || "").trim();
    const a = (cols[iA] || "").trim();
    if (!dStr || !h || !a) continue;
    const num = (ix) => {
      if (ix < 0) return null;
      const raw = (cols[ix] || "").trim();
      return raw === "" ? null : parseFloat(raw);
    };
    rows.push({
      dateStr: dStr,
      dateMs: parseISODate(dStr),
      season: (cols[iSeason] || "").trim(),
      h,
      a,
      bh: parseInt(cols[iFTHG], 10),
      ba: parseInt(cols[iFTAG], 10),
      hst: num(iHST),
      ast: num(iAST),
      hs: num(iHS),
      as: num(iAS),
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

function parseCalendrier(text, defaultDiv = "E0") {
  const lines = text.replace(/^\uFEFF/, "").trim().split(/\r?\n/);
  if (lines.length < 2) return [];
  const headers = lines[0].split(",").map((h) => h.trim());
  const iDiv = headers.indexOf("Div");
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
      div: iDiv >= 0 ? (cols[iDiv] || "").trim() || defaultDiv : defaultDiv,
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
      : x.div !== y.div
      ? x.div.localeCompare(y.div)
      : x.h.localeCompare(y.h)
  );
  return rows;
}

function drawCAdaptatif(passes) {
  const rec = passes.slice(-DRAW_FENETRE);
  if (!rec.length) return 0.30;
  let nuls = 0;
  for (const m of rec) {
    if (m.bh === m.ba) nuls++;
  }
  const drEmp = nuls / rec.length;
  return Math.min(DRAW_MAX, Math.max(DRAW_MIN, drEmp * DRAW_SCALE));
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

  probas(h, a, drawC = 0.30) {
    const e = 1.0 / (1.0 + Math.pow(10.0, (this.note(a) - this.note(h) - this.av) / 400.0));
    const nul = drawC * (1.0 - Math.pow(Math.abs(2.0 * e - 1.0), 2));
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

function poissonFit(passes, dateMs, demiVie = POISSON_DEMI_VIE, prudence = POISSON_PRUDENCE, sotW = SOT_POIDS, shW = SH_POIDS) {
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

  const gw = 1.0 - sotW - shW;
  let bhEff = passes.map((m) => m.bh);
  let baEff = passes.map((m) => m.ba);

  if (sotW > 0.0 || shW > 0.0) {
    let shTot = 0, saTot = 0, ghSot = 0, gaSot = 0;
    let thTot = 0, taTot = 0, ghSh = 0, gaSh = 0;
    for (let idx = 0; idx < passes.length; idx++) {
      const m = passes[idx];
      const x = w[idx];
      if (m.hst !== null && m.ast !== null) {
        shTot += x * m.hst;
        saTot += x * m.ast;
        ghSot += x * m.bh;
        gaSot += x * m.ba;
      }
      if (m.hs !== null && m.as !== null) {
        thTot += x * m.hs;
        taTot += x * m.as;
        ghSh += x * m.bh;
        gaSh += x * m.ba;
      }
    }
    const echSotH = shTot > 0 ? ghSot / shTot : 0.0;
    const echSotA = saTot > 0 ? gaSot / saTot : 0.0;
    const echShH = thTot > 0 ? ghSh / thTot : 0.0;
    const echShA = taTot > 0 ? gaSh / taTot : 0.0;

    bhEff = passes.map((m) =>
      gw * m.bh +
      (sotW > 0 && m.hst !== null && shTot > 0 ? sotW * m.hst * echSotH : sotW * m.bh) +
      (shW > 0 && m.hs !== null && thTot > 0 ? shW * m.hs * echShH : shW * m.bh)
    );
    baEff = passes.map((m) =>
      gw * m.ba +
      (sotW > 0 && m.ast !== null && saTot > 0 ? sotW * m.ast * echSotA : sotW * m.ba) +
      (shW > 0 && m.as !== null && taTot > 0 ? shW * m.as * echShA : shW * m.ba)
    );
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

function calculerPrediction(matchs, h, a, dateStr, ligueCode = "E0") {
  if (!matchs || !matchs.length) throw new Error("Aucun match disponible pour cette ligue.");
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

  const drawC = drawCAdaptatif(subset);
  const mod = poissonFit(subset, dateMs);
  const pRes = poissonProbas(mod, h, a, DC_RHO);
  const pe = elo.probas(h, a, drawC);
  const pp = pRes.probas;
  const mix = [
    POIDS_ELO * pe[0] + (1 - POIDS_ELO) * pp[0],
    POIDS_ELO * pe[1] + (1 - POIDS_ELO) * pp[1],
    POIDS_ELO * pe[2] + (1 - POIDS_ELO) * pp[2],
  ];

  return {
    ligue: ligueCode,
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
    drawC,
  };
}

function analyserCombine(predictions) {
  let prodSimple = 1.0;
  let prodDouble = 1.0;
  const lignes = predictions.map((r) => {
    const [ph, pd, pa] = r.mix;
    const simples = [
      { code: "1", label: r.home, prob: ph },
      { code: "N", label: "Nul", prob: pd },
      { code: "2", label: r.away, prob: pa },
    ].sort((x, y) => y.prob - x.prob);
    const doubles = [
      { code: "1N", label: `${r.home} ou nul`, prob: ph + pd },
      { code: "12", label: `${r.home} ou ${r.away}`, prob: ph + pa },
      { code: "N2", label: `${r.away} ou nul`, prob: pd + pa },
    ].sort((x, y) => y.prob - x.prob);

    prodSimple *= simples[0].prob;
    prodDouble *= doubles[0].prob;
    return {
      home: r.home,
      away: r.away,
      dateStr: r.dateStr,
      ligue: r.ligue,
      simple: simples[0],
      double: doubles[0],
    };
  });
  return { lignes, prodSimple, prodDouble };
}

// ---------- UI ----------
const leagueData = new Map();
let allFixtures = [];
let activeLeague = "E0";
let combineItems = [];
let deferredPrompt = null;

const elStatus = document.getElementById("data-status");
const elLeague = document.getElementById("select-league");
const elHome = document.getElementById("select-home");
const elAway = document.getElementById("select-away");
const elDate = document.getElementById("input-date");
const elForm = document.getElementById("form-prono");
const elSwap = document.getElementById("btn-swap");
const elToday = document.getElementById("btn-today");
const elInstall = document.getElementById("btn-install");
const elAddCombine = document.getElementById("btn-add-combine");
const elClearCombine = document.getElementById("btn-clear-combine");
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

const elCombPicker = document.getElementById("combine-picker");
const elCombCalList = document.getElementById("combine-calendar-list");
const elCombEmpty = document.getElementById("combine-empty");
const elCombBody = document.getElementById("combine-body");
const elCombTableBody = document.querySelector("#combine-table tbody");
const elCombSimple = document.getElementById("comb-simple");
const elCombSimpleOdd = document.getElementById("comb-simple-odd");
const elCombDouble = document.getElementById("comb-double");
const elCombDoubleOdd = document.getElementById("comb-double-odd");

function pct(v) {
  return `${Math.round(v * 100)}%`;
}

function pct1(v) {
  return `${(v * 100).toFixed(1).replace(".", ",")}%`;
}

function escapeAttr(s) {
  return String(s).replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function leagueMatches() {
  return leagueData.get(activeLeague) || [];
}

function leagueName(code) {
  const f = LIGUES.find((l) => l.code === code);
  return f ? f.nom : code;
}

function getTeamsForSeason(matchs, dateStr) {
  if (!matchs.length) return [];
  const last = matchs[matchs.length - 1];
  const ref = matchs.find((x) => x.dateStr >= dateStr) || last;
  const set = new Set(matchs.filter((m) => m.season === ref.season).map((m) => m.h));
  for (const m of matchs.filter((x) => x.season === last.season)) set.add(m.h);
  return Array.from(set).sort((a, b) => a.localeCompare(b));
}

function isAlreadyPlayed(code, dateStr, h, a) {
  const matchs = leagueData.get(code) || [];
  return matchs.some((m) => m.dateStr === dateStr && m.h === h && m.a === a);
}

function getMatchesForDate(code, dateStr) {
  const today = todayISO();
  if (dateStr < today) return [];
  const list = [];
  for (const f of allFixtures) {
    if (f.div === code && f.dateStr === dateStr && !isAlreadyPlayed(code, f.dateStr, f.h, f.a)) {
      list.push({ div: code, dateStr, h: f.h, a: f.a, badge: f.time || "À jouer", played: false });
    }
  }
  return list;
}

function getUpcomingForLeague(code, fromDateStr, limit = 10) {
  const minDate = fromDateStr >= todayISO() ? fromDateStr : todayISO();
  return allFixtures
    .filter((f) => f.div === code && f.dateStr >= minDate && !isAlreadyPlayed(code, f.dateStr, f.h, f.a))
    .slice(0, limit)
    .map((f) => ({
      div: code,
      dateStr: f.dateStr,
      h: f.h,
      a: f.a,
      badge: `${formatShortFR(f.dateStr)}${f.time ? " • " + f.time : ""}`,
    }));
}

function populateSelects(dateStr, dayMatches, autoSelectFirst) {
  const matchs = leagueMatches();
  const prevH = elHome.value;
  const prevA = elAway.value;
  const allTeams = getTeamsForSeason(matchs, dateStr);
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
    html += `</optgroup><optgroup label="Toutes les équipes">`;
    html += otherTeams.map((t) => `<option value="${escapeAttr(t)}">${escapeAttr(t)}</option>`).join("");
    html += `</optgroup>`;
  } else {
    html = allTeams.map((t) => `<option value="${escapeAttr(t)}">${escapeAttr(t)}</option>`).join("");
  }
  elHome.innerHTML = html;
  elAway.innerHTML = html;

  if (!autoSelectFirst && prevH && allTeams.includes(prevH) && prevA && allTeams.includes(prevA) && !dayMatches.length) {
    elHome.value = prevH;
    elAway.value = prevA;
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
    btn.classList.toggle("active", btn.dataset.h === h && btn.dataset.a === a && btn.dataset.date === d);
  }
}

function updateStatus() {
  const matchs = leagueMatches();
  if (!matchs.length) {
    elStatus.textContent = "Données indisponibles pour ce championnat.";
    elStatus.classList.add("error");
    return;
  }
  elStatus.classList.remove("error");
  const last = matchs[matchs.length - 1];
  const today = todayISO();
  const nFix = allFixtures.filter(
    (f) => f.div === activeLeague && f.dateStr >= today && !isAlreadyPlayed(activeLeague, f.dateStr, f.h, f.a)
  ).length;
  const calTxt = nFix ? ` • ${nFix} matchs à venir` : " • Calendrier à mettre à jour";
  elStatus.textContent = `${leagueName(activeLeague)} • ${matchs.length} matchs jusqu'au ${formatFR(last.dateStr)}${calTxt}`;
}

function renderDayMatches(dateStr, autoSelectFirst = false) {
  const dayMatches = getMatchesForDate(activeLeague, dateStr);
  populateSelects(dateStr, dayMatches, autoSelectFirst);

  let items = dayMatches;
  let title = `Matchs du ${formatFR(dateStr)} (${dayMatches.length})`;
  if (!items.length) {
    items = getUpcomingForLeague(activeLeague, dateStr, 10);
    if (items.length) title = `Aucun match le ${formatFR(dateStr)} • Calendrier ${leagueName(activeLeague)}`;
  }

  if (!items.length) {
    elDayBox.hidden = false;
    elDayTitle.textContent = "Calendrier à mettre à jour";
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
        populateSelects(targetDate, getMatchesForDate(activeLeague, targetDate), false);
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
  const matchs = leagueMatches();
  if (!matchs.length) {
    elEloBody.innerHTML = "";
    return;
  }
  const curTeams = getTeamsForSeason(matchs, matchs[matchs.length - 1].dateStr);
  const sorted = Array.from(eloMap.entries())
    .filter(([team]) => curTeams.includes(team))
    .sort((a, b) => b[1] - a[1]);
  elEloBody.innerHTML = sorted
    .map(
      ([team, rating], idx) =>
        `<tr><td>${idx + 1}</td><td>${escapeAttr(team)}</td><td class="num">${Math.round(rating)}</td></tr>`
    )
    .join("");
}

function updateRankingForDate(dateStr) {
  const matchs = leagueMatches();
  if (!matchs.length || !dateStr) return;
  const derniere = matchs[matchs.length - 1].dateStr;
  const subset = dateStr <= derniere ? matchs.filter((m) => m.dateStr < dateStr) : matchs;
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
  const matchs = leagueMatches();
  const h = elHome.value;
  const a = elAway.value;
  const d = elDate.value || todayISO();
  if (!matchs.length) {
    showError("Données indisponibles", "Impossible de calculer sans le fichier des matchs.");
    return null;
  }
  if (!h || !a || h === a) {
    showError("Sélection invalide", "Choisissez deux équipes différentes.");
    return null;
  }
  try {
    const r = calculerPrediction(matchs, h, a, d, activeLeague);
    elResMatch.textContent = `[${leagueName(activeLeague)}] ${r.home} - ${r.away} (${formatFR(r.dateStr)})`;
    elResMsg.hidden = true;
    elResBody.hidden = false;

    const played = matchs.find((m) => m.dateStr === r.dateStr && m.h === r.home && m.a === r.away);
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
      `Poisson DC+xG ${pct(r.poisson[0])}/${pct(r.poisson[1])}/${pct(r.poisson[2])}`;

    renderRanking(r.eloMap);
    highlightActiveChip();
    return r;
  } catch (err) {
    showError("Erreur de prédiction", err.message);
    return null;
  }
}

// ---------- Combiné proposé ----------
function keyOf(r) {
  return `${r.ligue}|${r.dateStr}|${r.home}|${r.away}`;
}

function addToCombine(r) {
  if (!r) return;
  const k = keyOf(r);
  const existingIdx = combineItems.findIndex((x) => keyOf(x) === k);
  if (existingIdx >= 0) {
    combineItems.splice(existingIdx, 1);
    renderCombine();
    return;
  }
  if (combineItems.length >= 4) {
    alert("Maximum 4 matchs dans le combiné. Retirez un match ou cliquez sur « Vider ».");
    return;
  }
  combineItems.push(r);
  renderCombine();
}

function renderCombineCalendar() {
  const from = todayISO();
  const upcoming = allFixtures.filter(
    (f) => f.div === activeLeague && f.dateStr >= from && !isAlreadyPlayed(activeLeague, f.dateStr, f.h, f.a)
  );
  if (!upcoming.length) {
    elCombPicker.hidden = false;
    elCombCalList.innerHTML = `<p class="muted">Calendrier à mettre à jour</p>`;
    return;
  }
  elCombPicker.hidden = false;
  const selectedKeys = new Set(combineItems.map(keyOf));
  elCombCalList.innerHTML = upcoming
    .slice(0, 12)
    .map((f) => {
      const k = `${f.div}|${f.dateStr}|${f.h}|${f.a}`;
      const active = selectedKeys.has(k) ? " active" : "";
      return `<button type="button" class="match-chip${active}" data-div="${escapeAttr(f.div)}" data-date="${escapeAttr(f.dateStr)}" data-h="${escapeAttr(f.h)}" data-a="${escapeAttr(f.a)}">
        <span class="match-chip-teams">${escapeAttr(f.h)} - ${escapeAttr(f.a)}</span>
        <span class="match-chip-badge">${escapeAttr(formatShortFR(f.dateStr))}${f.time ? " • " + escapeAttr(f.time) : ""}</span>
      </button>`;
    })
    .join("");

  for (const btn of elCombCalList.querySelectorAll(".match-chip")) {
    btn.addEventListener("click", () => {
      const code = btn.dataset.div;
      const m = leagueData.get(code) || [];
      try {
        const r = calculerPrediction(m, btn.dataset.h, btn.dataset.a, btn.dataset.date, code);
        addToCombine(r);
      } catch (err) {
        alert(err.message);
      }
    });
  }
}

function renderCombine() {
  renderCombineCalendar();
  if (!combineItems.length) {
    elCombEmpty.hidden = false;
    elCombEmpty.textContent = "Ajoutez 2 à 4 matchs ci-dessus ou via le bouton « + Combiné ».";
    elCombBody.hidden = true;
    return;
  }
  if (combineItems.length === 1) {
    const r = combineItems[0];
    elCombEmpty.hidden = false;
    elCombEmpty.textContent = `1/4 sélectionné (${r.home} - ${r.away}). Ajoutez au moins 1 match supplémentaire.`;
    elCombBody.hidden = true;
    return;
  }
  const cb = analyserCombine(combineItems);
  elCombEmpty.hidden = true;
  elCombBody.hidden = false;
  elCombTableBody.innerHTML = cb.lignes
    .map(
      (x, idx) =>
        `<tr>
          <td><strong>${escapeAttr(x.home)} - ${escapeAttr(x.away)}</strong><br><span class="subtitle">${formatShortFR(x.dateStr)} • ${escapeAttr(x.ligue)}</span></td>
          <td>${escapeAttr(x.simple.label)}<br><strong>${pct(x.simple.prob)}</strong></td>
          <td>${escapeAttr(x.double.label)}<br><strong>${pct(x.double.prob)}</strong></td>
          <td><button type="button" class="btn-remove" data-idx="${idx}" aria-label="Retirer">✕</button></td>
        </tr>`
    )
    .join("");

  for (const btn of elCombTableBody.querySelectorAll(".btn-remove")) {
    btn.addEventListener("click", () => {
      combineItems.splice(Number(btn.dataset.idx), 1);
      renderCombine();
    });
  }

  elCombSimple.textContent = pct1(cb.prodSimple);
  elCombSimpleOdd.textContent = cb.prodSimple > 0 ? `≈ cote juste ${(1 / cb.prodSimple).toFixed(2)}` : "";
  elCombDouble.textContent = pct1(cb.prodDouble);
  elCombDoubleOdd.textContent = cb.prodDouble > 0 ? `≈ cote juste ${(1 / cb.prodDouble).toFixed(2)}` : "";
}

async function init() {
  elDate.value = todayISO();
  elLeague.innerHTML = LIGUES.map(
    (l) => `<option value="${escapeAttr(l.code)}">${escapeAttr(l.nom)}</option>`
  ).join("");
  elLeague.value = activeLeague;

  try {
    const [resCalMulti, ...resLeagues] = await Promise.all([
      fetch(CAL_MULTI_URL, { cache: "no-store" }).catch(() => null),
      ...LIGUES.map((l) => fetch(l.fichier, { cache: "no-store" }).catch(() => null)),
    ]);

    for (let i = 0; i < LIGUES.length; i++) {
      const r = resLeagues[i];
      if (r && r.ok) {
        leagueData.set(LIGUES[i].code, parseCSV(await r.text()));
      }
    }

    if (resCalMulti && resCalMulti.ok) {
      allFixtures = parseCalendrier(await resCalMulti.text(), "E0");
    } else {
      const resPl = await fetch(CAL_PL_URL, { cache: "no-store" }).catch(() => null);
      if (resPl && resPl.ok) {
        allFixtures = parseCalendrier(await resPl.text(), "E0");
      }
    }

    if (!leagueData.size) throw new Error("Aucun fichier de ligue accessible.");
    if (!leagueData.has(activeLeague)) activeLeague = Array.from(leagueData.keys())[0];
    elLeague.value = activeLeague;

    updateStatus();
    renderDayMatches(elDate.value, true);
    updateRankingForDate(elDate.value);
    renderCombine();
  } catch (err) {
    elStatus.textContent = `Erreur de chargement (${err.message}).`;
    elStatus.classList.add("error");
  }

  elLeague.addEventListener("change", () => {
    activeLeague = elLeague.value;
    updateStatus();
    renderDayMatches(elDate.value, true);
    updateRankingForDate(elDate.value);
    renderCombineCalendar();
  });

  elForm.addEventListener("submit", (e) => {
    e.preventDefault();
    runPrediction();
  });

  elAddCombine.addEventListener("click", () => {
    const r = runPrediction();
    if (r) addToCombine(r);
  });

  elClearCombine.addEventListener("click", () => {
    combineItems = [];
    renderCombine();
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
