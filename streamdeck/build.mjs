// Bundles src/plugin.js into the plugin folder. Same on Windows, macOS and Linux.
import { build } from "esbuild";

await build({
	entryPoints: ["src/plugin.js"],
	bundle: true,
	minify: true,
	platform: "node",
	format: "esm",
	target: "node24",
	// the Elgato SDK pulls in CommonJS code; this gives it the require() it expects inside an ES module
	banner: { js: "import{createRequire}from'module';const require=createRequire(import.meta.url);" },
	outfile: "com.pinadesign.sctelemetry.sdPlugin/bin/plugin.js",
	logLevel: "warning",
});
