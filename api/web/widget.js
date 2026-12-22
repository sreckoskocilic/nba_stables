const esc = s => String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
const TIERS = { points:[30,20,15], rebounds:[15,10,7], assists:[15,10,7], steals:[4,3,2], blocks:[4,3,2] };
function sc(t,v) { const s=TIERS[t]; return !s||v<=0?"":v>=s[0]?"stat-elite":v>=s[1]?"stat-great":v>=s[2]?"stat-good":""; }
function safeParse(raw, fallback) { try { return raw ? JSON.parse(raw) : fallback; } catch { return fallback; } }

let _league = localStorage.getItem("widget_league") || "nba";
let tracked = safeParse(localStorage.getItem("widget_tracked_" + _league), []);
let refreshTimer = null;
let _prevVals = {};
let _stats = [];
let _changed = new Set();
let _checked = new Set();
let _loadSeq = 0;
const _pins = safeParse(localStorage.getItem("pinnedStats"), {});
function _pinCls(pid, stat) { return _pins[pid + "_" + stat] ? " stat-pinned" : ""; }
function _togglePin(pid, stat) {
    const k = pid + "_" + stat;
    if (_pins[k]) delete _pins[k]; else _pins[k] = 1;
    localStorage.setItem("pinnedStats", JSON.stringify(_pins));
}
function _leagueP() { return _league === "wnba" ? "&league=wnba" : ""; }

const $search = document.getElementById("search");
const $results = document.getElementById("results");
const $content = document.getElementById("content");
const $loadBtn = document.getElementById("loadBtn");
const $status = document.getElementById("status");
const $autoRefresh = document.getElementById("autoRefresh");

function save() { localStorage.setItem("widget_tracked_" + _league, JSON.stringify(tracked)); }

const STAT_COLS = [
    ["min", "MIN", "minutes"], ["pts", "PTS", "points"], ["fg", "FG", "fg"], ["3pt", "3 PT", "threePointers"],
    ["ft", "FT", "ft"], ["reb", "REB", "rebounds"], ["ast", "AST", "assists"], ["blk", "BLK", "blocks"],
    ["stl", "STL", "steals"], ["pf", "PF", "fouls"],
];
const TOGGLE_COLS = [["team", "Team"], ...STAT_COLS];
const _hiddenCols = new Set(safeParse(localStorage.getItem("widget_hidden_cols"), []));
const _visible = cols => cols.filter(([col]) => !_hiddenCols.has(col));
let _sort = safeParse(localStorage.getItem("widget_sort"), null);
let _hideIdle = localStorage.getItem("widget_hide_idle") === "1";
const $hideIdleBtn = document.getElementById("hideIdleBtn");
const $removeAllBtn = document.getElementById("removeAllBtn");
const EMPTY_HTML = $content.innerHTML;

function _rmCell(p) {
    return `<td class="rm-col"><button class="rm" data-id="${p.id}" aria-label="Remove ${esc(p.name)}">&times;</button></td>`;
}

function _statsRow(p) {
    const cells = _visible(STAT_COLS).map(([stat, , field]) => {
        const changed = _changed.has(p.id + "_" + stat) ? " stat-changed" : "";
        return `<td data-pid="${p.id}" data-stat="${stat}" class="${sc(field, p[field])}${_pinCls(p.id, stat)}${changed}">${p[field]}</td>`;
    }).join("");
    return `<tr>${_rmCell(p)}<td class="name">${p.onCourt ? '<span class="oc" title="On court"></span>' : ""}<strong>${esc(p.name)}</strong></td>${_hiddenCols.has("team") ? "" : `<td>${esc(p.team)}</td>`}${cells}</tr>`;
}

function _idleRow(p) {
    const span = _visible(TOGGLE_COLS).length;
    const note = span ? `<td colspan="${span}">${_checked.has(p.id) ? "No live stats" : ""}</td>` : "";
    return `<tr class="idle">${_rmCell(p)}<td class="name">${esc(p.name)}</td>${note}</tr>`;
}

const _isText = col => col === "name" || col === "team";

function _sortValue({ player, stats }, col) {
    if (col === "name") return stats?.name ?? player.name;
    if (!stats) return null;
    if (col === "team") return stats.team;
    const [main, seconds = 0] = String(stats[STAT_COLS.find(c => c[0] === col)[2]]).split("/")[0].split(":").map(Number);
    return main + seconds / 60;
}

function _sortRows(rows) {
    if (!_sort) return rows;
    const { col, dir } = _sort;
    return rows.sort((a, b) => {
        const x = _sortValue(a, col), y = _sortValue(b, col);
        if (x === null || y === null) return (x === null) - (y === null);
        return dir * (_isText(col) ? x.localeCompare(y) : x - y);
    });
}

function _setSort(sort) {
    _sort = sort;
    localStorage.setItem("widget_sort", JSON.stringify(_sort));
}

function _cycleSort(col) {
    const first = _isText(col) ? 1 : -1;
    if (_sort?.col !== col) _setSort({ col, dir: first });
    else _setSort(_sort.dir === first ? { col, dir: -first } : null);
}

function _headerCell([col, label]) {
    if (_sort?.col !== col) return `<th data-col="${col}">${label}</th>`;
    const asc = _sort.dir === 1;
    return `<th data-col="${col}" aria-sort="${asc ? "ascending" : "descending"}">${label} ${asc ? "&#9650;" : "&#9660;"}</th>`;
}

function render() {
    $loadBtn.disabled = $removeAllBtn.disabled = tracked.length === 0;
    const statsById = new Map(_stats.map(s => [s.id, s]));
    const isIdle = t => _checked.has(t.id) && !statsById.has(t.id);
    $hideIdleBtn.textContent = _hideIdle ? `Show no stats (${tracked.filter(isIdle).length})` : "Hide no stats";
    $hideIdleBtn.setAttribute("aria-pressed", String(_hideIdle));
    if (!tracked.length) { $content.innerHTML = EMPTY_HTML; return; }
    const shown = _hideIdle ? tracked.filter(t => !isIdle(t)) : tracked;
    const rows = _sortRows(shown.map(t => ({ player: t, stats: statsById.get(t.id) })));
    $content.innerHTML = `<table>
        <thead><tr><th class="rm-col"></th>${_headerCell(["name", "Player"])}${_visible(TOGGLE_COLS).map(_headerCell).join("")}</tr></thead>
        <tbody>${rows.map(r => r.stats ? _statsRow(r.stats) : _idleRow(r.player)).join("")}</tbody></table>`;
}

function clearStatus() {
    $status.textContent = "";
    $status.className = "status";
}

function setTracked(players) {
    tracked = players;
    save(); render();
    if (!tracked.length) { _loadSeq++; stopRefresh(); clearStatus(); }
}

$hideIdleBtn.addEventListener("click", () => {
    _hideIdle = !_hideIdle;
    localStorage.setItem("widget_hide_idle", _hideIdle ? "1" : "0");
    render();
});

$removeAllBtn.addEventListener("click", () => {
    if (confirm(`Remove all ${tracked.length} ${_league.toUpperCase()} players?`)) setTracked([]);
});

$content.addEventListener("click", e => {
    const rm = e.target.closest(".rm");
    if (rm) {
        setTracked(tracked.filter(p => p.id !== parseInt(rm.dataset.id)));
        return;
    }
    const th = e.target.closest("th[data-col]");
    if (th) { _cycleSort(th.dataset.col); render(); return; }
    const td = e.target.closest("td[data-stat]");
    if (!td) return;
    _togglePin(td.dataset.pid, td.dataset.stat);
    td.classList.toggle("stat-pinned");
});

let searchTimeout;
let _resultsFor = "";
let _activeIdx = -1;

function closeResults() {
    $results.classList.remove("open");
    _activeIdx = -1;
}

function showResults(q, html) {
    if ($search.value.trim() !== q) return;
    $results.innerHTML = html;
    $results.scrollTop = 0;
    $results.classList.add("open");
    _resultsFor = q;
    _activeIdx = -1;
}

function addPlayer(item) {
    if (!item) return;
    const id = parseInt(item.dataset.id);
    $search.value = "";
    closeResults();
    if (tracked.some(t => t.id === id)) return;
    tracked.push({ id, name: item.dataset.name });
    save(); render();
}

$search.addEventListener("input", () => {
    clearTimeout(searchTimeout);
    const q = $search.value.trim();
    if (q.length < 2) { closeResults(); return; }
    const league = _league;
    searchTimeout = setTimeout(async () => {
        let html;
        try {
            const r = await fetch(`/api/players/search?q=${encodeURIComponent(q)}${_leagueP()}`);
            if (!r.ok) throw new Error();
            const data = await r.json();
            html = data.players.filter(p => !tracked.some(t => t.id === p.id)).map(p =>
                `<div class="search-result" data-id="${p.id}" data-name="${esc(p.name)}">${esc(p.name)}<span>ID: ${p.id}</span></div>`
            ).join("") || '<div class="search-result">No players found</div>';
        } catch {
            html = '<div class="search-result">Search error</div>';
        }
        if (league === _league) showResults(q, html);
    }, 300);
});

$search.addEventListener("keydown", e => {
    const open = $results.classList.contains("open");
    const items = $results.querySelectorAll(".search-result[data-id]");
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!open || !items.length) return;
        items[_activeIdx]?.classList.remove("active");
        _activeIdx = e.key === "ArrowDown" ? Math.min(_activeIdx + 1, items.length - 1) : Math.max(_activeIdx - 1, 0);
        items[_activeIdx].classList.add("active");
        items[_activeIdx].scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") {
        e.preventDefault();
        if (open && _resultsFor === $search.value.trim()) addPlayer(items[Math.max(_activeIdx, 0)]);
    } else if (e.key === "Escape") closeResults();
});

$results.addEventListener("click", e => {
    addPlayer(e.target.closest(".search-result[data-id]"));
    $search.focus();
});

document.addEventListener("click", e => {
    if (!e.target.closest(".search-wrap")) closeResults();
});

$loadBtn.addEventListener("click", () => loadStats());

async function loadStats() {
    if (!tracked.length) return;
    const seq = ++_loadSeq;
    $status.textContent = "Loading...";
    $status.className = "status";
    try {
        const requested = tracked.map(p => p.id);
        const r = await fetch(`/api/players/stats?ids=${requested.join(",")}${_leagueP()}`);
        const data = await r.json();
        if (seq !== _loadSeq) return;
        if (!r.ok) throw new Error(data.detail || "Failed to load stats");
        _stats = data.players;
        _checked = new Set(requested);
        const vals = {};
        _changed = new Set();
        _stats.forEach(p => STAT_COLS.forEach(([stat, , field]) => {
            const k = p.id + "_" + stat;
            vals[k] = String(p[field]).split("/")[0];
            if (k in _prevVals && _prevVals[k] !== vals[k]) _changed.add(k);
        }));
        _prevVals = vals;
        render();
        if (_stats.length) {
            const now = new Date().toLocaleTimeString("en-US", { hour:"2-digit", minute:"2-digit", second:"2-digit" });
            $status.textContent = `Updated ${now}`;
            $status.className = "status live";
        } else {
            $status.textContent = "No games";
        }
    } catch (e) {
        if (seq !== _loadSeq) return;
        $status.textContent = `Error: ${e.message}`;
    }
    scheduleRefresh();
}

function scheduleRefresh() {
    stopRefresh();
    if ($autoRefresh.checked && tracked.length) {
        refreshTimer = setTimeout(() => loadStats(), 30000);
    }
}
function stopRefresh() { clearTimeout(refreshTimer); refreshTimer = null; }

$autoRefresh.addEventListener("change", () => {
    if ($autoRefresh.checked) scheduleRefresh();
    else stopRefresh();
});

document.getElementById("leagueToggle").addEventListener("click", e => {
    const btn = e.target.closest(".league-btn");
    if (!btn || btn.dataset.league === _league) return;
    _league = btn.dataset.league;
    localStorage.setItem("widget_league", _league);
    document.querySelectorAll(".league-btn").forEach(b => b.classList.toggle("active", b === btn));
    stopRefresh();
    tracked = safeParse(localStorage.getItem("widget_tracked_" + _league), []);
    _loadSeq++;
    _stats = [];
    _checked = new Set();
    clearStatus();
    $search.value = "";
    closeResults();
    render();
    loadStats();
});

const $colsBtn = document.getElementById("colsBtn");
const $colsPanel = document.getElementById("colsPanel");
$colsPanel.innerHTML = TOGGLE_COLS.map(([col, label]) =>
    `<label><input type="checkbox" data-col="${col}"${_hiddenCols.has(col) ? "" : " checked"}>${label}</label>`
).join("");

$colsBtn.addEventListener("click", () => {
    $colsPanel.hidden = !$colsPanel.hidden;
    $colsBtn.setAttribute("aria-expanded", String(!$colsPanel.hidden));
});

$colsPanel.addEventListener("change", e => {
    const col = e.target.dataset.col;
    if (e.target.checked) _hiddenCols.delete(col); else _hiddenCols.add(col);
    if (_sort && _hiddenCols.has(_sort.col)) _setSort(null);
    localStorage.setItem("widget_hidden_cols", JSON.stringify([..._hiddenCols]));
    render();
});

(function initLeagueToggle() {
    document.querySelectorAll(".league-btn").forEach(b => b.classList.toggle("active", b.dataset.league === _league));
})();

render();
loadStats();

if ("serviceWorker" in navigator) {
  navigator.serviceWorker
    .getRegistrations()
    .then((regs) => {
      // A leftover /web/-scoped worker would shadow the root one on this page.
      regs.forEach((r) => r.scope.endsWith("/web/") && r.unregister());
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    })
    .catch(() => {});
}
