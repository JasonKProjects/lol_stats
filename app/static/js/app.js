// Page behaviour for Tracked Accounts and Lookups. User data is only ever
// inserted with textContent, never innerHTML.

const API = "/api/tracked-accounts";

// The read-only Netlify snapshot (export_site.py) has no server: data comes
// from JSON files beside the pages, and players are keyed by opaque ids.
const STATIC = document.body.dataset.static === "true";

function api(path = "", options = {}) {
  return request(API + path, options);
}

async function request(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let data = {};
  try {
    data = await response.json();
  } catch {
    // Non-JSON error page; fall through to the generic message.
  }
  if (!response.ok) {
    throw new Error(data.error || `Request failed (${response.status}).`);
  }
  return data;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function showMessage(node, text, kind) {
  node.textContent = text;
  node.className = `form-message${kind ? ` ${kind}` : ""}`;
}

function riotIdNode(account) {
  const name = el("span", "account-name", account.game_name);
  name.append(el("span", "tag", `#${account.tag_line}`));
  return name;
}

function puuidBadge(account) {
  return account.puuid
    ? el("span", "badge badge-ok", "PUUID ✓")
    : el("span", "badge", "No PUUID");
}

function setBusy(list, busy) {
  list.setAttribute("aria-busy", String(busy));
}

/* ---------- Tracked Accounts page ---------- */

function initTrackedAccounts() {
  const form = document.getElementById("add-account-form");
  if (!form) return;

  const nameInput = document.getElementById("riot-name");
  const tagInput = document.getElementById("riot-tag");
  const message = document.getElementById("add-account-message");
  const list = document.getElementById("account-list");
  const followCount = document.getElementById("follow-count");

  // Typing or pasting a full "name#tag" into the name box splits it.
  nameInput.addEventListener("input", () => {
    const value = nameInput.value;
    const hash = value.lastIndexOf("#");
    if (hash !== -1) {
      nameInput.value = value.slice(0, hash);
      tagInput.value = value.slice(hash + 1).trim();
      tagInput.focus();
    }
  });

  function render(state) {
    setBusy(list, false);
    list.replaceChildren();
    const followed = state.accounts.filter((account) => account.following).length;
    followCount.textContent = `${followed} of ${state.accounts.length} followed`;

    if (state.accounts.length === 0) {
      list.append(el("li", "muted", "No accounts yet. Add one above."));
      return;
    }

    for (const account of state.accounts) {
      const row = el("li", account.following ? "" : "unfollowed");
      const meta = el("div", "account-meta");

      const toggle = el("label", "switch");
      const checkbox = el("input");
      checkbox.type = "checkbox";
      checkbox.checked = account.following;
      checkbox.setAttribute("aria-label", `Follow ${account.riot_id}`);
      const label = el("span", "switch-label", account.following ? "Following" : "Not following");
      toggle.append(checkbox, el("span", "switch-track"), label);

      checkbox.addEventListener("change", async () => {
        checkbox.disabled = true;
        try {
          render(
            await api("/following", {
              method: "POST",
              body: JSON.stringify({ riot_id: account.riot_id, following: checkbox.checked }),
            }),
          );
        } catch (error) {
          checkbox.checked = !checkbox.checked;
          checkbox.disabled = false;
          showMessage(message, error.message, "error");
        }
      });

      meta.append(puuidBadge(account), toggle);
      row.append(riotIdNode(account), meta);
      list.append(row);
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = nameInput.value.trim();
    const tag = tagInput.value.trim().replace(/^#/, "");
    if (!name || !tag) {
      showMessage(message, "Enter both the Riot ID name and the tag.", "error");
      (name ? tagInput : nameInput).focus();
      return;
    }
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      const state = await api("", {
        method: "POST",
        body: JSON.stringify({ riot_id: `${name}#${tag}` }),
      });
      render(state);
      form.reset();
      nameInput.focus();
      showMessage(message, `Added ${state.added.riot_id}.`, "success");
    } catch (error) {
      showMessage(message, error.message, "error");
    } finally {
      button.disabled = false;
    }
  });

  api()
    .then(render)
    .catch((error) => {
      setBusy(list, false);
      list.replaceChildren(el("li", "muted", error.message));
    });
}

/* ---------- Lookups page ---------- */

function applyPuuidGate(ready) {
  // Every lookup request button is marked data-requires-puuids.
  for (const button of document.querySelectorAll("[data-requires-puuids]")) {
    button.disabled = !ready;
    button.title = ready ? "" : "Gather PUUIDs for all followed accounts first.";
  }
  const status = document.getElementById("requests-status");
  if (status) {
    status.textContent = ready ? "Unlocked" : "Locked";
    status.className = `badge ${ready ? "badge-ok" : "badge-locked"}`;
  }
}

/* ----- Match history ----- */

const relativeTime = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });

function timeAgo(epochMs) {
  const seconds = Math.round((epochMs - Date.now()) / 1000);
  const units = [
    ["year", 31536000],
    ["month", 2592000],
    ["week", 604800],
    ["day", 86400],
    ["hour", 3600],
    ["minute", 60],
  ];
  for (const [unit, size] of units) {
    if (Math.abs(seconds) >= size) return relativeTime.format(Math.round(seconds / size), unit);
  }
  return "just now";
}

function formatDuration(totalSeconds) {
  const minutes = Math.floor(totalSeconds / 60);
  return `${minutes}:${String(totalSeconds % 60).padStart(2, "0")}`;
}

function matchesUrl(puuid, suffix = "") {
  if (STATIC) return `/data/matches/${encodeURIComponent(puuid)}.json`;
  return `/api/matches/by-puuid/${encodeURIComponent(puuid)}${suffix}`;
}

function timelineUrl(matchId, puuid) {
  if (STATIC) {
    return `/data/timelines/${encodeURIComponent(matchId)}_${encodeURIComponent(puuid)}.json`;
  }
  return `/api/matches/${encodeURIComponent(matchId)}/timeline?puuid=${encodeURIComponent(puuid)}`;
}

function cell(text, className) {
  return el("td", className, text);
}

function headerRow(labels) {
  const head = el("thead");
  const row = el("tr");
  for (const label of labels) row.append(el("th", "", label));
  head.append(row);
  return head;
}

function accountSummary(history) {
  if (!history.synced_at) return "Not synced yet";
  const played = history.wins + history.losses;
  const parts = [];
  if (played) {
    const rate = Math.round((history.wins / played) * 100);
    parts.push(`${history.wins}W ${history.losses}L (${rate}%) over the last ${history.matches.length}`);
  } else {
    parts.push("No games saved");
  }
  parts.push(`synced ${timeAgo(history.synced_at * 1000)}`);
  return parts.join(" · ");
}

function signed(value) {
  if (value > 0) return `+${value.toLocaleString()}`;
  if (value < 0) return `−${Math.abs(value).toLocaleString()}`;
  return "0";
}

// A diff against the lane opponent, coloured by who is ahead, with the
// player's own value beside it.
function diffCell(diff, own) {
  const td = el("td");
  if (diff === null || diff === undefined) {
    td.append(own.toLocaleString());
    return td;
  }
  const kind = diff > 0 ? "diff-up" : diff < 0 ? "diff-down" : "diff-even";
  td.append(el("span", `diff ${kind}`, signed(diff)));
  td.append(el("span", "muted small", ` ${own.toLocaleString()}`));
  return td;
}

function timelineTable(data) {
  const wrapper = el("div");
  wrapper.append(
    el(
      "p",
      "muted small timeline-caption",
      data.opponent
        ? `Diff vs lane opponent ${data.opponent} (green: ahead); team gold diff is ` +
          "your team minus the enemy. Own value beside it."
        : "No lane opponent found, so only the player's own values are shown.",
    ),
  );
  const table = el("table", "data-table timeline-table");
  const labels = data.opponent
    ? ["Min", "Gold diff", "CS diff", "Level diff", "XP diff"]
    : ["Min", "Gold", "CS", "Level", "XP"];
  const teamGold = new Map(
    (data.gold_graph?.points || []).map((point) => [Math.round(point.t / 60), point]),
  );
  if (teamGold.size) labels.push("Team gold diff");
  table.append(headerRow(labels));
  const body = el("tbody");
  for (const frame of data.frames) {
    const row = el("tr");
    row.append(
      cell(String(frame.minute)),
      diffCell(frame.gold_diff, frame.gold),
      diffCell(frame.cs_diff, frame.cs),
      diffCell(frame.level_diff, frame.level),
      diffCell(frame.xp_diff, frame.xp),
    );
    if (teamGold.size) {
      const point = teamGold.get(frame.minute);
      row.append(point ? diffCell(point.diff, point.ally) : cell(""));
    }
    body.append(row);
  }
  table.append(body);
  wrapper.append(table);
  return wrapper;
}

/* ----- Team gold graph ----- */

const SVG_NS = "http://www.w3.org/2000/svg";
// Letter glyphs for objectives on the event strip; kills are plain ticks.
const OBJECTIVES = {
  dragon: ["D", "Dragon"],
  elder: ["E", "Elder Dragon"],
  baron: ["B", "Baron"],
  herald: ["H", "Rift Herald"],
  grubs: ["G", "Voidgrubs"],
  atakhan: ["A", "Atakhan"],
  tower: ["T", "Tower"],
  inhibitor: ["I", "Inhibitor"],
};
const SIDE_NAMES = { ally: "your team", enemy: "enemy" };

function svg(tag, attributes = {}, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

function clock(seconds) {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

// Axis label: +5k, −2.5k, 0.
function goldTick(value) {
  if (value === 0) return "0";
  const k = Math.abs(value) / 1000;
  return `${value > 0 ? "+" : "−"}${Number.isInteger(k) ? k : k.toFixed(1)}k`;
}

// A symmetric y range around zero, so the zero line sits in the middle and
// the lean reads by position as well as colour.
function goldScale(points) {
  const biggest = Math.max(1000, ...points.map((point) => Math.abs(point.diff)));
  const steps = [500, 1000, 2000, 2500, 5000, 10000, 20000];
  const step = steps.find((size) => biggest / size <= 3) || 25000;
  return { max: Math.ceil(biggest / step) * step, step };
}

let goldGraphCount = 0;

function goldGraph(graph) {
  const points = graph.points;
  const wrapper = el("figure", "gold-graph");
  if (points.length < 2) return wrapper;
  goldGraphCount += 1;
  const id = `gold-${goldGraphCount}`;

  const head = el("figcaption", "gold-graph-head");
  head.append(el("span", "gold-graph-title", "Team gold difference"));
  const legend = el("span", "gold-legend");
  for (const side of ["ally", "enemy"]) {
    const item = el("span", "gold-legend-item");
    item.append(
      el("span", `gold-swatch gold-${side}`),
      side === "ally" ? "Your team ahead" : "Enemy ahead",
    );
    legend.append(item);
  }
  head.append(legend);
  wrapper.append(head);

  const W = 640;
  const L = 52;
  const R = 14;
  const top = 10;
  const bottom = top + 150;
  const rows = { ally: bottom + 40, enemy: bottom + 60 };
  const H = rows.enemy + 14;
  const end = points[points.length - 1].t || 1;
  const { max, step } = goldScale(points);
  const x = (t) => L + (t / end) * (W - L - R);
  const y = (diff) => top + ((max - diff) / (2 * max)) * (bottom - top);
  const zero = y(0);

  const chart = svg("svg", {
    viewBox: `0 0 ${W} ${H}`,
    class: "gold-graph-svg",
    role: "img",
    tabindex: "0",
    "aria-label":
      "Team gold difference by minute. Use the arrow keys to step through minutes; " +
      "the table below lists every minute.",
  });

  // Recessive grid and y labels.
  for (let value = -max; value <= max; value += step) {
    chart.append(
      svg("line", {
        x1: L,
        x2: W - R,
        y1: y(value),
        y2: y(value),
        class: value === 0 ? "gold-zero" : "gold-grid",
      }),
      svg(
        "text",
        { x: L - 8, y: y(value) + 4, class: "gold-axis", "text-anchor": "end" },
        goldTick(value),
      ),
    );
  }
  const minuteStep = end > 40 * 60 ? 10 : 5;
  for (let minute = 0; minute * 60 <= end - 90; minute += minuteStep) {
    chart.append(
      svg(
        "text",
        { x: x(minute * 60), y: bottom + 16, class: "gold-axis", "text-anchor": "middle" },
        String(minute),
      ),
    );
  }
  chart.append(
    svg(
      "text",
      { x: W - R, y: bottom + 16, class: "gold-axis", "text-anchor": "end" },
      `${clock(end)} min`,
    ),
  );

  // The same area and line, clipped above zero (ally colour) and below zero
  // (enemy colour).
  const defs = svg("defs");
  const up = svg("clipPath", { id: `${id}-up` });
  up.append(svg("rect", { x: 0, y: 0, width: W, height: zero }));
  const down = svg("clipPath", { id: `${id}-down` });
  down.append(svg("rect", { x: 0, y: zero, width: W, height: H - zero }));
  defs.append(up, down);
  chart.append(defs);
  const line = points
    .map((point, i) => `${i ? "L" : "M"}${x(point.t).toFixed(1)},${y(point.diff).toFixed(1)}`)
    .join("");
  const area = `${line}L${x(end).toFixed(1)},${zero}L${x(0)},${zero}Z`;
  for (const [side, clip] of [
    ["ally", "up"],
    ["enemy", "down"],
  ]) {
    const group = svg("g", { "clip-path": `url(#${id}-${clip})` });
    group.append(
      svg("path", { d: area, class: `gold-area gold-${side}` }),
      svg("path", { d: line, class: `gold-line gold-${side}` }),
    );
    chart.append(group);
  }

  // Event strip: one row per team, kills as ticks, objectives as letters.
  for (const side of ["ally", "enemy"]) {
    chart.append(
      svg(
        "text",
        { x: L - 8, y: rows[side] + 4, class: "gold-axis", "text-anchor": "end" },
        side === "ally" ? "You" : "Enemy",
      ),
    );
  }
  for (const event of graph.events.filter((item) => item.kind === "kill")) {
    const cx = x(event.t);
    const row = rows[event.side];
    chart.append(
      svg("line", { x1: cx, x2: cx, y1: row - 5, y2: row + 5, class: `gold-kill gold-${event.side}` }),
    );
  }
  for (const event of graph.events.filter((item) => OBJECTIVES[item.kind])) {
    const cx = x(event.t);
    const row = rows[event.side];
    const glyph = svg("g", { class: `gold-objective gold-${event.side}` });
    glyph.append(
      svg("circle", { cx, cy: row, r: 7 }),
      svg("text", { x: cx, y: row + 3.5, "text-anchor": "middle" }, OBJECTIVES[event.kind][0]),
    );
    chart.append(glyph);
  }

  // Crosshair and tooltip, snapped to the nearest minute.
  const crosshair = svg("line", {
    y1: top,
    y2: rows.enemy + 8,
    class: "gold-crosshair",
    visibility: "hidden",
  });
  const dot = svg("circle", { r: 4.5, class: "gold-dot", visibility: "hidden" });
  const hit = svg("rect", { x: L, y: 0, width: W - L - R, height: H, class: "gold-hit" });
  chart.append(crosshair, dot, hit);

  const frame = el("div", "gold-graph-frame");
  const tip = el("div", "gold-tip");
  tip.hidden = true;
  frame.append(chart, tip);
  wrapper.append(frame);

  const glyphKey = Object.values(OBJECTIVES)
    .map(([letter, name]) => `${letter} ${name}`)
    .join(" · ");
  wrapper.append(
    el(
      "p",
      "muted small gold-key",
      `Ticks are kills. ${glyphKey}. Hover, or focus and use the arrow keys, for each minute.`,
    ),
  );

  let current = -1;
  function show(index) {
    current = Math.max(0, Math.min(points.length - 1, index));
    const point = points[current];
    const px = x(point.t);
    for (const node of [crosshair, dot]) node.setAttribute("visibility", "visible");
    crosshair.setAttribute("x1", px);
    crosshair.setAttribute("x2", px);
    dot.setAttribute("cx", px);
    dot.setAttribute("cy", y(point.diff));
    dot.setAttribute("class", `gold-dot gold-${point.diff >= 0 ? "ally" : "enemy"}`);

    const last = current === points.length - 1;
    tip.replaceChildren(
      el("div", "gold-tip-time", last ? `End of game · ${clock(point.t)}` : `Minute ${Math.round(point.t / 60)}`),
    );
    const value = el("div", "gold-tip-value", point.diff === 0 ? "Even" : `${signed(point.diff)} gold`);
    if (point.diff) {
      value.append(el("span", "muted", point.diff > 0 ? " your team ahead" : " enemy ahead"));
    }
    tip.append(
      value,
      el("div", "muted", `You ${point.ally.toLocaleString()} · Enemy ${point.enemy.toLocaleString()}`),
    );

    // What happened in the minute leading up to this point.
    const since = current ? points[current - 1].t : -1;
    const happened = graph.events.filter((event) => event.t > since && event.t <= point.t);
    if (happened.length) {
      const list = el("ul", "gold-tip-events");
      for (const event of happened.slice(0, 6)) {
        const row = el("li");
        row.append(el("span", `gold-tip-key gold-${event.side}`), `${clock(event.t)} ${event.label}`);
        if (event.kind !== "kill") row.append(el("span", "muted", ` (${SIDE_NAMES[event.side]})`));
        list.append(row);
      }
      if (happened.length > 6) list.append(el("li", "muted", `and ${happened.length - 6} more`));
      tip.append(list);
    }
    tip.hidden = false;
    // Keep the tooltip inside the chart: past the middle it opens to the left.
    const share = px / W;
    tip.style.left = share < 0.55 ? `calc(${(share * 100).toFixed(2)}% + 12px)` : "";
    tip.style.right = share < 0.55 ? "" : `calc(${((1 - share) * 100).toFixed(2)}% + 12px)`;
  }
  function hide() {
    for (const node of [crosshair, dot]) node.setAttribute("visibility", "hidden");
    tip.hidden = true;
  }
  function nearest(event) {
    const box = chart.getBoundingClientRect();
    const t = ((((event.clientX - box.left) / box.width) * W - L) / (W - L - R)) * end;
    let best = 0;
    for (const [i, point] of points.entries()) {
      if (Math.abs(point.t - t) < Math.abs(points[best].t - t)) best = i;
    }
    return best;
  }
  hit.addEventListener("pointermove", (event) => show(nearest(event)));
  hit.addEventListener("pointerleave", hide);
  chart.addEventListener("focus", () => show(current < 0 ? points.length - 1 : current));
  chart.addEventListener("blur", hide);
  chart.addEventListener("keydown", (event) => {
    const moves = { ArrowRight: current + 1, ArrowLeft: current - 1, Home: 0, End: points.length - 1 };
    if (!(event.key in moves)) return;
    event.preventDefault();
    show(moves[event.key]);
  });
  return wrapper;
}

/* ----- Team comps ----- */

const COMP_LABELS = ["Top", "Jungle", "Mid", "Bot", "Support"];

// Both teams' champions by role, the player's own pick highlighted. Riot
// IDs come from the API, so they only ever go in via textContent.
function compTable(comps, match) {
  const table = el("table", "data-table comp-table");
  table.append(el("caption", "comp-caption", "Team comps"), headerRow(["", ...COMP_LABELS]));
  const body = el("tbody");
  const won = match.remake ? null : match.win;
  for (const side of ["ally", "enemy"]) {
    const row = el("tr");
    const label = el("th", "comp-side");
    label.scope = "row";
    label.append(el("span", `gold-swatch gold-${side}`), side === "ally" ? "Your team" : "Enemy team");
    if (won !== null) {
      const sideWon = side === "ally" ? won : !won;
      label.append(el("span", "muted small", sideWon ? " Win" : " Loss"));
    }
    row.append(label);
    for (const slot of comps[side]) {
      const td = el("td", slot?.me ? "comp-me" : "");
      if (slot) {
        td.append(el("span", "comp-champion", slot.champion));
        if (slot.riot_id) {
          const name = el("span", "comp-player muted small", slot.me ? "You" : slot.riot_id.split("#")[0]);
          name.title = slot.riot_id;
          td.append(name);
        }
      }
      row.append(td);
    }
    body.append(row);
  }
  table.append(body);
  const scroll = el("div", "comp-scroll");
  scroll.append(table);
  return scroll;
}

const TAG_CLASSES = { MVP: "tag-mvp", "Hard carry": "tag-carry", Leppy: "tag-leppy" };
const LEPPY_REASONS = {
  game: "The team won without them.",
  early: "Lost their lane badly by 15 minutes; the team won anyway.",
};

// "At 15 minutes their duo was 2,900 gold and 1,300 XP behind the enemy
// duo, with 4 of the duo's 5 deaths. The team won anyway."
function leppyTitle(info) {
  const early = info.early;
  if (info.leppy_reason !== "early" || !early) return LEPPY_REASONS[info.leppy_reason] || "";
  const behind =
    `${early.gold_behind.toLocaleString()} gold and ${early.xp_behind.toLocaleString()} XP behind`;
  const deaths = early.duo
    ? `${early.deaths} of the duo's ${early.duo_deaths} deaths`
    : `${early.deaths} death${early.deaths === 1 ? "" : "s"}`;
  const who = early.duo
    ? `their duo was ${behind} the enemy duo`
    : `they were ${behind} their lane opponent`;
  return `At 15 minutes ${who}, with ${deaths}. The team won anyway.`;
}

// The player's MVP / Hard carry / Leppy badges. On a win where someone else
// was MVP, names them instead.
function tagNodes(match) {
  const info = match.game_tags;
  if (!info) return [el("span", "muted small", "Sync to tag")];
  if (info.impact === null) {
    const short = el("span", "muted small", "—");
    short.title = "No tags for games under 15 minutes.";
    return [short];
  }
  const nodes = info.tags.map((tag) => {
    const badge = el("span", `badge ${TAG_CLASSES[tag] || ""}`, tag);
    if (tag === "Leppy") badge.title = leppyTitle(info);
    return badge;
  });
  if (!info.tags.includes("MVP") && info.mvp) {
    const name = info.mvp.riot_id.split("#")[0];
    const mvp = el("span", "muted small", `MVP: ${name} · ${info.mvp.champion}`);
    mvp.title = info.mvp.riot_id;
    nodes.push(mvp);
  }
  return nodes;
}

function matchRow(match, puuid) {
  const result = match.remake ? "Remake" : match.win ? "Win" : "Loss";
  const row = el("tr", `result-${result.toLowerCase()}`);

  const champion = el("td");
  champion.append(el("span", "champion", match.champion));
  if (match.position) champion.append(el("span", "muted small", ` ${match.position}`));

  const kda = el("td");
  kda.append(`${match.kills} / ${match.deaths} / ${match.assists}`);
  const ratio = match.deaths
    ? ((match.kills + match.assists) / match.deaths).toFixed(1)
    : "Perfect";
  kda.append(el("span", "muted small", ` ${ratio}`));

  const minutes = Math.max(match.duration_seconds / 60, 1);
  const cs = el("td");
  cs.append(String(match.cs));
  cs.append(el("span", "muted small", ` ${(match.cs / minutes).toFixed(1)}/m`));

  const tagsCell = el("td");
  const tagList = el("span", "tag-list");
  tagList.append(...tagNodes(match));
  tagsCell.append(tagList);

  const timelineCell = el("td");
  const timelineButton = el("button", "button small", "Details");
  timelineButton.type = "button";
  timelineButton.setAttribute("aria-expanded", "false");
  timelineCell.append(timelineButton);

  row.append(
    cell(result, "result"),
    champion,
    tagsCell,
    kda,
    cs,
    cell(match.damage_to_champions.toLocaleString()),
    cell(formatDuration(match.duration_seconds)),
    cell(match.created_at ? timeAgo(match.created_at) : ""),
    timelineCell,
  );

  let detail = null;
  timelineButton.addEventListener("click", async () => {
    if (detail) {
      detail.remove();
      detail = null;
      timelineButton.setAttribute("aria-expanded", "false");
      return;
    }
    detail = el("tr", "timeline-row");
    const holder = el("td");
    holder.colSpan = row.children.length;
    // Team comps are in the saved game, so they show at once; the timeline
    // loads below them.
    if (match.team_comps) holder.append(compTable(match.team_comps, match));
    const timeline = el("div", "", "Loading timeline…");
    holder.append(timeline);
    detail.append(holder);
    row.after(detail);
    timelineButton.setAttribute("aria-expanded", "true");
    try {
      const data = await request(timelineUrl(match.match_id, puuid));
      const scroll = el("div", "timeline-scroll");
      scroll.append(timelineTable(data));
      timeline.replaceChildren(scroll);
      if (data.gold_graph) timeline.prepend(goldGraph(data.gold_graph));
    } catch (error) {
      const text = STATIC ? "Timeline not included in this snapshot." : error.message;
      timeline.replaceChildren(el("span", STATIC ? "muted" : "form-message error", text));
    }
  });

  return row;
}

function renderAccountMatches(block, account, history, note) {
  const head = el("div", "match-account-head");
  head.append(riotIdNode(account), el("span", "muted small", accountSummary(history)));
  block.replaceChildren(head);
  if (note) block.append(note);

  if (history.matches.length === 0) {
    const empty =
      history.synced_at || STATIC ? "No games found." : "Press Sync matches to fetch games.";
    block.append(el("p", "muted", empty));
    return;
  }

  const table = el("table", "data-table match-table");
  table.append(
    headerRow(["Result", "Champion", "Tags", "K / D / A", "CS", "Damage", "Length", "Played", ""]),
  );
  const body = el("tbody");
  for (const match of history.matches) body.append(matchRow(match, account.puuid));
  table.append(body);

  const scroll = el("div", "table-scroll");
  scroll.append(table);
  block.append(scroll);
}

/* ----- Tabs ----- */

// Wires up a [role=tablist]: each tab's aria-controls names its panel.
// Click or arrow keys switch tabs. Returns select(tab) for switching in code.
function setupTabs(tablist, { initial, onSelect } = {}) {
  const tabs = [...tablist.querySelectorAll('[role="tab"]')];

  function select(tab, focus = false) {
    for (const each of tabs) {
      const selected = each === tab;
      each.setAttribute("aria-selected", String(selected));
      each.tabIndex = selected ? 0 : -1;
      document.getElementById(each.getAttribute("aria-controls")).hidden = !selected;
    }
    if (focus) tab.focus();
    if (onSelect) onSelect(tab);
  }

  tablist.addEventListener("click", (event) => {
    const tab = event.target.closest('[role="tab"]');
    if (tabs.includes(tab)) select(tab);
  });
  tablist.addEventListener("keydown", (event) => {
    const index = tabs.indexOf(document.activeElement);
    if (index < 0) return;
    const next = { ArrowRight: index + 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1 }[
      event.key
    ];
    if (next === undefined) return;
    event.preventDefault();
    select(tabs[(next + tabs.length) % tabs.length], true);
  });

  select(initial && tabs.includes(initial) ? initial : tabs[0]);
  return select;
}

/* ----- Match sync status and match history ----- */

const PLAYER_TAB_KEY = "lookups-player";

function syncStatusText(history) {
  if (!history.synced_at) return "Not synced yet";
  const games = history.saved_count;
  return `Synced ${timeAgo(history.synced_at * 1000)} · ${games} game${games === 1 ? "" : "s"} saved`;
}

function initMatchHistory() {
  const container = document.getElementById("match-history");
  const statusList = document.getElementById("sync-status");
  const syncButton = document.getElementById("sync-matches");
  const message = document.getElementById("sync-message");
  if (!container) return () => {};

  let accounts = [];
  // Per PUUID: { block, statusText, statusBadge } for updating after a sync.
  const views = new Map();

  function setStatus(account, history, badgeText, badgeKind) {
    const view = views.get(account.puuid);
    if (!view.statusText) return;
    if (history) view.statusText.textContent = syncStatusText(history);
    view.statusBadge.textContent = badgeText || "";
    view.statusBadge.className = `badge ${badgeKind || ""}`;
    view.statusBadge.hidden = !badgeText;
  }

  function show(state) {
    setBusy(container, false);
    if (statusList) setBusy(statusList, false);
    accounts = state.puuids_ready
      ? state.accounts.filter((account) => account.following && account.puuid)
      : [];
    container.replaceChildren();
    if (statusList) statusList.replaceChildren();
    views.clear();
    if (accounts.length === 0) {
      const text = STATIC ? "No players in this snapshot." : "Gather PUUIDs for every followed account first.";
      container.append(el("p", "muted", text));
      if (statusList) statusList.append(el("li", "muted", text));
      return;
    }

    // One sub-tab per player; the last one viewed is remembered.
    const tablist = el("div", "tabs sub-tabs");
    tablist.setAttribute("role", "tablist");
    tablist.setAttribute("aria-label", "Players");
    container.append(tablist);
    const remembered = localStorage.getItem(PLAYER_TAB_KEY);
    let initial = null;

    for (const [index, account] of accounts.entries()) {
      const tab = el("button", "tab");
      tab.type = "button";
      tab.id = `player-tab-${index}`;
      tab.dataset.puuid = account.puuid;
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-controls", `player-panel-${index}`);
      tab.append(riotIdNode(account));
      tablist.append(tab);
      if (account.puuid === remembered) initial = tab;

      const block = el("article", "match-account tab-panel", "Loading…");
      block.id = `player-panel-${index}`;
      block.tabIndex = 0;
      block.hidden = true;
      block.setAttribute("role", "tabpanel");
      block.setAttribute("aria-labelledby", tab.id);
      container.append(block);

      let statusText = null;
      let statusBadge = null;
      if (statusList) {
        const row = el("li");
        statusText = el("span", "muted small", "Loading…");
        statusBadge = el("span", "badge");
        statusBadge.hidden = true;
        const details = el("span", "sync-status-details");
        details.append(statusText, statusBadge);
        row.append(riotIdNode(account), details);
        statusList.append(row);
      }

      views.set(account.puuid, { block, statusText, statusBadge });
      request(matchesUrl(account.puuid))
        .then((history) => {
          renderAccountMatches(block, account, history);
          setStatus(account, history);
        })
        .catch((error) => {
          block.replaceChildren(el("p", "form-message error", error.message));
          setStatus(account, null, error.message, "badge-error");
        });
    }

    setupTabs(tablist, {
      initial,
      onSelect: (tab) => localStorage.setItem(PLAYER_TAB_KEY, tab.dataset.puuid),
    });
  }

  syncButton?.addEventListener("click", async () => {
    syncButton.disabled = true;
    let added = 0;
    let gaps = 0;
    const failures = [];
    for (const account of accounts) setStatus(account, null, "Waiting");
    for (const [index, account] of accounts.entries()) {
      showMessage(
        message,
        `Syncing ${account.riot_id} (${index + 1} of ${accounts.length})… ` +
          "Pauses are Riot's rate limit, not a hang.",
      );
      setStatus(account, null, "Syncing…", "badge-locked");
      const { block } = views.get(account.puuid);
      try {
        const history = await request(matchesUrl(account.puuid, "/sync"), { method: "POST" });
        added += history.sync.new;
        if (history.sync.may_have_gap) gaps += 1;
        let note = null;
        if (history.sync.error) {
          failures.push(account.riot_id);
          note = el("p", "form-message error", `Stopped early: ${history.sync.error}`);
          setStatus(account, history, `Stopped early: ${history.sync.error}`, "badge-error");
        } else {
          const gap = history.sync.may_have_gap ? " · some older games skipped" : "";
          setStatus(account, history, `+${history.sync.new} new${gap}`, "badge-ok");
        }
        renderAccountMatches(block, account, history, note);
      } catch (error) {
        failures.push(account.riot_id);
        block.prepend(el("p", "form-message error", error.message));
        setStatus(account, null, error.message, "badge-error");
      }
    }
    let text =
      `Synced ${accounts.length - failures.length} of ${accounts.length} accounts: ` +
      `${added} new game${added === 1 ? "" : "s"}.`;
    if (gaps) {
      text +=
        ` ${gaps} account${gaps === 1 ? "" : "s"} played more games than one sync fetches, ` +
        "so some older games were skipped.";
    }
    showMessage(message, text, failures.length ? "error" : "success");
    syncButton.disabled = false;
  });

  return show;
}

function initLookups() {
  const gatherButton = document.getElementById("gather-puuids");
  if (!gatherButton) return;

  const list = document.getElementById("puuid-list");
  const summary = document.getElementById("puuid-summary");
  const message = document.getElementById("gather-message");
  const showMatches = initMatchHistory();

  // Main tabs. The URL hash keeps the open tab across reloads; with no hash,
  // Match History opens once PUUIDs are ready.
  const tabList = document.querySelector('.tabs[aria-label="Lookups"]');
  const tabForHash = () =>
    tabList.querySelector(`[data-hash="${CSS.escape(location.hash.slice(1))}"]`);
  const hashTab = tabForHash();
  const selectTab = setupTabs(tabList, {
    initial: hashTab,
    onSelect: (tab) => window.history.replaceState(null, "", `#${tab.dataset.hash}`),
  });
  window.addEventListener("hashchange", () => {
    const tab = tabForHash();
    if (tab) selectTab(tab);
  });
  let firstRender = true;

  function render(state, results = []) {
    if (firstRender && !hashTab && state.puuids_ready) {
      selectTab(document.getElementById("tab-history"));
    }
    firstRender = false;
    setBusy(list, false);
    list.replaceChildren();
    const followed = state.accounts.filter((account) => account.following);
    const gathered = followed.filter((account) => account.puuid).length;
    summary.textContent = `${gathered} of ${followed.length} followed accounts have a PUUID`;
    gatherButton.disabled = followed.length === 0 || gathered === followed.length;
    applyPuuidGate(state.puuids_ready);
    showMatches(state);

    if (followed.length === 0) {
      list.append(el("li", "muted", "No followed accounts. Follow some on the Tracked Accounts page."));
      return;
    }

    const errors = new Map(
      results.filter((result) => result.error).map((result) => [result.riot_id, result.error]),
    );
    for (const account of followed) {
      const row = el("li");
      const error = errors.get(account.riot_id);
      const badge = error ? el("span", "badge badge-error", error) : puuidBadge(account);
      row.append(riotIdNode(account), badge);
      list.append(row);
    }
  }

  gatherButton.addEventListener("click", async () => {
    gatherButton.disabled = true;
    showMessage(message, "Asking Riot for PUUIDs…");
    try {
      const state = await api("/puuids", { method: "POST" });
      const failed = state.results.filter((result) => result.error).length;
      const fetched = state.results.length - failed;
      render(state, state.results);
      if (failed) {
        showMessage(message, `Got ${fetched}, ${failed} failed. See below.`, "error");
      } else {
        showMessage(message, `Gathered ${fetched} PUUID${fetched === 1 ? "" : "s"}.`, "success");
      }
    } catch (error) {
      gatherButton.disabled = false;
      showMessage(message, error.message, "error");
    }
  });

  applyPuuidGate(false);
  api()
    .then((state) => render(state))
    .catch((error) => {
      setBusy(list, false);
      list.replaceChildren(el("li", "muted", error.message));
    });
}

// Snapshot Lookups page: Match History only, from data/accounts.json.
function initSnapshotLookups() {
  if (!STATIC) return;
  const container = document.getElementById("match-history");
  if (!container) return;
  const showMatches = initMatchHistory();
  request("/data/accounts.json")
    .then((accounts) => showMatches({ accounts, puuids_ready: true }))
    .catch(() => {
      setBusy(container, false);
      container.replaceChildren(el("p", "muted", "Could not load the player list."));
    });
}

if (STATIC) {
  initSnapshotLookups();
} else {
  initTrackedAccounts();
  initLookups();
}
