// TatkalGuard UI: trains -> waiting room -> booking form (with behavioural telemetry) -> result.
"use strict";

const API_QUEUE = "/api/queue/v1/queue";
const API_BOOKING = "/api/booking/v1";
const POLL_MS = 2000;

const state = {
  userId: loadUserId(),
  train: null,
  token: null,
  idempotencyKey: null,
  pollTimer: null,
};

// ------------------------------------------------------------------ telemetry
const telemetry = {
  pageLoadedAt: performance.now(),
  formStartedAt: null,
  mouseMoves: 0,
  keyPresses: 0,
  pasteUsed: false,
};
let lastMove = 0;
document.addEventListener("mousemove", () => {
  const now = performance.now();
  if (now - lastMove > 50) { telemetry.mouseMoves += 1; lastMove = now; }
});
document.addEventListener("keydown", () => { telemetry.keyPresses += 1; });
document.addEventListener("paste", () => { telemetry.pasteUsed = true; });

function snapshotTelemetry() {
  const now = performance.now();
  return {
    form_fill_ms: Math.round(now - (telemetry.formStartedAt ?? now)),
    page_dwell_ms: Math.round(now - telemetry.pageLoadedAt),
    mouse_moves: telemetry.mouseMoves,
    key_presses: telemetry.keyPresses,
    paste_used: telemetry.pasteUsed,
    js_enabled: true,
  };
}

// ------------------------------------------------------------------ helpers
function loadUserId() {
  let id = localStorage.getItem("tg_user");
  if (!id) {
    id = "web_" + Math.random().toString(36).slice(2, 12);
    localStorage.setItem("tg_user", id);
  }
  return id;
}

function newKey() {
  return (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random()).replace(/-/g, "");
}

function $(id) { return document.getElementById(id); }

function show(view) {
  for (const v of ["trains-view", "queue-view", "booking-view", "result-view"]) {
    $(v).hidden = v !== view;
  }
  $("error").hidden = true;
}

function showError(message) {
  $("error").textContent = message;
  $("error").hidden = false;
}

async function api(method, url, { body, headers } = {}) {
  const resp = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json", "X-User-Id": state.userId, ...(headers || {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = null;
  try { data = await resp.json(); } catch (_) { data = null; }
  return { status: resp.status, data };
}

function errorMessage(data, fallback) {
  return data && data.error ? data.error.message : fallback;
}

function rupees(paise) { return "₹" + (paise / 100).toFixed(2); }

function localTime(iso) { return new Date(iso).toLocaleString(); }

// ------------------------------------------------------------------ trains
async function loadTrains() {
  show("trains-view");
  const { status, data } = await api("GET", `${API_BOOKING}/trains`);
  const tbody = document.querySelector("#trains tbody");
  tbody.innerHTML = "";
  if (status !== 200) { showError("Could not load trains."); return; }
  $("trains-empty").hidden = data.length > 0;
  for (const t of data) {
    const row = document.createElement("tr");
    const cells = [t.name + " (" + t.id + ")", t.journey_date, localTime(t.tatkal_opens_at), rupees(t.fare_paise), String(t.seats_left)];
    for (const text of cells) {
      const td = document.createElement("td");
      td.textContent = text;
      row.appendChild(td);
    }
    const td = document.createElement("td");
    const btn = document.createElement("button");
    btn.textContent = t.seats_left > 0 ? "Join queue" : "Sold out";
    btn.disabled = t.seats_left === 0;
    btn.addEventListener("click", () => joinQueue(t));
    td.appendChild(btn);
    row.appendChild(td);
    tbody.appendChild(row);
  }
}

// ------------------------------------------------------------------ waiting room
async function joinQueue(train) {
  state.train = train;
  $("queue-train").textContent = train.name;
  const { status, data } = await api("POST", `${API_QUEUE}/${encodeURIComponent(train.id)}/join`);
  handleQueue(status, data);
}

function handleQueue(status, data) {
  if (status === 200 && data.state === "ADMITTED") { admitted(data); return; }
  if (status === 202 && data.state === "WAITING") {
    show("queue-view");
    $("queue-state").textContent = `Position ${data.position + 1} of ${data.queue_length} — about ${data.eta_s}s`;
    schedulePoll();
    return;
  }
  show("trains-view");
  showError(errorMessage(data, "Could not join the queue."));
}

function schedulePoll() {
  clearTimeout(state.pollTimer);
  state.pollTimer = setTimeout(async () => {
    const { status, data } = await api("GET", `${API_QUEUE}/${encodeURIComponent(state.train.id)}/status`);
    if (data && data.state === "NOT_IN_QUEUE") { joinQueue(state.train); return; }
    handleQueue(status, data);
  }, POLL_MS);
}

// ------------------------------------------------------------------ booking
function admitted(data) {
  clearTimeout(state.pollTimer);
  state.token = data.admission_token;
  state.idempotencyKey = newKey();
  $("booking-train").textContent = state.train.name;
  $("admission-expiry").textContent = localTime(data.expires_at);
  show("booking-view");
  $("passenger-name").focus();
}

$("booking-form").addEventListener("focusin", () => {
  if (telemetry.formStartedAt === null) telemetry.formStartedAt = performance.now();
});

$("booking-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const body = {
    train_id: state.train.id,
    passenger: { name: $("passenger-name").value.trim(), age: Number($("passenger-age").value) },
    telemetry: snapshotTelemetry(),
  };
  const { status, data } = await api("POST", `${API_BOOKING}/bookings`, {
    body,
    headers: { Authorization: `Bearer ${state.token}`, "Idempotency-Key": state.idempotencyKey },
  });
  if (status === 201) {
    result("Booking confirmed", `Seat ${data.seat_no} on ${state.train.name}. Booking ${data.booking_id}.`);
  } else if (data && data.error && data.error.retryable) {
    showError(errorMessage(data, "Please try again.") + " (you can retry safely)");
  } else {
    result("Booking not completed", errorMessage(data, `Request failed (${status}).`));
  }
});

function result(title, detail) {
  $("result-title").textContent = title;
  $("result-detail").textContent = detail;
  show("result-view");
}

$("result-back").addEventListener("click", loadTrains);
$("queue-leave").addEventListener("click", () => { clearTimeout(state.pollTimer); loadTrains(); });

// ------------------------------------------------------------------ release footer
async function loadRelease() {
  try {
    const resp = await fetch("/version.json", { cache: "no-store" });
    const v = await resp.json();
    $("release").textContent = `Release ${v.git_sha}`;
    $("banner").textContent = v.release_banner || "";
  } catch (_) {
    $("release").textContent = "Release unknown";
  }
}

$("user-id").textContent = state.userId;
loadRelease();
loadTrains();
