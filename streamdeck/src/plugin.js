// SC Telemetry - Stream Deck plugin (thin terminal for the SC telemetry bridge).
// The bridge decides what every key shows; this plugin only reports which keys are on screen,
// forwards presses, and paints the faces it is sent. Protocol: see bridge\deck.py.
// Actions: SC Key (the bridge draws the face), SC Icon (the user's own two images; the bridge only says
// which state to show) and SC Auto Page (shows where the player is and flips the pages of the profile
// that ships with the plugin: flight / on foot / turret).
import streamDeck, { SingletonAction } from "@elgato/streamdeck";

const BRIDGE_URL = "ws://127.0.0.1:8765";
const PROTO = 3;
const PLUGIN_VERSION = "0.6.0";
const RETRY_MS = 2000;

const log = streamDeck.logger;
const keys = new Map();          // context id -> { action, settings, coords, kind: "key" | "icon" }
const isIcon = (k) => k.kind === "icon";
let ws = null;
let bridgeUp = false;            // websocket open AND bridge said hello
let mismatch = false;

// ---------------------------------------------------------------- faces drawn by the plugin itself
function svgUrl(svg) {
	return "data:image/svg+xml;charset=utf8," + encodeURIComponent(svg);
}

function messageFace(top, bottom, color) {
	// full-bleed alert colour with black text, same as the bridge's status faces (no box: keys are rounded)
	const t = (y, s) =>
		`<text x="72" y="${y}" fill="#000" font-family="Consolas, 'Courier New', monospace" font-size="26" font-weight="900" text-anchor="middle">${s}</text>`;
	return svgUrl(
		`<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144"><rect width="144" height="144" fill="${color}"/>` +
		t(68, top) + t(100, bottom) + `</svg>`
	);
}

const OFFLINE = messageFace("BRIDGE", "OFFLINE", "#ffb000");
const UPDATE = messageFace("UPDATE", "BRIDGE", "#ff4040");
const BLANK = svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144"><rect width="144" height="144" fill="#000"/></svg>`);

// Only keys set to show Alerts shout about the bridge; every other key just goes dark.
const isAlertKey = (k) => (k.settings ?? {}).field === "alerts";

function paint(k, image) {
	if (isIcon(k)) return;                      // icon keys keep the user's images, whatever happens
	k.action.setImage(isAlertKey(k) ? image : BLANK).catch(() => {});
}

function paintAll(image) {
	for (const k of keys.values()) paint(k, image);
}

// ---------------------------------------------------------------- bridge connection
function send(obj) {
	if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj));
}

function appear(id, k) {
	send({ deck: "appear", ctx: id, settings: k.settings, coords: k.coords ?? null, kind: k.kind });
}

function connect() {
	try {
		ws = new WebSocket(BRIDGE_URL);
	} catch (e) {
		setTimeout(connect, RETRY_MS);
		return;
	}
	ws.addEventListener("open", () => {
		send({ hello: "streamdeck", v: PROTO, plugin: PLUGIN_VERSION });
	});
	ws.addEventListener("message", (ev) => {
		let msg;
		try {
			msg = JSON.parse(ev.data);
		} catch {
			return;
		}
		if (msg.hello === "bridge") {
			bridgeUp = true;
			mismatch = msg.v < PROTO;        // an older bridge: it can't do key down/up
			log.info(`bridge ${msg.bridge ?? "?"} connected (protocol v${msg.v}, plugin ${PLUGIN_VERSION} v${PROTO})`);
			if (mismatch) {
				paintAll(UPDATE);
				return;
			}
			for (const [id, k] of keys) appear(id, k);
		} else if (msg.deck === "face" && !mismatch) {
			const k = keys.get(msg.ctx);
			if (k && k.kind === "key") k.action.setImage(svgUrl(msg.svg)).catch(() => {});
		} else if (msg.deck === "situation") {
			onSituation(msg.situation ?? null);
		} else if (msg.deck === "state" && !mismatch) {
			const k = keys.get(msg.ctx);
			if (k && isIcon(k)) setIconState(k, Number(msg.state) || 0, msg.title ?? "");
		}
		// anything else (acks, the raw frame the bridge sends before our hello) is ignored:
		// press feedback is drawn by the bridge as part of the key face
	});
	// Node's WebSocket may fire only "error" (no "close") when the bridge isn't running,
	// so either event ends this socket and schedules exactly one retry.
	const me = ws;
	const lost = () => {
		if (ws !== me) return;              // already handled for this socket
		const wasUp = bridgeUp;
		bridgeUp = false;
		ws = null;
		try {
			me.close();
		} catch {}
		onSituation(null);                  // no bridge: we don't know where the player is
		if (wasUp) {
			log.info("bridge disconnected");
			paintAll(OFFLINE);              // keys that appear while offline paint themselves
		}
		setTimeout(connect, RETRY_MS);
	};
	ws.addEventListener("close", lost);
	ws.addEventListener("error", lost);
}

function setIconState(k, n, title) {
	k.action.setState(n).catch(() => {});
	// text over the icon while gear / VTOL moves. Stream Deck only lets a plugin set the title when the
	// user hasn't typed their own, and undefined puts the (empty) manifest title back.
	if (title) {
		k.action.setTitle(title).catch(() => {});
		k.titled = true;
	} else if (k.titled) {
		k.action.setTitle(undefined).catch(() => {});
		k.titled = false;
	}
	// a press-toggle icon remembers its state, so it survives restarts (only saved when it changed)
	if ((k.settings.mode ?? "field") === "toggle" && Number(k.settings.toggled ?? 0) !== n) {
		k.settings = { ...k.settings, toggled: n };
		k.action.setSettings(k.settings).catch(() => {});
	}
}

// ---------------------------------------------------------------- the actions
class ScKey extends SingletonAction {
	manifestId = "com.pinadesign.sctelemetry.key";
	kind = "key";

	onWillAppear(ev) {
		const coords = ev.action.isKey() ? ev.action.coordinates : undefined;
		const k = { action: ev.action, settings: ev.payload.settings ?? {}, coords, kind: this.kind };
		keys.set(ev.action.id, k);
		if (!bridgeUp) {
			paint(k, OFFLINE);
		} else if (mismatch) {
			paint(k, UPDATE);
		} else {
			appear(ev.action.id, k);
		}
	}

	onWillDisappear(ev) {
		keys.delete(ev.action.id);
		send({ deck: "disappear", ctx: ev.action.id });
	}

	onDidReceiveSettings(ev) {
		const k = keys.get(ev.action.id);
		if (!k) return;
		k.settings = ev.payload.settings ?? {};
		if (!bridgeUp) paint(k, OFFLINE);
		else if (mismatch) paint(k, UPDATE);
		else appear(ev.action.id, k);
	}

	onKeyDown(ev) {
		if (bridgeUp && !mismatch) send({ deck: "down", ctx: ev.action.id });   // the bridge decides tap vs hold
	}

	onKeyUp(ev) {
		if (bridgeUp && !mismatch) send({ deck: "up", ctx: ev.action.id });
	}
}

// SC Icon: same keys, presses and settings flow; only the picture is the user's own (two states)
class ScIcon extends ScKey {
	manifestId = "com.pinadesign.sctelemetry.icon";
	kind = "icon";
}

// ---------------------------------------------------------------- automatic pages
// Stream Deck only lets a plugin switch to profiles that ship with it (manifest "Profiles"), one per
// device type. Pages are switched only on a device where an Auto Page key is showing right now, so a
// user on another profile (Discord, OBS...) is never pulled back into the SC profile.
const PROFILES = { 2: "profiles/SC Telemetry XL" };  // DeviceType -> manifest Profiles "Name" (path, no extension; 2 = XL)
const SITUATIONS = { flight: "FLIGHT", foot: "ON FOOT", gunner: "TURRET" };
const autoKeys = new Map();                         // context id -> action
let situation = null;                               // last situation from the bridge
let lastSwitched = null;                            // situation we last switched pages for
let pageCfg = { auto: true, pages: { flight: 1, foot: 2, gunner: 3 } };

function loadPageCfg(s) {
	const p = (s && s.pages) || {};
	const n = (v, d) => (Number.isInteger(Number(v)) && Number(v) >= 1 && Number(v) <= 10 ? Number(v) : d);
	pageCfg = { auto: s && s.auto !== undefined ? !!s.auto : true,
		pages: { flight: n(p.flight, 1), foot: n(p.foot, 2), gunner: n(p.gunner, 3) } };
}

// manual = this deck type has no bundled profile: the key shows where you are, but never switches pages
function autoFace(manual = false) {
	const on = pageCfg.auto && !manual;
	const name = situation ? SITUATIONS[situation] : "— —";
	const size = name.length >= 6 ? 27 : 34;        // FLIGHT, TURRET, ON FOOT fit with a margin
	const col = !situation ? "#4a5a4e" : on ? "#3cff6e" : "#e6efe8";
	const foot = manual ? "MANUAL" : on ? "AUTO ON" : "AUTO OFF";
	const font = "'Bahnschrift SemiCondensed', Bahnschrift, 'Arial Narrow', sans-serif";
	const t = (y, txt, sz, fill, w = 600, ls = 0) =>
		`<text x="72" y="${y}" fill="${fill}" font-family="${font}" font-size="${sz}" font-weight="${w}" letter-spacing="${ls}" text-anchor="middle">${txt}</text>`;
	return svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="144" height="144" viewBox="0 0 144 144"><rect width="144" height="144" fill="#000"/>` +
		t(30, "AUTO PAGE", 17, "#9fb8a4", 600, 1.5) + t(84, name, size, col, 700) +
		t(124, foot, 16, on ? "#3cff6e" : "#4a5a4e", 600, 1) + `</svg>`);
}

const isManual = (action) => !PROFILES[action.device.type];

function drawAutoKeys() {
	for (const a of autoKeys.values()) a.setImage(autoFace(isManual(a))).catch(() => {});
}

function onSituation(sit) {
	if (sit === situation) return;
	situation = sit;
	drawAutoKeys();
	if (!sit || !pageCfg.auto || sit === lastSwitched) return;
	lastSwitched = sit;                             // only on change: a page picked by hand is kept
	const page = pageCfg.pages[sit] - 1;            // Stream Deck counts pages from 0
	const devices = new Map();
	for (const a of autoKeys.values()) devices.set(a.device.id, a.device);
	for (const d of devices.values()) {
		const profile = PROFILES[d.type];
		if (!profile) continue;                     // no bundled layout for this device type: no auto pages
		streamDeck.profiles.switchToProfile(d.id, profile, page).catch((e) => log.warn(`page switch failed: ${e}`));
		log.info(`${SITUATIONS[sit]}: page ${page + 1} on ${d.name}`);
	}
}

class ScAutoPage extends SingletonAction {
	manifestId = "com.pinadesign.sctelemetry.autopage";

	onWillAppear(ev) {
		autoKeys.set(ev.action.id, ev.action);
		ev.action.setImage(autoFace(isManual(ev.action))).catch(() => {});
	}

	onWillDisappear(ev) {
		autoKeys.delete(ev.action.id);
	}

	async onKeyDown(ev) {
		if (isManual(ev.action)) return;             // no bundled profile for this deck: nothing to switch
		pageCfg.auto = !pageCfg.auto;
		if (pageCfg.auto) lastSwitched = null;      // turning it back on jumps to the current situation
		await streamDeck.settings.setGlobalSettings(pageCfg).catch(() => {});
		drawAutoKeys();
		if (pageCfg.auto && situation) { const s = situation; situation = null; onSituation(s); }
	}
}

streamDeck.settings.onDidReceiveGlobalSettings((ev) => { loadPageCfg(ev.settings); drawAutoKeys(); });
streamDeck.settings.getGlobalSettings().then((s) => { loadPageCfg(s); drawAutoKeys(); }).catch(() => {});

streamDeck.actions.registerAction(new ScKey());
streamDeck.actions.registerAction(new ScIcon());
streamDeck.actions.registerAction(new ScAutoPage());
streamDeck.connect();
connect();
