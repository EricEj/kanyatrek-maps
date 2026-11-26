/**
 * Map downloads helper. The app talks only to this; it holds the GitHub token, starts the build
 * robot, says how a build is going and serves the finished files from R2.
 *
 *   POST /build  {bbox:[w,s,e,n], phone}  -> {id, status: ready|building|failed, files?}
 *   GET  /status/:id                      -> same
 *   GET  /file/:id/<path>                 -> the file
 *   PUT/POST /upload/:id/<path>           -> build robot only (GitHub sign-in token, no stored keys)
 *
 * Areas are snapped to 0.05° so the same area asked twice is the same region (built once,
 * then downloaded instantly by everyone).
 */
const SNAP = 0.05, MAX_DEG2 = 1.5, STALE_MS = 5 * 3600e3;

const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json" } });
const snap = (v, up) => Math.round((up ? Math.ceil(v / SNAP - 1e-9) : Math.floor(v / SNAP + 1e-9)) * SNAP * 100) / 100;
const part = (v, pos, neg) => `${Math.round(Math.abs(v) * 100)}${v >= 0 ? pos : neg}`;

export function regionId([w, s, e, n]) {
  return `${part(w, "e", "w")}${part(s, "n", "s")}-${part(e, "e", "w")}${part(n, "n", "s")}`;
}

export function snapBox(b) {
  if (!Array.isArray(b) || b.length !== 4 || !b.every(Number.isFinite)) return null;
  const [w, s, e, n] = [snap(b[0], false), snap(b[1], false), snap(b[2], true), snap(b[3], true)];
  if (!(w >= -180 && e <= 180 && s >= -85 && n <= 85 && w < e && s < n)) return null;
  if ((e - w) * (n - s) > MAX_DEG2) return null;
  return [w, s, e, n];
}

async function status(env, id) {
  const list = await env.BUCKET.list({ prefix: `regions/${id}/` });
  const keys = list.objects.map((o) => o.key.slice(`regions/${id}/`.length));
  if (keys.includes("manifest.json")) {
    let all = list.objects, cur = list;
    while (cur.truncated) { cur = await env.BUCKET.list({ prefix: `regions/${id}/`, cursor: cur.cursor }); all = all.concat(cur.objects); }
    const files = all.map((o) => ({ path: o.key.slice(`regions/${id}/`.length), size: o.size }));
    return { id, status: "ready", files: files.filter((f) => f.path !== "failed") }; // left by an earlier try
  }
  if (keys.includes("failed")) return { id, status: "failed" };
  const started = Number(await env.KV.get(`started:${id}`)) || 0;
  if (Date.now() - started < STALE_MS) return { id, status: "building", started };
  return { id, status: "none" };
}

async function count(env, key, max, ttlDays = 2) {
  const n = Number(await env.KV.get(key)) || 0;
  if (n >= max) return false;
  await env.KV.put(key, String(n + 1), ttlDays ? { expirationTtl: ttlDays * 86400 } : undefined);
  return true;
}

async function build(req, env) {
  let body;
  try { body = await req.json(); } catch { return json({ error: "bad request" }, 400); }
  const box = snapBox(body?.bbox);
  if (!box) return json({ error: "That area is too big or not valid. Mark a smaller area (about 120 × 120 km at most)." }, 400);
  const id = regionId(box);
  const st = await status(env, id);
  if (st.status === "ready" || st.status === "building") return json(st);
  const day = new Date().toISOString().slice(0, 10);
  const phone = String(body.phone ?? "").replace(/[^a-zA-Z0-9-]/g, "").slice(0, 64) || req.headers.get("cf-connecting-ip") || "?";
  if (!(await count(env, `day:${day}:phone:${phone}`, Number(env.MAX_BUILDS_PER_PHONE))))
    return json({ error: "You've asked for the most new maps for today. Try again tomorrow." }, 429);
  if (!(await count(env, `day:${day}:all`, Number(env.MAX_BUILDS_PER_DAY))))
    return json({ error: "Too many new maps are being made today. Try again tomorrow." }, 429);
  // Free-plan guards: GitHub robot minutes per month, R2 storage (10 GB) for all maps ever made.
  if (!(await count(env, `month:${day.slice(0, 7)}:all`, Number(env.MAX_BUILDS_PER_MONTH), 40)))
    return json({ error: "The monthly limit for new maps is reached. Try again next month." }, 429);
  if (!(await count(env, "total", Number(env.MAX_REGIONS_TOTAL), 0)))
    return json({ error: "The map storage is full. New areas can't be made right now." }, 429);
  if (st.status === "failed") await env.BUCKET.delete(`regions/${id}/failed`);
  const r = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/build-region.yml/dispatches`, {
    method: "POST",
    headers: { authorization: `Bearer ${env.GITHUB_TOKEN}`, accept: "application/vnd.github+json", "user-agent": "kanyatrek-maps" },
    body: JSON.stringify({ ref: "main", inputs: { id, bbox: box.join(",") } }),
  });
  if (!r.ok) return json({ error: "Couldn't start making the map. Please try again later." }, 502);
  await env.KV.put(`started:${id}`, String(Date.now()), { expirationTtl: 86400 });
  return json({ id, status: "building", started: Date.now(), bbox: box });
}

// The build robot proves who it is with GitHub's own sign-in token (OIDC): only this repo's
// build-region workflow may upload, so no storage key is ever stored anywhere.
const GH_ISS = "https://token.actions.githubusercontent.com", AUD = "kanyatrek-maps";
const b64u = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const jwks = async () => (await (await fetch(`${GH_ISS}/.well-known/jwks`)).json()).keys;

export async function robotAllowed(auth, repo, keys = jwks, now = Date.now() / 1000) {
  const m = /^Bearer ([\w-]+)\.([\w-]+)\.([\w-]+)$/.exec(auth ?? "");
  if (!m) return false;
  try {
    const head = JSON.parse(new TextDecoder().decode(b64u(m[1])));
    const jwk = (await keys()).find((k) => k.kid === head.kid);
    if (head.alg !== "RS256" || !jwk) return false;
    const key = await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
    if (!(await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, b64u(m[3]), new TextEncoder().encode(`${m[1]}.${m[2]}`)))) return false;
    const c = JSON.parse(new TextDecoder().decode(b64u(m[2])));
    return c.iss === GH_ISS && c.aud === AUD && c.exp > now && c.nbf <= now + 60 && c.repository === repo &&
      String(c.workflow_ref).startsWith(`${repo}/.github/workflows/build-region.yml@`);
  } catch { return false; }
}

async function upload(req, env, id, path, q) {
  if (!(await robotAllowed(req.headers.get("authorization"), env.GITHUB_REPO))) return json({ error: "forbidden" }, 403);
  const key = `regions/${id}/${path}`;
  if (req.method === "PUT" && !q.has("uploadId")) { await env.BUCKET.put(key, req.body); return json({ ok: true }); }
  // Files over the 100 MB request limit go up in parts.
  if (req.method === "POST" && q.has("start")) return json({ uploadId: (await env.BUCKET.createMultipartUpload(key)).uploadId });
  const mp = env.BUCKET.resumeMultipartUpload(key, q.get("uploadId") ?? "");
  if (req.method === "PUT" && q.has("part")) return json(await mp.uploadPart(Number(q.get("part")), req.body));
  if (req.method === "POST" && q.has("complete")) { await mp.complete(await req.json()); return json({ ok: true }); }
  return json({ error: "bad request" }, 400);
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const p = url.pathname.split("/").filter(Boolean).map(decodeURIComponent);
    if (req.method === "POST" && p[0] === "build" && p.length === 1) return build(req, env);
    if (req.method === "GET" && p[0] === "status" && p.length === 2) return json(await status(env, p[1]));
    if ((p[0] === "file" || p[0] === "upload") && p.length >= 3 &&
        (p.some((x) => x === ".." || x === "." || x.includes("\\")) || !/^[0-9a-z-]+$/.test(p[1]))) return json({ error: "bad path" }, 400);
    if (p[0] === "upload" && p.length >= 3) return upload(req, env, p[1], p.slice(2).join("/"), url.searchParams);
    if (req.method === "GET" && p[0] === "file" && p.length >= 3) {
      const obj = await env.BUCKET.get(`regions/${p[1]}/${p.slice(2).join("/")}`);
      if (!obj) return json({ error: "not found" }, 404);
      return new Response(obj.body, { headers: { "content-length": String(obj.size), "cache-control": "public, max-age=86400" } });
    }
    return json({ error: "not found" }, 404);
  },
};
