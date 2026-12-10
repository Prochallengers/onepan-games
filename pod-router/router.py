"""POD router: picks the best Printify print provider per destination country.

Score = total cost (production + shipping, USD) + days penalty + quality penalty.
Quality and real delivery days are learned from our own order history.
Keeps ranked backups: if the first provider fails, the next one is tried.

Secrets come from environment variables only (never commit them):
  PRINTIFY_TOKEN, PRINTIFY_SHOP_ID
DRY_RUN=1 (default) never creates or pays for an order.
Buyer data: name/address are used only to place the order and are not stored.
"""
import re, json, os, time, urllib.request, urllib.error

API = "https://api.printify.com/v1"
TOKEN = os.environ.get("PRINTIFY_TOKEN", "")
SHOP = os.environ.get("PRINTIFY_SHOP_ID", "")
DRY_RUN = os.environ.get("DRY_RUN", "1") != "0"
W_DAYS = float(os.environ.get("W_DAYS", "0.6"))      # USD per extra day
W_QUALITY = float(os.environ.get("W_QUALITY", "4"))  # USD per quality point below 5
STATS_FILE = os.environ.get("STATS_FILE", "provider_stats.json")  # private storage, not the repo

def api(method, path, body=None):
    req = urllib.request.Request(API + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {TOKEN}", "User-Agent": "pod-router/1.0",
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"{}")

# ---------- learned provider stats ----------
def load_stats():
    try: return json.load(open(STATS_FILE))
    except FileNotFoundError: return {}

def save_stats(s): json.dump(s, open(STATS_FILE, "w"), indent=1)

def quality(stats, pid):
    """Bayesian average: starts at 4.0 (prior weight 5 orders)."""
    st = stats.get(str(pid), {})
    n, bad = st.get("orders", 0), st.get("issues", 0)
    return (4.0 * 5 + 5.0 * (n - bad) + 1.0 * bad) / (5 + n)

def real_days(stats, pid, country, catalog_days):
    st = stats.get(str(pid), {}).get("days", {}).get(country)
    if not st: return catalog_days
    return (catalog_days * 2 + st["sum"]) / (2 + st["n"])  # blend catalog with observed

# ---------- ranking ----------
def shipping_for(blueprint, pid, variant, country):
    info = api("GET", f"/catalog/blueprints/{blueprint}/print_providers/{pid}/shipping.json")
    handling = info.get("handling_time", {}).get("value", 5)
    best = None
    for prof in info.get("profiles", []):
        if variant not in prof.get("variant_ids", []): continue
        cs = prof.get("countries", [])
        if country in cs: best = prof; break
        if "REST_OF_THE_WORLD" in cs and best is None: best = prof
    if not best: return None
    return best["first_item"]["cost"] / 100, handling

# ---------- paper requirements per product kind (see PAPER.md for sources) ----------
# Benchmarks: long-selling flashcards praised at 300-350 gsm with matte laminate; glossy cardstock
# drew "shows wear" complaints. Workbooks: thin paper ghosts; KDP baseline is 74-90 gsm.
PAPER = {
    "copywork": {"min_gsm": 90, "reject": ["gloss", "coated", "laminat"], "prefer": ["uncoated", "cream", "ivory"]},
    "cards":    {"min_gsm": 300, "reject": ["gloss"], "prefer": ["matte", "laminat"]},
    "workbook": {"min_gsm": 90,  "reject": ["gloss", "coated"], "prefer": ["uncoated"]},
    "poster":   {"min_gsm": 170, "reject": ["gloss"], "prefer": ["matte"]},
}
def paper_ok(kind, text):
    """text: blueprint/variant title+description. Unknown gsm passes but is flagged for a manual check."""
    req = PAPER.get(kind)
    if not req: return True, ""
    t = (text or "").lower()
    if any(w in t and "un" + w not in t for w in req["reject"]): return False, "rejected finish"
    m = re.findall(r"(\d{2,3})\s*gsm", t)
    if m and max(map(int, m)) < req["min_gsm"]: return False, "too thin"
    return True, "" if m else "gsm unknown - check sample"

def rank(candidates, country, stats, kind=None):
    """candidates: [{provider_id, blueprint_id, product_id, variant_id, cost_cents, transit_days, paper_text}]"""
    out = []
    for c in candidates:
        ok, note = paper_ok(kind, c.get("paper_text", ""))
        if not ok: continue
        if note: c = dict(c, paper_note=note)
        try: sh = shipping_for(c["blueprint_id"], c["provider_id"], c["catalog_variant_id"], country)
        except urllib.error.HTTPError: sh = None
        if not sh: continue
        ship, handling = sh
        days = real_days(stats, c["provider_id"], country, handling + c.get("transit_days", {}).get(country, c.get("transit_days", {}).get("default", 10)))
        q = quality(stats, c["provider_id"])
        total = c["cost_cents"] / 100 + ship
        score = total + W_DAYS * days + W_QUALITY * (5 - q)
        out.append(dict(c, ship=ship, total=round(total, 2), days=round(days, 1), quality=round(q, 2), score=round(score, 2)))
    return sorted(out, key=lambda x: x["score"])

# ---------- ordering with failover ----------
def place(order, ranked, stats):
    """order: {external_id, quantity, address_to{first_name,last_name,email,country,region,address1,address2,city,zip}}"""
    log = []
    for c in ranked:
        body = {"external_id": order["external_id"], "label": order["external_id"],
                "line_items": [{"product_id": c["product_id"], "variant_id": c["variant_id"], "quantity": order.get("quantity", 1)}],
                "shipping_method": 1, "send_shipping_notification": True, "address_to": order["address_to"]}
        if DRY_RUN:
            log.append({"provider": c["provider_id"], "dry_run": True, "total": c["total"]})
            return {"ok": True, "chosen": c, "log": log}
        try:
            res = api("POST", f"/shops/{SHOP}/orders.json", body)
            api("POST", f"/shops/{SHOP}/orders/{res['id']}/send_to_production.json", {})
            st = stats.setdefault(str(c["provider_id"]), {})
            st["orders"] = st.get("orders", 0) + 1
            st.setdefault("open", {})[res["id"]] = {"country": order["address_to"]["country"], "t": time.time()}
            save_stats(stats)
            return {"ok": True, "chosen": c, "printify_order": res["id"], "log": log}
        except urllib.error.HTTPError as e:
            log.append({"provider": c["provider_id"], "error": e.code})  # try backup
    return {"ok": False, "log": log}

# ---------- feedback loop ----------
def record_issue(stats, provider_id, kind):
    """kind: damage | print_quality | late | refund"""
    st = stats.setdefault(str(provider_id), {})
    st["issues"] = st.get("issues", 0) + 1
    st.setdefault("issue_kinds", {})[kind] = st.get("issue_kinds", {}).get(kind, 0) + 1
    save_stats(stats)

def sync_delivered(stats):
    """Poll open orders; when delivered, store real days per country. Keeps no buyer data."""
    for pid, st in stats.items():
        for oid, meta in list(st.get("open", {}).items()):
            o = api("GET", f"/shops/{SHOP}/orders/{oid}.json")
            if o.get("status") == "fulfilled":
                ship = (o.get("shipments") or [{}])[0]
                done = ship.get("delivered_at") or ship.get("shipped_at")
                if done:
                    t = time.mktime(time.strptime(done[:19], "%Y-%m-%d %H:%M:%S")) if " " in done[:19] else time.time()
                    d = max(1, (t - meta["t"]) / 86400)
                    dd = st.setdefault("days", {}).setdefault(meta["country"], {"n": 0, "sum": 0})
                    dd["n"] += 1; dd["sum"] += d
                del st["open"][oid]
    save_stats(stats)

def report(stats):
    return {pid: {"orders": s.get("orders", 0), "issues": s.get("issues", 0), "quality": round(quality(stats, pid), 2),
                  "avg_days": {k: round(v["sum"] / v["n"], 1) for k, v in s.get("days", {}).items()}} for pid, s in stats.items()}
