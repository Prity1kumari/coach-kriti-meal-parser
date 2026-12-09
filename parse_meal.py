"""Coach Kriti meal-message -> structured JSON.

Rules-first parser (no API key needed, deterministic, offline) with an optional
Gemini mode (--llm) that falls back to the rules if the call or validation fails.

Usage:
  python parse_meal.py "2 roti aur ek katori dal khayi lunch mein"
  python parse_meal.py --run-tests          # runs the 10 test messages -> outputs.json
  GEMINI_API_KEY=... python parse_meal.py --llm "dinner me thoda chawal"
"""
import json, os, re, sys, urllib.request

# ---------- vocab ----------
NUM = {"ek": 1, "एक": 1, "one": 1, "a": 1, "an": 1, "do": 2, "दो": 2, "two": 2,
       "teen": 3, "तीन": 3, "three": 3, "char": 4, "chaar": 4, "चार": 4, "four": 4,
       "paanch": 5, "panch": 5, "पांच": 5, "five": 5, "chhe": 6, "six": 6,
       "aadha": 0.5, "adha": 0.5, "half": 0.5, "आधा": 0.5}
UNITS = {"katori": "katori", "kattori": "katori", "कटोरी": "katori", "bowl": "bowl",
         "plate": "plate", "प्लेट": "plate", "glass": "glass", "ग्लास": "glass",
         "गिलास": "glass", "cup": "cup", "कप": "cup", "piece": "piece", "pieces": "piece",
         "pcs": "piece", "pc": "piece", "slice": "slice", "spoon": "spoon",
         "chamach": "spoon", "tbsp": "tbsp", "tsp": "tsp"}
APPROX = {"thoda", "thodi", "थोड़ा", "थोड़ी", "kuch", "bahut", "zyada", "thora"}
SEP = {",", "-", "aur", "and", "और", "bas", "with", "phir", "fir", "then", "या"}

# (alias, canonical name, default unit when a bare number is given)
FOODS = [
    ("roti", "roti", "piece"), ("rotis", "roti", "piece"), ("chapati", "roti", "piece"),
    ("chapatti", "roti", "piece"), ("phulka", "roti", "piece"), ("रोटी", "roti", "piece"),
    ("dal", "dal", None), ("daal", "dal", None), ("दाल", "dal", None),
    ("rajma", "rajma", None), ("राजमा", "rajma", None),
    ("chawal", "rice", None), ("rice", "rice", None), ("चावल", "rice", None),
    ("salad", "salad", None), ("सलाद", "salad", None),
    ("poha", "poha", "plate"), ("पोहा", "poha", "plate"),
    ("chai", "chai", "cup"), ("tea", "chai", "cup"), ("चाय", "chai", "cup"),
    ("coffee", "coffee", "cup"),
    ("ande ka omelette", "omelette", "egg"), ("anda omelette", "omelette", "egg"),
    ("egg omelette", "omelette", "egg"), ("omelette", "omelette", "piece"),
    ("omelet", "omelette", "piece"), ("ande", "egg", "piece"), ("anda", "egg", "piece"),
    ("egg", "egg", "piece"), ("eggs", "egg", "piece"), ("अंडा", "egg", "piece"),
    ("doodh haldi wala", "turmeric milk", "glass"), ("haldi wala doodh", "turmeric milk", "glass"),
    ("haldi doodh", "turmeric milk", "glass"),
    ("doodh", "milk", "glass"), ("milk", "milk", "glass"), ("दूध", "milk", "glass"),
    ("idli", "idli", "piece"), ("idlis", "idli", "piece"), ("इडली", "idli", "piece"),
    ("sambar", "sambar", None), ("sambhar", "sambar", None),
    ("coconut chutney", "coconut chutney", None), ("chutney", "chutney", None),
    ("bhune chane", "roasted chana", None), ("bhuna chana", "roasted chana", None),
    ("भुने चने", "roasted chana", None), ("भुना चना", "roasted chana", None),
    ("curd", "curd", None), ("dahi", "curd", None), ("दही", "curd", None),
    ("aloo gobhi sabzi", "aloo gobhi", None), ("aloo gobi", "aloo gobhi", None),
    ("aloo gobhi", "aloo gobhi", None), ("sabzi", "sabzi", None), ("sabji", "sabzi", None),
    ("banana", "banana", "piece"), ("kela", "banana", "piece"), ("केला", "banana", "piece"),
    ("almonds", "almonds", "piece"), ("almond", "almonds", "piece"), ("badam", "almonds", "piece"),
]
ALIAS = {tuple(a.split()): (c, u) for a, c, u in FOODS}
MAXLEN = max(len(k) for k in ALIAS)

MEAL_EXPLICIT = {"breakfast": "breakfast", "nashta": "breakfast", "naashta": "breakfast",
                 "नाश्ता": "breakfast", "lunch": "lunch", "dinner": "dinner", "snack": "snack",
                 "snacks": "snack"}
MEAL_TIME = {"subah": "breakfast", "सुबह": "breakfast", "dopahar": "lunch", "दोपहर": "lunch",
             "shaam": "snack", "शाम": "snack", "raat": "dinner", "रात": "dinner"}
NO_SUGAR = [("without", "sugar"), ("no", "sugar"), ("bina", "cheeni"), ("bina", "chini"),
            ("बिना", "चीनी"), ("sugar", "free")]


def tokenize(text):
    text = text.lower().replace("’", "'")
    text = re.sub(r"[,;+&|]", " , ", text)
    toks = [t.strip(".:!?()\"'") for t in text.split()]
    return [t for t in toks if t]


def as_number(t):
    if re.fullmatch(r"\d+(\.\d+)?", t):
        v = float(t)
        return int(v) if v == int(v) else v
    return NUM.get(t)


def detect_meal(toks, text):
    for t in toks:
        if t in MEAL_EXPLICIT:
            return MEAL_EXPLICIT[t]
    for t in toks:
        if t in MEAL_TIME:
            return MEAL_TIME[t]
    m = re.search(r"\bat (\d{1,2})\b", text.lower())
    if m:
        h = int(m.group(1))
        if 5 <= h <= 10: return "breakfast"
        if 11 == h or 16 <= h <= 18: return "snack"
        if 12 <= h <= 15: return "lunch"
        if 19 <= h <= 23: return "dinner"
    return None


def parse_rules(text):
    toks = tokenize(text)
    foods, i = [], 0
    while i < len(toks):
        for n in range(MAXLEN, 0, -1):
            key = tuple(toks[i:i + n])
            if len(key) == n and key in ALIAS:
                foods.append((i, i + n) + ALIAS[key])
                i += n
                break
        else:
            i += 1
    food_idx = {j for s, e, *_ in foods for j in range(s, e)}
    food_starts = {s for s, *_ in foods}
    used = set()

    def free(j):
        return 0 <= j < len(toks) and j not in food_idx and j not in used and toks[j] not in SEP

    items = []
    for s, e, canon, dunit in foods:
        qty = unit = note = None
        j = s - 1
        if free(j) and toks[j] in UNITS:                      # "ek katori dal"
            unit = UNITS[toks[j]]; used.add(j); j -= 1
        if free(j) and as_number(toks[j]) is not None:        # "2 roti"
            qty = as_number(toks[j]); used.add(j)
        elif free(j) and toks[j] in APPROX and unit is None:  # "thoda chawal"
            note = "small amount"; used.add(j)
        if qty is None and unit is None and note is None:     # "poha 1 plate"
            k = e
            if free(k) and as_number(toks[k]) is not None:
                q, k2, u = as_number(toks[k]), k + 1, None
                if free(k2) and toks[k2] in UNITS:
                    u = UNITS[toks[k2]]; k2 += 1
                if k2 not in food_starts:                     # number belongs to next food otherwise
                    qty, unit = q, u
                    used.update(range(k, k2))
        for a, b in NO_SUGAR:                                 # "chai without sugar"
            if tuple(toks[e:e + 2]) == (a, b):
                note = "no sugar"; used.update({e, e + 1}); break
        if qty is not None and unit is None:
            unit = dunit or "serving"
        item = {"food": canon, "quantity": qty, "unit": unit}
        if note:
            item["note"] = note
        items.append(item)

    meal = detect_meal(toks, text)
    needs_review = (meal is None or not items or
                    any(it["quantity"] is None for it in items))
    return {"meal": meal, "items": items, "needs_review": needs_review}


# ---------- optional LLM mode (Gemini REST; untested here: no API key in my sandbox) ----------
PROMPT = """Extract food data from this Indian user's meal message (Hindi/Hinglish/English/Devanagari).
Return ONLY JSON: {"meal": "breakfast|lunch|dinner|snack|null", "items": [{"food": "<english name>", "quantity": <number|null>, "unit": "<piece|katori|bowl|plate|glass|cup|spoon|serving|null>"}]}
Rules: never invent quantities the user did not state (use null); normalise chapati/phulka to roti;
if the user ate nothing, items is []. Do not guess the meal if the message gives no clue."""


def valid(d):
    return (isinstance(d, dict) and isinstance(d.get("items"), list) and
            all(isinstance(i, dict) and isinstance(i.get("food"), str) for i in d["items"]))


def parse_llm(text):
    key = os.environ["GEMINI_API_KEY"]
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    body = {"contents": [{"parts": [{"text": PROMPT + "\nMessage: " + text}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0}}
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    out = json.loads(json.load(urllib.request.urlopen(req, timeout=30))
                     ["candidates"][0]["content"]["parts"][0]["text"])
    if not valid(out):
        raise ValueError("bad schema")
    if out.get("meal") in ("null", ""): out["meal"] = None
    out["needs_review"] = out.get("meal") is None or any(i.get("quantity") is None for i in out["items"])
    return out


def parse(text, use_llm=False):
    if use_llm:
        try:
            return parse_llm(text)
        except Exception as ex:
            print(f"[llm failed, using rules: {ex}]", file=sys.stderr)
    return parse_rules(text)


TESTS = [
    "2 roti aur ek katori dal khayi lunch mein",
    "Breakfast: poha 1 plate + chai without sugar",
    "maine aaj subah 2 ande ka omelette khaya",
    "dinner me thoda chawal, rajma aur salad",
    "ek glass doodh haldi wala raat ko",
    "2 idli sambar and 1 coconut chutney",
    "शाम को एक कटोरी भुने चने खाए",
    "lunch - 3 chapati, aloo gobhi sabzi, 1 bowl curd",
    "ate a banana and 5 almonds at 11",
    "aaj kuch nahi khaya bas 2 cup chai pi",
]

if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--llm"]
    llm = "--llm" in sys.argv
    if args and args[0] == "--run-tests":
        res = [{"input": t, "output": parse(t, llm)} for t in TESTS]
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outputs.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
        for r in res:
            print(r["input"], "\n  ", json.dumps(r["output"], ensure_ascii=False))
    elif args:
        print(json.dumps(parse(" ".join(args), llm), ensure_ascii=False))
    else:
        print(__doc__)
