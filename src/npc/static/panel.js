const el = id => document.getElementById(id);
const buttons = [...document.querySelectorAll("[data-button]")];
const WORDS = { idle: "Ready", recording: "Listening", processing: "Thinking", speaking: "Speaking" };
let shownSecret = null;
let card = null; // the card as it was loaded: {stem, name, text}

// only touch what changed, or a screen reader hears it twice a second
function put(id, text) {
  if (el(id).textContent !== text) el(id).textContent = text;
}

function show(state) {
  put("npc", state.npc);
  put("state", WORDS[state.state] ?? state.state);
  put("player", state.player || "–");
  put("reply", state.reply || "–");
  const secret = state.secret;
  if (secret?.id !== shownSecret) {
    shownSecret = secret?.id ?? null;
    put("hint", secret ? `${state.npc} asks to tell: ${secret.hint}` : "");
  }
  el("no-secret").hidden = Boolean(secret);
  el("secret").toggleAttribute("data-waiting", Boolean(secret));
  for (const button of buttons) {
    const name = button.dataset.button;
    button.disabled = state.labels[name] === "";
    if (button.hasAttribute("aria-pressed")) {
      button.ariaPressed = String(name === state.mood || (name === "wrap-up" && state.wrap_up));
    }
  }
}

function lost() {
  put("state", "npc is not running");
  for (const button of buttons) button.disabled = true;
}

async function refresh() {
  try {
    show(await (await fetch("/api/state")).json());
  } catch {
    lost();
  }
}

async function post(path, data) {
  return fetch(path, { method: "POST", body: JSON.stringify(data) });
}

for (const button of buttons) {
  button.addEventListener("click", async () => {
    const data = { button: button.dataset.button };
    // decide about the secret on the screen, not one that came up since
    if (button.closest("#secret")) data.secret = shownSecret;
    try {
      const response = await post("/api/press", data);
      if (response.ok) show(await response.json());
    } catch {
      lost();
    }
  });
}

el("editor").addEventListener("toggle", async () => {
  if (!el("editor").open) return;
  if (card && el("card").value !== card.text) return; // unsaved words stay
  try {
    card = await (await fetch("/api/card")).json();
    put("card-name", card.name);
    el("card").value = card.text;
    put("card-status", "");
  } catch {
    put("card-status", "npc is not running, so the card could not be read.");
  }
});

el("editor").querySelector("form").addEventListener("submit", async event => {
  event.preventDefault();
  if (!card) return;
  const text = el("card").value;
  try {
    const response = await post("/api/card", { stem: card.stem, before: card.text, text });
    const answer = await response.json();
    if (response.ok) card.text = text;
    put("card-status", response.ok ? `Saved ${new Date().toLocaleTimeString("sv-SE")}` : answer.error);
  } catch {
    put("card-status", "Not saved: npc is not running. Your text is still here.");
  }
});

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");

while (true) {
  await refresh();
  await new Promise(done => setTimeout(done, 500));
}
