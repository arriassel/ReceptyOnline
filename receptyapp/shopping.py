"""Merge ingredient lines of several recipes into one shopping list."""
import re

FRACTIONS = {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3}

# unit word -> (canonical unit, multiplier)
UNITS = {}
for words, canon, mult in [
    ("g", "g", 1), ("dkg", "g", 10), ("kg", "g", 1000),
    ("ml", "ml", 1), ("cl", "ml", 10), ("dl dcl", "ml", 100), ("l", "ml", 1000),
    ("ks kus kusy kusů", "ks", 1),
    ("lžíce lžic lžíci lžící", "lžíce", 1),
    ("lžička lžičky lžiček lžičku", "lžička", 1),
    ("stroužek stroužky stroužků", "stroužek", 1),
    ("plechovka plechovky plechovek", "plechovka", 1),
    ("balení balíček balíčky balíčků", "balení", 1),
    ("hrnek hrnky hrnků", "hrnek", 1),
    ("hrst hrsti", "hrst", 1),
    ("svazek svazky", "svazek", 1),
]:
    for w in words.split():
        UNITS[w] = (canon, mult)

NUM = r"\d+\s*[½¼¾⅓⅔]|\d+(?:[.,]\d+)?(?:\s*/\s*\d+)?|[½¼¾⅓⅔]"
QTY_RE = re.compile(rf"^(?P<q>{NUM})(?:\s*[-–]\s*(?P<q2>{NUM}))?\s*(?P<rest>.*)$")

SKIP_RE = re.compile(r"^(voda|vody|vodu)\b|^na podávání|^k podávání", re.I)
PANTRY_RE = re.compile(
    r"\b(vod[auy]|sůl|soli|pepř|pepře|olej\w*|olivov\w*|ocet|octa|cukr\w*|koření|kmín\w*|kurkum\w*|majoránk\w*|"
    r"oregano|bobkov\w*|skořic\w*|muškát\w*|prášk\w* do pečiva|prášek do pečiva|jedlé sody|sód\w*|"
    r"sójov\w*|škrob\w*|maizen\w*|solamyl\w*|hladk\w* mouk\w*|mouk\w*|mlet\w* papri\w*|uzen\w* papri\w*|sladk\w* papri\w*|"
    r"sušen\w*|tymián|vanilk\w*|kari koření|garam)\b", re.I)

# … but not when it is meat ("mleté maso" is not a spice)
NOT_PANTRY_RE = re.compile(r"mlet\w* mas|\bkuř|hověz|vepř", re.I)

SECTIONS = [
    ("Konzervy, sklenice, mražené", re.compile(r"plechov|protlak|sklenic|konzerv|kysel\w* okur|mražen|pesto|tuňák|olivy|oliv\b|kukuřic", re.I)),
    ("Maso a ryby", re.compile(r"\bkuř|hověz|vepř|\bmas[oa]\b|masa|slanin|šunk|losos|ryb|tresk|krevet|okoun|klobás|chobot|pancett|krkovic|stehn|prsa|prsou|křídl|uzen\w* mas", re.I)),
    ("Mléčné a vejce", re.compile(r"mlék|mléka|smetan|másl|sýr|jogurt|tvaroh|vejce|vajec|vajíč|mozzarell|parma[zs]|parmez|gorgonzol|\bfet[ayu]\b|ricott|kefír|podmásl|bryndz|brynz|čedar|mascarpon|balkán|majonéz", re.I)),
    ("Pečivo", re.compile(r"pečiv|chléb|chleb|\bbulk|\bhousk|tortill|toast|rohlík|baget|krutony", re.I)),
    ("Zelenina a ovoce", re.compile(
        r"cibul|česn|mrkev|mrkv|brambor|rajč|paprik|cuket|lilek|lilk|brokolic|květák|špenát|salát|okurk|dýn|"
        r"batát|celer|petržel|kopr|koriandr|bazalk|zázvor|citron|limet|jabl|banán|houb|žampion|hlív|pórek|"
        r"zel[íé]|kapust|řep|chilli|avokád|bylink|mát[auy]?\b|fenykl|kedlub|hrášek|hrášku|ovoce|borůvk|malin|"
        r"jahod|bok choy|enoki|ředkv|šalvěj|rozmarýn|pažitk", re.I)),
]
OTHER = "Trvanlivé a ostatní"
SECTION_ORDER = ["Zelenina a ovoce", "Maso a ryby", "Mléčné a vejce", "Pečivo", "Konzervy, sklenice, mražené", OTHER]


def to_num(s):
    if s is None:
        return None
    s = s.replace(" ", "")
    if s in FRACTIONS:
        return FRACTIONS[s]
    if s[-1] in FRACTIONS:  # "1 ½"
        return int(s[:-1]) + FRACTIONS[s[-1]]
    if "/" in s:
        a, b = s.split("/")
        return float(a) / float(b) if float(b) else None
    return float(s.replace(",", "."))


def parse_line(line):
    """-> dict(low, high, unit, name) ; low/high None if no quantity."""
    text = line.strip().lstrip("-•–* ").strip()
    low = high = None
    unit = ""
    optional = text.startswith("(") and text.endswith(")")
    if optional:  # "(několik kousků slaniny)" = optional ingredient
        text = text[1:-1].strip()
    m = QTY_RE.match(text)
    if not m and re.match(r"^(lžíce|lžička|lžičku|hrst|svazek|balení|plechovka|hrnek)\b", text, re.I):
        m = QTY_RE.match("1 " + text)  # "lžíce másla" = 1 lžíce
    if m:
        low, high = to_num(m["q"]), to_num(m["q2"])
        text = m["rest"]
        um = re.match(r"^([^\W\d_]+)\.?\b\s*(.*)$", text)
        if um and um[1].lower() in UNITS:
            canon, mult = UNITS[um[1].lower()]
            unit, text = canon, um[2]
            low = low * mult if low is not None else None
            high = high * mult if high is not None else None
    name = text.strip(" ,")
    return {"low": low, "high": high, "unit": unit, "name": name, "optional": optional}


def name_key(name):
    n = re.sub(r"\(.*?\)", "", name.lower())
    n = re.sub(r"\s+", " ", n).strip(" ,.")
    return n


def section_of(name):
    if PANTRY_RE.search(name) and not NOT_PANTRY_RE.search(name):
        return "pantry"
    for sec, rx in SECTIONS:
        if rx.search(name):
            return sec
    return OTHER


def fmt_num(x):
    if x is None:
        return ""
    if abs(x - round(x)) < 1e-9:
        return str(int(round(x)))
    return f"{x:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def fmt_amount(low, high, unit):
    if unit == "g" and low and low >= 1000:
        return fmt_amount(low / 1000, high / 1000 if high else None, "kg")
    if unit == "ml" and low and low >= 1000:
        return fmt_amount(low / 1000, high / 1000 if high else None, "l")
    q = fmt_num(low)
    if high:
        q += "–" + fmt_num(high)
    return f"{q} {unit}".strip()


def build(recipes):
    """recipes: list of dicts with 'title' and 'ingredients'.
    -> {"sections": [{"name", "items": [{"amount", "name", "recipes"}]}], "pantry": [...]}"""
    merged = {}  # (key, unit) -> item
    order = []
    for r in recipes:
        for line in r.get("ingredients", []):
            if not line.strip() or line.strip().endswith(":") or SKIP_RE.search(line.strip()):
                continue
            p = parse_line(line)
            if not p["name"]:
                continue
            k = (name_key(p["name"]), p["unit"] if p["low"] is not None else "-")
            item = merged.get(k)
            if item is None:
                item = merged[k] = {"name": p["name"], "low": None, "high": None, "unit": p["unit"],
                                    "has_qty": p["low"] is not None, "count": 0, "recipes": [],
                                    "optional": True}
                order.append(k)
            item["optional"] = item["optional"] and p["optional"]
            if p["low"] is not None:
                item["low"] = (item["low"] or 0) + p["low"]
                if p["high"] is not None or item["high"] is not None:
                    item["high"] = (item["high"] or item["low"] - p["low"]) + (p["high"] or p["low"])
            item["count"] += 1
            if r["title"] not in item["recipes"]:
                item["recipes"].append(r["title"])

    sections = {s: [] for s in SECTION_ORDER}
    for k in order:
        it = merged[k]
        sec = section_of(it["name"])
        if sec == "pantry":  # salt, flour, oil, spices… are always at home – left out
            continue
        sections[sec].append({"amount": fmt_amount(it["low"], it["high"], it["unit"]) if it["has_qty"] else "",
                              "name": it["name"] + (" (nepovinné)" if it["optional"] else ""),
                              "recipes": it["recipes"]})
    for items in sections.values():
        items.sort(key=lambda i: i["name"].lower())
    return {"sections": [{"name": s, "items": sections[s]} for s in SECTION_ORDER if sections[s]]}
