function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

function showGlobalAlert(type, message) {
  // type: success | danger | warning | info
  const el = document.getElementById("globalAlert");
  if (!el) return;
  el.className = `alert alert-${type}`;
  el.textContent = message;
  el.classList.remove("d-none");
  window.scrollTo({ top: 0, behavior: "smooth" });
  setTimeout(() => {
    el.classList.add("d-none");
  }, 4500);
}

function escapeHtml(str) {
  const s = String(str ?? "");
  return s.replace(/[&<>"']/g, (c) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[c]));
}

function formToJson(form) {
  const fd = new FormData(form);
  const obj = {};
  for (const [k, v] of fd.entries()) obj[k] = v;
  return obj;
}

async function apiGet(url) {
  try {
    const res = await fetch(url, { headers: { "Accept": "application/json" }});
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      showGlobalAlert("danger", data?.error || `GET ${url} failed (${res.status})`);
      return null;
    }
    return data;
  } catch (e) {
    showGlobalAlert("danger", `Network error: ${e?.message || e}`);
    return null;
  }
}

async function apiPost(url, payload) {
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      showGlobalAlert("danger", data?.error || `POST ${url} failed (${res.status})`);
      return null;
    }
    return data;
  } catch (e) {
    showGlobalAlert("danger", `Network error: ${e?.message || e}`);
    return null;
  }
}
