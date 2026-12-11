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

Нове: для б/в 385/65 R22.5 без market_price_unit ціна береться з TREAD_TABLE за tread_mm.
Якщо tread_mm невідомий, у виводі є roi_scenarios (7 мм / 10 мм) і стеля закупівлі для ROI 30%.

Вивід: JSON {"results": [...]}, перевірений через json.loads.
"""
import json
import re
import sys

DEFAULTS = {"min_roi_threshold": 10.0, "selling_cost_pct": 5.0, "currency": "UAH",
            "priority_roi": 30.0}

# Ціна продажу б/в за залишком протектора, грн/шт (ринок України, грудень 2026, оновлювати щомісяця).
# (мінімальний протектор у мм, консервативна ціна продажу)
TREAD_TABLE = {
    "385/65 R22.5": [(12.0, 8400), (9.0, 7600), (7.0, 5500), (0.0, 3000)],
}
# Сценарії, коли протектор невідомий: песимістичний і реалістичний.
SCENARIOS_MM = (7.0, 10.0)


def table_price(size, tread_mm):
    """Ринкова ціна б/в з таблиці протектора або None, якщо розміру немає в таблиці."""
    rows = TREAD_TABLE.get(norm_size(size))
    if not rows or tread_mm is None:
        return None
    for min_mm, price in rows:
        if tread_mm >= min_mm:
            return price
    return None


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


def max_buy_unit(sell_price, delivery_unit, params, roi):
    """Стеля закупівлі за 1 шт, щоб ROI був не нижче roi."""
    k = 1 - params["selling_cost_pct"] / 100
    return round(sell_price * k / (1 + roi / 100) - delivery_unit, 0)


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
    used = str(item.get("condition", "used")).lower() in ("used", "б/в", "б/у", "")
    tread = item.get("tread_mm")
    market_source = "input" if market is not None else None
    if market is None and used:
        market = table_price(item.get("size"), tread)
        if market is not None:
            market_source = "tread_table"

    out = {"listing_id": item.get("listing_id"), "risk_flags": flags,
           "quantity": qty, "finance": None, "inventory_warning": None}

    stock = get_inventory(item.get("size"), inventory)
    if stock:
        parts = ", ".join(f"{i['qty']} {i.get('condition', '')}".strip() for i in stock)
        out["inventory_warning"] = f"На складі {item.get('size')}: {parts}"

    # Протектор невідомий: ROI за двома сценаріями (7 мм і 10 мм) і стеля закупівлі.
    if market is None and used and buy is not None and TREAD_TABLE.get(norm_size(item.get("size"))):
        d_unit = (item.get("delivery_estimated") or 0) / qty
        sc = {}
        for mm in SCENARIOS_MM:
            p = table_price(item.get("size"), mm)
            rev = p * qty
            fc = buy + delivery + other
            net = rev * (1 - params["selling_cost_pct"] / 100) - fc
            sc[f"{int(mm)}mm"] = {"sell_price_unit": p, "roi_pct": pct(net, fc),
                                   "max_buy_unit_roi30": max_buy_unit(p, d_unit, params, params["priority_roi"])}
        out["roi_scenarios"] = sc
        out["risk_flags"].append("tread_unknown_scenarios")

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
        "market_source": market_source,
        "max_buy_unit_roi30": max_buy_unit(market, delivery / qty, params, params["priority_roi"]),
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
