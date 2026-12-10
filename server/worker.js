// Orbit Hop play-count server (Cloudflare Worker + KV).
// Server time decides refills; payments are confirmed server-side with Toss Payments.
const FREE_CAP = 5;                 // free plays held at most
const REFILL_MS = 30 * 60 * 1000;   // +1 free play every 30 minutes (server clock)
const PRODUCTS = { p10: { amount: 1000, plays: 10, name: 'Orbit Hop 10 plays' },
                   p40: { amount: 3000, plays: 40, name: 'Orbit Hop 40 plays' } };

const enc = new TextEncoder();
async function hmac(secret, msg) {
  const key = await crypto.subtle.importKey('raw', enc.encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const sig = await crypto.subtle.sign('HMAC', key, enc.encode(msg));
  return btoa(String.fromCharCode(...new Uint8Array(sig))).replace(/[+/=]/g, c => ({ '+': '-', '/': '_', '=': '' }[c]));
}
async function makeToken(env, id) { return id + '.' + await hmac(env.TOKEN_SECRET, id); }
async function readToken(env, token) {
  if (typeof token !== 'string' || !token.includes('.')) return null;
  const [id, sig] = token.split('.');
  return (await hmac(env.TOKEN_SECRET, id)) === sig ? id : null;
}
function refill(p, now) {
  if (p.free >= FREE_CAP) { p.last = now; return p; }
  const n = Math.floor((now - p.last) / REFILL_MS);
  if (n > 0) { p.free = Math.min(FREE_CAP, p.free + n); p.last = p.free >= FREE_CAP ? now : p.last + n * REFILL_MS; }
  return p;
}
function view(p, now) {
  return { free: p.free, bonus: p.bonus, plays: p.free + p.bonus, serverNow: now,
           nextRefillIn: p.free >= FREE_CAP ? 0 : Math.max(0, REFILL_MS - (now - p.last)) };
}
async function load(env, id, now) {
  const raw = await env.PLAYS.get('p:' + id);
  return raw ? JSON.parse(raw) : { free: FREE_CAP, bonus: 0, last: now };
}
const save = (env, id, p) => env.PLAYS.put('p:' + id, JSON.stringify(p));

export default {
  async fetch(req, env) {
    const origin = env.ALLOWED_ORIGIN || '*';
    const cors = { 'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Methods': 'POST, OPTIONS',
                   'Access-Control-Allow-Headers': 'Content-Type', 'Content-Type': 'application/json' };
    if (req.method === 'OPTIONS') return new Response(null, { headers: cors });
    const json = (o, s = 200) => new Response(JSON.stringify(o), { status: s, headers: cors });
    if (req.method !== 'POST') return json({ error: 'method' }, 405);
    const path = new URL(req.url).pathname;
    let body = {}; try { body = await req.json(); } catch (e) {}
    const now = Date.now();

    if (path === '/api/session') {
      let id = await readToken(env, body.token);
      if (!id) id = crypto.randomUUID().replace(/-/g, '');
      const p = refill(await load(env, id, now), now); await save(env, id, p);
      return json({ token: await makeToken(env, id), ...view(p, now) });
    }
    const id = await readToken(env, body.token);

    if (path === '/api/play') {
      if (!id) return json({ error: 'token' }, 401);
      const p = refill(await load(env, id, now), now);
      if (p.free + p.bonus <= 0) { await save(env, id, p); return json({ error: 'no_plays', ...view(p, now) }, 402); }
      if (p.free > 0) { if (p.free === FREE_CAP) p.last = now; p.free--; } else p.bonus--;
      await save(env, id, p);
      return json({ ok: true, ...view(p, now) });
    }
    if (path === '/api/order') {
      if (!id) return json({ error: 'token' }, 401);
      const prod = PRODUCTS[body.product]; if (!prod) return json({ error: 'product' }, 400);
      const orderId = 'oh_' + now + '_' + crypto.randomUUID().slice(0, 8);
      await env.PLAYS.put('o:' + orderId, JSON.stringify({ id, product: body.product, amount: prod.amount, status: 'pending' }), { expirationTtl: 86400 });
      return json({ orderId, amount: prod.amount, orderName: prod.name });
    }
    if (path === '/api/confirm') {
      const { paymentKey, orderId } = body; const amount = Number(body.amount);
      const raw = await env.PLAYS.get('o:' + orderId); if (!raw) return json({ error: 'order' }, 404);
      const o = JSON.parse(raw);
      if (o.status === 'done') return json({ ok: true, already: true });
      if (o.amount !== amount) return json({ error: 'amount_mismatch' }, 400);
      const r = await fetch('https://api.tosspayments.com/v1/payments/confirm', { method: 'POST',
        headers: { Authorization: 'Basic ' + btoa(env.TOSS_SECRET_KEY + ':'), 'Content-Type': 'application/json' },
        body: JSON.stringify({ paymentKey, orderId, amount }) });
      const pay = await r.json();
      if (!r.ok || pay.status !== 'DONE' || pay.totalAmount !== o.amount) return json({ error: 'confirm_failed', detail: pay.code || pay.status }, 400);
      const p = refill(await load(env, o.id, now), now); p.bonus += PRODUCTS[o.product].plays; await save(env, o.id, p);
      o.status = 'done'; o.paymentKey = paymentKey; await env.PLAYS.put('o:' + orderId, JSON.stringify(o));
      return json({ ok: true, added: PRODUCTS[o.product].plays, ...view(p, now) });
    }
    return json({ error: 'not_found' }, 404);
  }
};
