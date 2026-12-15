/* Draftbook — fearless draft cockpit.
 * Static, dependency-free front end. All numbers come from artifacts/aggregates.json,
 * which scripts/build_artifacts.py builds from the GRID LoL series feeds.
 */
'use strict';

const DATA_URL = './artifacts/aggregates.json';

/* Official LoL draft order. blue/red are sides, ban/pick the action. */
const ORDER = [
  ['blue', 'ban'], ['red', 'ban'], ['blue', 'ban'], ['red', 'ban'], ['blue', 'ban'], ['red', 'ban'],
  ['blue', 'pick'], ['red', 'pick'], ['red', 'pick'], ['blue', 'pick'], ['blue', 'pick'], ['red', 'pick'],
  ['red', 'ban'], ['blue', 'ban'], ['red', 'ban'], ['blue', 'ban'],
  ['red', 'pick'], ['blue', 'pick'], ['blue', 'pick'], ['red', 'pick'],
];
const PHASES = [
  { label: 'Ban phase 1', from: 0, to: 6 },
  { label: 'Pick phase 1', from: 6, to: 12 },
  { label: 'Ban phase 2', from: 12, to: 16 },
  { label: 'Pick phase 2', from: 16, to: 20 },
];

const state = {
  data: null,
  scope: 'all',
  ourId: null,
  oppId: null,
  ourSide: 'blue',
  game: 1,
  series: [],   // [{game, champion, side, type}] across the series (fearless pool)
  draft: [],    // actions for the current game: [{side, type, champion}]
  activeSlot: null,
};

const $ = (sel) => document.querySelector(sel);
const el = (tag, cls, txt) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (txt !== undefined) n.textContent = txt;
  return n;
};
const pct = (v, digits = 0) => (v === null || v === undefined ? '–' : (v * 100).toFixed(digits) + '%');
const signed = (v, digits = 0) => {
  if (v === null || v === undefined) return '–';
  if (Math.abs(v) < 0.005) return '0%';
  return (v > 0 ? '+' : '') + (v * 100).toFixed(digits) + '%';
};
const sigmoid = (x) => 1 / (1 + Math.exp(-x));

/* ---------------------------------------------------------------- data */
function scopeData() { return state.data.scopes[state.scope]; }
function teamById(id, scope = state.scope) {
  const s = state.data.scopes[scope];
  return s.teams.find((t) => String(t.id) === String(id)) || null;
}
function championStats(scope = state.scope) {
  const map = new Map();
  for (const c of state.data.scopes[scope].champions) map.set(c.champion, c);
  return map;
}

async function boot() {
  const res = await fetch(DATA_URL);
  state.data = await res.json();
  const meta = state.data.meta;
  $('#dataMeta').innerHTML =
    `${meta.games.toLocaleString()} games · ${meta.series} series · ${meta.events.length} events<br>` +
    `${meta.patches.length} patches · ${meta.date_range[0].slice(0, 10)} → ${meta.date_range[1].slice(0, 10)}`;

  const teams = [...scopeData().teams].sort((a, b) => b.games - a.games || a.name.localeCompare(b.name));
  const ourSel = $('#ourTeam'), oppSel = $('#oppTeam'), boardSel = $('#boardTeam');
  for (const t of teams) {
    ourSel.append(new Option(`${t.name} (${t.games}g)`, t.id));
    oppSel.append(new Option(`${t.name} (${t.games}g)`, t.id));
    boardSel.append(new Option(`${t.name} (${t.games}g)`, t.id));
  }
  const c9 = teams.find((t) => /Cloud9/.test(t.name)) || teams[0];
  const notC9 = teams.find((t) => t.id !== c9.id);
  state.ourId = c9.id; state.oppId = notC9.id;
  ourSel.value = state.ourId; oppSel.value = state.oppId; boardSel.value = state.oppId;

  ourSel.onchange = () => { state.ourId = ourSel.value; renderRoom(); };
  oppSel.onchange = () => { state.oppId = oppSel.value; renderRoom(); };
  $('#ourSide').onchange = (e) => { state.ourSide = e.target.value; renderRoom(); };
  $('#gameNumber').onchange = (e) => { archiveDraft(); state.game = Number(e.target.value); state.draft = []; renderRoom(); };
  $('#scopeSel').onchange = (e) => { state.scope = e.target.value; renderRoom(); };
  $('#autoFill').onclick = () => autoFill();
  $('#resetSeries').onclick = () => { state.series = []; state.draft = []; state.game = 1; $('#gameNumber').value = '1'; renderRoom(); };
  boardSel.onchange = () => { $('#boardTeam').value = boardSel.value; renderBoard(); };
  $('#boardScope').onchange = () => renderBoard();

  initTabs();
  initPicker();
  renderRoom();
  renderBoard();
  renderFearless();
  renderMethod();
}

/* ---------------------------------------------------------------- tabs */
function initTabs() {
  document.querySelectorAll('.tab').forEach((btn) => {
    btn.onclick = () => {
      document.querySelectorAll('.tab').forEach((b) => b.classList.toggle('active', b === btn));
      document.querySelectorAll('.panel').forEach((p) => p.classList.toggle('active', p.id === 'tab-' + btn.dataset.tab));
    };
  });
}

/* ------------------------------------------------------------- helpers */
function sideOf(who) { return who === 'our' ? state.ourSide : (state.ourSide === 'blue' ? 'red' : 'blue'); }

function archiveDraft() {
  for (const a of state.draft) {
    if (a && !state.series.some((s) => s.game === state.game && s.champion === a.champion)) {
      state.series.push({ ...a, game: state.game });
    }
  }
}

function usedInSeries() {
  const used = new Map();
  for (const a of state.series) used.set(a.champion, a);
  return used;
}

function ourPicks() { return state.draft.filter((a) => a.type === 'pick' && a.who === 'our').map((a) => a.champion); }
function oppPicks() { return state.draft.filter((a) => a.type === 'pick' && a.who === 'opp').map((a) => a.champion); }

function draftProbability() {
  const coefs = state.data.model.coefficients;
  let score = 0;
  const contrib = [];
  for (const c of ourPicks()) { const v = coefs[c] || 0; score += v; contrib.push([c, v]); }
  for (const c of oppPicks()) { const v = coefs[c] || 0; score -= v; contrib.push([c, -v]); }
  const sideCoef = state.data.model.side_coefficient;
  score += state.ourSide === 'blue' ? sideCoef : -sideCoef;
  return { score, p: sigmoid(score), contrib };
}

function autoFill() {
  for (let i = 0; i < ORDER.length; i++) {
    if (state.draft[i]) continue;
    const [side, type] = ORDER[i];
    const who = side === sideOf('our') ? 'our' : 'opp';
    const team = who === 'our' ? teamById(state.ourId) : teamById(state.oppId);
    const taken = new Set([...state.draft.filter(Boolean).map((a) => a.champion), ...usedInSeries().keys()]);
    const pick = candidateList(who, team, type).find((c) => !taken.has(c.name));
    state.draft[i] = { champion: pick ? pick.name : '—', who, type, side };
  }
  renderRoom();
}

/* ------------------------------------------------------------ the room */
function renderRoom() {
  const opp = teamById(state.oppId);
  const our = teamById(state.ourId);
  renderBoardSlots(opp, our);
  renderProbability();
  renderOppRead(opp);
  renderPool();
}

function renderBoardSlots(opp, our) {
  const board = $('#board');
  board.innerHTML = '';
  for (const phase of PHASES) {
    const wrap = el('div', 'phase');
    wrap.append(el('div', 'phaseLabel', phase.label));
    const slots = el('div', 'slots');
    for (let i = phase.from; i < phase.to; i++) {
      const [side, type] = ORDER[i];
      const who = side === sideOf('our') ? 'our' : 'opp';
      const filled = state.draft[i];
      const slot = el('div', `slot ${who} ${type}`);
      slot.append(el('div', 'who', `${side} · ${type}${type === 'ban' ? ' ' + banIndex(i) : ''}`));
      if (filled) {
        slot.append(el('div', 'name', filled.champion));
      } else {
        slot.classList.add('empty');
        slot.append(el('div', 'name', 'choose'));
        slot.onclick = () => openPicker(i);
      }
      if (state.activeSlot === i) slot.classList.add('active');
      slots.append(slot);

      // a slot that is filled but the champion was already used in an earlier game
      const used = usedInSeries();
      if (filled && used.get(filled.champion) && used.get(filled.champion).game < state.game) {
        slot.classList.add('disabled');
      }
    }
    wrap.append(slots);
    board.append(wrap);
  }
}

function banIndex(i) {
  const map = { 0: 1, 1: 1, 2: 2, 3: 2, 4: 3, 5: 3, 12: 4, 13: 4, 14: 5, 15: 5 };
  return map[i] || '';
}

function renderProbability() {
  const { p, score } = draftProbability();
  $('#probFill').style.width = (p * 100).toFixed(1) + '%';
  $('#probValue').textContent = (p * 100).toFixed(1) + '%';
  const picks = ourPicks().length + oppPicks().length;
  $('#probNote').textContent = picks ? `${picks}/10 picks in` : 'no picks yet';
  $('#scoreLine').textContent =
    `draft score ${score >= 0 ? '+' : ''}${score.toFixed(3)} · side ${state.ourSide} ` +
    `(${state.data.model.side_coefficient >= 0 ? '+' : ''}${state.data.model.side_coefficient})`;
  $('#probBadge').textContent = `n=${state.data.model.validation.games}`;
}

function renderOppRead(opp) {
  const box = $('#oppRead');
  box.innerHTML = '';
  $('#oppSample').textContent = opp ? `${opp.games} games` : '';
  if (!opp) return;

  // 1. their most-picked champion still on the board, with the fearless split
  const used = usedInSeries();
  const available = opp.champions_picked.filter((c) => !used.has(c.champion));
  const top = available[0];
  if (top) {
    const g1 = (opp.position_picks.g1 || []).find((c) => c.champion === top.champion);
    const late = (opp.position_picks.g3 || []).find((c) => c.champion === top.champion) ||
                 (opp.position_picks.g4plus || []).find((c) => c.champion === top.champion);
    box.append(readCard(
      `Comfort pick still open: ${top.champion}`,
      `${top.count} picks in ${opp.games} games (${pct(top.pick_rate)}), ${pct(top.win_rate)} WR · ` +
      `G1 ${g1 ? g1.count : 0} → G3+ ${late ? late.count : 0}.`,
      'rec'));
  }

  // 2. ban target that historically hurt them
  const banTarget = [...opp.bans_against].filter((b) => b.delta !== null && b.delta > 0 && b.count >= 10 && b.games_when_available >= 20)
    .sort((a, b) => b.delta - a.delta)[0];
  if (banTarget) {
    box.append(readCard(
      `Ban ${banTarget.champion}?`,
      `They face it ${banTarget.count} times. Win rate while banned ${pct(banTarget.win_rate_when_banned)} ` +
      `vs ${pct(banTarget.win_rate_when_available)} when available ` +
      `(${banTarget.games_when_available} games) — Δ ${signed(banTarget.delta)}.`,
      'rec'));
  }

  // 3. first-pick tendency
  const fp = opp.first_picks[0];
  if (fp) {
    box.append(readCard(
      `First-pick tell: ${fp.champion}`,
      `${pct(fp.share)} of their ${opp.games} games open on it (${fp.count}×). ` +
      `Their whole first-pick list has ${opp.first_picks.length} different champions.`,
      ''));
  }

  // 4. game-number shift
  const g1 = opp.by_game_number['1'], g3 = opp.by_game_number['3'];
  if (g1 && g3) {
    const drop = g1.win_rate - g3.win_rate;
    box.append(readCard(
      drop > 0.02 ? 'Game 3 is their weak point' : 'They hold their level in Game 3',
      `Win rate ${pct(g1.win_rate)} in Game 1 → ${pct(g3.win_rate)} in Game 3 (${g3.games} games). ` +
      (drop > 0.02
        ? 'The pool shrink costs them before it costs us — plan the ban phase for Game 3.'
        : 'Shrinking the pool does not by itself knock them down; the ban edge has to come from their pick list.'),
      ''));
  }

  // 5. pocket pick warning
  if (opp.pocket_picks.length) {
    const p = opp.pocket_picks.slice(0, 4).map((c) => `${c.champion} (${c.count})`).join(', ');
    box.append(readCard('Pocket picks to respect in Game 3+', p, ''));
  }
}

function readCard(title, why, cls) {
  const d = el('div', 'read ' + (cls || ''));
  const t = el('div', 'title');
  t.append(el('span', '', title));
  d.append(t);
  d.append(el('div', 'why', why));
  return d;
}

function renderPool() {
  const box = $('#pool');
  box.innerHTML = '';
  const archived = state.series;
  const current = state.draft.filter(Boolean).map((a) => ({ ...a, game: state.game }));
  const all = [...archived, ...current];
  const games = new Set(all.map((a) => a.game));
  const names = [...new Set(all.map((a) => a.champion))].sort();
  $('#poolCount').textContent =
    `${names.length} champion${names.length === 1 ? '' : 's'} used across ${games.size} game${games.size === 1 ? '' : 's'}`;
  if (!names.length) { box.append(el('span', 'mini', 'Nothing used yet — Game 1 pool is full.')); return; }
  for (const n of names) box.append(el('span', 'pill locked', n));
}

/* -------------------------------------------------------------- picker */
function initPicker() {
  $('#pickerClose').onclick = closePicker;
  $('#picker').addEventListener('click', (e) => { if (e.target.id === 'picker') closePicker(); });
  $('#pickerSearch').addEventListener('input', () => drawPickerList());
}

function openPicker(slot) {
  const [side, type] = ORDER[slot];
  const who = side === sideOf('our') ? 'our' : 'opp';
  state.activeSlot = slot;
  const team = who === 'our' ? teamById(state.ourId) : teamById(state.oppId);
  $('#pickerTitle').textContent =
    `${who === 'our' ? 'Our' : 'Opponent'} ${type} · ${side} · Game ${state.game} — read: ${team.name}`;
  $('#pickerSearch').value = '';
  $('#picker').hidden = false;
  drawPickerList();
  $('#pickerSearch').focus();
}

function closePicker() {
  $('#picker').hidden = true;
  state.activeSlot = null;
  renderRoom();
}

/* Score a champion for the open slot: opponent tendency first, then global presence. */
function candidateList(who, team, type) {
  const used = usedInSeries();
  const inGame = new Set(state.draft.filter(Boolean).map((a) => a.champion));
  const champs = championStats();
  const bucket = state.game === 1 ? 'g1' : state.game === 2 ? 'g2' : state.game === 3 ? 'g3' : 'g4plus';
  const teamPicks = new Map();
  if (team) {
    const source = type === 'ban' ? team.bans_made : team.champions_picked;
    for (const c of source) teamPicks.set(c.champion, { ...c, count: c.count });
  }
  const pos = new Map();
  if (team && type === 'pick') for (const c of (team.position_picks[bucket] || [])) pos.set(c.champion, c);

  const out = [];
  for (const [name, stat] of champs) {
    const tp = teamPicks.get(name);
    const bp = pos.get(name);
    const tendency = (tp ? tp.count / Math.max(1, team.games) : 0) * 3 + (bp ? bp.count / Math.max(1, team.games) : 0) * 2;
    out.push({
      name,
      locked: used.has(name) || inGame.has(name),
      tendency,
      meta: `${bpshort(stat)}${tp ? ` · ${tp.count}× ${type === 'ban' ? 'banned by them' : 'for them'}` : ''}${bp ? ` · ${bp.count}× in G${state.game}` : ''}`,
      count: tp ? tp.count : 0,
    });
  }
  out.sort((a, b) => (b.tendency - a.tendency) || (b.count - a.count) || a.name.localeCompare(b.name));
  return out;
}

function bpshort(stat) {
  return `${pct(stat.presence_rate)} presence · ${stat.picks}p/${stat.bans}b`;
}

function drawPickerList() {
  const slot = state.activeSlot;
  if (slot === null) return;
  const [side, type] = ORDER[slot];
  const who = side === sideOf('our') ? 'our' : 'opp';
  const team = who === 'our' ? teamById(state.ourId) : teamById(state.oppId);
  const q = $('#pickerSearch').value.trim().toLowerCase();
  const list = $('#pickerList');
  list.innerHTML = '';
  const items = candidateList(who, team, type).filter((c) => !q || c.name.toLowerCase().includes(q));
  const head = el('div', 'mini');
  head.style.gridColumn = '1/-1';
  head.textContent = type === 'ban'
    ? `Sorted by what ${team.name} actually bans — the ban we expect them to make, not a guess.`
    : `Sorted by ${team.name}'s own pick tendency in Game ${state.game}, then league presence.`;
  list.append(head);
  for (const c of items.slice(0, 80)) {
    const b = el('button', 'pickBtn');
    b.disabled = c.locked;
    b.append(el('span', 'n', c.name));
    b.append(el('span', 'm', c.meta));
    b.onclick = () => commitSlot(slot, c.name, who, type);
    list.append(b);
  }
}

function commitSlot(slot, champion, who, type) {
  state.activeSlot = null;
  $('#picker').hidden = true;
  state.draft[slot] = { champion, who, type, side: ORDER[slot][0] };
  renderRoom();
}

/* --------------------------------------------------------- opponent board */
function renderBoard() {
  const id = $('#boardTeam').value || state.oppId;
  const scope = $('#boardScope').value || 'all';
  const t = teamById(id, scope);
  if (!t) return;
  $('#boardSample').textContent = `${t.games} games · ${t.wins} wins · ${pct(t.win_rate, 1)}`;

  const stats = $('#boardSide');
  stats.innerHTML = '';
  const topPick = t.champions_picked[0];
  const cells = [
    ['Champions used', t.champions_picked.length],
    ['Top pick share', topPick ? `${pct(topPick.pick_rate)} ${topPick.champion}` : '–'],
    ['Blue side', `${t.by_side.blue ? pct(t.by_side.blue.win_rate) : '–'} (${t.by_side.blue ? t.by_side.blue.games : 0}g)`],
    ['Red side', `${t.by_side.red ? pct(t.by_side.red.win_rate) : '–'} (${t.by_side.red ? t.by_side.red.games : 0}g)`],
    ['Game 1', t.by_game_number['1'] ? pct(t.by_game_number['1'].win_rate) : '–'],
    ['Game 3', t.by_game_number['3'] ? pct(t.by_game_number['3'].win_rate) : '–'],
    ['Game 5', t.by_game_number['5'] ? pct(t.by_game_number['5'].win_rate) : '–'],
  ];
  for (const [k, v] of cells) {
    const d = el('div', 'stat');
    d.append(el('div', 'k', k));
    d.append(el('div', 'v', v));
    stats.append(d);
  }

  // comfort erosion bars
  const erosion = $('#boardErosion');
  erosion.innerHTML = '';
  const buckets = [['g1', 'Game 1'], ['g2', 'Game 2'], ['g3', 'Game 3'], ['g4plus', 'Game 4+']];
  for (const [key, label] of buckets) {
    const v = (t.comfort_erosion || {})[key];
    if (!v) continue;
    erosion.append(bar(label, v.top10_share, `${pct(v.top10_share)} of ${v.picks} picks`));
  }

  // tables
  table($('#boardPicks'), ['Champion', 'Picks', 'Pick rate', 'Wins', 'Win rate', 'First picks'],
    t.champions_picked.slice(0, 14).map((c) => [c.champion, c.count, pct(c.pick_rate), c.wins, pct(c.win_rate), c.first_picks]));

  table($('#boardBans'), ['Champion', 'Banned', 'WR banned', 'WR available', 'Delta'],
    t.bans_against.filter((b) => b.count >= 3).slice(0, 14).map((b) => [
      b.champion, b.count, pct(b.win_rate_when_banned), pct(b.win_rate_when_available),
      b.delta === null ? '–' : signed(b.delta),
    ]));

  table($('#boardFirst'), ['Champion', 'Times', 'Share'],
    t.first_picks.slice(0, 10).map((f) => [f.champion, f.count, pct(f.share)]));

  const pocket = $('#boardPocket');
  pocket.innerHTML = '';
  if (!t.pocket_picks.length) pocket.append(el('span', 'mini', 'No Game 3+ only picks in this scope.'));
  for (const p of t.pocket_picks.slice(0, 18)) pocket.append(el('span', 'pill', `${p.champion} · ${p.count}`));

  // pick profile by game number
  const cols = $('#boardByNumber');
  cols.innerHTML = '';
  for (const [key, label] of buckets) {
    const rows = (t.position_picks || {})[key];
    if (!rows) continue;
    const col = el('div', 'numCol');
    col.append(el('h4', '', label));
    const ul = el('ul');
    for (const r of rows.slice(0, 6)) ul.append(el('li', '', `${r.champion} — ${r.count}× (${pct(r.win_rate)} WR)`));
    col.append(ul);
    cols.append(col);
  }
}

function bar(label, value, note) {
  const row = el('div', 'bar');
  row.append(el('span', 'mini', label));
  const track = el('div', 'barTrack');
  const fill = el('div', 'barFill');
  fill.style.width = (Math.max(0, Math.min(1, value || 0)) * 100).toFixed(1) + '%';
  track.append(fill);
  row.append(track);
  row.append(el('span', 'val', note || pct(value)));
  return row;
}

function table(host, headers, rows) {
  host.innerHTML = '';
  const thead = el('thead');
  const trh = el('tr');
  headers.forEach((h, i) => {
    const th = el('th', i === 0 ? '' : 'num', h);
    trh.append(th);
  });
  thead.append(trh);
  host.append(thead);
  const tb = el('tbody');
  for (const r of rows) {
    const tr = el('tr');
    r.forEach((cell, i) => tr.append(el('td', i === 0 ? '' : 'num', String(cell))));
    tb.append(tr);
  }
  host.append(tb);
}

/* ------------------------------------------------------------ fearless lab */
function renderFearless() {
  const meta = state.data.meta;
  const slow = [...state.data.fearless_by_event].sort((a, b) => a.repeat_share_of_3plus - b.repeat_share_of_3plus);
  const series = meta.series;
  const withRepeat = slow.reduce((s, e) => s + e.series_3plus_with_repeat, 0);
  const threePlus = slow.reduce((s, e) => s + e.series_3plus, 0);
  $('#fearlessHeadline').innerHTML =
    `Across <b>${series} series</b> and <b>${meta.games.toLocaleString()} games</b>, a champion picked in an earlier ` +
    `game came back <b>${withRepeat} times</b> (${threePlus} series reached at least three games). The pool really ` +
    `does shrink, so the organizer models the series — not a single draft.`;

  const league = state.data.league_summary;
  const totalSeries = meta.series;
  const rows = Object.keys(league).sort((a, b) => Number(a) - Number(b)).map((g) => {
    const d = league[g];
    return [`Game ${g}`, d.games, pct(d.series / totalSeries), d.distinct_champions,
      d.top_champions.slice(0, 3).map((c) => c.champion).join(', ')];
  });
  table($('#leagueTable'), ['Game', 'Games', 'Series reaching', 'Distinct champs', 'Most picked'], rows);

  // league-wide comfort survival (average across teams)
  const erosion = $('#leagueErosion');
  erosion.innerHTML = '';
  const buckets = [['g1', 'Game 1'], ['g2', 'Game 2'], ['g3', 'Game 3'], ['g4plus', 'Game 4+']];
  const teams = state.data.scopes.all.teams;
  for (const [key, label] of buckets) {
    const vals = teams.map((t) => (t.comfort_erosion || {})[key]).filter(Boolean);
    if (!vals.length) continue;
    const share = vals.reduce((s, v) => s + v.top10_share, 0) / vals.length;
    erosion.append(bar(label, share, `${pct(share)} of picks`));
  }

  table($('#eventTable'), ['Event', 'Series', '3+ game series', 'Repeats', 'Repeat share', 'Unique pick ratio'],
    slow.map((e) => [e.event, e.series, e.series_3plus, e.series_3plus_with_repeat,
      pct(e.repeat_share_of_3plus), e.avg_unique_pick_ratio ? e.avg_unique_pick_ratio.toFixed(3) : '–']));
}

/* ------------------------------------------------------------------ method */
function renderMethod() {
  const m = state.data.model;
  const meta = state.data.meta;
  const v = m.validation;
  $('#methodBody').innerHTML = `
    <h2>Method</h2>
    <p class="lead">Draftbook answers the three questions a coach actually asks before a match, from official GRID
    match data: what does this opponent draft, what happens to them when we take it away, and what does the
    fearless pool leave them in Game 3 to 5?</p>

    <h3>1. Data pipeline</h3>
    <ul>
      <li><code>scripts/extract_drafts.py</code> streams all ${meta.series} LoL series feeds (JSON Lines in zstd),
        keeps only <code>team-banned-character</code> / <code>team-picked-character</code> events, and rebuilds the
        ordered draft (20 actions per game) from GRID's <code>draftActions</code> state.</li>
      <li>Drafts are joined with <code>meta/games.csv</code> for result, patch, side and event — giving
        <b>${meta.games.toLocaleString()} complete drafts</b> with a known winner.</li>
      <li><code>scripts/build_artifacts.py</code> aggregates them into <code>artifacts/aggregates.json</code>. The raw
        feeds never enter this repository: the GRID licence allows project use only, so only aggregates and model
        coefficients are published.</li>
    </ul>

    <h3>2. Coach-facing statistics</h3>
    <ul>
      <li><b>Tendency with a denominator.</b> Every rate carries its sample size ("Rumble banned in 30 of Karmine
        Corp's 162 games"), because a 2-game pattern is noise.</li>
      <li><b>Ban impact test.</b> For each champion an opponent faces, we compare their win rate while it is banned
        with their win rate while it is available to them. The delta is only shown once both arms have at least two
        games.</li>
      <li><b>Fearless depth split.</b> Picks are broken into Game 1 / 2 / 3 / 4+ so the shift after the comfort pool
        empties is visible, and Game 3+ only "pocket picks" are surfaced separately.</li>
    </ul>

    <h3>3. Draft win probability</h3>
    <ul>
      <li>Model: ${m.type}</li>
      <li>Features: ${m.features}</li>
      <li>Train: ${m.train.games} games (${m.train.period}), ${m.train.examples} team-examples ·
        Validation: ${v.games} games (${v.period}), out of time.</li>
      <li>Validation log loss <b>${v.logloss}</b>, accuracy <b>${pct(v.accuracy, 1)}</b>
        against a ${pct(v.baseline_accuracy, 1)} baseline.</li>
      <li><b>What this does and does not say:</b> champions explain a slice of the outcome, not the match. A log
        loss of ${v.logloss} is close to 0.693 (a coin flip), so treat the number as "is this draft shape favourable
        for us", never as a prediction. Macro execution, form and patch drift dominate, and the model is trained on
        2025 champions without role or player features.</li>
    </ul>

    <h3>4. Known limits</h3>
    <ul>
      <li>No role attribution: GRID rosters give player and champion, not lane, so picks are ordered by draft slot
        rather than by role. Role-aware priors are the next step.</li>
      <li>Patch drift: a 2025 champion coefficient is only partially valid in 2026. The scope switch exposes the
        2026-only view for teams, and per-patch coefficients are queued.</li>
      <li>Ban impact is correlational: teams ban strong champions, so a champion being banned says as much about the
        champion as about the opponent.</li>
    </ul>

    <h3>5. JetBrains tooling</h3>
    <ul>
      <li>The project is a PyCharm project: committed <code>.idea/</code> holds the run configurations for the two
        pipeline scripts and the pytest suite, the interpreter settings and the inspection profile used while
        building the parser.</li>
      <li>Both scripts and the tests run from those configurations, so the artifact is rebuilt inside the IDE in
        one click — the JSON schema of <code>artifacts/aggregates.json</code> was designed against real records.</li>
      <li>See <code>AI_SHOWCASE.md</code> for how AI assistance was used while building this.</li>
    </ul>
    <p class="mini">Generated ${m ? meta.generated_at : ''} from ${meta.source}.</p>
  `;
}

boot().catch((err) => {
  document.getElementById('dataMeta').textContent = 'could not load aggregates: ' + err.message;
  console.error(err);
});
