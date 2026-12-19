function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
const escAttr = (value) => esc(value).replace(/`/g, "&#96;");
function _lsGet(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
function _lsSet(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {}
}
let trackedPlayerIds = [],
  currentBoxscoreOffset = 0,
  currentLeadersOffset = 0,
  currentLeague = _lsGet("league") || "nba";
function safeParse(raw, fallback) {
  try {
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}
const _pinnedStats = safeParse(_lsGet("pinnedStats"), {});
function _isPinned(pid, stat) {
  return !!_pinnedStats[pid + "_" + stat];
}
function _togglePin(pid, stat) {
  const k = pid + "_" + stat;
  if (_pinnedStats[k]) delete _pinnedStats[k];
  else _pinnedStats[k] = 1;
  _lsSet("pinnedStats", JSON.stringify(_pinnedStats));
}
function leagueParam() {
  return currentLeague === "wnba" ? "&league=wnba" : "";
}
function leagueQuery() {
  return currentLeague === "wnba" ? "?league=wnba" : "";
}
const _abortControllers = {};
function _fetchWithAbort(key, url) {
  _abortControllers[key] && _abortControllers[key].abort();
  const ctrl = new AbortController();
  _abortControllers[key] = ctrl;
  const timer = setTimeout(() => ctrl.abort(new Error("Request timed out")), 15e3);
  return fetch(url, { signal: ctrl.signal })
    .catch((e) => {
      // superseded by a newer request for the same key: settle never, so the stale caller renders nothing
      if (e.name === "AbortError") return new Promise(() => {});
      throw e;
    })
    .finally(() => clearTimeout(timer));
}
const STAT_TIERS = {
  points: [30, 20, 15],
  rebounds: [15, 10, 7],
  assists: [15, 10, 7],
  steals: [4, 3, 2],
  blocks: [4, 3, 2],
};
function statClass(stat, value) {
  const s = STAT_TIERS[stat];
  return !s || value <= 0
    ? ""
    : value >= s[0]
      ? "t-elite"
      : value >= s[1]
        ? "t-great"
        : value >= s[2]
          ? "t-good"
          : "";
}
function statVal(stat, value, extra = "") {
  const cls = [statClass(stat, value), extra].filter(Boolean).join(" ");
  return `<span class="v${cls ? " " + cls : ""}">${esc(value)}</span>`;
}
function loadingHtml(msg, inline) {
  return `<div class="loading${inline ? " inl" : ""}"><span class="spin"></span>${msg}</div>`;
}
function emptyHtml(title, msg) {
  return `<div class="empty">${title ? `<div class="empty-t">${title}</div>` : ""}<p>${msg}</p></div>`;
}
const pct = (value, digits) => {
  const n = Number(value);
  return Number.isFinite(n) ? `${(n * 100).toFixed(digits)}%` : "-";
};
const safeVal = (value) => (value == null ? "-" : esc(value));
// Lay cards out in as many columns as fit, each column as wide as its widest card.
function _alignGrid(grid) {
  const widths = Array.from(grid.children, (c) => c.offsetWidth);
  if (!widths[0]) return;
  grid.classList.add("eq");
  let lastAvail = 0;
  grid._fit = () => {
    const avail = grid.clientWidth;
    if (!avail || avail === lastAvail) return;
    lastAvail = avail;
    const gap = parseFloat(getComputedStyle(grid).columnGap) || 0;
    for (let n = widths.length; n >= 1; n--) {
      const cols = Array.from({ length: n }, (_, k) => Math.max(...widths.filter((_, i) => i % n === k)));
      if (n === 1 || cols.reduce((a, b) => a + b, 0) + gap * (n - 1) <= avail) {
        grid.style.gridTemplateColumns = cols.map((w) => `min(100%, ${w}px)`).join(" ");
        return;
      }
    }
  };
  grid._fit();
}
const _gridObserver = new ResizeObserver((entries) =>
  entries.forEach((e) => e.target.querySelector(".eq")?._fit?.()),
);
function _setSegOn(buttons, active) {
  buttons.forEach((b) => {
    b.classList.toggle("on", b === active);
    b.setAttribute("aria-pressed", b === active ? "true" : "false");
  });
}

function _dateLabel(offset) {
  const d = new Date();
  d.setDate(d.getDate() - offset);
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}
const _boxscoreDateBtns = Array.from(document.querySelectorAll("#bxDates button"));
const _leaderDateBtns = Array.from(document.querySelectorAll("#ldDates button"));
function _initDateSeg(buttons, onPick) {
  buttons.forEach((b) => {
    b.textContent = _dateLabel(parseInt(b.dataset.offset));
    b.addEventListener("click", () => {
      _setSegOn(buttons, b);
      onPick(parseInt(b.dataset.offset));
    });
  });
}
_initDateSeg(_boxscoreDateBtns, (o) => {
  currentBoxscoreOffset = o;
  loadBoxscores();
});
_initDateSeg(_leaderDateBtns, (o) => {
  currentLeadersOffset = o;
  loadLeaders();
});
function _loadDateLabels() {
  const league = currentLeague;
  fetch(`/api/dates${leagueQuery()}`)
    .then((r) => r.json())
    .then((t) => {
      if (league !== currentLeague) return;
      const fmt = (v) => {
        const d = new Date(v);
        return isNaN(d) ? v : d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
      };
      [
        [_boxscoreDateBtns, "boxscores"],
        [_leaderDateBtns, "leaders"],
      ].forEach(([buttons, view]) => {
        buttons.forEach((b) => {
          const i = parseInt(b.dataset.offset);
          if (t.dates[i]) b.textContent = fmt(t.dates[i]);
          if (t.hasGames && !t.hasGames[i]) b.hidden = true;
        });
        const first = buttons.find((b) => !b.hidden);
        if (!first || !buttons.find((b) => b.classList.contains("on") && b.hidden)) return;
        if (_activeView() === view) {
          first.click();
          return;
        }
        _setSegOn(buttons, first);
        if (view === "boxscores") currentBoxscoreOffset = parseInt(first.dataset.offset);
        else currentLeadersOffset = parseInt(first.dataset.offset);
      });
    })
    .catch(() => {});
}

function _poller(view, load) {
  let timer,
    armed = false;
  const run = () => {
    if (armed && !document.hidden && _activeView() === view) load(true);
  };
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && _activeView() === view) load(true);
  });
  return {
    arm() {
      armed = true;
      clearTimeout(timer);
      timer = setTimeout(run, 30e3);
    },
    stop() {
      armed = false;
      clearTimeout(timer);
    },
  };
}
const _sbPoll = _poller("scoreboard", loadScoreboard);
const _trPoll = _poller("tracker", loadTrackedStats);
const _bxPoll = _poller("boxscores", () => _bxLiveRefresh());

const _navRows = Array.from(document.querySelectorAll(".row[data-view]"));
const _views = Array.from(document.querySelectorAll("section.view"));
function _activeView() {
  const on = _views.find((s) => s.classList.contains("on"));
  return on ? on.id.slice(2) : "scoreboard";
}
function showView(view) {
  _navRows.forEach((b) => {
    const on = b.dataset.view === view;
    b.classList.toggle("on", on);
    if (on) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  _views.forEach((s) => s.classList.toggle("on", s.id === "v-" + view));
  document.getElementById("main").scrollTop = 0;
  switch (view) {
    case "scoreboard":
      loadScoreboard();
      break;
    case "boxscores":
      loadBoxscores();
      break;
    case "leaders":
      loadLeaders();
      break;
    case "standings":
      loadStandings();
      break;
    case "seasonGames":
      loadSeasonGames();
      break;
    case "injuries":
      loadInjuries();
      break;
    case "playoffs":
      loadPlayoffs();
      break;
    case "trades":
      loadTrades();
      break;
    case "seasonDoubles":
      loadSeasonDoubles();
      break;
    case "seasonLeaders":
      loadSeasonLeaders();
      break;
    case "seasonHighs":
      loadSeasonHighs();
  }
}
_navRows.forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));

function initPlayerSearch(inputId, resultsId, onSelect, buttonId) {
  const input = document.getElementById(inputId),
    list = document.getElementById(resultsId);
  let timer,
    idx = -1;
  const items = () => Array.from(list.querySelectorAll(".sr-item[data-id]"));
  const close = () => {
    list.hidden = true;
    idx = -1;
  };
  function pick(item) {
    if (!item || !item.dataset.id) return;
    onSelect(parseInt(item.dataset.id), item.dataset.name);
    input.value = "";
    close();
  }
  input.addEventListener("keydown", (e) => {
    const open = !list.hidden;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!open) return;
      const all = items();
      const next = e.key === "ArrowDown" ? Math.min(idx + 1, all.length - 1) : Math.max(idx - 1, 0);
      all.forEach((x) => x.classList.remove("on"));
      idx = next < 0 || next >= all.length ? -1 : next;
      if (idx >= 0) {
        all[idx].classList.add("on");
        all[idx].scrollIntoView({ block: "nearest" });
      }
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (open) {
        const all = items();
        pick(idx >= 0 ? all[idx] : all[0]);
      } else {
        const btn = document.getElementById(buttonId);
        if (!btn.disabled) btn.click();
      }
    } else if (e.key === "Escape") close();
  });
  input.addEventListener("input", () => {
    idx = -1;
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) {
      list.hidden = true;
      return;
    }
    timer = setTimeout(async () => {
      try {
        const r = await _fetchWithAbort(
          "search_" + inputId,
          `/api/players/search?q=${encodeURIComponent(q)}${leagueParam()}`,
        );
        if (!r.ok) throw new Error("Search failed");
        const d = await r.json();
        if (input.value.trim() !== q) return;
        list.innerHTML =
          d.players.length === 0
            ? '<div class="sr-item m">No players found</div>'
            : d.players
                .map(
                  (p) =>
                    `<div class="sr-item" data-id="${escAttr(p.id)}" data-name="${escAttr(p.name)}"><span>${esc(p.name)}</span><span class="sr-id">ID: ${esc(p.id)}</span></div>`,
                )
                .join("");
      } catch {
        if (input.value.trim() !== q) return;
        list.innerHTML = '<div class="sr-item m">Error searching</div>';
      }
      list.hidden = false;
    }, 300);
  });
  list.addEventListener("click", (e) => pick(e.target.closest(".sr-item")));
  document.addEventListener("click", (e) => {
    if (!input.contains(e.target) && !list.contains(e.target)) close();
  });
}

function _chip(name, action, idAttr) {
  return `<span class="chip">${esc(name)}<button class="chip-x" aria-label="Remove player" data-action="${action}"${idAttr}>&times;</button></span>`;
}
function addTrackedPlayer(id, name) {
  if (trackedPlayerIds.find((p) => p.id === id)) return;
  trackedPlayerIds.push({ id, name });
  updateTrackedPlayersUI();
}
function removeTrackedPlayer(id) {
  trackedPlayerIds = trackedPlayerIds.filter((p) => p.id !== id);
  updateTrackedPlayersUI();
}
function updateTrackedPlayersUI() {
  document.getElementById("trackedPlayers").innerHTML = trackedPlayerIds
    .map((p) => _chip(p.name, "removeTracked", ` data-player-id="${escAttr(p.id)}"`))
    .join("");
  document.getElementById("trackBtn").disabled = trackedPlayerIds.length === 0;
}
async function loadTrackedStats(quiet = false) {
  _trPoll.stop();
  if (trackedPlayerIds.length === 0) return;
  const el = document.getElementById("trackerContent");
  if (!quiet) el.innerHTML = loadingHtml("Loading player stats...");
  const league = currentLeague;
  try {
    const ids = trackedPlayerIds.map((p) => p.id).join(","),
      r = await _fetchWithAbort("trackedStats", `/api/players/stats?ids=${ids}${leagueParam()}`),
      d = await r.json();
    if (league !== currentLeague) return;
    if (!r.ok) throw new Error(d.detail || "Failed to load stats");
    _trPoll.arm();
    if (d.players.length === 0) {
      el.innerHTML = emptyHtml("No Active Games", "Selected players don't have games in progress today");
      return;
    }
    const cell = (p, stat, value, tierKey) => {
      const pid = escAttr(p.id);
      const pin = _isPinned(p.id, stat) ? "pin" : "";
      const inner = tierKey ? statVal(tierKey, value, pin) : `<span class="v${pin ? " pin" : ""}">${esc(value)}</span>`;
      return `<td class="n" data-pid="${pid}" data-stat="${stat}">${inner}</td>`;
    };
    el.innerHTML = `<div class="wrap"><table class="t ps pins"><thead><tr><th>Player</th><th>Team</th><th class="n">MIN</th><th class="n">PTS</th><th class="n">FG</th><th class="n">3 PT</th><th class="n">FT</th><th class="n">REB</th><th class="n">AST</th><th class="n">BLK</th><th class="n">STL</th><th class="n">PF</th></tr></thead><tbody>${d.players
      .map(
        (p) =>
          `<tr><td class="b">${_pLink(p.id, p.name)}</td><td>${esc(p.team)}</td>${cell(p, "min", p.minutes)}${cell(p, "pts", p.points, "points")}${cell(p, "fg", p.fg)}${cell(p, "3pt", p.threePointers)}${cell(p, "ft", p.ft)}${cell(p, "reb", p.rebounds, "rebounds")}${cell(p, "ast", p.assists, "assists")}${cell(p, "blk", p.blocks, "blocks")}${cell(p, "stl", p.steals, "steals")}${cell(p, "pf", p.fouls)}</tr>`,
      )
      .join("")}</tbody></table></div>`;
    el.querySelector(".pins").addEventListener("click", (e) => {
      const td = e.target.closest("td[data-stat]");
      if (!td) return;
      _togglePin(td.dataset.pid, td.dataset.stat);
      td.querySelector(".v").classList.toggle("pin");
    });
  } catch (e) {
    if (quiet) {
      _trPoll.arm();
      return;
    }
    el.innerHTML = emptyHtml("Error Loading Stats", esc(e.message));
  }
}

const _FLOW_COLS = [
  ["paint", "PA", "Points in the paint"],
  ["secondChance", "2C", "Second chance points"],
  ["fastBreak", "FB", "Fast break points"],
  ["offTurnovers", "TP", "Points off turnovers"],
  ["bench", "BP", "Bench points"],
  ["biggestLead", "BL", "Biggest lead"],
  ["biggestRun", "BR", "Biggest run"],
];
function _renderTopRow(body) {
  const teams = body.teams || [];
  const periods = Math.max(0, ...teams.map((t) => (t.periods || []).length));
  const flow = teams.some((t) => t.flow);
  const pHeads = Array.from({ length: periods }, (_, i) => (i < 4 ? `Q${i + 1}` : `OT${i - 3}`));
  const game = body.leadChanges != null || body.timesTied != null;
  const gameCells = `<td class="n sep" rowspan="${teams.length}">${safeVal(body.leadChanges)}</td><td class="n" rowspan="${teams.length}">${safeVal(body.timesTied)}</td>`;
  const table =
    teams.length && (periods || flow || game)
      ? `<div class="wrap"><table class="t dt-s"><thead><tr><th>Team</th>${periods ? '<th class="n">F</th>' : ""}${pHeads.map((h) => `<th class="n">${h}</th>`).join("")}${flow ? _FLOW_COLS.map(([, h, title], i) => `<th class="n${i === 0 && periods ? " sep" : ""}" title="${title}">${h}</th>`).join("") : ""}${game ? '<th class="n sep" title="Lead changes">LC</th><th class="n" title="Times tied">TT</th>' : ""}</tr></thead><tbody>${teams
          .map(
            (t, ti) =>
              `<tr><td class="b">${esc(t.tricode)}</td>${periods ? `<td class="n hl">${esc(t.score)}</td>` : ""}${pHeads.map((_, i) => `<td class="n">${t.periods?.[i] ? esc(t.periods[i].score) : "-"}</td>`).join("")}${flow ? _FLOW_COLS.map(([k], i) => `<td class="n${i === 0 && periods ? " sep" : ""}">${safeVal(t.flow?.[k])}</td>`).join("") : ""}${game && ti === 0 ? gameCells : ""}</tr>`,
          )
          .join("")}</tbody></table></div>`
      : "";
  const info = [];
  if (body.arena) info.push(["Arena", esc(body.arena)]);
  if (body.attendance) info.push(["Attendance", esc(body.attendance.toLocaleString("en-US"))]);
  if (body.officials && body.officials.length) info.push(["Officials", body.officials.map((o) => esc(o.name)).join(", ")]);
  const infoHtml = info.length
    ? `<div class="bx-info">${info.map(([k, v]) => `<span><span class="m">${k}</span> ${v}</span>`).join("")}</div>`
    : "";
  if (!table && !infoHtml) return "";
  return `<div class="bx-strip">${table}${infoHtml}</div>`;
}
const _signed = (v) => (v > 0 ? `+${v}` : esc(v ?? "-"));
function _renderTeamPlayersShort(team, nameCh) {
  const players = team.players.filter((p) => p.minutes !== "0:00" && p.minutes !== "0" && p.minutes !== 0);
  const cols = _BX_PLAYER_COLS.filter(([k]) => _bxCfg.player.includes(k));
  return `<div class="pt"><div class="pt-cap">${esc(team.name)} - ${esc(team.score)}</div><div class="wrap"><table class="t dt-p short"><colgroup><col style="width:calc(${nameCh}ch + 24px)">${cols.map(([, , , w]) => _bxCol(w)).join("")}</colgroup><thead><tr><th>Player</th>${cols.map(([, h]) => `<th class="n">${h}</th>`).join("")}</tr></thead><tbody>${players
    .map(
      (p) =>
        `<tr><td class="pl${p.starter ? " starter" : ""}" title="${escAttr(p.name)}">${p.onCourt ? '<span class="oc" title="On court"></span>' : ""}${_pLink(p.playerId, p.name)}</td>${cols.map(([, , f]) => `<td class="n">${f(p)}</td>`).join("")}</tr>`,
    )
    .join("")}</tbody></table></div></div>`;
}
function _renderTeamPlayers(team, nameCh) {
  const players = team.players.filter((p) => p.minutes !== "0:00" && p.minutes !== "0" && p.minutes !== 0);
  const inactive = (team.inactive || []).filter((i) => !/g league|two-way/i.test(i.reason ?? ""));
  const out = inactive.length
    ? `<div class="pt-out"><span class="m">Inactive:</span> ${inactive.map((i) => `${_pLink(i.playerId, i.name)} <span class="m">(${esc(i.reason)})</span>`).join(", ")}</div>`
    : "";
  return `<div class="pt"><div class="pt-cap">${esc(team.name)} - ${esc(team.score)}</div><div class="wrap"><table class="t dt-p"><colgroup><col style="width:calc(${nameCh}ch + 24px)">${[5, 3, 3, 3, 3, 5, 5, 5, 3, 3, 3, 3, 3].map(_bxCol).join("")}</colgroup><thead><tr><th>Player</th><th class="n">MIN</th><th class="n">PTS</th><th class="n">REB</th><th class="n">OR</th><th class="n">AST</th><th class="n">FG</th><th class="n">3 PT</th><th class="n">FT</th><th class="n">STL</th><th class="n">BLK</th><th class="n">TO</th><th class="n">PF</th><th class="n">+/-</th></tr></thead><tbody>${players
    .map(
      (p) =>
        `<tr><td class="pl${p.starter ? " starter" : ""}" title="${escAttr(p.name)}">${p.onCourt ? '<span class="oc" title="On court"></span>' : ""}${_pLink(p.playerId, p.name)}</td><td class="n m2">${esc(p.minutes)}</td><td class="n">${statVal("points", p.points)}</td><td class="n">${statVal("rebounds", p.rebounds)}</td><td class="n od">${esc(p.offRebounds)}</td><td class="n">${statVal("assists", p.assists)}</td><td class="n">${esc(p.fg)}</td><td class="n">${esc(p.threePt)}</td><td class="n">${esc(p.ft)}</td><td class="n">${statVal("steals", p.steals)}</td><td class="n">${statVal("blocks", p.blocks)}</td><td class="n">${esc(p.turnovers)}</td><td class="n">${esc(p.fouls)}</td><td class="n">${_signed(p.plusMinus)}</td></tr>`,
    )
    .join("")}</tbody></table></div>${out}</div>`;
}
const _bxNameCh = (d) => Math.max(...d.teams.flatMap((t) => t.players.map((p) => String(p.name ?? "").length)));
function _bxDetHtml(d) {
  const nameCh = _bxNameCh(d);
  return (
    (_bxShort ? "" : _renderTopRow(d)) +
    `<div class="bx-teams">${d.teams.map((t) => (_bxShort ? _renderTeamPlayersShort(t, nameCh) : _renderTeamPlayers(t, nameCh))).join("")}</div>`
  );
}
const _bxLiveIds = () =>
  [...document.querySelectorAll("#boxscoresContent .bxg.open")]
    .map((c) => c.dataset.gameId)
    .filter((id) => _bxDetails.has(id) && !String(_bxDetails.get(id).status ?? "").startsWith("Final"));
const _bxArm = () => (_bxLiveIds().length ? _bxPoll.arm() : _bxPoll.stop());
async function _bxLiveRefresh() {
  const ids = _bxLiveIds();
  if (!ids.length) return _bxPoll.stop();
  const league = currentLeague,
    offset = currentBoxscoreOffset;
  try {
    for (const id of ids) {
      const r = await _fetchWithAbort("bxLive_" + id, `/api/games/${encodeURIComponent(id)}/players`);
      if (r.ok) _bxDetails.set(id, await r.json());
    }
    const r = await _fetchWithAbort("bxLive", `/api/boxscores?days_offset=${offset}${leagueParam()}`);
    const data = await r.json();
    if (league !== currentLeague || offset !== currentBoxscoreOffset) return;
    if (r.ok && Array.isArray(data.boxscores) && data.boxscores.length) _bxGames = data.boxscores;
    _renderBoxscores();
  } catch {}
  _bxArm();
}
async function toggleGameDetails(gameId, card) {
  const det = card.querySelector(".bx-det");
  if (card.classList.contains("open")) {
    card.classList.remove("open");
    _bxArm();
    return;
  }
  det.innerHTML = loadingHtml("Loading player stats...", true);
  card.classList.add("open");
  try {
    const r = await _fetchWithAbort("gameDetails_" + gameId, `/api/games/${encodeURIComponent(gameId)}/players`),
      d = await r.json();
    if (!r.ok) throw new Error(d.detail);
    _bxDetails.set(gameId, d);
    det.innerHTML = _bxDetHtml(d);
    _bxArm();
  } catch {
    det.innerHTML = '<p class="m det-msg">Error loading player stats</p>';
  }
}

let _standingsData = null;
function renderStandings() {
  const el = document.getElementById("standingsContent");
  const card = (rows, title, po = 6, pi = 10, style = "") =>
    `<section class="card"${style}><h3 class="card-h">${title}</h3><div class="wrap"><table class="t st-t"><thead><tr><th class="rk">#</th><th>Team</th><th class="n">W</th><th class="n">L</th><th class="n">PCT</th><th class="n">GB</th><th class="n">Streak</th><th class="n">L10</th><th class="n">Home</th><th class="n">Away</th><th class="n">PPG</th><th class="n">OPP</th><th class="n">DIFF</th><th class="c">Games</th></tr></thead><tbody>${rows
      .map(
        (t, i) =>
          `<tr class="${i < po ? "po" : i < pi ? "pi" : ""}"><td class="rk">${i + 1}</td><td class="b">${esc(t.name)}</td><td class="n hl">${esc(t.wins)}</td><td class="n">${esc(t.losses)}</td><td class="n">${(100 * t.winPct).toFixed(1)}%</td><td class="n">${esc(t.gamesBack)}</td><td class="n">${esc(t.streak)}</td><td class="n">${esc(t.last10)}</td><td class="n">${esc(t.homeRecord)}</td><td class="n">${esc(t.awayRecord)}</td><td class="n">${safeVal(t.ppg)}</td><td class="n">${safeVal(t.oppPpg)}</td><td class="n">${_signed(t.diff)}</td><td class="c"><button class="mini" data-action="toggleTeamGames" data-team-id="${escAttr(t.teamId)}" aria-expanded="false">Details</button></td></tr><tr class="tdd" id="tg-details-${escAttr(t.teamId)}" hidden><td colspan="14"><div class="tg" id="tg-games-${escAttr(t.teamId)}"></div></td></tr>`,
      )
      .join("")}</tbody></table></div></section>`;
  try {
    el.innerHTML = _standingsData.all
      ? card(_standingsData.all, "Standings", 8, 8, ' style="width:fit-content;max-width:100%"')
      : `<div class="two">${card(_standingsData.east, "Eastern Conference")}${card(_standingsData.west, "Western Conference")}</div>`;
    const two = el.querySelector(".two");
    if (two) _alignGrid(two);
  } catch (e) {
    el.innerHTML = emptyHtml("Error Loading Standings", esc(e.message));
  }
}
async function toggleTeamGames(teamId, btn) {
  const detailRow = document.getElementById(`tg-details-${teamId}`);
  if (!detailRow.hidden) {
    detailRow.hidden = true;
    btn.textContent = "Details";
    btn.setAttribute("aria-expanded", "false");
    return;
  }
  detailRow.hidden = false;
  btn.textContent = "Hide";
  btn.setAttribute("aria-expanded", "true");
  const container = document.getElementById(`tg-games-${teamId}`);
  container.innerHTML = '<p class="m sm">Loading games...</p>';
  try {
    const r = await _fetchWithAbort("teamGames_" + teamId, `/api/standings/${teamId}/games` + leagueQuery()),
      d = await r.json();
    if (!r.ok) throw new Error(d.detail);
    const games = d.games || [];
    if (games.length === 0) {
      container.innerHTML = '<p class="m sm">No games played yet</p>';
      return;
    }
    const half = Math.ceil(games.length / 2);
    const tbl = (list) =>
      `<table class="t tdg"><thead><tr><th>Matchup</th><th class="n">Result</th></tr></thead><tbody>${list
        .map((g) => {
          const hw = g.homeScore > g.awayScore;
          const w = (v, win) => (win ? `<span class="t-elite">${esc(v)}</span>` : esc(v));
          return `<tr><td class="nw">${esc(g.date)} ${w(g.home, hw)}-${w(g.away, !hw)}</td><td class="n">${w(g.homeScore, hw)}-${w(g.awayScore, !hw)}</td></tr>`;
        })
        .join("")}</tbody></table>`;
    container.innerHTML = tbl(games.slice(0, half)) + (games.length > half ? tbl(games.slice(half)) : "");
  } catch {
    container.innerHTML = '<p class="s-out sm">Error loading games</p>';
  }
}
async function loadStandings(force = false) {
  if (_standingsData && !force) {
    renderStandings();
    return;
  }
  const el = document.getElementById("standingsContent");
  el.innerHTML = loadingHtml("Loading standings...");
  const league = currentLeague;
  try {
    const r = await _fetchWithAbort("standings", `/api/standings${leagueQuery()}`),
      d = await r.json();
    if (league !== currentLeague) return;
    if (!r.ok) throw new Error(d.detail || "Failed to load standings");
    _standingsData = d;
    renderStandings();
  } catch (e) {
    el.innerHTML = emptyHtml("Error Loading Standings", esc(e.message));
  }
}

const _TEAM_CODES = {
    atlanta: "ATL",
    boston: "BOS",
    brooklyn: "BKN",
    charlotte: "CHA",
    chicago: "CHI",
    cleveland: "CLE",
    dallas: "DAL",
    denver: "DEN",
    detroit: "DET",
    "golden st.": "GSW",
    houston: "HOU",
    indiana: "IND",
    "l.a. clippers": "LAC",
    "l.a. lakers": "LAL",
    memphis: "MEM",
    miami: "MIA",
    milwaukee: "MIL",
    minnesota: "MIN",
    "new orleans": "NOP",
    "new york": "NYK",
    "oklahoma city": "OKC",
    orlando: "ORL",
    philadelphia: "PHI",
    phoenix: "PHX",
    portland: "POR",
    sacramento: "SAC",
    "san antonio": "SAS",
    toronto: "TOR",
    utah: "UTA",
    washington: "WAS",
  },
  _RETURN_DATE_RE = /\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d+/i;
let injuriesData = null,
  injuriesView = "list";
function setInjuriesView(view) {
  injuriesView = view;
  const buttons = Array.from(document.querySelectorAll("#injViews button"));
  _setSegOn(buttons, buttons.find((b) => b.dataset.inj === view));
  injuriesData && renderInjuries();
}
function _injUpdatedLabel(data) {
  const d = data.updatedAt ? new Date(data.updatedAt) : null;
  const when =
    d && !isNaN(d)
      ? d.toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false })
      : data.lastUpdated || "unknown";
  return `Updated: ${esc(when)}`;
}
function renderInjuries() {
  const el = document.getElementById("injuriesContent");
  const data = injuriesData;
  if (!data) return;
  if (injuriesView === "list") {
    const rows = [];
    (data.injuries || []).forEach((teamEntry) => {
      (teamEntry.players || []).forEach((player) => {
        rows.push({ name: player.name, status: player.status, team: teamEntry.team });
      });
    });
    const perCol = Math.ceil(rows.length / 4);
    const columns = [
      rows.slice(0, perCol),
      rows.slice(perCol, 2 * perCol),
      rows.slice(2 * perCol, 3 * perCol),
      rows.slice(3 * perCol),
    ];
    const statusChip = (row) => {
      const statusRaw = String(row.status || "");
      const statusLower = statusRaw.toLowerCase();
      let shortStatus = "GTD";
      if (statusLower.includes("out for") || statusLower === "suspension") shortStatus = "OUT";
      else if (statusLower.includes("expected") || statusLower.includes("return"))
        shortStatus = statusRaw.match(_RETURN_DATE_RE)?.[0] || "TBD";
      else if (statusLower === "out") shortStatus = "OUT";
      const cls = shortStatus === "OUT" ? "s-out" : shortStatus === "GTD" ? "s-gtd" : "s-date";
      return { shortStatus: esc(shortStatus), cls };
    };
    const rowHtml = (row) => {
      const teamName = String(row.team || "");
      const teamLower = teamName.toLowerCase();
      const teamCode =
        _TEAM_CODES[teamLower] ||
        Object.entries(_TEAM_CODES).find(([k]) => teamLower.includes(k))?.[1] ||
        teamName.substring(0, 3).toUpperCase();
      const status = statusChip(row);
      return `<tr><td class="b el">${esc(row.name)}</td><td class="c m">${esc(teamCode)}</td><td class="n ${status.cls}">${status.shortStatus}</td></tr>`;
    };
    const colHtml = (items) =>
      `<div class="card"><table class="t inj-l"><colgroup><col><col style="width:36px"><col style="width:68px"></colgroup><thead><tr><th>Player</th><th class="c">Team</th><th class="n">Status</th></tr></thead><tbody>${items.map(rowHtml).join("")}</tbody></table></div>`;
    el.innerHTML = `<p class="note">${rows.length} injured | ${_injUpdatedLabel(data)}</p><div class="inj-cols">${columns.map(colHtml).join("")}</div>`;
    return;
  }
  el.innerHTML = `<p class="note">${_injUpdatedLabel(data)} | Source: ${esc(data.source)}</p><div class="inj-grp">${(data.injuries || [])
    .map((teamEntry) => {
      const players = teamEntry.players || [];
      return `<section class="card"><h3 class="card-h sm-h">${esc(teamEntry.team)} <span class="m nb">${players.length} player${players.length !== 1 ? "s" : ""}</span></h3><div class="wrap"><table class="t inj-g"><thead><tr><th>Player</th><th>Updated</th><th>Injury</th><th>Status</th></tr></thead><tbody>${players
        .map((player) => {
          const status = String(player.status || "");
          const statusLower = status.toLowerCase();
          const cls =
            statusLower.includes("out") || statusLower === "suspension"
              ? "s-out"
              : statusLower.includes("expected")
                ? "s-date"
                : "s-gtd";
          return `<tr><td class="b">${esc(player.name)}</td><td class="m sm">${esc(player.updated)}</td><td>${esc(player.injury)}</td><td class="${cls}">${esc(status)}</td></tr>`;
        })
        .join("")}</tbody></table></div></section>`;
    })
    .join("")}</div>`;
}
async function loadInjuries() {
  const el = document.getElementById("injuriesContent");
  el.innerHTML = loadingHtml("Loading injury report...");
  try {
    const r = await _fetchWithAbort("injuries", "/api/injuries");
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || "Failed to load injuries");
    if (!data.injuries || data.injuries.length === 0) {
      el.innerHTML = emptyHtml("No Injuries Reported", "All players are healthy!");
      return;
    }
    injuriesData = data;
    renderInjuries();
  } catch (e) {
    el.innerHTML = emptyHtml("Error Loading Injuries", esc(e.message));
  }
}

let lastNSelectedPlayer = null;
const _pLink = (id, name) =>
  id
    ? `<a class="plink" href="#" data-action="openProfile" data-player-id="${escAttr(id)}" data-name="${escAttr(name)}">${esc(name)}</a>`
    : esc(name);
function openProfile(id, name) {
  lastNSelectedPlayer = { id, name };
  document.getElementById("lastNPlayerChip").innerHTML = _chip(name, "clearLastNPlayer", "");
  document.getElementById("lastNBtn").disabled = false;
  showView("lastngames");
  loadPlayerProfile();
}
const PROFILE_RECENT_N = 10;
function _renderProfileBio(profile, fallbackName) {
  const bio = (profile && profile.bio) || {};
  const name = bio.name || fallbackName || "";
  const teamLine = [bio.teamName, bio.jersey ? `#${bio.jersey}` : "", bio.position].filter(Boolean).join(" · ");
  let heightStr = bio.height || "";
  const hParts = heightStr.match(/^(\d+)-(\d+)$/);
  if (hParts) {
    const cm = Math.round(parseInt(hParts[1]) * 30.48 + parseInt(hParts[2]) * 2.54);
    heightStr = `${heightStr} (${cm} cm)`;
  }
  let weightStr = "";
  if (bio.weight) {
    const kg = Math.round(parseInt(bio.weight) * 0.4536);
    weightStr = `${bio.weight} lbs (${kg} kg)`;
  }
  const physical = [heightStr, weightStr, bio.age ? `Age ${bio.age}` : "", bio.country].filter(Boolean).join(" · ");
  const draft = bio.draftYear
    ? `Draft ${esc(bio.draftYear)}${bio.draftNumber ? " #" + esc(bio.draftNumber) : ""}`
    : "";
  const meta = [
    draft,
    bio.school ? `College: ${esc(bio.school)}` : "",
    bio.experience != null ? `Experience: ${esc(bio.experience)} yrs` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  return `<div class="bio card"><div class="bio-n">${esc(name)}</div>${teamLine ? `<div class="bio-l1">${esc(teamLine)}</div>` : ""}${physical ? `<div class="bio-l2">${esc(physical)}</div>` : ""}${meta ? `<div class="bio-l3">${meta}</div>` : ""}</div>`;
}
function _renderCareerHighs(profile) {
  const highs = (profile && profile.careerHighs) || [];
  if (!highs.length) return "";
  const tiles = highs
    .map((c) => {
      const d = c.date
        ? new Date(`${c.date}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })
        : "";
      return `<div class="ch-t card"><div class="ch-v"><span class="ch-s">${esc(c.stat)}</span>${esc(c.value)}</div><div class="ch-m">${c.opponent ? `vs ${esc(c.opponent)}` : ""}</div><div class="ch-m">${esc(d)}</div></div>`;
    })
    .join("");
  return `<div class="ch"><div class="ch-h">Career Highs</div><div class="ch-g">${tiles}</div></div>`;
}
function _renderProfileCareer(profile, pct1) {
  const career = (profile && profile.career) || [];
  if (!career.length) return "";
  return `<div class="wrap"><table class="t ps"><thead><tr><th>Season</th><th>Team</th><th class="n">GP</th><th class="n">MIN</th><th class="n">PTS</th><th class="n">REB</th><th class="n">AST</th><th class="n">STL</th><th class="n">BLK</th><th class="n">FG%</th><th class="n">3 PT%</th><th class="n">FT%</th></tr></thead><tbody>${career
    .map(
      (r) =>
        `<tr><td class="b">${esc(r.season)}</td><td>${esc(r.team)}</td><td class="n">${esc(r.gp)}</td><td class="n">${esc(r.minutes)}</td><td class="n">${statVal("points", r.points)}</td><td class="n">${statVal("rebounds", r.rebounds)}</td><td class="n">${statVal("assists", r.assists)}</td><td class="n">${esc(r.steals)}</td><td class="n">${esc(r.blocks)}</td><td class="n">${pct1(r.fgPct)}</td><td class="n">${pct1(r.fg3Pct)}</td><td class="n">${pct1(r.ftPct)}</td></tr>`,
    )
    .join("")}</tbody></table></div>`;
}
async function loadPlayerProfile() {
  const player = lastNSelectedPlayer;
  if (!player) return;
  const el = document.getElementById("lastNContent");
  el.innerHTML = loadingHtml("Loading profile...");
  try {
    const [e, s, p] = await Promise.all([
        _fetchWithAbort(
          "lastNGames",
          `/api/players/${player.id}/last-n-games?n=${PROFILE_RECENT_N}${leagueParam()}`,
        ),
        _fetchWithAbort("lastNSeasonAvg", `/api/players/${player.id}/season-avg${leagueQuery()}`),
        _fetchWithAbort("playerProfile", `/api/players/${player.id}/profile${leagueQuery()}`),
      ]),
      a = await e.json(),
      n = s.ok ? await s.json() : null,
      profile = p.ok ? await p.json() : null;
    if (player !== lastNSelectedPlayer) return;
    const hasGames = a.games && a.games.length > 0;
    const hasProfile = profile && (profile.bio || (profile.career && profile.career.length));
    if (!hasGames && !hasProfile) {
      el.innerHTML = emptyHtml(
        "No Data Found",
        `No profile data available for ${esc((a && a.playerName) || player.name)}`,
      );
      return;
    }
    const played = a.games || [];
    const avgNum = (key) => {
      if (!played.length) return "0.0";
      return (played.reduce((sum, g) => sum + (Number(g[key]) || 0), 0) / played.length).toFixed(1);
    };
    const avgMinutes = () => {
      if (!played.length) return "0.0";
      const toMinutes = (value) => {
        const txt = String(value).trim();
        const m = txt.match(/^(\d+):(\d+)$/);
        if (m) return (Number(m[1]) || 0) + (Number(m[2]) || 0) / 60;
        return Number(txt) || 0;
      };
      return (played.reduce((sum, g) => sum + toMinutes(g.minutes), 0) / played.length).toFixed(1);
    };
    const avgPairPct = (key) => {
      if (!played.length) return "-";
      let made = 0,
        attempt = 0;
      played.forEach((g) => {
        const m = String(g[key] ?? "").match(/^(\d+)\/(\d+)$/);
        if (m) {
          made += Number(m[1]);
          attempt += Number(m[2]);
        }
      });
      if (!attempt) return "0.0%";
      return `${((made / attempt) * 100).toFixed(1)}%`;
    };
    const pct1 = (value) => {
      const v = Number(value);
      return Number.isFinite(v) ? `${v.toFixed(1)}%` : "-";
    };
    const recentHtml = hasGames
      ? `<div class="wrap"><table class="t ps"><thead><tr><th class="fit">Matchup</th><th class="n">MIN</th><th class="n">PTS</th><th class="n">FG</th><th class="n">3 PT</th><th class="n">FT</th><th class="n">REB</th><th class="n">AST</th><th class="n">BLK</th><th class="n">STL</th><th class="n">PF</th></tr></thead><tbody>${a.games
          .map((g, i) => {
            const po = i < a.playoffGames;
            return `<tr${po ? ' class="pg"' : ""}><td>${esc(g.matchup)}</td><td class="n">${esc(g.minutes)}</td><td class="n">${statVal("points", g.points)}</td><td class="n">${esc(g.fg)}</td><td class="n">${esc(g.threePointers)}</td><td class="n">${esc(g.ft)}</td><td class="n">${statVal("rebounds", g.rebounds)}</td><td class="n">${statVal("assists", g.assists)}</td><td class="n">${statVal("blocks", g.blocks)}</td><td class="n">${statVal("steals", g.steals)}</td><td class="n">${esc(g.fouls)}</td></tr>`;
          })
          .join("")}<tr class="avg"><td class="b">Last ${played.length} Games Average</td><td class="n">${avgMinutes()}</td><td class="n hl">${avgNum("points")}</td><td class="n">${avgPairPct("fg")}</td><td class="n">${avgPairPct("threePointers")}</td><td class="n">${avgPairPct("ft")}</td><td class="n">${avgNum("rebounds")}</td><td class="n">${avgNum("assists")}</td><td class="n">${avgNum("blocks")}</td><td class="n">${avgNum("steals")}</td><td class="n">${avgNum("fouls")}</td></tr></tbody></table></div>`
      : "";
    const seasonHtml = n
      ? `<div class="sa"><div class="ch-h">${esc(n.season)} Averages</div><div class="wrap"><table class="t ps sa-t"><thead><tr><th class="n">GP</th><th class="n">MIN</th><th class="n">PTS</th><th class="n">REB</th><th class="n">AST</th><th class="n">BLK</th><th class="n">STL</th><th class="n">FG%</th><th class="n">3P%</th><th class="n">FT%</th><th class="n">PF</th></tr></thead><tbody><tr><td class="n">${esc(n.gp)}</td><td class="n">${esc(n.minutes)}</td><td class="n hl">${esc(n.points)}</td><td class="n">${esc(n.rebounds)}</td><td class="n">${esc(n.assists)}</td><td class="n">${esc(n.blocks)}</td><td class="n">${esc(n.steals)}</td><td class="n">${pct1(n.fgPct)}</td><td class="n">${pct1(n.fg3Pct)}</td><td class="n">${pct1(n.ftPct)}</td><td class="n">${esc(n.fouls)}</td></tr></tbody></table></div></div>`
      : "";
    const careerHtml = _renderProfileCareer(profile, pct1);
    const panel = (title, html, fallback) =>
      `<section class="card"><h3 class="card-h">${title}</h3>${html || `<p class="m det-msg">${fallback}</p>`}</section>`;
    el.innerHTML =
      _renderProfileBio(profile, player.name) +
      _renderCareerHighs(profile) +
      seasonHtml +
      `<div class="prof">${panel("Last 10 Games", recentHtml, "No recent games")}${panel("Career Stats", careerHtml, "No career data")}</div>`;
  } catch {
    if (player !== lastNSelectedPlayer) return;
    el.innerHTML = emptyHtml("Error Loading Stats", "Error loading stats");
  }
}
function clearLastNPlayer() {
  lastNSelectedPlayer = null;
  document.getElementById("lastNPlayerChip").innerHTML = "";
  document.getElementById("lastNBtn").disabled = true;
}

let playoffsData = null,
  activeConference = "east";
const _poButtons = Array.from(document.querySelectorAll("#poConfs button"));
function _renderPlayoffs() {
  if (activeConference === "finals" && !playoffsData.all) showFinals();
  else showConference(activeConference);
}
async function loadPlayoffs(force = false) {
  if (playoffsData && !force) {
    _renderPlayoffs();
    return;
  }
  const el = document.getElementById("playoffsContent");
  el.innerHTML = loadingHtml("Loading bracket...");
  const league = currentLeague;
  try {
    const r = await _fetchWithAbort("playoffs", `/api/playoffs${leagueQuery()}`),
      d = await r.json();
    if (league !== currentLeague) return;
    if (!r.ok) throw new Error(d.detail || "Failed to load bracket");
    playoffsData = d;
    _renderPlayoffs();
  } catch (e) {
    el.innerHTML = emptyHtml("Error Loading Bracket", esc(e.message));
  }
}
function showConference(conf) {
  if (!playoffsData) return;
  const el = document.getElementById("playoffsContent");
  const seg = document.getElementById("poConfs");
  if (playoffsData.all) {
    seg.hidden = true;
    el.innerHTML = drawBracket(playoffsData.all, "Playoff Bracket", {}, playoffsData.seriesResults || {}, true);
    return;
  }
  seg.hidden = false;
  activeConference = conf;
  _setSegOn(_poButtons, _poButtons.find((b) => b.dataset.conference === conf));
  const piA = (playoffsData.playinActual && playoffsData.playinActual[conf]) || {};
  el.innerHTML = drawBracket(
    conf === "east" ? playoffsData.east : playoffsData.west,
    `${conf === "east" ? "Eastern Conference" : "Western Conference"} ${esc(playoffsData.season || "")}`,
    piA,
    playoffsData.seriesResults || {},
  );
}
function showFinals() {
  if (!playoffsData) return;
  activeConference = "finals";
  const el = document.getElementById("playoffsContent");
  _setSegOn(_poButtons, _poButtons.find((b) => b.dataset.action === "showFinals"));
  const f = playoffsData.finals;
  if (!f || (!f.east && !f.west)) {
    el.innerHTML = emptyHtml("NBA Finals", "Conference Finals still in progress");
    return;
  }
  const eastName = f.east ? esc(f.east.name) : "TBD";
  const westName = f.west ? esc(f.west.name) : "TBD";
  const eastW = f.east && f.seriesScore ? f.seriesScore[String(f.east.teamId)] || 0 : 0;
  const westW = f.west && f.seriesScore ? f.seriesScore[String(f.west.teamId)] || 0 : 0;
  const header = `<div class="card fin-h"><div class="fin-t"><div class="fin-c">East</div><div class="fin-n">${eastName}</div></div><div class="fin-s">${esc(eastW)} - ${esc(westW)}</div><div class="fin-t"><div class="fin-c">West</div><div class="fin-n">${westName}</div></div></div>`;
  if (!f.games || f.games.length === 0) {
    el.innerHTML = `<div class="fin">${header}${emptyHtml("", "No games played yet")}</div>`;
    return;
  }
  const games = f.games
    .map((g, i) => {
      const d = g.date ? new Date(`${g.date}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" }) : "";
      return `<article class="bxg" data-action="toggleGameDetails" data-game-id="${escAttr(g.gameId)}"><div class="fin-row"><span class="fin-gn">Game ${i + 1}<span class="m">${esc(d)}</span></span><span class="fin-sc">${esc(g.home?.tricode || "—")} <b>${esc(g.home?.score ?? "—")}</b> - <b>${esc(g.away?.score ?? "—")}</b> ${esc(g.away?.tricode || "—")}</span></div><button class="bx-more" title="Player details" aria-label="Player details">▼</button><div class="bx-det"></div></article>`;
    })
    .join("");
  el.innerHTML = `<div class="fin">${header}${games}</div>`;
}
function drawBracket(t, title, piA, _sr, wnba = false) {
  const SW = 320,
    X = [0, 376, 752],
    seed7 = piA.seed7TeamId,
    g3w = piA.g3WinnerTeamId;
  const ts = [...t].sort((a, b) => a.rank - b.rank);
  const _wR1 = wnba ? 2 : 4,
    _wSF = wnba ? 3 : 4;
  const s7 = wnba
    ? ts[6]
    : seed7
      ? t.find((x) => x.teamId === seed7)
      : { rank: 7, name: "Game 1 Winner", wins: "", losses: "", teamId: null };
  const s8 = wnba
    ? ts[7]
    : g3w
      ? t.find((x) => x.teamId === g3w)
      : { rank: 8, name: "Game 3 Winner", wins: "", losses: "", teamId: null };
  const r = [ts[0], s8, ts[3], ts[4], ts[2], ts[5], ts[1], s7];
  const serMap = {};
  const pairs = [
    [0, 1],
    [2, 3],
    [4, 5],
    [6, 7],
  ];
  pairs.forEach(([ai, bi]) => {
    const tA = r[ai],
      tB = r[bi];
    if (!tA || !tB || !tA.teamId || !tB.teamId) return;
    const sd = _sr[`${Math.min(tA.teamId, tB.teamId)}_${Math.max(tA.teamId, tB.teamId)}`];
    if (sd) {
      serMap[tA.teamId] = { w: sd[String(tA.teamId)] || 0, l: sd[String(tB.teamId)] || 0 };
      serMap[tB.teamId] = { w: sd[String(tB.teamId)] || 0, l: sd[String(tA.teamId)] || 0 };
    }
  });
  const _r1Winners = pairs.map(([ai, bi]) => {
    const tA = r[ai],
      tB = r[bi];
    if (!tA || !tB || !tA.teamId || !tB.teamId) return null;
    const sA = serMap[tA.teamId];
    if (sA && sA.w >= _wR1) return tA;
    const sB = serMap[tB.teamId];
    if (sB && sB.w >= _wR1) return tB;
    return null;
  });
  function _getSeries(tA, tB) {
    if (!tA || !tB || !tA.teamId || !tB.teamId) return null;
    const sd = _sr[`${Math.min(tA.teamId, tB.teamId)}_${Math.max(tA.teamId, tB.teamId)}`];
    if (!sd) return null;
    return {
      [tA.teamId]: { w: sd[String(tA.teamId)] || 0, l: sd[String(tB.teamId)] || 0 },
      [tB.teamId]: { w: sd[String(tB.teamId)] || 0, l: sd[String(tA.teamId)] || 0 },
    };
  }
  function _findWinner(tA, tB, sr, win = _wSF) {
    if (!sr) return null;
    if (tA && sr[tA.teamId] && sr[tA.teamId].w >= win) return tA;
    if (tB && sr[tB.teamId] && sr[tB.teamId].w >= win) return tB;
    return null;
  }
  const _semiSr = [_getSeries(_r1Winners[0], _r1Winners[1]), _getSeries(_r1Winners[2], _r1Winners[3])];
  const _semiWinners = [
    _findWinner(_r1Winners[0], _r1Winners[1], _semiSr[0]),
    _findWinner(_r1Winners[2], _r1Winners[3], _semiSr[1]),
  ];
  const _cfSr = _getSeries(_semiWinners[0], _semiWinners[1]);
  const _cfWinner = _findWinner(_semiWinners[0], _semiWinners[1], _cfSr, 4);
  function _recStr(sr, team) {
    if (!sr || !team || !sr[team.teamId]) return "";
    const e = sr[team.teamId];
    return `${e.w}-${e.l}`;
  }
  function slot(x, y, team, cls, recOverride) {
    const sd = serMap[team.teamId];
    const rec = recOverride !== undefined ? recOverride : sd ? `${sd.w}-${sd.l}` : `${team.wins}-${team.losses}`;
    const seedCls = team.rank <= (wnba ? 8 : 6) ? "sd-po" : "sd-pi";
    return `<div class="slot${team.teamId ? "" : " ph"}${cls}" style="left:${x}px;top:${y}px"><span class="sd ${seedCls}">${esc(team.rank)}</span><span class="sn">${esc(team.name)}</span><span class="sr">${esc(rec)}</span></div>`;
  }
  const placeholder = (x, y, label, cls) =>
    `<div class="slot ph mid${cls}" style="left:${x}px;top:${y}px"><span class="sn">${label}</span></div>`;
  const joint = (x, top, height) =>
    `<i class="br" style="left:${x}px;top:${top}px;height:${height}px;width:28px"></i><i class="hz" style="left:${x + 28}px;top:${top + height / 2}px;width:28px"></i>`;
  const parts = [
    `<div class="bh" style="left:${X[0]}px;width:${SW}px">FIRST ROUND</div>`,
    `<div class="bh" style="left:${X[1]}px;width:${SW}px">SEMIFINALS</div>`,
    `<div class="bh" style="left:${X[2]}px;width:${SW}px">${wnba ? "FINALS" : "CONF. FINALS"}</div>`,
  ];
  const semiTops = [];
  pairs.forEach(([ai, bi], i) => {
    const top = 26 + 82 * i;
    if (r[ai]) parts.push(slot(X[0], top, r[ai], ""));
    if (r[bi]) parts.push(slot(X[0], top + 36, r[bi], ""));
    parts.push(joint(SW, top + 16, 36));
    semiTops.push(top + 18);
  });
  semiTops.forEach((top, i) => {
    const team = _r1Winners[i];
    parts.push(
      team ? slot(X[1], top, team, "", _recStr(_semiSr[Math.floor(i / 2)], team)) : placeholder(X[1], top, "Semifinal", ""),
    );
  });
  [0, 1].forEach((i) => {
    const c0 = semiTops[2 * i] + 16,
      c1 = semiTops[2 * i + 1] + 16,
      top = (c0 + c1) / 2 - 16,
      team = _semiWinners[i];
    parts.push(joint(X[1] + SW, c0, c1 - c0));
    parts.push(
      team
        ? slot(X[2], top, team, _cfWinner && team === _cfWinner ? " cf" : "", _recStr(_cfSr, team))
        : placeholder(X[2], top, wnba ? "Finals" : "Conf. Finals", " cf"),
    );
  });
  let html = `<div class="bracket-wrap wrap"><div class="bracket" style="width:${X[2] + SW}px;height:340px" aria-label="${escAttr(title)} bracket">${parts.join("")}</div></div>`;
  if (!wnba) html += _drawPlayIn(t.slice(6, 10), piA);
  return html;
}
function _drawPlayIn(o, piA) {
  const scrs = piA.gameScores || {};
  const piKey = (a, b) => (a.teamId < b.teamId ? a.teamId + "_" + b.teamId : b.teamId + "_" + a.teamId);
  function sT(t, sc) {
    if (!t || !sc || sc[String(t.teamId)] == null) return t;
    return Object.assign({}, t, { gameScore: sc[String(t.teamId)] });
  }
  function piSlot(team, win) {
    if (!team) team = { rank: "?", name: "—", wins: "?", losses: "?" };
    const seed = (piA.initialSeeds && piA.initialSeeds[String(team.teamId)]) || team.rank;
    const rec =
      team.gameScore != null
        ? String(team.gameScore)
        : !team.losses || team.losses === "?"
          ? "—"
          : team.wins + "-" + team.losses;
    return `<div class="slot${team.teamId ? "" : " ph"}${win ? " piw" : ""}"><span class="sd sd-pi">${esc(seed)}</span><span class="sn">${esc(team.name)}</span><span class="sr">${esc(rec)}</span></div>`;
  }
  const matchup = (top, bot, label, result, topWin, botWin) =>
    `<div class="pig"><div class="pig-l">${label}</div>${piSlot(top, topWin)}${piSlot(bot, botWin)}<div class="pig-r">${result}</div></div>`;
  const g1Sc = o[0] && o[1] ? scrs[piKey(o[0], o[1])] : null;
  const g2Sc = o[2] && o[3] ? scrs[piKey(o[2], o[3])] : null;
  const g1WinIdx = piA.seed7TeamId && o[0] ? (o[0].teamId === piA.seed7TeamId ? 0 : 1) : -1;
  const g2WinIdx = piA.g2WinnerTeamId && o[2] ? (o[2].teamId === piA.g2WinnerTeamId ? 0 : 1) : -1;
  const g3TopPh = { rank: "?", name: "G1 Loser", wins: "?", losses: "?" };
  const g3BotPh = { rank: "?", name: "G2 Winner", wins: "?", losses: "?" };
  const g3Top =
    piA.g1LoserTeamId && o[0]
      ? o[0].teamId === piA.g1LoserTeamId
        ? o[0]
        : o[1] && o[1].teamId === piA.g1LoserTeamId
          ? o[1]
          : g3TopPh
      : g3TopPh;
  const g3Bot =
    piA.g2WinnerTeamId && o[2]
      ? o[2].teamId === piA.g2WinnerTeamId
        ? o[2]
        : o[3] && o[3].teamId === piA.g2WinnerTeamId
          ? o[3]
          : g3BotPh
      : g3BotPh;
  const g3Sc = g3Top.teamId && g3Bot.teamId ? scrs[piKey(g3Top, g3Bot)] : null;
  const g3WTop = !!(piA.g3WinnerTeamId && g3Top.teamId && g3Top.teamId === piA.g3WinnerTeamId);
  const g3WBot = !!(piA.g3WinnerTeamId && g3Bot.teamId && g3Bot.teamId === piA.g3WinnerTeamId);
  return `<div class="playin"><div class="pi-h">PLAY-IN TOURNAMENT (Seeds 7-10)</div><div class="pi-g">${matchup(
    sT(o[0], g1Sc),
    sT(o[1], g1Sc),
    "GAME 1",
    "→ Winner clinches 7th seed",
    g1WinIdx === 0,
    g1WinIdx === 1,
  )}${matchup(
    sT(o[2], g2Sc),
    sT(o[3], g2Sc),
    "GAME 2",
    "→ Winner advances · Loser eliminated",
    g2WinIdx === 0,
    g2WinIdx === 1,
  )}${matchup(
    sT(g3Top, g3Sc),
    sT(g3Bot, g3Sc),
    "GAME 3",
    "→ Winner clinches 8th seed · Loser eliminated",
    g3WTop,
    g3WBot,
  )}</div></div>`;
}

let _tradesData = null,
  _tradesMonth = "";
const _TYPE_CLASS = {
  Trade: "mv-trade",
  Signing: "mv-sign",
  Waive: "mv-waive",
  ContractConverted: "mv-conv",
};
const _TYPE_LABEL = {
  Trade: "TRADE",
  Signing: "SIGN",
  Waive: "WAIVE",
  ContractConverted: "CONVERT",
};
const _HL_PATTERNS = [
  [/\b10-Day Contract/gi, "kw-a"],
  [/\bRest-of-Season Contract/gi, "kw-m"],
  [/\bTwo-Way Contract/gi, "kw-s"],
  [/\bExhibit 10 Contract/gi, "kw-x"],
  [/\b\d+-Year Contract/gi, "kw-a"],
  [/\bMinimum Contract/gi, "kw-t"],
  [/\bQualifying Offer/gi, "kw-t"],
];
function _buildTradesMonthBtns() {
  const sel = document.getElementById("tradesMonthSelector");
  const now = new Date();
  const btns = [];
  for (let i = 0; i < 6; i++) {
    const d = new Date(now.getFullYear(), now.getMonth() - i, 1);
    btns.push({
      key: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`,
      label: d.toLocaleDateString("en-US", { month: "short", year: "numeric" }),
    });
  }
  sel.innerHTML = btns
    .map(
      (b, i) =>
        `<button class="${i === 0 ? "on" : ""}" aria-pressed="${i === 0}" data-month="${b.key}">${b.label}</button>`,
    )
    .join("");
  _tradesMonth = btns[0].key;
  const buttons = Array.from(sel.querySelectorAll("button"));
  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      _setSegOn(buttons, btn);
      _tradesMonth = btn.dataset.month;
      _renderTrades();
    });
  });
}
async function loadTrades(force = false) {
  if (_tradesData && !force) {
    _renderTrades();
    return;
  }
  const el = document.getElementById("tradesContent");
  el.innerHTML = loadingHtml("Loading transactions...");
  try {
    const r = await _fetchWithAbort("trades", "/api/trades"),
      d = await r.json();
    if (!r.ok) throw new Error(d.detail || "Failed to load trades");
    _tradesData = d;
    _renderTrades();
  } catch (e) {
    el.innerHTML = emptyHtml("Error Loading Trades", esc(e.message));
  }
}
function _hlDesc(desc) {
  let safe = esc(desc);
  _HL_PATTERNS.forEach(([re, cls]) => {
    safe = safe.replace(re, (m) => `<span class="${cls}">${m}</span>`);
  });
  return safe;
}
function _renderTrades() {
  const el = document.getElementById("tradesContent");
  if (!_tradesData) return;
  const transactions = Array.isArray(_tradesData.transactions) ? _tradesData.transactions : [];
  const filtered = transactions.filter((t) => String(t.date || "").startsWith(_tradesMonth));
  document.getElementById("tradesCount").textContent = `${filtered.length} Moves`;
  if (filtered.length === 0) {
    el.innerHTML = emptyHtml("No Transactions", "No player movement for this month");
    return;
  }
  el.innerHTML = `<div class="wrap"><table class="t ps tr-t"><thead><tr><th>Date</th><th>Team</th><th>Player</th><th>Movement</th><th>Description</th></tr></thead><tbody>${filtered
    .map((t) => {
      const dateStr = new Date(`${t.date}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });
      const badge = `<span class="mv ${_TYPE_CLASS[t.type] || "mv-other"}">${esc(_TYPE_LABEL[t.type] || t.type)}</span>`;
      return `<tr><td class="nw">${esc(dateStr)}</td><td class="nw">${esc(t.teamName)}</td><td class="nw b">${_pLink(t.playerId, t.playerName)}</td><td>${badge}</td><td class="desc">${_hlDesc(t.description)}</td></tr>`;
    })
    .join("")}</tbody></table></div>`;
}

let _seasonDoublesData = null;
async function loadSeasonDoubles(force = false) {
  if (_seasonDoublesData && !force) {
    renderSeasonDoubles();
    return;
  }
  const el = document.getElementById("seasonDoublesContent");
  el.innerHTML = loadingHtml("Loading season leaders...");
  const league = currentLeague;
  try {
    const r = await _fetchWithAbort("seasonDoubles", "/api/season/doubles" + leagueQuery()),
      d = await r.json();
    if (league !== currentLeague) return;
    if (!r.ok) throw new Error(d.detail || "Failed to load");
    _seasonDoublesData = d;
    renderSeasonDoubles();
  } catch (e) {
    el.innerHTML = emptyHtml("Error Loading Data", esc(e.message));
  }
}
function renderSeasonDoubles() {
  const el = document.getElementById("seasonDoublesContent");
  const d = _seasonDoublesData;
  if (!d) return;
  const tbl = (title, list, isTd) => {
    const head = `<thead><tr><th class="rk">Rank</th><th>Player</th><th class="c">Team</th><th class="n">Count</th>${isTd ? '<th class="c">Details</th>' : ""}</tr></thead>`;
    const body =
      !list || list.length === 0
        ? `<tr><td class="rk"></td><td class="m">No ${isTd ? "triple" : "double"}-doubles yet</td><td></td><td></td>${isTd ? "<td></td>" : ""}</tr>`
        : list
            .map((p) => {
              const pid = escAttr(p.playerId);
              return `<tr><td class="rk">${esc(p.rank)}</td><td class="b">${_pLink(p.playerId, p.name)}</td><td class="c">${esc(p.team)}</td><td class="n hl">${p.playoff ? `${esc(p.count)}/${esc(p.playoff)}` : esc(p.count)}</td>${
                isTd
                  ? `<td class="c"><button class="mini" data-action="toggleTdGames" data-player-id="${pid}" aria-expanded="false">Details</button></td></tr><tr class="tdd" id="td-details-${pid}" hidden><td colspan="5"><div class="wrap" id="td-games-${pid}"></div></td>`
                  : ""
              }</tr>`;
            })
            .join("");
    return `<section class="card"><h3 class="card-h">${title}</h3><div class="wrap"><table class="t db-t">${head}<tbody>${body}</tbody></table></div></section>`;
  };
  el.innerHTML = `<div class="dbl">${tbl("Double-Doubles", d.doubleDoubles ? d.doubleDoubles.slice(0, 20) : [], false)}${tbl("Triple-Doubles", d.tripleDoubles ? d.tripleDoubles.slice(0, 20) : [], true)}</div>`;
}
async function toggleTdGames(playerId, btn) {
  const detailRow = document.getElementById(`td-details-${playerId}`);
  if (!detailRow.hidden) {
    detailRow.hidden = true;
    btn.textContent = "Details";
    btn.setAttribute("aria-expanded", "false");
    return;
  }
  detailRow.hidden = false;
  btn.textContent = "Hide";
  btn.setAttribute("aria-expanded", "true");
  const container = document.getElementById(`td-games-${playerId}`);
  container.innerHTML = '<p class="m sm">Loading games...</p>';
  try {
    const r = await _fetchWithAbort("tdGames_" + playerId, `/api/season/triple-double-games/${playerId}` + leagueQuery()),
      d = await r.json();
    if (!r.ok) throw new Error(d.detail);
    if (!d.games || d.games.length === 0) {
      container.innerHTML = '<p class="m sm">No triple-double games found</p>';
      return;
    }
    container.innerHTML = `<table class="t dt-s tdg"><thead><tr><th>Matchup</th><th class="n">PTS</th><th class="n">REB</th><th class="n">AST</th><th class="n">STL</th><th class="n">BLK</th></tr></thead><tbody>${d.games
      .map(
        (g) =>
          `<tr><td class="nw">${esc(g.matchup)}</td><td class="n">${statVal("points", g.points)}</td><td class="n">${statVal("rebounds", g.rebounds)}</td><td class="n">${statVal("assists", g.assists)}</td><td class="n">${statVal("steals", g.steals)}</td><td class="n">${statVal("blocks", g.blocks)}</td></tr>`,
      )
      .join("")}</tbody></table>`;
  } catch {
    container.innerHTML = '<p class="s-out sm">Error loading games</p>';
  }
}

let _sbExt = _lsGet("sbExt") === "1",
  _sbGames = [];
const _sbBoards = new Map();
const _sbCollapsed = new Set(safeParse(_lsGet("sbCollapsed"), []));
const _sbExtBtn = document.getElementById("sbExt");
_sbExtBtn.setAttribute("aria-pressed", String(_sbExt));
// postponement has no status code of its own, only the text
const _sbOff = (g) => /^(ppd|postponed|cancel)/i.test(String(g.status ?? "").trim());
const _sbLive = () => _sbGames.filter((g) => g.gameStatus === 2 && !_sbOff(g));
async function _sbLoadBoards(ids) {
  await Promise.all(
    ids.map(async (id) => {
      try {
        const r = await _fetchWithAbort("sbBoard_" + id, `/api/games/${encodeURIComponent(id)}/players`);
        if (r.ok) _sbBoards.set(id, await r.json());
      } catch {}
    }),
  );
}
function _sbFiveHtml(team) {
  const five = (team?.players || []).filter((p) => p.onCourt);
  if (!five.length) return '<p class="m det-msg">-</p>';
  return `<table class="t eb-five"><colgroup><col><col class="s"><col class="s"><col class="s"><col class="s"></colgroup><thead><tr><th>${esc(team.tricode)}</th><th class="n">PTS</th><th class="n">REB</th><th class="n">AST</th><th class="n">PF</th></tr></thead><tbody>${five
    .map(
      (p) =>
        `<tr><td class="pl" title="${escAttr(p.name)}">${_pLink(p.playerId, p.name)}</td><td class="n">${statVal("points", p.points)}</td><td class="n">${statVal("rebounds", p.rebounds)}</td><td class="n">${statVal("assists", p.assists)}</td><td class="n">${safeVal(p.fouls)}</td></tr>`,
    )
    .join("")}</tbody></table>`;
}
function _sbBoardHtml(g) {
  const id = g.gameId,
    col = _sbCollapsed.has(id),
    d = _sbBoards.get(id);
  const h = g.homeTeam,
    a = g.awayTeam;
  const hs = parseInt(h?.score, 10),
    as = parseInt(a?.score, 10);
  const top = `<button type="button" class="eb-top" data-action="toggleSbBoard" data-game-id="${escAttr(id)}" aria-expanded="${!col}"><span class="eb-tm h" title="${escAttr(h?.name ?? "")}">${esc(h?.tricode ?? "-")}</span><span class="eb-sc${hs > as ? " lead" : ""}">${safeVal(h?.score)}</span><span class="st st-live">${esc(g.status ?? "")}</span><span class="eb-sc${as > hs ? " lead" : ""}">${safeVal(a?.score)}</span><span class="eb-tm" title="${escAttr(a?.name ?? "")}">${esc(a?.tricode ?? "-")}</span><span class="eb-arr" aria-hidden="true">${col ? "▾" : "▴"}</span></button>`;
  const team = (t, i) => d?.teams?.find((x) => x.tricode && x.tricode === t?.tricode) ?? d?.teams?.[i];
  const body = col
    ? ""
    : d
    ? `<div class="eb-teams">${_sbFiveHtml(team(h, 0))}${_sbFiveHtml(team(a, 1))}</div>`
    : '<p class="m det-msg">Player stats unavailable</p>';
  return `<div class="eb" data-game-id="${escAttr(id)}">${top}${body}</div>`;
}
function _renderSbBoards() {
  const live = _sbLive();
  document.getElementById("scoreboardContent").innerHTML = live.length
    ? `<div class="eb-list">${live.map(_sbBoardHtml).join("")}</div>`
    : emptyHtml("No Live Games", "Turn off Extended to see all games");
}
function toggleSbExt() {
  _sbExt = !_sbExt;
  _lsSet("sbExt", _sbExt ? "1" : "0");
  _sbExtBtn.setAttribute("aria-pressed", String(_sbExt));
  loadScoreboard();
}
async function toggleSbBoard(id) {
  const opening = _sbCollapsed.delete(id);
  if (!opening) _sbCollapsed.add(id);
  const ids = new Set(_sbGames.map((g) => g.gameId));
  _lsSet("sbCollapsed", JSON.stringify([..._sbCollapsed].filter((x) => ids.has(x))));
  if (opening) {
    const box = document.querySelector(`.eb[data-game-id="${CSS.escape(id)}"]`);
    if (box) box.insertAdjacentHTML("beforeend", loadingHtml("Loading players...", true));
    await _sbLoadBoards([id]);
  }
  if (_sbExt && _activeView() === "scoreboard") _renderSbBoards();
}
async function loadScoreboard(quiet = false) {
  const content = document.getElementById("scoreboardContent");
  const dateEl = document.getElementById("sbDate");
  _sbPoll.stop();
  if (!quiet) content.innerHTML = loadingHtml("Loading games...");
  const league = currentLeague;
  try {
    const response = await _fetchWithAbort("scoreboard", `/api/scoreboard${leagueQuery()}`);
    const data = await response.json();
    if (league !== currentLeague) return;
    if (!response.ok) throw new Error(data.detail || "Failed to load scoreboard");
    const games = Array.isArray(data.games) ? data.games : [];
    if (games.some((g) => g.gameStatus !== 3)) _sbPoll.arm();
    const sbDate = games.length ? new Date(data.date) : null;
    dateEl.textContent =
      sbDate && !isNaN(sbDate)
        ? sbDate.toLocaleDateString("en-US", { month: "short", day: "2-digit", year: "numeric" })
        : "";
    _sbGames = games;
    if (games.length === 0) {
      content.innerHTML = emptyHtml("No Games Today", "Check back later for live games");
      return;
    }
    if (_sbExt) {
      await _sbLoadBoards(_sbLive().map((g) => g.gameId).filter((id) => !_sbCollapsed.has(id)));
      if (league !== currentLeague) return;
      _renderSbBoards();
      return;
    }
    const leaderCells = (leader, sched) =>
      sched
        ? '<td class="ldn"></td><td class="n"></td><td class="n"></td><td class="n"></td>'
        : leader && leader.name
        ? `<td class="ldn">${_pLink(leader.playerId, leader.name)}</td><td class="n">${safeVal(leader.points)}</td><td class="n">${safeVal(leader.rebounds)}</td><td class="n">${safeVal(leader.assists)}</td>`
        : '<td class="ldn z">-</td><td class="n z">-</td><td class="n z">-</td><td class="n z">-</td>';
    const showRec = games.some((g) => g.homeTeam?.record || g.awayTeam?.record);
    const rec = (team) => (showRec ? `<td class="n rec">${esc(team?.record ?? "")}</td>` : "");
    const toNum = (value) => {
      const parsed = parseInt(value, 10);
      return Number.isFinite(parsed) ? parsed : null;
    };
    const body = games
      .map((game) => {
        const homeScore = toNum(game.homeTeam?.score);
        const awayScore = toNum(game.awayTeam?.score);
        const decided = homeScore != null && awayScore != null && homeScore !== awayScore;
        const homeCls = decided ? (homeScore > awayScore ? "win" : "lose") : "";
        const awayCls = decided ? (awayScore > homeScore ? "win" : "lose") : "";
        const statusRaw = String(game.status ?? "");
        const sched = _sbOff(game) || game.gameStatus === 1;
        const stCls = sched ? "st-sched" : game.gameStatus === 3 ? "st-final" : "st-live";
        const score = (team) => (sched ? "" : safeVal(team?.score));
        const s = game.series;
        let series = "";
        if (s) {
          const home = Number(s.home) || 0;
          const away = Number(s.away) || 0;
          const homeTri = game.homeTeam?.tricode ?? "";
          const awayTri = game.awayTeam?.tricode ?? "";
          const [leadTri, trailTri, leadW, trailW] =
            home >= away ? [homeTri, awayTri, home, away] : [awayTri, homeTri, away, home];
          series = `<span class="ser">${esc(leadTri)}-${esc(trailTri)} ${leadW}-${trailW}</span>`;
        }
        return `<tbody><tr class="${homeCls} g1"><td class="stc" rowspan="2"><span class="st ${stCls}">${esc(statusRaw)}</span>${series}</td><td class="tm">${esc(game.homeTeam?.name ?? "-")}</td>${rec(game.homeTeam)}<td class="n sc">${score(game.homeTeam)}</td>${leaderCells(game.homeTeam?.leader, sched)}</tr><tr class="${awayCls}"><td class="tm">${esc(game.awayTeam?.name ?? "-")}</td>${rec(game.awayTeam)}<td class="n sc">${score(game.awayTeam)}</td>${leaderCells(game.awayTeam?.leader, sched)}</tr></tbody>`;
      })
      .join("");
    content.innerHTML = `<div class="wrap"><table class="t sb"><thead><tr><th>Status</th><th>Team</th>${showRec ? '<th class="n">W-L</th>' : ""}<th class="n">Score</th><th>Leader</th><th class="n">PTS</th><th class="n">REB</th><th class="n">AST</th></tr></thead>${body}</table></div>`;
  } catch (e) {
    if (quiet) {
      _sbPoll.arm();
      return;
    }
    content.innerHTML = emptyHtml("Error Loading Games", esc(e.message));
  }
}

function _playerLines(players, fn) {
  return players.length ? players.map(fn).join("<br>") : "-";
}
async function loadLeaders() {
  const content = document.getElementById("leadersContent");
  content.innerHTML = loadingHtml("Loading leaders...");
  const league = currentLeague;
  try {
    const response = await _fetchWithAbort("leaders", `/api/leaders?days_offset=${currentLeadersOffset}${leagueParam()}`);
    const data = await response.json();
    if (league !== currentLeague) return;
    if (!response.ok) throw new Error(data.detail || "Failed to load leaders");
    const leaders = Object.values(data.leaders || {});
    if (leaders.length === 0) {
      const offset = currentLeadersOffset;
      const activeBtn = _leaderDateBtns.find((b) => b.classList.contains("on"));
      if (activeBtn && offset > 0) activeBtn.hidden = true;
      const nextBtn = _leaderDateBtns.find((b) => !b.hidden && parseInt(b.dataset.offset) > offset);
      if (nextBtn) {
        nextBtn.click();
        return;
      }
      content.innerHTML = emptyHtml("No Stats Available", `No completed games for ${esc(data.date)}`);
      return;
    }
    content.innerHTML = `<div class="wrap"><table class="t lt-t"><thead><tr><th>Category</th><th class="n">Best</th><th>Player</th><th>Team</th></tr></thead><tbody>${leaders
      .map((leader) => {
        const players = Array.isArray(leader.players) ? leader.players : [];
        return `<tr><td>${esc(leader.label)}</td><td class="n hl">${esc(leader.value)}</td><td>${_playerLines(players, (p) => _pLink(p.playerId, p.name))}</td><td>${_playerLines(players, (p) => esc(p.team))}</td></tr>`;
      })
      .join("")}</tbody></table></div>`;
  } catch (e) {
    content.innerHTML = emptyHtml("Error Loading Leaders", esc(e.message));
  }
}

let _seasonLeadersData = null;
async function loadSeasonLeaders(force = false) {
  if (_seasonLeadersData && !force) {
    renderSeasonLeaders();
    return;
  }
  const content = document.getElementById("seasonLeadersContent");
  document.getElementById("seasonLeadersNote").textContent = "";
  content.innerHTML = loadingHtml("Loading season leaders...");
  const league = currentLeague;
  try {
    const response = await _fetchWithAbort("seasonLeaders", "/api/season/leaders" + leagueQuery());
    const data = await response.json();
    if (league !== currentLeague) return;
    if (!response.ok) throw new Error(data.detail || "Failed to load season leaders");
    _seasonLeadersData = data;
    renderSeasonLeaders();
  } catch (e) {
    content.innerHTML = emptyHtml("Error Loading Season Leaders", esc(e.message));
  }
}
function renderSeasonLeaders() {
  const content = document.getElementById("seasonLeadersContent");
  const data = _seasonLeadersData;
  const categories = (data.categories || []).filter((c) => c.players.length);
  if (!categories.length) {
    document.getElementById("seasonLeadersNote").textContent = "";
    content.innerHTML = emptyHtml("No Data Available", "Season leaders not available yet");
    return;
  }
  document.getElementById("seasonLeadersNote").textContent =
    `Per game, ${data.season} regular season (min. ${data.minGames} games played)`;
  content.innerHTML = `<div class="sl-grid">${categories
    .map(
      (c) =>
        `<section class="card"><div class="wrap"><table class="t db-t"><thead><tr><th class="rk">#</th><th>${esc(c.label)}</th><th class="c">Team</th><th class="n">${esc(c.short)}</th></tr></thead><tbody>${c.players
          .map(
            (p) =>
              `<tr><td class="rk">${esc(p.rank)}</td><td class="b">${_pLink(p.playerId, p.name)}</td><td class="c">${esc(p.team)}</td><td class="n hl">${Number(p.value).toFixed(1)}</td></tr>`,
          )
          .join("")}</tbody></table></div></section>`,
    )
    .join("")}</div>`;
  _alignGrid(content.querySelector(".sl-grid"));
}

let _seasonGamesData = null,
  _sgMonth = null,
  _sgTeam = "";
async function loadSeasonGames(force = false) {
  if (_seasonGamesData && !force) {
    renderSeasonGames();
    return;
  }
  const content = document.getElementById("seasonGamesContent");
  content.innerHTML = loadingHtml("Loading games...");
  const league = currentLeague;
  try {
    const response = await _fetchWithAbort("seasonGames", "/api/season/games" + leagueQuery());
    const data = await response.json();
    if (league !== currentLeague) return;
    if (!response.ok) throw new Error(data.detail || "Failed to load season games");
    _seasonGamesData = Array.isArray(data.games) ? data.games : [];
    _buildSeasonGamesControls();
    renderSeasonGames();
  } catch (e) {
    content.innerHTML = emptyHtml("Error Loading Games", esc(e.message));
  }
}
function _buildSeasonGamesControls() {
  const games = _seasonGamesData;
  const months = [...new Set(games.map((g) => g.date.slice(0, 7)))].sort();
  const now = new Date();
  const thisMonth = `${now.getFullYear()}/${String(now.getMonth() + 1).padStart(2, "0")}`;
  if (_sgMonth !== "all" && !months.includes(_sgMonth))
    _sgMonth = months.includes(thisMonth) ? thisMonth : months[months.length - 1] || "all";
  const label = (m) => {
    const [y, mo] = m.split("/").map(Number);
    return new Date(y, mo - 1, 1).toLocaleDateString("en-US", { month: "short", year: "numeric" });
  };
  const seg = document.getElementById("sgMonths");
  seg.innerHTML = [...months.map((m) => [m, label(m)]), ["all", "Season"]]
    .map(
      ([key, text]) =>
        `<button class="${key === _sgMonth ? "on" : ""}" aria-pressed="${key === _sgMonth}" data-action="setSgMonth" data-month="${escAttr(key)}">${esc(text)}</button>`,
    )
    .join("");
  const teams = new Map();
  games.forEach((g) => {
    teams.set(String(g.homeId), g.homeName);
    teams.set(String(g.awayId), g.awayName);
  });
  if (_sgTeam && !teams.has(_sgTeam)) _sgTeam = "";
  document.getElementById("sgTeam").innerHTML =
    '<option value="">All Teams</option>' +
    [...teams]
      .sort((a, b) => a[1].localeCompare(b[1]))
      .map(([id, name]) => `<option value="${escAttr(id)}"${id === _sgTeam ? " selected" : ""}>${esc(name)}</option>`)
      .join("");
}
function setSgMonth(month) {
  _sgMonth = month;
  const buttons = Array.from(document.querySelectorAll("#sgMonths button"));
  _setSegOn(buttons, buttons.find((b) => b.dataset.month === month));
  renderSeasonGames();
}
function renderSeasonGames() {
  const content = document.getElementById("seasonGamesContent");
  if (!_seasonGamesData) return;
  const team = _sgTeam;
  const games = _seasonGamesData
    .filter(
      (g) =>
        (_sgMonth === "all" || g.date.startsWith(_sgMonth)) &&
        (!team || String(g.homeId) === team || String(g.awayId) === team),
    );
  document.getElementById("sgCount").textContent = `${games.length} Games`;
  if (games.length === 0) {
    content.innerHTML = emptyHtml("No Games", "No games for this selection");
    return;
  }
  const w = (v, win) => (win ? `<span class="t-elite">${esc(v)}</span>` : esc(v));
  content.innerHTML = `<div class="wrap"><table class="t ps sg-t"><thead><tr><th>Date</th><th>Home</th><th class="c">Score</th><th>Away</th>${team ? '<th class="c">W/L</th>' : ""}<th class="c">Box Score</th></tr></thead><tbody>${games
    .map((g) => {
      const d = new Date(`${g.date.replaceAll("/", "-")}T12:00:00`).toLocaleDateString("en-US", {
        month: "short",
        day: "numeric",
      });
      if (!g.final)
        return `<tr${g.playoff ? ' class="pg"' : ""}><td class="nw">${esc(d)}</td><td class="nw">${esc(g.homeName)}</td><td class="c nw m">${esc(g.time || "TBD")}</td><td class="nw">${esc(g.awayName)}</td>${team ? "<td></td>" : ""}<td></td></tr>`;
      const hw = g.homeScore > g.awayScore;
      const won = String(g.homeId) === team ? hw : !hw;
      const wl = team ? `<td class="c">${won ? '<span class="t-elite">W</span>' : '<span class="s-out">L</span>'}</td>` : "";
      const gid = escAttr(g.gameId);
      return `<tr${g.playoff ? ' class="pg"' : ""}><td class="nw">${esc(d)}</td><td class="nw">${w(g.homeName, hw)}</td><td class="c nw">${w(g.homeScore, hw)} - ${w(g.awayScore, !hw)}</td><td class="nw">${w(g.awayName, !hw)}</td>${wl}<td class="c"><button class="mini" data-action="toggleSgBox" data-game-id="${gid}" aria-expanded="false">Details</button></td></tr><tr class="tdd" id="sg-det-${gid}" hidden><td colspan="${team ? 6 : 5}"><div class="sg-box"></div></td></tr>`;
    })
    .join("")}</tbody></table></div>`;
}
async function toggleSgBox(gameId, btn) {
  const row = document.getElementById(`sg-det-${gameId}`);
  row.hidden = !row.hidden;
  btn.textContent = row.hidden ? "Details" : "Hide";
  btn.setAttribute("aria-expanded", String(!row.hidden));
  const box = row.querySelector(".sg-box");
  if (row.hidden || box.dataset.loaded) return;
  box.innerHTML = loadingHtml("Loading box score...", true);
  try {
    const r = await _fetchWithAbort("sgBox_" + gameId, `/api/games/${encodeURIComponent(gameId)}/players`),
      d = await r.json();
    if (!r.ok) throw new Error(d.detail);
    box.innerHTML = _renderTopRow(d) + `<div class="bx-teams">${d.teams.map((t) => _renderTeamPlayers(t, _bxNameCh(d))).join("")}</div>`;
    box.dataset.loaded = "1";
  } catch {
    box.innerHTML = '<p class="m det-msg">Error loading box score</p>';
  }
}
document.getElementById("sgTeam").addEventListener("change", (e) => {
  _sgTeam = e.target.value;
  renderSeasonGames();
});

let _seasonHighsData = null;
async function loadSeasonHighs(force = false) {
  if (_seasonHighsData && !force) {
    renderSeasonHighs();
    return;
  }
  const content = document.getElementById("seasonHighsContent");
  document.getElementById("seasonHighsNote").textContent = "";
  content.innerHTML = loadingHtml("Loading season highs...");
  const league = currentLeague;
  try {
    const response = await _fetchWithAbort("seasonHighs", "/api/season/highs" + leagueQuery());
    const data = await response.json();
    if (league !== currentLeague) return;
    if (!response.ok) throw new Error(data.detail || "Failed to load season highs");
    _seasonHighsData = data;
    renderSeasonHighs();
  } catch (e) {
    content.innerHTML = emptyHtml("Error Loading Season Highs", esc(e.message));
  }
}
function renderSeasonHighs() {
  const content = document.getElementById("seasonHighsContent");
  const note = document.getElementById("seasonHighsNote");
  const data = _seasonHighsData;
  if (!data) return;
  const highs = Object.values(data.highs || {});
  if (highs.length === 0) {
    note.textContent = "";
    content.innerHTML = emptyHtml("No Data Available", "Season highs not available yet");
    return;
  }
  note.textContent = `Best single-game performances this season (${data.season || ""})`;
  content.innerHTML = `<div class="wrap"><table class="t lt-t"><thead><tr><th>Category</th><th class="n">High</th><th>Player</th><th>Team</th><th class="c">Details</th></tr></thead><tbody>${highs
    .map((high, i) => {
      const players = Array.isArray(high.players) ? high.players : [];
      const isPlayoff = players.some((p) => p.playoff);
      const details = players.length
        ? `<td class="c"><button class="mini" data-action="toggleHighDetails" data-idx="${i}" aria-expanded="false">Details</button></td></tr><tr class="tdd" id="sh-details-${i}" hidden><td colspan="5"><div class="wrap">${_highGamesTable(players)}</div></td>`
        : "<td></td>";
      return `<tr${isPlayoff ? ' class="pg"' : ""}><td>${esc(high.label)}</td><td class="n hl">${esc(high.value)}</td><td>${_playerLines(players, (p) => _pLink(p.playerId, p.name))}</td><td>${_playerLines(players, (p) => esc(p.team))}</td>${details}</tr>`;
    })
    .join("")}</tbody></table></div>`;
}
function _highGamesTable(players) {
  return `<table class="t ps"><thead><tr><th class="fit">Matchup</th><th class="n">MIN</th><th class="n">PTS</th><th class="n">FG</th><th class="n">3 PT</th><th class="n">FT</th><th class="n">REB</th><th class="n">AST</th><th class="n">BLK</th><th class="n">STL</th><th class="n">PF</th></tr></thead><tbody>${players
    .map((p) => {
      const g = p.line || {};
      return `<tr${p.playoff ? ' class="pg"' : ""}><td>${esc(p.matchup || "-")}</td><td class="n">${esc(g.minutes)}</td><td class="n">${statVal("points", g.points)}</td><td class="n">${esc(g.fg)}</td><td class="n">${esc(g.threePointers)}</td><td class="n">${esc(g.ft)}</td><td class="n">${statVal("rebounds", g.rebounds)}</td><td class="n">${statVal("assists", g.assists)}</td><td class="n">${statVal("blocks", g.blocks)}</td><td class="n">${statVal("steals", g.steals)}</td><td class="n">${esc(g.fouls)}</td></tr>`;
    })
    .join("")}</tbody></table>`;
}
function toggleHighDetails(idx, btn) {
  const row = document.getElementById(`sh-details-${idx}`);
  row.hidden = !row.hidden;
  btn.textContent = row.hidden ? "Details" : "Hide";
  btn.setAttribute("aria-expanded", String(!row.hidden));
}

const _bxCol = (ch) => `<col style="width:calc(${ch}ch + 12px)">`;
const _BX_TEAM_COLS = [
  ["fg", "FG", (s) => esc(s.fg ?? "-"), 5],
  ["fgPct", "FG%", (s) => pct(s.fgPct, 0), 4],
  ["threePt", "3 PT", (s) => esc(s.threePt ?? "-"), 5],
  ["threePtPct", "3P%", (s) => pct(s.threePtPct, 0), 4],
  ["ft", "FT", (s) => esc(s.ft ?? "-"), 5],
  ["ftPct", "FT%", (s) => pct(s.ftPct, 0), 4],
  ["rebounds", "REB", (s) => safeVal(s.rebounds), 3],
  ["assists", "AST", (s) => safeVal(s.assists), 3],
  ["steals", "STL", (s) => safeVal(s.steals), 3],
  ["blocks", "BLK", (s) => safeVal(s.blocks), 3],
  ["turnovers", "TO", (s) => safeVal(s.turnovers), 3],
];
const _BX_PLAYER_COLS = [
  ["minutes", "MIN", (p) => esc(p.minutes), 5],
  ["points", "PTS", (p) => statVal("points", p.points), 3],
  ["rebounds", "REB", (p) => statVal("rebounds", p.rebounds), 3],
  ["offRebounds", "OR", (p) => esc(p.offRebounds), 3],
  ["assists", "AST", (p) => statVal("assists", p.assists), 3],
  ["fg", "FG", (p) => esc(p.fg), 5],
  ["fgPct", "FG%", (p) => pct(p.fgPct, 0), 4],
  ["threePt", "3 PT", (p) => esc(p.threePt), 5],
  ["ft", "FT", (p) => esc(p.ft), 5],
  ["steals", "STL", (p) => statVal("steals", p.steals), 3],
  ["blocks", "BLK", (p) => statVal("blocks", p.blocks), 3],
  ["turnovers", "TO", (p) => esc(p.turnovers), 3],
  ["fouls", "PF", (p) => esc(p.fouls), 3],
  ["plusMinus", "+/-", (p) => _signed(p.plusMinus), 3],
];
const _BX_MAX = { team: 5, player: 7 };
const _BX_DEFAULT = {
  team: ["fgPct", "threePtPct", "rebounds", "assists", "turnovers"],
  player: ["minutes", "points", "rebounds", "assists", "fg", "threePt"],
};
const _bxCfgSaved = safeParse(_lsGet("bxCfg"), {});
const _bxCfg = {
  team: Array.isArray(_bxCfgSaved.team) ? _bxCfgSaved.team.slice(0, _BX_MAX.team) : _BX_DEFAULT.team,
  player: Array.isArray(_bxCfgSaved.player) ? _bxCfgSaved.player.slice(0, _BX_MAX.player) : _BX_DEFAULT.player,
};
let _bxShort = _lsGet("bxShort") === "1";
const _bxShortBtn = document.getElementById("bxShort");
const _bxCfgBtn = document.getElementById("bxCfgBtn");
const _bxCfgEl = document.getElementById("bxCfg");
function _renderBxCfg() {
  const group = (kind, title, cols) => {
    const full = _bxCfg[kind].length >= _BX_MAX[kind];
    return `<fieldset><legend>${title} <span class="m">(max ${_BX_MAX[kind]})</span></legend>${cols
      .map(([k, h]) => {
        const on = _bxCfg[kind].includes(k);
        return `<label><input type="checkbox" data-kind="${kind}" value="${k}"${on ? " checked" : ""}${!on && full ? " disabled" : ""}> ${h}</label>`;
      })
      .join("")}</fieldset>`;
  };
  _bxCfgEl.innerHTML = group("team", "Team", _BX_TEAM_COLS) + group("player", "Player", _BX_PLAYER_COLS);
}
function _syncBxShort() {
  _bxShortBtn.setAttribute("aria-pressed", String(_bxShort));
  _bxCfgBtn.hidden = !_bxShort;
  if (!_bxShort) {
    _bxCfgEl.hidden = true;
    _bxCfgBtn.setAttribute("aria-pressed", "false");
  }
}
_syncBxShort();
function toggleBxShort() {
  _bxShort = !_bxShort;
  _lsSet("bxShort", _bxShort ? "1" : "0");
  _syncBxShort();
  _renderBoxscores();
}
function toggleBxCfg() {
  _bxCfgEl.hidden = !_bxCfgEl.hidden;
  _bxCfgBtn.setAttribute("aria-pressed", String(!_bxCfgEl.hidden));
  if (!_bxCfgEl.hidden) _renderBxCfg();
}
_bxCfgEl.addEventListener("change", (e) => {
  const kind = e.target.dataset.kind;
  const all = kind === "team" ? _BX_TEAM_COLS : _BX_PLAYER_COLS;
  const set = new Set(_bxCfg[kind]);
  if (e.target.checked) set.add(e.target.value);
  else set.delete(e.target.value);
  _bxCfg[kind] = all.map(([k]) => k).filter((k) => set.has(k));
  _lsSet("bxCfg", JSON.stringify(_bxCfg));
  _renderBxCfg();
  _renderBoxscores();
});
const _bxCols = (teamCh) =>
  `<colgroup><col style="width:calc(${teamCh + 1}ch + 10px)">` +
  '<col style="width:calc(5ch + 16px)">' +
  '<col style="width:calc(6ch + 16px)">'.repeat(3) +
  '<col style="width:calc(3ch + 16px)">'.repeat(5) +
  "</colgroup>";
let _bxGames = [];
const _bxDetails = new Map();
function _renderBoxscores(fresh = false) {
  const content = document.getElementById("boxscoresContent");
  if (!fresh && !content.querySelector(".bx-list")) return;
  const boxscores = _bxGames;
  const openIds = [...content.querySelectorAll(".bxg.open")].map((c) => c.dataset.gameId);
  const mobile = window.innerWidth <= 768;
  const teamCh = Math.max(4, ...boxscores.flatMap((g) => (Array.isArray(g.teams) ? g.teams : []).map((t) => String(t.name ?? "").length)));
  const bxCols = _bxCols(teamCh);
  const teamCols = _BX_TEAM_COLS.filter(([k]) => _bxCfg.team.includes(k));
  const tail = '<button class="bx-more" title="Player details" aria-label="Player details">▼</button><div class="bx-det"></div>';
  content.innerHTML = `<div class="bx-list${_bxShort ? " short" : ""}">${boxscores
    .map((game) => {
      const teams = Array.isArray(game.teams) ? game.teams : [];
      const leaders = `<div class="bx-ld">${teams
        .map((team) => {
          const leader = team.leader || {};
          return `<span><span class="m">${esc(team.tricode || team.name)}</span> ${_pLink(leader.playerId, leader.name)} <b>${safeVal(leader.points)}/${safeVal(leader.rebounds)}/${safeVal(leader.assists)}</b></span>`;
        })
        .join("")}</div>`;
      const open = `<article class="bxg" data-action="toggleGameDetails" data-game-id="${escAttr(game.gameId ?? "")}">`;
      if (mobile) {
        return `${open}${teams
          .map((team) => {
            const leader = team.leader || {};
            const body = _bxShort
              ? ""
              : `<div class="bxm-s"><span>FG ${pct(team.stats?.fgPct, 0)}</span><span>3 PT ${pct(team.stats?.threePtPct, 0)}</span><span>FT ${pct(team.stats?.ftPct, 0)}</span><span>REB ${safeVal(team.stats?.rebounds)}</span><span>AST ${safeVal(team.stats?.assists)}</span><span>TO ${safeVal(team.stats?.turnovers)}</span></div><div class="bxm-l">${_pLink(leader.playerId, leader.name)} <span>${safeVal(leader.points)}/${safeVal(leader.rebounds)}/${safeVal(leader.assists)}</span></div>`;
            return `<div class="bxm"><div class="bxm-h"><span class="tm">${esc(team.name)}</span><span class="sc">${safeVal(team.score)}</span></div>${body}</div>`;
          })
          .join("")}${tail}</article>`;
      }
      if (_bxShort) {
        return `${open}<div class="bx-top"><div class="wrap grow"><table class="t bxs short"><colgroup><col style="width:calc(${teamCh + 1}ch + 10px)">${_bxCol(5)}${teamCols.map(([, , , w]) => _bxCol(w)).join("")}<col style="width:calc(1ch + 20px)"></colgroup><thead><tr><th>Team</th><th class="n">Score</th>${teamCols.map(([, h]) => `<th class="n">${h}</th>`).join("")}<th class="c bx-arr"><span>▼</span></th></tr></thead><tbody>${teams
          .map((team) => {
            const st = team.stats || {};
            return `<tr><td class="tm">${esc(team.name)}</td><td class="n sc">${safeVal(team.score)}</td>${teamCols.map(([, , f]) => `<td class="n">${f(st)}</td>`).join("")}<td class="bx-arr"></td></tr>`;
          })
          .join("")}</tbody></table></div></div>${tail}</article>`;
      }
      return `${open}<div class="bx-top"><div class="wrap grow"><table class="t bxs">${bxCols}<thead><tr><th>Team</th><th class="n">Score</th><th class="n">FG</th><th class="n">3 PT</th><th class="n">FT</th><th class="n">REB</th><th class="n">AST</th><th class="n">STL</th><th class="n">BLK</th><th class="n">TO</th></tr></thead><tbody>${teams
        .map((team) => {
          const st = team.stats || {};
          return `<tr><td class="tm">${esc(team.name)}</td><td class="n sc">${safeVal(team.score)}</td><td class="n">${safeVal(st.fg)}</td><td class="n">${safeVal(st.threePt)}</td><td class="n">${safeVal(st.ft)}</td><td class="n">${safeVal(st.rebounds)}</td><td class="n">${safeVal(st.assists)}</td><td class="n">${safeVal(st.steals)}</td><td class="n">${safeVal(st.blocks)}</td><td class="n">${safeVal(st.turnovers)}</td></tr>`;
        })
        .join("")}</tbody></table></div></div>${leaders}${tail}</article>`;
    })
    .join("")}</div>`;
  for (const id of openIds) {
    const card = content.querySelector(`.bxg[data-game-id="${CSS.escape(id)}"]`);
    const d = _bxDetails.get(id);
    if (!card || !d) continue;
    card.classList.add("open");
    card.querySelector(".bx-det").innerHTML = _bxDetHtml(d);
  }
}
async function loadBoxscores() {
  const content = document.getElementById("boxscoresContent");
  content.innerHTML = loadingHtml("Loading box scores...");
  _bxDetails.clear();
  _bxPoll.stop();
  const league = currentLeague;
  try {
    const response = await _fetchWithAbort(
      "boxscores",
      `/api/boxscores?days_offset=${currentBoxscoreOffset}${leagueParam()}`,
    );
    const data = await response.json();
    if (league !== currentLeague) return;
    if (!response.ok) throw new Error(data.detail || "Failed to load box scores");
    const boxscores = Array.isArray(data.boxscores) ? data.boxscores : [];
    if (boxscores.length === 0) {
      const offset = currentBoxscoreOffset;
      const activeBtn = _boxscoreDateBtns.find((b) => b.classList.contains("on"));
      if (activeBtn && offset > 0) activeBtn.hidden = true;
      const nextBtn = _boxscoreDateBtns.find((b) => !b.hidden && parseInt(b.dataset.offset) > offset);
      if (nextBtn) {
        nextBtn.click();
        return;
      }
      content.innerHTML = emptyHtml("No Box Scores Available", `No completed games for ${esc(data.date)}`);
      return;
    }
    _bxGames = boxscores;
    _renderBoxscores(true);
  } catch (e) {
    content.innerHTML = emptyHtml("Error Loading Box Scores", esc(e.message));
  }
}

const _ACTIONS = {
  loadScoreboard: () => loadScoreboard(),
  loadBoxscores: () => loadBoxscores(),
  toggleSbExt: () => toggleSbExt(),
  toggleSbBoard: (t) => toggleSbBoard(t.dataset.gameId),
  toggleBxShort: () => toggleBxShort(),
  toggleBxCfg: () => toggleBxCfg(),
  loadLeaders: () => loadLeaders(),
  loadTrackedStats: () => loadTrackedStats(),
  loadStandings: () => loadStandings(true),
  loadInjuries: () => loadInjuries(),
  loadPlayerProfile: () => loadPlayerProfile(),
  loadPlayoffs: () => loadPlayoffs(true),
  loadTrades: () => loadTrades(true),
  loadSeasonDoubles: () => loadSeasonDoubles(true),
  loadSeasonLeaders: () => loadSeasonLeaders(true),
  loadSeasonHighs: () => loadSeasonHighs(true),
  loadSeasonGames: () => loadSeasonGames(true),
  setSgMonth: (t) => setSgMonth(t.dataset.month),
  toggleSgBox: (t) => toggleSgBox(t.dataset.gameId, t),
  setInjuriesView: (t) => setInjuriesView(t.dataset.inj),
  showConference: (t) => showConference(t.dataset.conference),
  showFinals: () => showFinals(),
  removeTracked: (t) => removeTrackedPlayer(parseInt(t.dataset.playerId, 10)),
  toggleTdGames: (t) => toggleTdGames(parseInt(t.dataset.playerId, 10), t),
  toggleHighDetails: (t) => toggleHighDetails(t.dataset.idx, t),
  toggleTeamGames: (t) => toggleTeamGames(parseInt(t.dataset.teamId, 10), t),
  toggleGameDetails: (t, e) => !e.target.closest(".bx-det") && toggleGameDetails(t.dataset.gameId, t),
  clearLastNPlayer: () => clearLastNPlayer(),
  openProfile: (t, e) => {
    e.preventDefault();
    openProfile(parseInt(t.dataset.playerId, 10), t.dataset.name);
  },
};
document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-action]");
  if (!t) return;
  const fn = _ACTIONS[t.dataset.action];
  if (fn) fn(t, e);
});

["standingsContent", "seasonLeadersContent"].forEach((id) => _gridObserver.observe(document.getElementById(id)));
const _NBA_ONLY_TABS = ["injuries", "trades"];
const _trackerEmpty = document.getElementById("trackerContent").innerHTML;
const _profileEmpty = document.getElementById("lastNContent").innerHTML;
const _leagueBtns = Array.from(document.querySelectorAll(".league [data-league]"));
function _applyLeagueToggle() {
  document.body.classList.toggle("wnba", currentLeague === "wnba");
  _setSegOn(_leagueBtns, _leagueBtns.find((b) => b.dataset.league === currentLeague));
}
function setLeague(league) {
  if (league === currentLeague) return;
  currentLeague = league;
  _lsSet("league", currentLeague);
  _applyLeagueToggle();
  ["playerSearch", "lastNSearch"].forEach((id) => (document.getElementById(id).value = ""));
  ["searchResults", "lastNSearchResults"].forEach((id) => {
    const el = document.getElementById(id);
    el.innerHTML = "";
    el.hidden = true;
  });
  trackedPlayerIds = [];
  updateTrackedPlayersUI();
  document.getElementById("trackerContent").innerHTML = _trackerEmpty;
  clearLastNPlayer();
  document.getElementById("lastNContent").innerHTML = _profileEmpty;
  _sgMonth = null;
  _sgTeam = "";
  _dropLoadedData();
  if (_NBA_ONLY_TABS.includes(_activeView())) {
    showView("scoreboard");
    return;
  }
  _reloadActiveView();
}
function _dropLoadedData() {
  _standingsData = null;
  playoffsData = null;
  _seasonDoublesData = null;
  _seasonLeadersData = null;
  _seasonHighsData = null;
  _seasonGamesData = null;
  _tradesData = null;
  _boxscoreDateBtns.forEach((b) => (b.hidden = false));
  _leaderDateBtns.forEach((b) => (b.hidden = false));
  _loadDateLabels();
}
function _reloadActiveView() {
  switch (_activeView()) {
    case "scoreboard":
      loadScoreboard();
      break;
    case "boxscores":
      loadBoxscores();
      break;
    case "leaders":
      loadLeaders();
      break;
    case "standings":
      loadStandings(true);
      break;
    case "seasonGames":
      loadSeasonGames(true);
      break;
    case "playoffs":
      loadPlayoffs(true);
      break;
    case "seasonDoubles":
      loadSeasonDoubles(true);
      break;
    case "seasonLeaders":
      loadSeasonLeaders(true);
      break;
    case "seasonHighs":
      loadSeasonHighs(true);
      break;
    case "injuries":
      loadInjuries();
      break;
    case "trades":
      loadTrades(true);
      break;
  }
}
const _scoreDay = () => new Date(Date.now() - 13 * 3600e3).toDateString();
let _dayKey = _scoreDay();
function _checkDayRoll() {
  if (_scoreDay() === _dayKey) return;
  _dayKey = _scoreDay();
  _dropLoadedData();
  _reloadActiveView();
}
setInterval(_checkDayRoll, 60e3);
document.addEventListener("visibilitychange", () => document.hidden || _checkDayRoll());
_leagueBtns.forEach((b) => b.addEventListener("click", () => setLeague(b.dataset.league)));

(function initHelp() {
  const help = document.getElementById("help"),
    btn = document.getElementById("helpBtn");
  const names = [
    ["elite", "t-elite"],
    ["great", "t-great"],
    ["good", "t-good"],
  ];
  const cols = ["points", "rebounds", "assists", "steals", "blocks"];
  document.getElementById("tierRows").innerHTML = names
    .map(
      ([label, cls], i) =>
        `<tr><td><span class="v ${cls}">${label}</span></td>${cols.map((c) => `<td class="n">${STAT_TIERS[c][i]}</td>`).join("")}</tr>`,
    )
    .join("");
  const setHelp = (open) => {
    if (!open && help.contains(document.activeElement)) btn.focus();
    help.hidden = !open;
    btn.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) help.focus();
  };
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    setHelp(help.hidden);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") setHelp(false);
  });
  document.addEventListener("click", (e) => {
    if (!help.hidden && !help.contains(e.target)) setHelp(false);
  });
})();

initPlayerSearch("playerSearch", "searchResults", addTrackedPlayer, "trackBtn");
initPlayerSearch(
  "lastNSearch",
  "lastNSearchResults",
  (id, name) => {
    lastNSelectedPlayer = { id, name };
    document.getElementById("lastNPlayerChip").innerHTML = _chip(name, "clearLastNPlayer", "");
    document.getElementById("lastNBtn").disabled = false;
  },
  "lastNBtn",
);
_buildTradesMonthBtns();
_applyLeagueToggle();
_loadDateLabels();
loadScoreboard();

if ("serviceWorker" in navigator) {
  navigator.serviceWorker
    .getRegistrations()
    .then((regs) => {
      regs.forEach((r) => r.scope.endsWith("/web/") && r.unregister());
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    })
    .catch(() => {});
}
