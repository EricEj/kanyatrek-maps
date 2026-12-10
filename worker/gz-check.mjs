// Self-check: gzipped grids report their unpacked size and are served with Content-Encoding: gzip.
import assert from "node:assert";
import { gzipSync, gunzipSync } from "node:zlib";
const worker = (await import("./index.js")).default;
const raw = Buffer.alloc(5000, 7), gz = gzipSync(raw);
const objs = {
  "regions/r1/manifest.json": { size: 10, body: "{}" },
  "regions/r1/elevation.bin": { size: gz.length, body: gz, httpMetadata: { contentEncoding: "gzip" }, customMetadata: { raw: String(raw.length) } },
  "regions/r1/map.pmtiles": { size: 3, body: "abc" },
};
const BUCKET = {
  list: async ({ prefix, include }) => ({ truncated: false, objects: Object.entries(objs).filter(([k]) => k.startsWith(prefix))
    .map(([key, o]) => ({ key, size: o.size, ...(include?.includes("customMetadata") ? { customMetadata: o.customMetadata } : {}) })) }),
  get: async (k) => objs[k] ?? null,
};
const env = { BUCKET, KV: { get: async () => null } };
const st = await (await worker.fetch(new Request("https://x/status/r1"), env)).json();
assert.equal(st.status, "ready");
assert.equal(st.files.find((f) => f.path === "elevation.bin").size, 5000);
assert.equal(st.files.find((f) => f.path === "map.pmtiles").size, 3);
const r = await worker.fetch(new Request("https://x/file/r1/elevation.bin"), env);
assert.equal(r.headers.get("content-encoding"), "gzip");
assert.equal(gunzipSync(Buffer.from(await r.arrayBuffer())).length, 5000);
assert.equal((await worker.fetch(new Request("https://x/file/r1/map.pmtiles"), env)).headers.get("content-encoding"), null);
console.log("gz self-check passed");
