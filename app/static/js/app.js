// Page behaviour for Tracked Accounts and Lookups. User data is only ever
// inserted with textContent, never innerHTML.

const API = "/api/tracked-accounts";

async function api(path = "", options = {}) {
  const response = await fetch(API + path, {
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

function initLookups() {
  const gatherButton = document.getElementById("gather-puuids");
  if (!gatherButton) return;

  const list = document.getElementById("puuid-list");
  const summary = document.getElementById("puuid-summary");
  const message = document.getElementById("gather-message");

  function render(state, results = []) {
    setBusy(list, false);
    list.replaceChildren();
    const followed = state.accounts.filter((account) => account.following);
    const gathered = followed.filter((account) => account.puuid).length;
    summary.textContent = `${gathered} of ${followed.length} followed accounts have a PUUID`;
    gatherButton.disabled = followed.length === 0 || gathered === followed.length;
    applyPuuidGate(state.puuids_ready);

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
