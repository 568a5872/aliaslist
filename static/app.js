"use strict";

const $ = (id) => document.getElementById(id);
let editingId = null;
let searchTimer = null;
let currentEntries = [];

let messageTimer = null;

function showMessage(text, isError = false) {
  const el = $("message");
  $("message-text").textContent = text;
  el.className = isError ? "error show" : "ok show";
  clearTimeout(messageTimer);
  if (text) {
    messageTimer = setTimeout(() => { el.className = ""; }, 3000);
  }
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `エラー (${res.status})`);
  return data;
}

async function refreshSuggestion() {
  const { email, domain } = await api("api/suggestion");
  $("email").value = email;
  $("domain-label").textContent = domain;
}

function formatDate(iso) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("ja-JP");
}

// LAN内のHTTPでは navigator.clipboard が使えない場合があるため、
// 旧来の execCommand 方式へフォールバックする。
async function copyText(text, button = null) {
  let ok = false;
  try {
    await navigator.clipboard.writeText(text);
    ok = true;
  } catch {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.append(textarea);
    textarea.select();
    try {
      ok = document.execCommand("copy");
    } catch {
      ok = false;
    }
    textarea.remove();
  }
  if (ok) {
    showMessage(`コピーしました: ${text}`);
    if (button) {
      const original = button.textContent;
      button.textContent = "コピー済み";
      button.classList.add("copied");
      setTimeout(() => {
        button.textContent = original;
        button.classList.remove("copied");
      }, 1500);
    }
  } else {
    showMessage("コピーできませんでした。アドレスを手動で選択してください", true);
  }
  return ok;
}

function sortedEntries(entries) {
  const mode = $("sort").value;
  const copy = [...entries];
  if (mode === "service") {
    copy.sort((a, b) => a.service.localeCompare(b.service, "ja"));
  }
  // "updated" はAPI側で更新日時の新しい順になっている
  return copy;
}

function renderEntries(entries) {
  currentEntries = sortedEntries(entries);
  const container = $("entries");
  container.textContent = "";
  $("count").textContent = `(${currentEntries.length}件)`;
  $("empty").hidden = currentEntries.length > 0;

  for (const entry of currentEntries) {
    const item = document.createElement("article");
    item.className = "entry";

    const main = document.createElement("div");
    main.className = "entry-main";

    const title = document.createElement("strong");
    title.className = "service";
    title.textContent = entry.service;

    const mail = document.createElement("button");
    mail.type = "button";
    mail.className = "email";
    mail.title = "クリックでコピー";
    mail.textContent = entry.email;

    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "copy-btn primary";
    copy.textContent = "コピー";
    copy.addEventListener("click", () => copyText(entry.email, copy));
    mail.addEventListener("click", () => copyText(entry.email, copy));

    main.append(title, mail);

    if (entry.memo) {
      const memo = document.createElement("p");
      memo.className = "memo";
      memo.textContent = entry.memo;
      main.append(memo);
    }

    const meta = document.createElement("div");
    meta.className = "entry-meta";
    const updated = document.createElement("span");
    updated.className = "hint";
    updated.textContent = `更新: ${formatDate(entry.updated_at)}`;
    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "small";
    edit.textContent = "編集";
    edit.addEventListener("click", () => startEdit(entry));
    const del = document.createElement("button");
    del.type = "button";
    del.className = "small danger";
    del.textContent = "削除";
    del.addEventListener("click", () => deleteEntry(entry));
    meta.append(updated, edit, del);
    main.append(meta);

    item.append(main, copy);
    container.append(item);
  }
}

async function loadEntries() {
  const q = encodeURIComponent($("search").value.trim());
  const { entries, domain } = await api(`api/entries?q=${q}`);
  $("domain-label").textContent = domain;
  renderEntries(entries);
}


function resetForm() {
  editingId = null;
  $("form-title").textContent = "新規登録";
  $("submit").textContent = "登録";
  $("cancel-edit").hidden = true;
  $("service").value = "";
  $("memo").value = "";
  return refreshSuggestion();
}

function startEdit(entry) {
  editingId = entry.id;
  $("form-title").textContent = "編集";
  $("submit").textContent = "更新";
  $("cancel-edit").hidden = false;
  $("service").value = entry.service;
  $("email").value = entry.email;
  $("memo").value = entry.memo;
  $("register").scrollIntoView({ behavior: "smooth" });
  $("service").focus();
}

let deleteTarget = null;

function deleteEntry(entry) {
  deleteTarget = entry;
  $("delete-service").textContent = entry.service;
  $("delete-email").textContent = entry.email;
  const input = $("delete-confirm-input");
  input.value = "";
  $("delete-submit").disabled = true;
  $("delete-dialog").showModal();
  input.focus();
}

$("delete-confirm-input").addEventListener("input", (event) => {
  const matches =
    deleteTarget &&
    event.target.value.trim().toLowerCase() === deleteTarget.email.toLowerCase();
  $("delete-submit").disabled = !matches;
});

$("delete-cancel").addEventListener("click", () => {
  $("delete-dialog").close();
});

$("delete-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!deleteTarget || $("delete-submit").disabled) return;
  const entry = deleteTarget;
  $("delete-dialog").close();
  try {
    await api(`api/entries/${entry.id}`, { method: "DELETE" });
    if (editingId === entry.id) await resetForm();
    await loadEntries();
    showMessage(`「${entry.service}」を削除しました`);
  } catch (err) {
    showMessage(err.message, true);
  }
});

$("entry-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const payload = {
    service: $("service").value,
    email: $("email").value,
    memo: $("memo").value,
  };
  try {
    if (editingId) {
      await api(`api/entries/${editingId}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      showMessage("更新しました");
    } else {
      await api("api/entries", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      showMessage("登録しました");
    }
    await resetForm();
    await loadEntries();
    window.scrollTo({ top: 0, behavior: "smooth" });
  } catch (err) {
    showMessage(err.message, true);
  }
});

$("cancel-edit").addEventListener("click", () => resetForm());
$("regenerate").addEventListener("click", async () => {
  try {
    await refreshSuggestion();
  } catch (err) {
    showMessage(err.message, true);
  }
});
$("copy-email").addEventListener("click", (event) =>
  copyText($("email").value, event.currentTarget)
);

$("search").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(
    () => loadEntries().catch((err) => showMessage(err.message, true)),
    150
  );
});

$("search").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && currentEntries.length > 0) {
    event.preventDefault();
    copyText(currentEntries[0].email);
  }
});

document.addEventListener("keydown", (event) => {
  const tag = document.activeElement?.tagName;
  if (event.key === "/" && tag !== "INPUT" && tag !== "TEXTAREA" && tag !== "SELECT") {
    event.preventDefault();
    $("search").focus();
    $("search").select();
  }
});

$("sort").addEventListener("change", () => {
  localStorage.setItem("aliaslist-sort", $("sort").value);
  renderEntries(currentEntries);
});


(async () => {
  const savedSort = localStorage.getItem("aliaslist-sort");
  if (savedSort === "service" || savedSort === "updated") {
    $("sort").value = savedSort;
  }
  try {
    await loadEntries();
    await resetForm();
  } catch (err) {
    showMessage(err.message, true);
  }
  if (window.matchMedia("(pointer: fine)").matches) {
    $("search").focus();
  }
})();
