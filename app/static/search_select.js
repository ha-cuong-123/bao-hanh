(function (global) {
  function normalize(value) {
    return String(value || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  }

  class SearchSelect {
    constructor(root, options) {
      this.root = typeof root === "string" ? document.querySelector(root) : root;
      this.options = options || {};
      this.hidden = this.root.querySelector("[data-search-value]");
      this.input = this.root.querySelector("[data-search-input]");
      this.list = this.root.querySelector("[data-search-list]");
      this.panel = this.root.querySelector("[data-search-panel]");
      this.emptyText = this.options.emptyText || "Không có kết quả.";
      this.items = [];
      this.open = false;
      this.activeIndex = -1;
      this.bind();
    }

    bind() {
      this.input.addEventListener("focus", () => this.toggle(true));
      this.input.addEventListener("click", (event) => {
        event.stopPropagation();
        this.toggle(true);
      });
      this.input.addEventListener("input", () => {
        if (this.hidden.value && this.input.value.trim() !== this.hidden.value) {
          this.hidden.value = "";
        }
        this.activeIndex = -1;
        this.toggle(true);
        this.render();
      });
      this.input.addEventListener("keydown", (event) => {
        const visible = this.filtered();
        if (event.key === "ArrowDown") {
          event.preventDefault();
          this.toggle(true);
          this.activeIndex = Math.min(this.activeIndex + 1, visible.length - 1);
          this.render();
        } else if (event.key === "ArrowUp") {
          event.preventDefault();
          this.activeIndex = Math.max(this.activeIndex - 1, 0);
          this.render();
        } else if (event.key === "Enter") {
          if (this.open && this.activeIndex >= 0 && visible[this.activeIndex]) {
            event.preventDefault();
            this.select(visible[this.activeIndex]);
          }
        } else if (event.key === "Escape") {
          this.toggle(false);
        }
      });

      this.list.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        const item = event.target.closest("[data-search-index]");
        if (!item) return;
        const index = Number(item.dataset.searchIndex);
        const visible = this.filtered();
        if (visible[index]) this.select(visible[index]);
      });

      this.panel.addEventListener("click", (event) => event.stopPropagation());

      document.addEventListener("click", (event) => {
        if (!this.open) return;
        const path = typeof event.composedPath === "function" ? event.composedPath() : [];
        if (path.includes(this.root) || this.root.contains(event.target)) return;
        this.commitOrClear();
        this.toggle(false);
      });
    }

    setItems(items) {
      this.items = Array.isArray(items) ? items.slice() : [];
      this.render();
    }

    filtered() {
      const query = normalize(this.input.value);
      if (!query) return this.items.slice();
      return this.items.filter((item) => {
        const blob = normalize([item.label, item.value, item.meta].filter(Boolean).join(" "));
        return blob.includes(query);
      });
    }

    render() {
      const visible = this.filtered();
      this.list.replaceChildren();
      if (!visible.length) {
        const empty = document.createElement("p");
        empty.className = "search-select-empty";
        empty.textContent = this.items.length ? this.emptyText : (this.options.noDataText || "Chưa có dữ liệu.");
        this.list.append(empty);
        return;
      }
      visible.forEach((item, index) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "search-select-item"
          + (index === this.activeIndex ? " is-active" : "")
          + (item.value === this.hidden.value ? " is-selected" : "");
        btn.dataset.searchIndex = String(index);
        btn.textContent = item.label;
        this.list.append(btn);
      });
    }

    select(item) {
      this.hidden.value = item.value;
      this.input.value = item.label;
      this.activeIndex = -1;
      this.toggle(false);
      if (this.options.onSelect) this.options.onSelect(item);
    }

    commitOrClear() {
      const typed = this.input.value.trim();
      if (!typed) {
        this.clear();
        return;
      }
      if (this.hidden.value && this.hidden.value === typed) return;
      const match = this.items.find((item) => item.value === typed || item.label === typed);
      if (match) {
        this.select(match);
        return;
      }
      const query = normalize(typed);
      const fuzzy = this.items.find((item) => normalize(item.label) === query);
      if (fuzzy) {
        this.select(fuzzy);
        return;
      }
      this.clear();
    }

    clear() {
      this.hidden.value = "";
      this.input.value = "";
      this.activeIndex = -1;
      this.render();
    }

    toggle(open) {
      this.open = open;
      this.panel.hidden = !open;
      this.root.classList.toggle("is-open", open);
      if (open) this.render();
    }

    getValue() {
      return this.hidden.value;
    }

    setValue(value) {
      const match = this.items.find((item) => item.value === value || item.label === value);
      if (match) this.select(match);
      else this.clear();
    }
  }

  global.SearchSelect = SearchSelect;
})(window);
