"""Map pictures for city guides: numbered pins on a street map, in the map's colors.

Used by build.py for cities with a Siren guide. Makes two PNGs per city:
  <slug>.png      1600x1200, for dropping into a Siren post or email (with a numbered key)
  <slug>-og.png   1200x630, the preview picture when a guide link is shared

Needs Pillow and internet access (map tiles from CARTO, fonts from Google Fonts on GitHub).
If anything fails it returns None, so a build never breaks over a picture.
"""
import io, math, os, urllib.request

CAT_COLORS = {"Stays": "#0292A9", "Food and drink": "#C7577A", "Shops": "#B7791F", "Things to do": "#4B5FA8",
              "Wellness and beauty": "#5E8C6A", "Tours and activities": "#0D5B66", "Experiences": "#0D5B66"}
CAT_SHORT = {"Stays": "Stay", "Food and drink": "Eat and drink", "Shops": "Shop", "Things to do": "Things to do",
             "Wellness and beauty": "Wellness", "Tours and activities": "Tour", "Experiences": "Experience"}
INK, PINK, CREAM = "#0D2B32", "#F6A3B8", "#FBF7F1"
# Siren / Wanderful blues
DEEP, MID, LIGHT, SLATE = "#017D9E", "#0292A9", "#45C2C9", "#717791"
FONTS = {
    "display": "https://raw.githubusercontent.com/google/fonts/main/ofl/gloock/Gloock-Regular.ttf",
    "body": "https://raw.githubusercontent.com/google/fonts/main/ofl/figtree/Figtree%5Bwght%5D.ttf",
}
UA = {"User-Agent": "womanownedmap.com site build (hello@sheswanderful.com)"}
_cache = {}


def _get(url):
    if url not in _cache:
        req = urllib.request.Request(url, headers=UA)
        _cache[url] = urllib.request.urlopen(req, timeout=30).read()
    return _cache[url]


def _font(kind, size, bold=False):
    from PIL import ImageFont
    f = ImageFont.truetype(io.BytesIO(_get(FONTS[kind])), size)
    if kind == "body":
        try:
            f.set_variation_by_axes([700 if bold else 500])
        except Exception:
            pass
    return f


def _xy(lat, lng, z, tile=512):
    n = tile * 2 ** z
    x = (lng + 180.0) / 360.0 * n
    s = math.sin(math.radians(lat))
    y = (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n
    return x, y


def _route(pts):
    """Number places in a walkable order: start at the westmost, then always the nearest next."""
    left = list(pts)
    left.sort(key=lambda p: p["lng"])
    out = [left.pop(0)]
    while left:
        a = out[-1]
        i = min(range(len(left)), key=lambda k: (left[k]["lat"] - a["lat"]) ** 2 + ((left[k]["lng"] - a["lng"]) * math.cos(math.radians(a["lat"]))) ** 2)
        out.append(left.pop(i))
    return out


def _basemap(pts, w, h, pad, key, maxz=17, style="voyager", tint=None):
    from PIL import Image
    for z in range(maxz, 2, -1):
        xs, ys = zip(*[_xy(p["lat"], p["lng"], z) for p in pts])
        if max(xs) - min(xs) <= w - 2 * pad[0] and max(ys) - min(ys) <= h - pad[1] - pad[2]:
            break
    cx = (max(xs) + min(xs)) / 2
    cy = (max(ys) + min(ys)) / 2 - (pad[1] - pad[2]) / 2
    x0, y0 = cx - w / 2, cy - h / 2
    img = Image.new("RGB", (w, h), CREAM)
    for tx in range(int(x0 // 512), int((x0 + w) // 512) + 1):
        for ty in range(int(y0 // 512), int((y0 + h) // 512) + 1):
            if ty < 0 or ty >= 2 ** z:
                continue
            url = "https://basemaps.cartocdn.com/rastertiles/%s/%d/%d/%d@2x.png" % (style, z, tx % 2 ** z, ty)
            if key:
                url += "?key=" + key
            t = Image.open(io.BytesIO(_get(url))).convert("RGB")
            img.paste(t, (int(tx * 512 - x0), int(ty * 512 - y0)))
    if tint:
        img = Image.blend(img, Image.new("RGB", (w, h), tint), 0.12)
    return img, [(x - x0, y - y0) for x, y in [_xy(p["lat"], p["lng"], z) for p in pts]]


def _pins(d, xy, pts, r, color=None):
    f = _font("body", int(r * 1.05), True)
    for (x, y), p, n in zip(xy, pts, range(1, len(pts) + 1)):
        d.ellipse((x - r - 4, y - r - 4, x + r + 4, y + r + 4), fill="white")
        d.ellipse((x - r, y - r, x + r, y + r), fill=color or CAT_COLORS.get(p["category"], INK))
        d.text((x, y + 1), str(n), font=f, fill="white", anchor="mm")


def _wrap(d, text, font, width):
    words, lines, cur = text.split(), [], ""
    for wd in words:
        t = (cur + " " + wd).strip()
        if d.textlength(t, font=font) <= width:
            cur = t
        else:
            lines.append(cur)
            cur = wd
    return lines + ([cur] if cur else [])


def make(slug, city, places, out_dir, key="", title="", eyebrow="Woman-Owned Map", siren=False):
    head, accent, pin, ink = (DEEP, LIGHT, MID, "#0B4F61") if siren else (INK, PINK, None, INK)
    style, tint = ("light_all", LIGHT) if siren else ("voyager", None)
    try:
        from PIL import Image, ImageDraw
        pts = []
        for r in places:
            try:
                pts.append(dict(name=r["name"], category=r.get("category", ""), lat=float(r["lat"]), lng=float(r["lng"])))
            except (KeyError, ValueError, TypeError):
                pass
        if len(pts) < 2:
            return None
        pts = _route(pts)[:30]
        os.makedirs(out_dir, exist_ok=True)

        # 1) Picture for a Siren post or email: 1600x1200, title card on top, numbered key at the bottom.
        W, H = 1600, 1200
        cols = 2 if len(pts) > 6 else 1
        rows = math.ceil(len(pts) / cols)
        key_h = 70 + rows * 46
        img, xy = _basemap(pts, W, H, (150, 260, key_h + 110), key, style=style, tint=tint)
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle((40, 40, W - 40, 220), 28, fill=head)
        d.rectangle((40, 40, 52, 220), fill=accent)
        d.text((84, 74), eyebrow.upper(), font=_font("body", 26, True), fill=accent if not siren else "#BDEFF2")
        d.text((84, 112), title or ("Woman-owned " + city), font=_font("display", 66), fill="white")
        _pins(d, xy, pts, 24, pin)
        top = H - key_h - 40
        d.rounded_rectangle((40, top, W - 40, H - 40), 28, fill=(255, 255, 255, 240))
        fn, fc = _font("body", 30, True), _font("body", 22)
        colw = (W - 160) / cols
        for i, p in enumerate(pts):
            c, rr = divmod(i, rows)
            x, y = 80 + c * colw, top + 36 + rr * 46
            d.ellipse((x, y, x + 34, y + 34), fill=pin or CAT_COLORS.get(p["category"], INK))
            d.text((x + 17, y + 18), str(i + 1), font=_font("body", 20, True), fill="white", anchor="mm")
            d.text((x + 50, y + 17), p["name"], font=fn, fill=ink, anchor="lm")
            nx = x + 50 + d.textlength(p["name"], font=fn) + 14
            if nx < x + colw - 40:
                d.text((nx, y + 19), CAT_SHORT.get(p["category"], ""), font=fc, fill=SLATE if siren else "#5B6B70", anchor="lm")
        d.text((W - 80, H - 72), "womanownedmap.com", font=_font("body", 24, True), fill=DEEP if siren else INK, anchor="rm")
        d.text((W - 44, H - 12), "© OpenStreetMap contributors © CARTO", font=_font("body", 15), fill="#5B6B70", anchor="rd")
        img.save(os.path.join(out_dir, slug + ".png"))

        # 2) Share preview: 1200x630, dark panel on the left, map on the right.
        W, H, P = 1200, 630, 470
        m, xy = _basemap(pts, W - P, H, (60, 60, 60), key, style=style, tint=tint)
        img = Image.new("RGB", (W, H), head)
        img.paste(m, (P, 0))
        d = ImageDraw.Draw(img, "RGBA")
        _pins(d, [(x + P, y) for x, y in xy], pts, 18, pin)
        d.rectangle((0, 0, 10, H), fill=accent)
        d.text((52, 70), eyebrow.upper(), font=_font("body", 22, True), fill=accent if not siren else "#BDEFF2")
        fd = _font("display", 58)
        lines = _wrap(d, title or ("Woman-owned " + city), fd, P - 90)[:4]
        y = 120
        for ln in lines:
            d.text((52, y), ln, font=fd, fill="white")
            y += 70
        d.text((52, y + 18), "%d woman-owned places in %s" % (len(pts), city), font=_font("body", 26), fill="#D7F3F5" if siren else "#C8DDE2")
        d.text((52, H - 62), "womanownedmap.com", font=_font("body", 24, True), fill="white")
        d.text((W - 10, H - 6), "© OpenStreetMap © CARTO", font=_font("body", 13), fill="#5B6B70", anchor="rd")
        img.save(os.path.join(out_dir, slug + "-og.png"))
        return slug
    except Exception as ex:
        print("Guide map for %s skipped: %s" % (slug, ex))
        return None
