import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ytJsEntry = pathToFileURL(
  path.resolve(__dirname, "../pot-provider/server/node_modules/youtubei.js/dist/src/platform/node.js")
).href;

const { Innertube, Platform } = await import(ytJsEntry);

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

const [, , videoId, cookiesPath = "", poToken = ""] = process.argv;
if (!videoId) {
  console.error("Usage: node node_extract.mjs <videoId> [cookiesPath] [poToken]");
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
  const reason = info.playability_status?.reason || status;
  throw new Error(`视频不可播: ${reason}`);
}

const sd = info.streaming_data;
const rawFormats = [...(sd?.formats || []), ...(sd?.adaptive_formats || [])];
const formats = [];
const seenItags = new Set();

for (const rf of rawFormats) {
  let url = "";
  try {
    url = await rf.decipher(yt.session.player);
  } catch {
    continue;
  }
  if (!url) continue;
  const mime = rf.mime_type || "";
  seenItags.add(rf.itag);
  formats.push({
    itag: rf.itag,
    mime_type: mime,
    height: rf.height ?? null,
    fps: rf.fps ?? null,
    bitrate: rf.bitrate || 0,
    content_length: rf.content_length ? Number(rf.content_length) : null,
    url,
    has_video: Boolean(rf.has_video ?? mime.includes("video")),
    has_audio: Boolean(rf.has_audio ?? mime.includes("audio")),
    is_sabr: false,
  });
}

// 若存在 SABR 流地址, 把没有直连 URL 的自适应高清轨标为 is_sabr: true
const hasSabr = Boolean(
  sd?.server_abr_streaming_url &&
    info.player_config?.media_common_config?.media_ustreamer_request_config?.video_playback_ustreamer_config
);
if (hasSabr) {
  for (const rf of sd?.adaptive_formats || []) {
    if (seenItags.has(rf.itag)) continue;
    const mime = rf.mime_type || "";
    formats.push({
      itag: rf.itag,
      mime_type: mime,
      height: rf.height ?? null,
      fps: rf.fps ?? null,
      bitrate: rf.bitrate || 0,
      content_length: rf.content_length ? Number(rf.content_length) : null,
      url: "",
      has_video: Boolean(rf.has_video ?? mime.includes("video")),
      has_audio: Boolean(rf.has_audio ?? mime.includes("audio")),
      is_sabr: true,
    });
  }
}

const details = info.basic_info || {};
process.stdout.write(
  JSON.stringify({
    video_id: details.id || videoId,
    title: details.title || "video",
    duration: Number(details.duration || 0),
    formats,
  })
);
