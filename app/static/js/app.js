// Page behaviour for Tracked Accounts and Lookups. User data is only ever
// inserted with textContent, never innerHTML.

const API = "/api/tracked-accounts";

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
  return `/api/matches/by-puuid/${encodeURIComponent(puuid)}${suffix}`;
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
    parts.push(`${history.wins}W ${history.losses}L (${rate}%) over ${history.saved_count} saved`);
  } else {
    parts.push("No games saved");
  }
  parts.push(`synced ${timeAgo(history.synced_at * 1000)}`);
  return parts.join(" · ");
}

function timelineTable(frames) {
  const table = el("table", "data-table timeline-table");
  table.append(headerRow(["Min", "Gold", "CS", "Level", "XP"]));
  const body = el("tbody");
  for (const frame of frames) {
    const row = el("tr");
    row.append(
      cell(String(frame.minute)),
      cell(frame.gold.toLocaleString()),
      cell(String(frame.cs)),
      cell(String(frame.level)),
      cell(frame.xp.toLocaleString()),
    );
    body.append(row);
  }
  table.append(body);
  return table;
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

  const timelineCell = el("td");
  const timelineButton = el("button", "button small", "Timeline");
  timelineButton.type = "button";
  timelineButton.setAttribute("aria-expanded", "false");
  timelineCell.append(timelineButton);

  row.append(
    cell(result, "result"),
    champion,
    cell(match.queue),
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
    const holder = el("td", "", "Loading timeline…");
    holder.colSpan = row.children.length;
    detail.append(holder);
    row.after(detail);
    timelineButton.setAttribute("aria-expanded", "true");
    try {
      const data = await request(
        `/api/matches/${encodeURIComponent(match.match_id)}/timeline` +
          `?puuid=${encodeURIComponent(puuid)}`,
      );
      const scroll = el("div", "timeline-scroll");
      scroll.append(timelineTable(data.frames));
      holder.replaceChildren(scroll);
    } catch (error) {
      holder.replaceChildren(el("span", "form-message error", error.message));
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
    const empty = history.synced_at ? "No games found." : "Press Sync matches to fetch games.";
    block.append(el("p", "muted", empty));
    return;
  }

  const table = el("table", "data-table match-table");
  table.append(
    headerRow(["Result", "Champion", "Queue", "K / D / A", "CS", "Damage", "Length", "Played", ""]),
  );
  const body = el("tbody");
  for (const match of history.matches) body.append(matchRow(match, account.puuid));
  table.append(body);

  const scroll = el("div", "table-scroll");
  scroll.append(table);
  block.append(scroll);
}

function initMatchHistory() {
  const container = document.getElementById("match-history");
  const syncButton = document.getElementById("sync-matches");
  const message = document.getElementById("sync-message");
  if (!container || !syncButton) return () => {};

  let accounts = [];
  const blocks = new Map();

  function show(state) {
    setBusy(container, false);
    accounts = state.puuids_ready
      ? state.accounts.filter((account) => account.following && account.puuid)
      : [];
    container.replaceChildren();
    blocks.clear();
    if (accounts.length === 0) {
      container.append(el("p", "muted", "Gather PUUIDs for every followed account first."));
      return;
    }
    for (const account of accounts) {
      const block = el("article", "match-account", "Loading…");
      blocks.set(account.puuid, block);
      container.append(block);
      request(matchesUrl(account.puuid))
        .then((history) => renderAccountMatches(block, account, history))
        .catch((error) => block.replaceChildren(el("p", "form-message error", error.message)));
    }
  }

  syncButton.addEventListener("click", async () => {
    syncButton.disabled = true;
    let added = 0;
    let gaps = 0;
    const failures = [];
    for (const [index, account] of accounts.entries()) {
      showMessage(
        message,
        `Syncing ${account.riot_id} (${index + 1} of ${accounts.length})… ` +
          "Pauses are Riot's rate limit, not a hang.",
      );
      const block = blocks.get(account.puuid);
      try {
        const history = await request(matchesUrl(account.puuid, "/sync"), { method: "POST" });
        added += history.sync.new;
        if (history.sync.may_have_gap) gaps += 1;
        let note = null;
        if (history.sync.error) {
          failures.push(account.riot_id);
          note = el("p", "form-message error", `Stopped early: ${history.sync.error}`);
        }
        renderAccountMatches(block, account, history, note);
      } catch (error) {
        failures.push(account.riot_id);
        block.prepend(el("p", "form-message error", error.message));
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

  function render(state, results = []) {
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

initTrackedAccounts();
initLookups();
