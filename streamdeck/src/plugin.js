// SC Telemetry - Stream Deck plugin (thin terminal for the SC telemetry bridge).
// The bridge decides what every key shows; this plugin only reports which keys are on screen,
// forwards presses, and paints the faces it is sent. Protocol: see bridge\deck.py.
import streamDeck, { SingletonAction } from "@elgato/streamdeck";

const BRIDGE_URL = "ws://127.0.0.1:8765";
const PROTO = 2;
const PLUGIN_VERSION = "0.3.0";
const RETRY_MS = 2000;

const log = streamDeck.logger;
const keys = new Map();          // context id -> { action, settings, coords }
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
	send({ deck: "appear", ctx: id, settings: k.settings, coords: k.coords ?? null });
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
			if (k) k.action.setImage(svgUrl(msg.svg)).catch(() => {});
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
		if (wasUp) {
			log.info("bridge disconnected");
			paintAll(OFFLINE);              // keys that appear while offline paint themselves
		}
		setTimeout(connect, RETRY_MS);
	};
	ws.addEventListener("close", lost);
	ws.addEventListener("error", lost);
}

// ---------------------------------------------------------------- the one action: "SC Key"
class ScKey extends SingletonAction {
	manifestId = "com.pinadesign.sctelemetry.key";

	onWillAppear(ev) {
		const coords = ev.action.isKey() ? ev.action.coordinates : undefined;
		const k = { action: ev.action, settings: ev.payload.settings ?? {}, coords };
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

streamDeck.actions.registerAction(new ScKey());
streamDeck.connect();
connect();
