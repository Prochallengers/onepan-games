"""Turns a Gumroad sale ping (form fields) into a router order.
Field names are checked on the first real physical sale; unknown sales are skipped, never guessed."""
def to_order(f):
    need = ["sale_id", "full_name", "street_address", "city", "zip_code", "country"]
    if not all(f.get(k) for k in need): return None
    first, _, last = f["full_name"].partition(" ")
    return {"external_id": "gumroad-" + f["sale_id"], "quantity": int(f.get("quantity", 1) or 1),
            "address_to": {"first_name": first, "last_name": last or "-", "email": f.get("email", ""),
                           "country": f.get("country_iso2") or f["country"], "region": f.get("state", ""),
                           "address1": f["street_address"], "address2": "", "city": f["city"], "zip": f["zip_code"]}}
