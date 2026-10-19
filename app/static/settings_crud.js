function statusLabel(value) {
  return value === "active" ? "Đang dùng" : "Ngưng";
}

function bindSettingsForm(config) {
  const formCard = document.querySelector("#settings-form-card");
  const form = document.querySelector("#settings-form");
  const title = document.querySelector("#settings-form-title");
  const search = document.querySelector("#settings-search");
  const body = document.querySelector("#settings-body");
  const meta = document.querySelector("#settings-meta");
  const foot = document.querySelector("#settings-foot");
  let items = [];
  let editingId = null;

  function resetForm() {
    editingId = null;
    form.reset();
    if (config.onReset) config.onReset(form);
    title.textContent = config.createTitle;
    formCard.hidden = true;
  }

  function openCreate() {
    resetForm();
    formCard.hidden = false;
    title.textContent = config.createTitle;
    const first = form.querySelector("input, select, textarea");
    if (first) first.focus();
  }

  function openEdit(item) {
    editingId = item.id;
    formCard.hidden = false;
    title.textContent = config.editTitle;
    config.fill(form, item);
    formCard.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function filtered() {
    const query = normalizeSearch(search.value);
    return items.filter((item) => includesQuery(config.searchBlob(item), query));
  }

  function render() {
    const rows = filtered();
    body.replaceChildren();
    meta.textContent = "Hiển thị " + rows.length + " / " + items.length;
    foot.textContent = "Tổng: " + items.length;
    if (!rows.length) {
      body.append(emptyRow(config.colSpan, items.length ? "Không có dòng khớp tìm kiếm." : config.emptyText));
      return;
    }
    for (const item of rows) body.append(config.row(item));
  }

  async function load() {
    const response = await fetch(config.listUrl, { cache: "no-store" });
    if (!response.ok) {
      setMsg(await errorText(response), "err");
      return;
    }
    const data = await response.json();
    items = config.mapList(data);
    if (config.afterLoad) config.afterLoad(data);
    render();
  }

  async function save(event) {
    event.preventDefault();
    const payload = config.payload(form);
    const url = editingId == null ? config.listUrl : config.listUrl + "/" + editingId;
    const method = editingId == null ? "POST" : "PATCH";
    const response = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    if (!response.ok) {
      setMsg(await errorText(response), "err");
      return;
    }
    const data = await response.json();
    setMsg(data.message || "Đã lưu.", "ok");
    resetForm();
    await load();
  }

  async function remove(id, label) {
    if (!window.confirm("Xóa " + label + "?")) return;
    const response = await fetch(config.listUrl + "/" + id, { method: "DELETE" });
    if (!response.ok) {
      setMsg(await errorText(response), "err");
      return;
    }
    const data = await response.json().catch(() => ({}));
    setMsg(data.message || "Đã xóa.", "ok");
    if (editingId === id) resetForm();
    await load();
  }

  document.querySelector("#settings-add").addEventListener("click", openCreate);
  document.querySelector("#settings-cancel").addEventListener("click", resetForm);
  form.addEventListener("submit", save);
  search.addEventListener("input", render);
  body.addEventListener("click", (event) => {
    const editBtn = event.target.closest("[data-edit]");
    if (editBtn) {
      const item = items.find((row) => row.id === Number(editBtn.dataset.edit));
      if (item) openEdit(item);
      return;
    }
    const delBtn = event.target.closest("[data-del]");
    if (delBtn) remove(Number(delBtn.dataset.del), delBtn.dataset.label || "mục này");
  });

  return { load, render, resetForm, get items() { return items; } };
}
