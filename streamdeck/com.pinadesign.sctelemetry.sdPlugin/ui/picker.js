// Searchable, categorised picker for the SC Telemetry settings panels.
// One component for everything a key links to: telemetry fields (Shows / Flip on) and game actions
// (Tap / Hold). Items come from the bridge's catalog, so it shows whatever categories the bridge
// sends - today our own groups, on 5.0 the game's own action list.
//
//   const p = new Picker(element, {
//     items: [{ id, name, cat, sub, mark, warn }],   // sub = small second line, mark = right-hand text
//     extras: [{ id, name }],                       // rows always on top (e.g. "nothing", "Custom keys…")
//     value: "current id", placeholder: "Search actions",
//     onPick: (id) => {}
//   });
//   p.set(id) / p.setItems(items)

class Picker {
	constructor(el, opts) {
		this.el = el;
		this.o = Object.assign({ items: [], extras: [], value: "", placeholder: "Search", onPick: () => {} }, opts);
		this.cat = "All";
		this.open = false;
		el.classList.add("picker");
		el.innerHTML = "";
		this.btn = document.createElement("button");
		this.btn.type = "button";
		this.btn.className = "picker-btn";
		this.btn.addEventListener("click", () => this.toggle());
		this.panel = document.createElement("div");
		this.panel.className = "picker-panel";
		this.search = document.createElement("input");
		this.search.placeholder = this.o.placeholder;
		this.search.addEventListener("input", () => this.draw());
		this.search.addEventListener("keydown", (e) => {
			if (e.key === "Escape") this.toggle(false);
			if (e.key === "Enter") {
				const first = this.list.querySelector(".picker-row");
				if (first) first.click();
			}
		});
		this.cats = document.createElement("div");
		this.cats.className = "picker-cats";
		this.list = document.createElement("div");
		this.list.className = "picker-list";
		this.panel.append(this.search, this.cats, this.list);
		el.append(this.btn, this.panel);
		this.label();
		Picker.all.push(this);
	}

	all() {
		return [...this.o.extras, ...this.o.items];
	}

	find(id) {
		return this.all().find((i) => i.id === id);
	}

	label() {
		const it = this.find(this.o.value);
		this.btn.textContent = "";
		const name = document.createElement("span");
		name.textContent = it ? it.name : (this.o.value ? this.o.value + " (unknown)" : "— choose —");
		this.btn.append(name);
		if (it && it.cat) {
			const c = document.createElement("span");
			c.className = "picker-btn-cat";
			c.textContent = it.cat;
			this.btn.append(c);
		}
		this.btn.classList.toggle("warn", !!(it && it.warn));
	}

	set(id) {
		this.o.value = id;
		this.label();
		if (this.open) this.draw();
	}

	setItems(items) {
		this.o.items = items;
		this.label();
		if (this.open) this.draw();
	}

	toggle(force) {
		this.open = force === undefined ? !this.open : force;
		this.panel.classList.toggle("on", this.open);
		if (this.open) {
			for (const p of Picker.all) if (p !== this) p.toggle(false);   // one open at a time
			this.search.value = "";
			this.cat = "All";
			this.draw();
			this.search.focus();
		}
	}

	draw() {
		const cats = ["All", ...new Set(this.o.items.map((i) => i.cat).filter(Boolean))];
		this.cats.innerHTML = "";
		if (cats.length > 2) {
			for (const c of cats) {
				const b = document.createElement("button");
				b.type = "button";
				b.textContent = c;
				b.className = c === this.cat ? "on" : "";
				b.addEventListener("click", () => { this.cat = c; this.draw(); this.search.focus(); });
				this.cats.append(b);
			}
		}
		const q = this.search.value.trim().toLowerCase();
		const match = (i) => !q || (i.name + " " + (i.sub || "") + " " + i.id + " " + (i.cat || "")).toLowerCase().includes(q);
		const rows = [
			...(q || this.cat !== "All" ? [] : this.o.extras),
			...this.o.items.filter((i) => (this.cat === "All" || i.cat === this.cat) && match(i)),
		];
		this.list.innerHTML = "";
		for (const i of rows) {
			const r = document.createElement("div");
			r.className = "picker-row" + (i.id === this.o.value ? " sel" : "") + (i.warn ? " warn" : "");
			const left = document.createElement("div");
			const n = document.createElement("div");
			n.textContent = i.name;
			left.append(n);
			const sub = [this.cat === "All" ? i.cat : "", i.sub].filter(Boolean).join(" · ");
			if (sub) {
				const s = document.createElement("div");
				s.className = "picker-sub";
				s.textContent = sub;
				left.append(s);
			}
			r.append(left);
			if (i.mark) {
				const m = document.createElement("span");
				m.className = "picker-mark";
				m.textContent = i.mark;
				r.append(m);
			}
			r.addEventListener("click", () => {
				this.set(i.id);
				this.toggle(false);
				this.o.onPick(i.id);
			});
			this.list.append(r);
		}
		if (!rows.length) {
			const e = document.createElement("div");
			e.className = "picker-empty";
			e.textContent = "Nothing matches.";
			this.list.append(e);
		}
	}
}
Picker.all = [];                      // opening one picker closes the others

// Shared styles, injected once so each panel only needs <script src="picker.js">.
(() => {
	const css = `
.picker { position: relative; min-width: 0; }
.picker-btn { width: 100%; min-width: 0; display: flex; justify-content: space-between; align-items: center; gap: 6px;
  background: #3d3d3d; color: #e8e8e8; border: 1px solid #555; border-radius: 3px; padding: 4px 6px;
  font: inherit; text-align: left; cursor: pointer; }
.picker-btn.warn span:first-child { color: #ffb000; }
.picker-btn > span:first-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.picker-btn-cat { color: #8a8a8a; font-size: 11px; white-space: nowrap; }
.picker-panel { display: none; margin-top: 4px; border: 1px solid #555; border-radius: 3px; background: #262626; padding: 6px; }
.picker-panel.on { display: block; }
.picker-panel input { width: 100%; box-sizing: border-box; background: #3d3d3d; color: #e8e8e8; border: 1px solid #555;
  border-radius: 3px; padding: 4px 6px; font: inherit; }
.picker-cats { display: flex; flex-wrap: wrap; gap: 4px; margin: 6px 0; }
.picker-cats button { background: transparent; color: #b8b8b8; border: 1px solid #555; border-radius: 10px;
  padding: 1px 8px; font: inherit; font-size: 11px; cursor: pointer; }
.picker-cats button.on { background: #3cff6e; color: #0b2a14; border-color: #3cff6e; }
.picker-list { max-height: 210px; overflow-y: auto; }
.picker-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 4px 6px;
  border-radius: 3px; cursor: pointer; }
.picker-row > div { min-width: 0; }
.picker-row > div > div { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.picker-row:hover { background: #3a3a3a; }
.picker-row.sel { background: #24452d; }
.picker-row.warn > div > div:first-child { color: #ffb000; }
.picker-sub { font-size: 10.5px; color: #8a8a8a; font-family: Consolas, monospace; }
.picker-mark { font-size: 11px; color: #9a9a9a; white-space: nowrap; }
.picker-empty { color: #8a8a8a; padding: 6px; }`;
	const s = document.createElement("style");
	s.textContent = css;
	document.head.append(s);
})();
