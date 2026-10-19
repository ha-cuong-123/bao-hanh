function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = String(text);
  return node;
}

function fmtDate(iso) {
  if (!iso) return "";
  const [year, month, day] = iso.slice(0, 10).split("-");
  return day + "/" + month + "/" + year;
}

function fmtWhen(iso) {
  if (!iso) return "";
  const [day, time] = iso.split("T");
  return fmtDate(day) + (time ? " " + time.slice(0, 5) : "");
}

function setMsg(text, kind) {
  const box = document.querySelector("#admin-msg");
  box.hidden = false;
  box.className = "msg msg-" + kind;
  box.textContent = text;
}

function emptyRow(colspan, text) {
  const tr = document.createElement("tr");
  tr.className = "empty-row";
  const td = el("td", "muted px-2.5 py-3 text-center sm:text-left", text);
  td.colSpan = colspan;
  td.dataset.label = "";
  tr.append(td);
  return tr;
}

function normalizeSearch(value) {
  return String(value || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

function includesQuery(haystack, query) {
  if (!query) return true;
  return normalizeSearch(haystack).includes(query);
}

function fillSelect(select, options, selected) {
  select.replaceChildren();
  for (const [value, label] of options) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    if (value === selected) option.selected = true;
    select.append(option);
  }
}

function selectedIds(body) {
  return [...body.querySelectorAll(".row-check:checked")].map((input) => Number(input.value));
}

function syncSelectAll(body, master) {
  const boxes = [...body.querySelectorAll(".row-check")];
  if (!boxes.length) {
    master.checked = false;
    master.indeterminate = false;
    return;
  }
  const checked = boxes.filter((box) => box.checked).length;
  master.checked = checked === boxes.length;
  master.indeterminate = checked > 0 && checked < boxes.length;
}

function setSelectedCount(node, count) {
  node.textContent = count ? "Đã chọn " + count + " dòng" : "Chưa chọn dòng nào";
}

async function errorText(response) {
  const data = await response.json().catch(() => ({}));
  return typeof data.detail === "string" ? data.detail : "Có lỗi xảy ra. Thử lại.";
}
