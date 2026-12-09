#!/usr/bin/env python3
"""GT Tires Hunter: розрахунок фінансів і перевірка складу.

Використання:
    python3 calc.py input.json [inventory.json]
    cat input.json | python3 calc.py - inventory.json

input.json:
{
  "params": {"min_roi_threshold": 10.0, "selling_cost_pct": 5.0, "currency": "UAH"},
  "listings": [{"listing_id": "1", "price_total": 14500, "qty": null,
                "market_price_unit": 19000, "delivery_estimated": 900,
                "size": "315/80 R22.5", "other_costs": 0}]
}

inventory.json: [{"size": "315/80 R22.5", "condition": "used", "qty": 2}]

Вивід: JSON {"results": [...]}, перевірений через json.loads.
"""
import json
import re
import sys

DEFAULTS = {"min_roi_threshold": 10.0, "selling_cost_pct": 5.0, "currency": "UAH"}


def norm_size(s):
    """'315/80 r22,5' -> '315/80 R22.5'"""
    if not s:
        return None
    s = s.upper().replace(",", ".").replace(" ", "")
    m = re.match(r"(\d{3}/\d{2})R(\d{2}(?:\.\d)?)", s)
    return f"{m.group(1)} R{m.group(2)}" if m else s


def get_inventory(size, inventory):
    """Повертає список позицій складу з тим самим розміром."""
    size = norm_size(size)
    return [i for i in inventory if norm_size(i.get("size")) == size]


def pct(a, b):
    return round(a / b * 100, 2) if b else None


def calc_listing(item, params, inventory):
    qty = item.get("qty")
    flags = []
    if qty is None:
        qty = 1
        flags.append("qty_assumed")

    buy = item.get("price_total")
    delivery = item.get("delivery_estimated") or 0
    other = item.get("other_costs") or 0
    market = item.get("market_price_unit")

    out = {"listing_id": item.get("listing_id"), "risk_flags": flags,
           "quantity": qty, "finance": None, "inventory_warning": None}

    stock = get_inventory(item.get("size"), inventory)
    if stock:
        parts = ", ".join(f"{i['qty']} {i.get('condition', '')}".strip() for i in stock)
        out["inventory_warning"] = f"На складі {item.get('size')}: {parts}"

    # Для розрахунку потрібні закупівля, доставка та ринкова ціна.
    if buy is None or item.get("delivery_estimated") is None or market is None:
        out["finance"] = None
        out["missing"] = [k for k, v in (("price_total", buy),
                                         ("delivery_estimated", item.get("delivery_estimated")),
                                         ("market_price_unit", market)) if v is None]
        return out

    full_cost = buy + delivery + other
    revenue = market * qty
    selling_cost = revenue * params["selling_cost_pct"] / 100
    net = revenue - full_cost - selling_cost
    roi = pct(net, full_cost)
    out["finance"] = {
        "currency": params["currency"],
        "full_cost": round(full_cost, 2),
        "expected_revenue": round(revenue, 2),
        "selling_cost": round(selling_cost, 2),
        "net_profit": round(net, 2),
        "markup_pct": roi,
        "margin_pct": pct(net, revenue),
        "roi_pct": roi,
        "meets_threshold": roi is not None and roi >= params["min_roi_threshold"],
        "min_market_price_unit": round(
            full_cost * (1 + params["min_roi_threshold"] / 100)
            / (1 - params["selling_cost_pct"] / 100) / qty, 2),
    }
    return out


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    src = sys.stdin.read() if sys.argv[1] == "-" else open(sys.argv[1], encoding="utf-8").read()
    data = json.loads(src)
    inventory = []
    if len(sys.argv) > 2:
        inventory = json.load(open(sys.argv[2], encoding="utf-8"))
    params = {**DEFAULTS, **data.get("params", {})}
    results = [calc_listing(i, params, inventory) for i in data["listings"]]
    text = json.dumps({"results": results}, ensure_ascii=False, indent=2)
    json.loads(text)  # перевірка, що вивід валідний
    print(text)


if __name__ == "__main__":
    main()
