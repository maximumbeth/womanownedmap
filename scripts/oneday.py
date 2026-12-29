"""Walking distances, nearby places and one-day routes for womanownedmap.com.

Everything here works from the lat/lng already in the sheet. Walking minutes
assume about 4.8 km an hour, plus 30% for streets that don't run straight.
"""
import math, re

WALK_KM = 1.6   # "nearby" on a place page: about a 25-minute walk at most
DAY_KM = 1.0    # one-day routes keep every stop within this distance of the middle of the cluster

MORNING = re.compile(r"\b(coffee|caf[eé]|bakery|bakeshop|bake shop|patisserie|p[aâ]tisserie|pastry|pastries|donuts?|doughnuts?|bagels?|tea ?(room|house|shop)?|breakfast|brunch|juice|croissants?)\b", re.I)
NOT_A_STOP = re.compile(r"\b(fitness|gym|boot ?camp|crossfit|personal train\w*|dental|dentist|clinic|chiropract\w*|therapy|counsel\w*|salon suites?|nail|lash(es)?|waxing|med ?spa|laser)\b", re.I)
TREAT = re.compile(r"\b(desserts?|ice cream|gelato|cupcakes?|cookies?|chocolates?|chocolatier|candy|confection\w*|sweets|treats|cheesecakes?|brigadeiros?|macarons?|pies?)\b", re.I)
EVENING = re.compile(r"\b(bar|wine|cocktails?|brewery|brewing|taproom|tavern|pub|bistro|restaurant|kitchen|grill|dinner|supper|trattoria|izakaya|tapas|steakhouse|eatery|cider(y|house)?|distillery)\b", re.I)


def pt(r):
    try:
        lat, lng = float(r.get("lat") or ""), float(r.get("lng") or "")
    except ValueError:
        return None
    if lat == 0 and lng == 0:
        return None
    return lat, lng


def km(a, b):
    (la1, lo1), (la2, lo2) = a, b
    t = math.pi / 180
    x = math.sin((la2 - la1) * t / 2) ** 2 + math.cos(la1 * t) * math.cos(la2 * t) * math.sin((lo2 - lo1) * t / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(x))


def walk_min(k):
    return max(1, int(round(k * 1.3 / 4.8 * 60)))


def walk_label(k):
    m = walk_min(k)
    return "%d min walk" % m if m <= 40 else "%.0f km away" % k


def text_of(r):
    return " ".join([r.get("name", ""), r.get("short_description", ""), r.get("why_visit", "")])


def nearby(r, pool, max_km=WALK_KM, n=6):
    """The closest places to r, nearest first, as (km, place) pairs."""
    p = pt(r)
    if not p:
        return []
    out = []
    for x in pool:
        if x is r or x.get("listing_id") == r.get("listing_id") or x.get("listing_type") != "Place":
            continue
        q = pt(x)
        if q:
            d = km(p, q)
            if d <= max_km:
                out.append((d, x))
    out.sort(key=lambda t: t[0])
    return out[:n]


def afternoon(r, near, cat_id):
    """r plus up to two nearby places of other kinds: an easy few hours on foot."""
    picks, kinds = [], {cat_id(r)}
    for d, x in near:
        if d > 1.0:
            break
        k = cat_id(x)
        if k not in kinds:
            picks.append(x)
            kinds.add(k)
        if len(picks) == 2:
            break
    return [r] + picks if picks else []


def maps_route(stops):
    """A Google Maps walking route through the stops, in order."""
    from urllib.parse import quote
    def q(r):
        return quote(", ".join(x for x in [r.get("name"), r.get("address"), r.get("city"), r.get("region")] if x))
    if len(stops) < 2:
        return ""
    wp = "%7C".join(q(r) for r in stops[1:-1])
    return ("https://www.google.com/maps/dir/?api=1&origin=%s&destination=%s%s&travelmode=walking"
            % (q(stops[0]), q(stops[-1]), ("&waypoints=" + wp) if wp else ""))


def _kind(r, cat_id):
    c = cat_id(r)
    t = text_of(r)
    if c in ("todo", "shops") and re.search(r"\b(restaurant|eatery|bistro|kitchen|cafe|café|bakery)\b", t, re.I):
        c = "food"   # some places to eat are filed under another category in the sheet
    if c == "food":
        if MORNING.search(r.get("name", "")) or (MORNING.search(t) and not EVENING.search(r.get("name", ""))):
            return "morning"
        if TREAT.search(t) and not EVENING.search(r.get("name", "")):
            return "treat"
        return "evening" if EVENING.search(t) else "food"
    if c in ("shops", "todo", "well"):
        return "" if NOT_A_STOP.search(text_of(r)) else "explore"
    return ""


def _order(stops):
    """Nearest next stop each time, starting from the first."""
    if len(stops) < 3:
        return stops
    out, left = [stops[0]], stops[1:]
    while left:
        cur = pt(out[-1])
        left.sort(key=lambda x: km(cur, pt(x)))
        out.append(left.pop(0))
    return out


def plan_day(places, cat_id, pinned_ids=None):
    """Pick a walkable day: coffee or a bakery, two or three places to browse, lunch, and a drink or dinner.

    Returns a list of (slot label, place) in walking order, or [] when the city has no good cluster.
    pinned_ids, from the City guides tab, hand-picks the stops instead (kept in the order given).
    """
    geo = [r for r in places if r.get("listing_type") == "Place" and pt(r)]
    if pinned_ids:
        by = {r["listing_id"]: r for r in geo}
        stops = [by[i] for i in pinned_ids if i in by]
        return label_slots(stops, cat_id) if len(stops) >= 3 else []
    best, best_score = [], 0
    for c in geo:
        here = [x for x in geo if km(pt(c), pt(x)) <= DAY_KM]
        if len(here) < 4:
            continue
        def good(x):
            return (1 if x.get("short_description") else 0) + (1 if x.get("photo_url") else 0)
        here.sort(key=lambda x: (-good(x), km(pt(c), pt(x))))
        groups = {"morning": [], "food": [], "evening": [], "explore": [], "treat": []}
        for x in here:
            k = _kind(x, cat_id)
            if k:
                groups[k].append(x)
        morning = groups["morning"][:1]
        lunch = (groups["food"] + groups["evening"])[:1]
        evening = [x for x in groups["evening"] if x not in lunch][:1]
        explore = groups["explore"][:3 if len(morning + lunch + evening) < 3 else 2]
        if not morning and len(groups["food"] + groups["evening"]) < 2:
            continue
        if not morning and groups["treat"]:
            morning = groups["treat"][:1]
        treat = [x for x in groups["treat"] if x not in morning][:1]
        stops = morning + explore[:1] + lunch + explore[1:2] + treat + explore[2:] + evening
        if len(stops) < 4 or len(explore) < 1:
            continue
        score = len(stops) * 10 + len(set(_kind(x, cat_id) for x in stops)) * 5 + sum(good(x) for x in stops)
        if score > best_score:
            best, best_score = stops, score
    if not best:
        return []
    first, last = best[0], best[-1]
    middle = _order([first] + best[1:-1])[1:] if len(best) > 2 else []
    return label_slots([first] + middle + [last], cat_id)


def label_slots(stops, cat_id):
    out, lunch_done = [], False
    n = len(stops)
    for i, r in enumerate(stops):
        k = _kind(r, cat_id)
        if i == 0:
            lab = "Morning" if k in ("morning", "explore", "") else "Start"
        elif i == n - 1 and k in ("evening", "food"):
            lab = "Evening"
        elif k in ("food", "evening") and not lunch_done:
            lab, lunch_done = "Lunch", True
        elif k in ("morning", "treat"):
            lab = "Something sweet" if k == "treat" else "Coffee break"
        else:
            lab = "Late morning" if not lunch_done else "Afternoon"
        out.append((lab, r))
    return out
