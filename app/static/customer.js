function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = String(text);
  return node;
}

function todayISO() {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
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

function remainText(item) {
  if (item.trang_thai === "huy") return "Phiếu đã hủy";
  if (item.trang_thai === "het_han") return "Đã quá hạn " + Math.abs(item.so_ngay_con_lai) + " ngày";
  if (item.so_ngay_con_lai === 0) return "Còn hạn, hết hạn hôm nay";
  return "Còn " + item.so_ngay_con_lai + " ngày";
}

function kv(parent, label, value) {
  const row = el("div", "kv");
  row.append(el("span", "", label), el("strong", "", value));
  parent.append(row);
}

function shipButton(ma) {
  const link = document.createElement("a");
  link.className = "btn btn-sm";
  link.href = "/xac-nhan-gui/" + ma;
  link.textContent = "Nhập vận chuyển";
  return link;
}

function statusWithShip(trangThai, trangThaiNhan, coTheGui, ma) {
  const wrap = el("div", "status-actions");
  wrap.append(el("span", "badge badge-" + trangThai, trangThaiNhan));
  if (coTheGui && ma) wrap.append(shipButton(ma));
  return wrap;
}

function renderPhieu(item) {
  const card = el("article", "result-card");
  const head = el("div", "result-head");
  head.append(el("strong", "", item.ma), el("span", "badge badge-" + item.trang_thai, item.trang_thai_nhan));
  card.append(head);
  kv(card, "Sản phẩm", item.san_pham);
  kv(card, "Serial", item.serial);
  kv(card, "Ngày mua", fmtDate(item.ngay_mua));
  kv(card, "Hết hạn", fmtDate(item.ngay_het_han));
  kv(card, "Thời hạn", item.so_thang + " tháng");
  kv(card, "Còn lại", remainText(item));
  card.append(el("h3", "", "Yêu cầu đã gửi"));
  if (!item.yeu_cau.length) {
    card.append(el("p", "muted", "Chưa có yêu cầu bảo hành."));
  } else {
    const list = el("ul", "claim-list");
    for (const claim of item.yeu_cau) {
      const li = el("li");
      const top = el("div", "claim-top");
      top.append(
        statusWithShip(claim.trang_thai, claim.trang_thai_nhan, claim.co_the_gui, claim.ma),
        el("span", "muted", fmtWhen(claim.created_at))
      );
      li.append(top, el("p", "", claim.mo_ta));
      list.append(li);
    }
    card.append(list);
  }
  return card;
}

function renderTheoDoi(item) {
  const card = el("article", "result-card");
  const head = el("div", "result-head");
  head.append(
    el("strong", "", item.ma),
    statusWithShip(item.trang_thai, item.trang_thai_nhan, item.co_the_gui, item.ma)
  );
  card.append(head);
  if (item.ten) kv(card, "Khách", item.ten);
  kv(card, "Sản phẩm", item.san_pham || "—");
  kv(card, "Mô tả lỗi", item.mo_ta);
  kv(card, "Ngày tạo", fmtWhen(item.created_at));
  if (item.don_vi_gui) kv(card, "Đơn vị gửi", item.don_vi_gui);
  if (item.van_don_gui) kv(card, "Mã vận đơn gửi đi", item.van_don_gui);
  if (item.van_don_tra) {
    const row = el("div", "kv");
    const link = document.createElement("a");
    link.href = item.link_viettel;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = item.van_don_tra;
    row.append(el("span", "", "Mã Viettel gửi lại"), link);
    card.append(row);
  }
  if (item.buoc && item.buoc.length) {
    const steps = el("ol", "timeline");
    for (const step of item.buoc) steps.append(el("li", step.xong ? "done" : "", step.nhan));
    card.append(steps);
  }
  appendMedia(card, "Ảnh lỗi", item.loi);
  appendMedia(card, "Ảnh kiện hàng", item.kien_hang);
  return card;
}

function appendMedia(card, title, files) {
  if (!files || !files.length) return;
  card.append(el("h3", "", title));
  const list = el("div", "media-list");
  for (const file of files) {
    if ((file.loai || "").startsWith("video/")) {
      const video = document.createElement("video");
      video.className = "media-preview";
      video.controls = true;
      video.src = file.url;
      list.append(video);
    } else {
      const image = document.createElement("img");
      image.className = "media-preview";
      image.alt = file.ten_goc || title;
      image.src = file.url;
      list.append(image);
    }
  }
  card.append(list);
}

async function errorText(response) {
  const data = await response.json().catch(() => ({}));
  return typeof data.detail === "string" ? data.detail : "Có lỗi xảy ra. Thử lại.";
}

function show(box, text, kind) {
  box.replaceChildren(el("p", "msg msg-" + kind, text));
}
