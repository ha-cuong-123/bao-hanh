(function (global) {
  const CACHE = {};

  function normalize(value) {
    return String(value || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  }

  function shortLabel(name) {
    return String(name || "")
      .replace(/^Thành phố\s+/i, "TP.")
      .replace(/^Tỉnh\s+/i, "T.")
      .replace(/^Quận\s+/i, "Q.")
      .replace(/^Huyện\s+/i, "H.")
      .replace(/^Thị xã\s+/i, "TX.")
      .replace(/^Phường\s+/i, "P.")
      .replace(/^Xã\s+/i, "X.")
      .replace(/^Thị trấn\s+/i, "TT.");
  }

  class AddressPicker {
    constructor(root, options) {
      this.root = typeof root === "string" ? document.querySelector(root) : root;
      this.options = options || {};
      this.required = this.options.required !== false && !!this.root.querySelector("[data-address-full][required]");
      this.hidden = this.root.querySelector("[data-address-full]");
      this.detail = this.root.querySelector("[data-address-detail]");
      this.detailError = this.root.querySelector("[data-address-detail-error]");
      this.levelError = this.root.querySelector("[data-address-level-error]");
      this.trigger = this.root.querySelector("[data-address-trigger]");
      this.triggerText = this.root.querySelector("[data-address-trigger-text]");
      this.panel = this.root.querySelector("[data-address-panel]");
      this.newToggle = this.root.querySelector("[data-address-new]");
      this.search = this.root.querySelector("[data-address-search]");
      this.list = this.root.querySelector("[data-address-list]");
      this.districtTab = this.root.querySelector("[data-address-district-tab]");
      this.tabButtons = [...this.root.querySelectorAll("[data-address-tab]")];
      this.state = {
        regime: "moi",
        tab: "province",
        province: "",
        district: "",
        ward: "",
        open: false
      };
      this.data = { cu: null, moi: null };
      this._listTab = "province";
      this._listItems = [];
      this._renderToken = 0;
      this.bind();
      this.syncRegimeUi();
      this.loadCurrent().then(() => this.renderList());
      this.compose();
    }

    bind() {
      this.trigger.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        this.togglePanel(!this.state.open);
      });

      this.panel.addEventListener("click", (event) => {
        event.stopPropagation();
      });

      this.newToggle.addEventListener("change", async () => {
        this.state.regime = this.newToggle.checked ? "moi" : "cu";
        this.state.province = "";
        this.state.district = "";
        this.state.ward = "";
        this.syncRegimeUi();
        this.setActiveTab("province");
        await this.loadCurrent();
        this.renderList();
        this.compose();
        this.validate(false);
      });

      this.tabButtons.forEach((btn) => {
        btn.addEventListener("click", (event) => {
          event.preventDefault();
          event.stopPropagation();
          const tab = btn.dataset.addressTab;
          if (!this.canOpenTab(tab)) return;
          this.setActiveTab(tab);
          this.renderList();
        });
      });

      this.search.addEventListener("input", () => this.renderList());
      this.search.addEventListener("click", (event) => event.stopPropagation());

      this.detail.addEventListener("input", () => {
        this.compose();
        this.validate(false);
      });

      this.list.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        const item = event.target.closest("[data-address-index]");
        if (!item) return;
        const index = Number(item.dataset.addressIndex);
        if (!Number.isInteger(index)) return;
        this.selectItem(index);
      });

      document.addEventListener("click", (event) => {
        if (!this.state.open) return;
        const path = typeof event.composedPath === "function" ? event.composedPath() : [];
        if (path.includes(this.root)) return;
        if (event.target && this.root.contains(event.target)) return;
        this.togglePanel(false);
      });

      document.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && this.state.open) this.togglePanel(false);
      });

      const form = this.root.closest("form");
      if (form) {
        form.addEventListener("submit", (event) => {
          this.compose();
          if (!this.validate(true)) event.preventDefault();
        });
      }
    }

    syncRegimeUi() {
      const isNew = this.state.regime === "moi";
      this.newToggle.checked = isNew;
      if (this.districtTab) this.districtTab.hidden = isNew;
      if (isNew && this.state.tab === "district") this.state.tab = "province";
      this.updateSearchPlaceholder();
      this.syncTabStyles();
    }

    tabOrder() {
      return this.state.regime === "moi" ? ["province", "ward"] : ["province", "district", "ward"];
    }

    valueForTab(tab) {
      if (tab === "province") return this.state.province;
      if (tab === "district") return this.state.district;
      return this.state.ward;
    }

    firstIncompleteTab() {
      return this.tabOrder().find((tab) => !this.valueForTab(tab)) || this.tabOrder().at(-1);
    }

    nextTab(fromTab) {
      const order = this.tabOrder();
      const index = order.indexOf(fromTab);
      if (index < 0 || index >= order.length - 1) return null;
      return order[index + 1];
    }

    canOpenTab(tab) {
      if (tab === "district" && this.state.regime === "moi") return false;
      const order = this.tabOrder();
      const index = order.indexOf(tab);
      if (index < 0) return false;
      for (let i = 0; i < index; i += 1) {
        if (!this.valueForTab(order[i])) return false;
      }
      return true;
    }

    syncTabStyles() {
      this.tabButtons.forEach((btn) => {
        const tab = btn.dataset.addressTab;
        btn.classList.toggle("is-active", tab === this.state.tab);
        btn.classList.toggle("is-done", !!this.valueForTab(tab));
        btn.classList.toggle("is-locked", !this.canOpenTab(tab));
      });
      const active = this.tabButtons.find((btn) => btn.dataset.addressTab === this.state.tab);
      if (active && typeof active.scrollIntoView === "function") {
        active.scrollIntoView({ inline: "nearest", block: "nearest" });
      }
    }

    setActiveTab(tab) {
      this.state.tab = tab;
      this.search.value = "";
      this.updateSearchPlaceholder();
      this.syncTabStyles();
    }

    updateSearchPlaceholder() {
      const map = {
        province: "Tìm kiếm Tỉnh/Thành phố",
        district: "Tìm kiếm Quận/Huyện",
        ward: "Tìm kiếm Phường/Xã"
      };
      this.search.placeholder = map[this.state.tab] || "Tìm kiếm";
    }

    togglePanel(open) {
      this.state.open = open;
      this.panel.hidden = !open;
      this.trigger.setAttribute("aria-expanded", open ? "true" : "false");
      this.trigger.classList.toggle("is-open", open);
      if (open) {
        this.setActiveTab(this.firstIncompleteTab());
        this.renderList();
        window.setTimeout(() => this.search.focus(), 0);
      }
    }

    async loadCurrent() {
      const regime = this.state.regime;
      if (!CACHE[regime]) {
        const response = await fetch("/static/dia-gioi/" + regime + ".json", { cache: "force-cache" });
        if (!response.ok) throw new Error("Không tải được dữ liệu địa giới.");
        CACHE[regime] = await response.json();
      }
      this.data[regime] = CACHE[regime];
    }

    findByName(list, name) {
      if (!name) return null;
      const exact = list.find((item) => item.n === name || item === name);
      if (exact) return exact;
      const needle = normalize(name);
      return list.find((item) => normalize(item.n || item) === needle) || null;
    }

    provinceRecord() {
      const list = this.data[this.state.regime] || [];
      return this.findByName(list, this.state.province);
    }

    itemsForTab(tab) {
      const query = normalize(this.search.value);
      let items = [];
      if (tab === "province") {
        items = (this.data[this.state.regime] || []).map((item) => item.n);
      } else if (tab === "district") {
        const record = this.provinceRecord();
        items = record && Array.isArray(record.d) ? record.d.map((item) => item.n) : [];
      } else if (tab === "ward") {
        const record = this.provinceRecord();
        if (!record) {
          items = [];
        } else if (this.state.regime === "moi") {
          items = Array.isArray(record.w) ? record.w.slice() : [];
        } else {
          const district = this.findByName(record.d || [], this.state.district);
          items = district && Array.isArray(district.w) ? district.w.slice() : [];
        }
      }
      if (!query) return items;
      return items.filter((item) => normalize(item).includes(query));
    }

    renderList() {
      const token = ++this._renderToken;
      const tab = this.state.tab;
      const items = this.itemsForTab(tab);
      if (token !== this._renderToken) return;

      this._listTab = tab;
      this._listItems = items;
      const selected = this.valueForTab(tab);

      this.list.replaceChildren();
      this.list.dataset.listTab = tab;

      if (!items.length) {
        const empty = document.createElement("p");
        empty.className = "vn-address-empty";
        empty.textContent = "Không có kết quả.";
        this.list.append(empty);
        return;
      }

      for (let index = 0; index < items.length; index += 1) {
        const name = items[index];
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "vn-address-item" + (name === selected ? " is-selected" : "");
        btn.dataset.addressIndex = String(index);
        btn.textContent = tab === "province" ? shortLabel(name) : name;
        this.list.append(btn);
      }
    }

    selectItem(index) {
      const name = this._listItems[index];
      const currentTab = this._listTab;
      if (!name || !currentTab) return;

      if (currentTab === "province") {
        this.state.province = name;
        this.state.district = "";
        this.state.ward = "";
      } else if (currentTab === "district") {
        this.state.district = name;
        this.state.ward = "";
      } else if (currentTab === "ward") {
        this.state.ward = name;
      } else {
        return;
      }

      this.compose();
      this.validate(false);

      const next = this.nextTab(currentTab);
      if (next) {
        this.setActiveTab(next);
        // Defer list swap so the same click cannot hit the new list.
        window.setTimeout(() => {
          if (!this.state.open) return;
          this.renderList();
          this.search.focus();
        }, 0);
        return;
      }

      this.syncTabStyles();
      this.renderList();
      if (this.levelsComplete()) this.togglePanel(false);
    }

    levelsComplete() {
      if (!this.state.province || !this.state.ward) return false;
      if (this.state.regime === "cu" && !this.state.district) return false;
      return true;
    }

    triggerLabel() {
      if (!this.state.province && !this.state.district && !this.state.ward) {
        return this.state.regime === "moi"
          ? "Tỉnh / Phường - Xã"
          : "Tỉnh / Quận - Huyện / Phường - Xã";
      }
      return [
        this.state.province,
        this.state.regime === "cu" ? this.state.district : "",
        this.state.ward
      ].filter(Boolean).join(" / ");
    }

    compose() {
      const detail = (this.detail.value || "").trim();
      const full = [
        detail,
        this.state.ward,
        this.state.regime === "cu" ? this.state.district : "",
        this.state.province
      ].filter(Boolean).join(", ");
      if (this.hidden) this.hidden.value = full;
      this.triggerText.textContent = this.triggerLabel();
      this.trigger.classList.toggle("has-value", this.levelsComplete());
      return full;
    }

    validate(showErrors) {
      const detail = (this.detail.value || "").trim();
      const hasAny = !!(detail || this.state.province || this.state.district || this.state.ward);
      const need = this.required || hasAny;
      const detailOk = !need || !!detail;
      const levelsOk = !need || this.levelsComplete();
      this.root.querySelector("[data-address-detail-wrap]").classList.toggle("is-invalid", showErrors && !detailOk);
      this.root.querySelector("[data-address-level-wrap]").classList.toggle("is-invalid", showErrors && !levelsOk);
      this.detailError.hidden = !(showErrors && !detailOk);
      this.levelError.hidden = !(showErrors && !levelsOk);
      return detailOk && levelsOk;
    }

    setValue(fullAddress) {
      const value = String(fullAddress || "").trim();
      this.state.province = "";
      this.state.district = "";
      this.state.ward = "";
      this.detail.value = value;
      this.setActiveTab("province");
      this.renderList();
      this.compose();
      this.validate(false);
      if (value) this.inferFromText(value).catch(() => {});
    }

    async inferFromText(text) {
      const response = await fetch("/api/dia-chi/parse", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dia_chi: text, che_do: this.state.regime })
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) return;
      if (data.che_do) {
        this.state.regime = data.che_do;
        this.syncRegimeUi();
        await this.loadCurrent();
      }
      const provinces = (this.data[this.state.regime] || []).map((item) => item.n);
      this.state.province = this.closest(provinces, data.tinh || "");
      if (this.state.regime === "cu") {
        const record = this.provinceRecord();
        const districts = record ? record.d.map((item) => item.n) : [];
        this.state.district = this.closest(districts, data.quan || "");
        const district = this.findByName(record ? record.d : [], this.state.district);
        this.state.ward = this.closest(district ? district.w : [], data.xa || "");
      } else {
        const record = this.provinceRecord();
        this.state.ward = this.closest(record ? record.w : [], data.xa || "");
      }
      if (data.chi_tiet) this.detail.value = data.chi_tiet;
      this.setActiveTab(this.firstIncompleteTab());
      this.compose();
      this.renderList();
    }

    closest(list, target) {
      const needle = normalize(target);
      if (!needle) return "";
      let best = "";
      let bestScore = 0;
      for (const item of list) {
        const hay = normalize(item);
        if (hay === needle) return item;
        if (hay.includes(needle) || needle.includes(hay)) {
          const score = Math.min(hay.length, needle.length) / Math.max(hay.length, needle.length);
          if (score > bestScore) {
            best = item;
            bestScore = score;
          }
        }
      }
      return bestScore >= 0.45 ? best : "";
    }

    getValue() {
      return this.compose();
    }
  }

  global.AddressPicker = AddressPicker;
})(window);
