import fs from "node:fs";
import path from "node:path";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const nmDir = path.resolve(__dirname, "../pot-provider/server/node_modules");

const { Innertube, Platform } = await import(
  pathToFileURL(path.join(nmDir, "youtubei.js/dist/src/platform/node.js")).href
);
const { SabrStream } = await import(
  pathToFileURL(path.join(nmDir, "googlevideo/dist/src/exports/sabr-stream.js")).href
);
const { buildSabrFormat } = await import(
  pathToFileURL(path.join(nmDir, "googlevideo/dist/src/exports/utils.js")).href
);

Platform.shim.eval = async (data, env) => {
  const properties = [];
  if (env.n) properties.push(`n: exportedVars.nFunction(${JSON.stringify(env.n)})`);
  if (env.sig) properties.push(`sig: exportedVars.sigFunction(${JSON.stringify(env.sig)})`);
  const code = `${data.output}\nreturn { ${properties.join(", ")} }`;
  return new Function(code)();
};

function loadCookieHeader(cookiesPath) {
  if (!cookiesPath || !fs.existsSync(cookiesPath)) return undefined;
  const raw = fs.readFileSync(cookiesPath, "utf8");
  const pairs = [];
  for (const line of raw.split(/\r?\n/)) {
    if (!line) continue;
    if (line.startsWith("#") && !line.startsWith("#HttpOnly_")) continue;
    const clean = line.startsWith("#HttpOnly_") ? line.slice(10) : line;
    const parts = clean.split("\t");
    if (parts.length >= 7 && parts[0].includes("youtube.com")) {
      pairs.push(`${parts[5]}=${parts[6]}`);
    }
  }
  return pairs.length ? pairs.join("; ") : undefined;
}

const [, , videoId, videoItag, audioItag, videoOut, audioOut, cookiesPath = "", poToken = ""] = process.argv;
if (!videoId || !videoItag || !audioItag || !videoOut || !audioOut) {
  console.error("Usage: node node_sabr.mjs <videoId> <videoItag> <audioItag> <videoOut> <audioOut> [cookiesPath] [poToken]");
  process.exit(2);
}

const cookie = loadCookieHeader(cookiesPath);
const opts = {};
if (cookie) opts.cookie = cookie;
if (poToken) opts.po_token = poToken;

const yt = await Innertube.create(opts);
const info = await yt.getBasicInfo(videoId);
const status = info.playability_status?.status;
if (status && status !== "OK") {
  throw new Error(`视频不可播: ${info.playability_status?.reason || status}`);
}

const rawSabrUrl = info.streaming_data?.server_abr_streaming_url;
const ustreamerCfg =
  info.player_config?.media_common_config?.media_ustreamer_request_config?.video_playback_ustreamer_config;
if (!rawSabrUrl || !ustreamerCfg) {
  throw new Error("页面未返回 SABR 流参数 (serverAbrStreamingUrl / ustreamerConfig)");
}

const sabrUrl = await yt.session.player.decipher(rawSabrUrl);
const sabr = new SabrStream({
  videoId,
  serverAbrStreamingUrl: sabrUrl,
  videoPlaybackUstreamerConfig: ustreamerCfg,
  ...(poToken ? { poToken } : {}),
  clientInfo: {
    clientName: 1,
    clientVersion: yt.session.context.client.clientVersion,
  },
  formats: (info.streaming_data?.adaptive_formats || []).map(buildSabrFormat),
  fetchFunction: (input, init) =>
    fetch(input, {
      ...init,
      headers: {
        ...(init?.headers || {}),
        ...(cookie ? { Cookie: cookie } : {}),
      },
    }),
});

sabr.on("error", (err) => {
  console.error("[SABR error]", err?.message || err);
});

const { videoStream, audioStream } = await sabr.start({
  videoFormat: Number(videoItag),
  audioFormat: Number(audioItag),
});

await Promise.all([
  pipeline(Readable.fromWeb(videoStream), fs.createWriteStream(videoOut)),
  pipeline(Readable.fromWeb(audioStream), fs.createWriteStream(audioOut)),
]);
