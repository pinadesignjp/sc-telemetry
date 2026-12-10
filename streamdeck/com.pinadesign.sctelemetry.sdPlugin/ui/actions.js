// Shared parts of the SC Telemetry settings panels:
//   Panel      - the Stream Deck connection (load / save settings) and the bridge's catalog
//   ActionRows - the Tap and Hold rows: a picker of game actions, custom keys, or a typed action name
// Needs picker.js first.

const BRIDGE_URL = "ws://127.0.0.1:8765";
const CUSTOM = "__custom__";
const TYPED = "__typed__";
const LENGTHS = [["", "tap"], ["700", "long 0.7 s"], ["1500", "long 1.5 s"], ["3000", "long 3 s"]];

const Panel = {
	sd: null, uuid: null, catalog: null,

	save(settings) {
		if (this.sd && this.sd.readyState === 1)
			this.sd.send(JSON.stringify({ event: "setSettings", context: this.uuid, payload: settings }));
	},

	// onSettings(settings) when Stream Deck sends them; onCatalog() once the bridge answered
	connect(port, uuid, registerEvent, actionInfo, onSettings, onCatalog) {
		this.uuid = uuid;
		let s = {};
		try { s = JSON.parse(actionInfo).payload.settings || {}; } catch { s = {}; }
		this.onSettings = onSettings;
		this.onCatalog = onCatalog;
		this.sd = new WebSocket("ws://127.0.0.1:" + port);
		this.sd.onopen = () => this.sd.send(JSON.stringify({ event: registerEvent, uuid }));
		this.sd.onmessage = (ev) => {
			let m; try { m = JSON.parse(ev.data); } catch { return; }
			if (m.event === "didReceiveSettings") onSettings(m.payload.settings || {});
		};
		onSettings(s);
		this.loadCatalog();
	},

	loadCatalog() {
		const status = document.getElementById("status");
		let ws;
		const retry = () => {
			if (this.catalog) return;
			status.textContent = "bridge not running — start it to edit this key";
			status.className = "status bad";
			setTimeout(() => this.loadCatalog(), 2000);
		};
		try { ws = new WebSocket(BRIDGE_URL); } catch { return retry(); }
		ws.onopen = () => ws.send(JSON.stringify({ catalog: 1 }));
		ws.onmessage = (ev) => {
			let m; try { m = JSON.parse(ev.data); } catch { return; }
			if (!m.catalog) return;
			this.catalog = m.catalog;
			status.textContent = "bridge connected";
			status.className = "status";
			this.onCatalog();
			ws.close();
		};
		ws.onerror = retry;
	},
};

class ActionRows {
	// el: container; onChange(): something changed; opts.hold: show the Hold row (default true)
	constructor(el, onChange, opts = {}) {
		this.el = el;
		this.onChange = onChange;
		this.showHold = opts.hold !== false;
		this.rows = {};
		el.innerHTML = "";
		for (const id of ["tap", "hold"]) this.rows[id] = this.makeRow(id);
		this.help = this.note("Keys as in SC's keybind files: a–z, 0–9, f1–f12, space, enter, tab, lalt / ralt, " +
			"lctrl / rctrl, lshift / rshift, np_0–np_9 … joined with +, e.g. lalt+n, rctrl+f5 (spaces don't matter). " +
			"Long = the key is held down in game (for actions SC only triggers on a long press).");
		this.help.style.display = "none";
		this.holdNote = this.note("");
		this.setHoldVisible(this.showHold);
	}

	note(text) {
		const n = document.createElement("div");
		n.className = "note";
		n.textContent = text;
		this.el.append(n);
		return n;
	}

	makeRow(id) {
		const row = document.createElement("div");
		row.className = "row";
		const label = document.createElement("label");
		label.textContent = id === "tap" ? "Tap" : "Hold";
		const pick = document.createElement("div");
		row.append(label, pick);

		const custom = document.createElement("div");
		custom.className = "row custom";
		custom.innerHTML = `<label>Keys</label><div style="display:grid;grid-template-columns:1fr 92px;gap:6px">
			<input placeholder="e.g. lalt+n" /><select></select></div>`;
		const keysIn = custom.querySelector("input");
		const len = custom.querySelector("select");
		for (const [v, t] of LENGTHS) { const o = document.createElement("option"); o.value = v; o.textContent = t; len.append(o); }

		const typed = document.createElement("div");
		typed.className = "row custom";
		typed.innerHTML = `<label>Action</label><div><input placeholder="game action name, e.g. v_lights"
			style="font-family:Consolas,monospace" /><div class="note" style="margin:3px 0 0"></div></div>`;
		const typedIn = typed.querySelector("input");
		const typedMsg = typed.querySelector(".note");

		this.el.append(row, custom, typed);
		const r = { row, custom, keysIn, len, typed, typedIn, typedMsg, picker: null, pickEl: pick, mode: "" };
		keysIn.addEventListener("input", () => { this.check(id); this.onChange(); });
		len.addEventListener("change", () => this.onChange());
		typedIn.addEventListener("input", () => { this.check(id); this.onChange(); });
		return r;
	}

	setHoldVisible(on) {
		this.showHold = on;
		const r = this.rows.hold;
		r.row.style.display = on ? "" : "none";
		if (!on) { r.custom.classList.remove("on"); r.typed.classList.remove("on"); }
		this.updateHoldNote();
	}

	updateHoldNote(text) {
		const c = Panel.catalog;
		this.holdNote.textContent = text ?? (this.showHold
			? `Hold = pressed for ${c ? c.hold_s ?? 0.45 : 0.45} s or longer. With no hold action, tap fires as soon as the key goes down.`
			: "");
		this.holdNote.style.display = this.holdNote.textContent ? "" : "none";
	}

	items() {
		const c = Panel.catalog;
		return (c ? c.actions : []).map((a) => ({
			id: a.id, name: a.name, cat: a.category || "Actions", sub: a.id,
			mark: a.source === "game" ? "game action" : a.keys, warn: !a.bound,
		}));
	}

	render(settings) {
		this.last = settings;
		if (!Panel.catalog) return;
		const extras = [{ id: "", name: "— nothing —" }, { id: CUSTOM, name: "Custom keys…" },
			{ id: TYPED, name: "Type a game action name…" }];
		const known = new Set(Panel.catalog.actions.map((a) => a.id));
		for (const id of ["tap", "hold"]) {
			const r = this.rows[id];
			const cur = settings[id] || "";
			let pickVal = cur;
			r.keysIn.value = ""; r.len.value = ""; r.typedIn.value = "";
			if (cur.startsWith("key:")) {
				pickVal = CUSTOM;
				const [k, ms] = cur.slice(4).split("@");
				r.keysIn.value = k; r.len.value = ms || "";
			} else if (cur && !known.has(cur)) {
				pickVal = TYPED;
				r.typedIn.value = cur;
			}
			if (!r.picker) {
				r.picker = new Picker(r.pickEl, { items: this.items(), extras, value: pickVal, placeholder: "Search actions",
					onPick: () => { this.show(id); this.check(id); this.onChange(); } });
			} else {
				r.picker.setItems(this.items());
				r.picker.set(pickVal);
			}
			this.show(id);
			this.check(id);
		}
		this.updateHoldNote();
	}

	show(id) {
		const r = this.rows[id];
		const visible = id === "tap" || this.showHold;
		const v = r.picker ? r.picker.o.value : "";
		r.custom.classList.toggle("on", visible && v === CUSTOM);
		r.typed.classList.toggle("on", visible && v === TYPED);
		const anyCustom = ["tap", "hold"].some((k) => this.rows[k].picker && this.rows[k].picker.o.value === CUSTOM
			&& (k === "tap" || this.showHold));
		this.help.style.display = anyCustom ? "" : "none";
	}

	validKeys(text) {
		const c = Panel.catalog;
		if (!c.keynames || !c.keynames.length) return !!text.trim();   // older bridge: let it decide
		const names = new Set(c.keynames);
		const mods = new Set(["lalt", "ralt", "lctrl", "rctrl", "lshift", "rshift"]);
		const parts = text.replace(/\s+/g, "").toLowerCase().split("+").filter(Boolean);   // spaces are ignored
		if (!parts.length || !parts.every((p) => names.has(p))) return false;
		return parts.filter((p) => !mods.has(p)).length <= 1;
	}

	check(id) {
		const r = this.rows[id];
		r.keysIn.classList.toggle("bad", !!r.keysIn.value && !this.validKeys(r.keysIn.value));
		const t = r.typedIn.value.trim();
		const known = Panel.catalog && Panel.catalog.actions.some((a) => a.id === t);
		r.typedMsg.textContent = !t ? "Saved as you type it. Checked against the game's list once 5.0 provides one."
			: known ? "Known action — you can also pick it from the list."
			: "Not in the list this bridge knows. Saved anyway; the Alerts key says UNKNOWN ACTION if it doesn't work.";
		r.typedMsg.style.color = t && !known ? "#ffb000" : "";
	}

	value(id) {
		const r = this.rows[id];
		if (id === "hold" && !this.showHold) return "";
		if (!r.picker) return (this.last || {})[id] || "";   // no catalog yet: keep what was saved
		const v = r.picker.o.value;
		if (v === CUSTOM) {
			const k = r.keysIn.value.replace(/\s+/g, "").toLowerCase();
			if (!k || !this.validKeys(k)) return "";        // not saved until it's a real key combo
			return "key:" + k + (r.len.value ? "@" + r.len.value : "");
		}
		if (v === TYPED) return r.typedIn.value.trim();
		return v;
	}
}
