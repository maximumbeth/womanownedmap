#!/usr/bin/env python3
"""Builds womanownedmap.com from the Woman-Owned Public Feed.

Every page is plain HTML that search engines and AI tools can read, with the
interactive map loaded on top for visitors. Run by GitHub Actions every night.

  python3 build.py            fetch the live feeds and build into ./site
  python3 build.py --local D  use D/listings.csv and D/cities.csv instead (for testing)
"""
import csv, hashlib, io, json, os, re, shutil, sys, urllib.parse, urllib.request
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts"))
import guidemap, embeds, oneday
from datetime import date
from html import escape

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(ROOT, "site")
S = json.load(open(os.path.join(ROOT, "site.json")))
DOMAIN = S["domain"].rstrip("/")
TODAY = date.today().isoformat()


import hashlib as _hl
def _asset_version():
    h = _hl.md5()
    for f in ("app.js", "app.css", "site.css", "config.js", "photos.js"):
        try:
            h.update(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "app", f), "rb").read())
        except OSError:
            pass
    return h.hexdigest()[:10]
AV = _asset_version()

def e(x):
    return escape(str(x or ""), quote=True)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "womanownedmap-build"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def rows_from(text):
    return [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(io.StringIO(text))]


def load_articles():
    """Approved creator articles (Public Feed > Articles tab). Never blocks a build."""
    if "--local" in sys.argv:
        f = os.path.join(sys.argv[sys.argv.index("--local") + 1], "articles.csv")
        return rows_from(open(f).read()) if os.path.exists(f) else []
    try:
        cfg = open(os.path.join(ROOT, "app", "config.js")).read()
        m = re.search(r'articlesCsvUrl:\s*"([^"]+)"', cfg)
        if not m:
            return []
        rows = rows_from(fetch(m.group(1)))
        rows = [r for r in rows if re.match(r"https?://", r.get("url", "")) and r.get("title")]
        print("Creator articles: %d" % len(rows))
        return rows
    except Exception as ex:
        print("Creator articles skipped: %s" % ex)
        return []


VID_RE = re.compile(r"(instagram\.com/(?:reel|reels|p)/([A-Za-z0-9_-]+))|(tiktok\.com/@[^/]+/video/(\d+))")


def video_embed(a):
    m = VID_RE.search(a.get("url", ""))
    if not m:
        return ""
    src = ("https://www.instagram.com/reel/%s/embed" % m.group(2)) if m.group(1) else ("https://www.tiktok.com/embed/v2/%s" % m.group(4))
    by = a.get("creator_handle") or a.get("creator_name") or ""
    return ('<figure class="st-vid"><iframe src="%s" loading="lazy" allowfullscreen title="%s"></iframe><figcaption>%s</figcaption></figure>'
            % (e(src), e(a.get("title") or "Video"), ("Video by " + e(by)) if by else ""))


def art_item(a):
    by = a.get("creator_name") or a.get("creator_handle") or ""
    return ('<li class="st-art"><a href="%s" rel="noopener">%s</a>%s%s</li>'
            % (e(a["url"]), e(a["title"]), (' <span>by %s</span>' % e(by)) if by else "",
               ('<p>%s</p>' % e(a["summary"])) if a.get("summary") else ""))


def load():
    if "--local" in sys.argv:
        d = sys.argv[sys.argv.index("--local") + 1]
        return rows_from(open(os.path.join(d, "listings.csv")).read()), rows_from(open(os.path.join(d, "cities.csv")).read())
    cfg = open(os.path.join(ROOT, "app", "config.js")).read()
    lu = re.search(r'listingsCsvUrl:\s*"([^"]+)"', cfg).group(1)
    cu = re.search(r'citiesCsvUrl:\s*"([^"]+)"', cfg).group(1)
    listings = rows_from(fetch(lu))
    if len(listings) < 100:
        sys.exit("The listings feed came back with only %d rows. Not publishing, so the live site stays as it was." % len(listings))
    return listings, rows_from(fetch(cu))


# ---------- categories (match the app) ----------
CATS = [
    ("Food and drink", "food", "Eat and drink", "Restaurant"),
    ("Shops", "shops", "Shops", "Store"),
    ("Stays", "stays", "Stays", "LodgingBusiness"),
    ("Things to do", "todo", "Things to do", "TouristAttraction"),
    ("Wellness and beauty", "well", "Wellness and beauty", "HealthAndBeautyBusiness"),
    ("Tours and activities", "tours", "Tours and activities", "TouristTrip"),
]


NOUN = {"food": "place to eat and drink", "shops": "shop", "stays": "place to stay", "todo": "thing to do",
        "well": "wellness and beauty spot", "tours": "tour company"}


def noun_of(r):
    cid, label, _ = cat_of(r)
    return NOUN.get(cid) or label.lower()


def cat_of(r):
    c = r.get("category", "")
    for name, cid, label, schema in CATS:
        if c == name:
            return cid, label, schema
    if r.get("listing_type") == "Online":
        return "online", c or "Brands and services", "Organization"
    if r.get("listing_type") == "Tour":
        return "tours", c or "Tours and activities", "TouristTrip"
    return "other", c or "Places", "LocalBusiness"


def slugify(s):
    s = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    return s or "place"


def url_fix(u):
    u = (u or "").strip()
    if not u:
        return ""
    return u if re.match(r"https?://", u) else "https://" + u


def ig_url(h):
    h = (h or "").strip().lstrip("@")
    if not h:
        return ""
    return h if h.startswith("http") else "https://www.instagram.com/" + h


def plural(n, one, many=None):
    return "{:,} {}".format(n, one if n == 1 else (many or one + "s"))


# ---------- page shell ----------
def ga():
    gid = S.get("google_analytics_id", "")
    if not gid:
        return ""
    return ('<script async src="https://www.googletagmanager.com/gtag/js?id=%s"></script>\n'
            '<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}gtag("js",new Date());gtag("config","%s");</script>\n') % (gid, gid)


NAV = [("/", "Home"), ("/#browse", "Browse"), ("/#map", "Map"), ("/cities/", "Cities"), ("/#deals", "Deals"),
       (S["trips_url"], "Trips"), ("/#saved", "My list"), ("/about/", "About"), ("/destinations/", "For destinations")]


def page(path, title, desc, body, jsonld=None, app_attrs="", noapp=False, image=""):
    canon = DOMAIN + path
    ld = "".join('<script type="application/ld+json">%s</script>\n' % json.dumps(x, ensure_ascii=False) for x in (jsonld or []))
    nav = "".join('<a href="%s">%s</a>' % (e(h), e(t)) for h, t in NAV)
    app = "" if noapp else (
        '<script src="/assets/config.js?v=%s"></script>\n<script src="/assets/photos.js?v=%s"></script>\n' % (AV, AV) + ''
        '<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.js"></script>\n'
        '<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet.markercluster/1.5.3/leaflet.markercluster.js"></script>\n'
        '<script src="/assets/app.js?v=%s"></script>\n' % AV)
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>%(title)s</title>
<meta name="description" content="%(desc)s">
<link rel="canonical" href="%(canon)s">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Woman-Owned Map">
<meta property="og:title" content="%(title)s">
<meta property="og:description" content="%(desc)s">
<meta property="og:url" content="%(canon)s">
<meta property="og:image" content="%(image)s">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="/assets/logo.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Figtree:wght@400;600;700&family=IBM+Plex+Mono:wght@400;600&family=Young+Serif&display=swap">
<link rel="stylesheet" href="/assets/vendor.css">
<link rel="stylesheet" href="/assets/app.css?v=%(av)s">
<link rel="stylesheet" href="/assets/site.css?v=%(av)s">
%(ga)s%(ld)s</head>
<body>
<div id="wo-app" %(attrs)s>
<div class="wo-static">
<header class="st-head"><a class="st-brand" href="/"><img src="/assets/logo.png" alt="" width="34" height="34"><span><b>Woman-Owned</b><small>by Wanderful</small></span></a><nav aria-label="Main">%(nav)s</nav></header>
<main>
%(body)s
</main>
</div>
</div>
<footer class="st-foot"><p><a href="/"><b>Woman-Owned Map</b></a> is a free directory of woman-owned places to visit, powered by <a href="https://sheswanderful.com">Wanderful</a>, the global community for women who travel.</p>
<p><a href="%(news)s"><b>Get our newsletter</b></a> · <a href="/about/">About the map</a> · <a href="/cities/">All city guides</a> · <a href="%(trips)s">Woman-owned trips</a> · <a href="%(submit)s">Add a place</a> · <a href="https://sheswanderful.com/join">Become a member</a> · <a href="/destinations/">For destinations and partners</a></p></footer>
%(app)s</body>
</html>
""" % dict(title=e(title), desc=e(desc), canon=e(canon), domain=DOMAIN, image=e(share_img(image)), ga=ga(), ld=ld, attrs=app_attrs, nav=nav, body=body,
           app=app, av=AV, trips=e(S["trips_url"]), submit=e(S["submit_url"]), news=e(S.get("newsletter_url", "https://sheswanderful.beehiiv.com/subscribe")))


def media_url(u):
    """Photo links people paste (Google Drive, Dropbox) turned into direct image links."""
    u = (u or "").strip()
    m = re.search(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?id=|thumbnail\?id=)([\w-]+)", u)
    if m:
        return "https://lh3.googleusercontent.com/d/%s=w1200" % m.group(1)
    if "dropbox.com" in u:
        return re.sub(r"[?&]dl=0", "", u).replace("www.dropbox.com", "dl.dropboxusercontent.com")
    return u if u.startswith("http") else ""


def share_img(u):
    """The picture shown when a page link is shared (Substack, Facebook, iMessage...)."""
    if not u:
        return DOMAIN + "/assets/share.jpg"
    return u if u.startswith("http") else DOMAIN + u


def carto_key():
    try:
        m = re.search(r'cartoKey:\s*"([^"]*)"', open(os.path.join(ROOT, "app", "config.js")).read())
        return m.group(1) if m and not m.group(1).startswith("PASTE_") else ""
    except Exception:
        return ""


CARTO_KEY = carto_key()


def write(path, html):
    fp = os.path.join(SITE, path.lstrip("/"))
    if path.endswith("/"):
        fp = os.path.join(fp, "index.html")
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    open(fp, "w").write(html)
    HASHES[path] = hashlib.sha1(html.encode("utf-8")).hexdigest()[:16]


HASHES = {}


def moved(old_path, new_path):
    """A tiny page that sends old map.sheswanderful.com links to their new home."""
    to = DOMAIN + new_path
    html = ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Moved</title>'
            '<meta name="robots" content="noindex"><link rel="canonical" href="%s">'
            '<meta http-equiv="refresh" content="0; url=%s"><script>location.replace(%s)</script></head>'
            '<body><p>This page moved to <a href="%s">%s</a>.</p></body></html>') % (e(to), e(to), json.dumps(to), e(to), e(to))
    fp = os.path.join(SITE, old_path.strip("/"), "index.html")
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    open(fp, "w").write(html)


def list_endpoint():
    m = re.search(r'listEndpoint:\s*"([^"]+)"', open(os.path.join(ROOT, "app", "config.js")).read())
    return m.group(1) if m and not m.group(1).startswith("PASTE_") else ""


def day_email(city, ids, title, page_url):
    """An email box for pages without the map app: sends the route the same way the app sends a saved list."""
    ep = list_endpoint()
    if not ep:
        return ""
    return ('<section class="st-dayemail" id="st-dayemail"><h2>Get this route in your inbox</h2>'
            '<p>We\'ll email you every stop with a walking route in Google Maps, so it\'s on your phone when you land in %s.</p>'
            '<form data-ep="%s" data-saved="%s" data-title="%s" data-page="%s" novalidate>'
            '<input name="email" type="email" required placeholder="you@example.com" aria-label="Email address" autocomplete="email"> <button type="submit">Email me the route</button>'
            '<label><input name="optin" type="checkbox"> Also send me Wanderful\'s newsletter with new woman-owned places and member deals. Unsubscribe any time.</label>'
            '<p class="st-msg" role="status"></p></form></section>'
            '<script>document.querySelectorAll(".st-dayemail form").forEach(function(f){f.addEventListener("submit",function(ev){ev.preventDefault();'
            'var em=f.email.value.trim(),m=f.querySelector(".st-msg");if(!/^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$/.test(em)){m.textContent="Enter an email address like name@example.com.";return;}'
            'm.textContent="Sending...";fetch(f.dataset.ep,{method:"POST",mode:"no-cors",body:new URLSearchParams({email:em,optin:f.optin.checked?"yes":"no",saved:f.dataset.saved,mode:"walking",title:f.dataset.title,page:f.dataset.page})})'
            '.then(function(){m.textContent="Sent. Check your inbox for the route.";if(window.gtag)gtag("event","email_guide",{source:"one_day",city_guide:location.pathname.split("/")[1]});},function(){m.textContent="That didn\u2019t send. Check your connection and try again.";});});});</script>'
            ) % (e(city), e(ep), e(ids), e(title), e(page_url))


def short_link(path, to):
    """womanownedmap.com/<path> forwards to a form or signup page (easy to say and type)."""
    html = ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Woman-Owned Map</title>'
            '<meta name="robots" content="noindex"><meta http-equiv="refresh" content="0; url=%s"><script>location.replace(%s)</script></head>'
            '<body><p><a href="%s">Continue</a></p></body></html>') % (e(to), json.dumps(to), e(to))
    fp = os.path.join(SITE, path.strip("/"), "index.html")
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    open(fp, "w").write(html)


def page_dates(urls):
    """Keep each page's last-changed date between builds, and list the pages that changed (for IndexNow)."""
    old = {}
    try:
        with urllib.request.urlopen(DOMAIN + "/manifest.json", timeout=20) as f:
            old = json.loads(f.read().decode("utf-8"))
    except Exception:
        pass
    new, changed = {}, []
    for u in urls:
        h = HASHES.get(u, "")
        o = old.get(u) or {}
        if o.get("h") == h:
            new[u] = o
        else:
            new[u] = {"h": h, "d": TODAY}
            changed.append(DOMAIN + u)
    gone = [DOMAIN + u for u in old if u not in new]
    json.dump(new, open(os.path.join(SITE, "manifest.json"), "w"), separators=(",", ":"))
    open(os.path.join(SITE, "indexnow.txt"), "w").write("\n".join((changed + gone)[:10000]) + "\n")
    if S.get("indexnow_key"):
        open(os.path.join(SITE, S["indexnow_key"] + ".txt"), "w").write(S["indexnow_key"])
    return new


# ---------- content blocks ----------
def place_url(r):
    return "/places/%s/" % slugify(r["listing_id"])


COUNTRY_NAMES = {"AC": "Ascension Island", "AD": "Andorra", "AE": "United Arab Emirates", "AF": "Afghanistan", "AG": "Antigua & Barbuda", "AI": "Anguilla", "AL": "Albania", "AM": "Armenia", "AN": "Curaçao", "AO": "Angola", "AQ": "Antarctica", "AR": "Argentina", "AS": "American Samoa", "AT": "Austria", "AU": "Australia", "AW": "Aruba", "AX": "Åland Islands", "AZ": "Azerbaijan", "BA": "Bosnia & Herzegovina", "BB": "Barbados", "BD": "Bangladesh", "BE": "Belgium", "BF": "Burkina Faso", "BG": "Bulgaria", "BH": "Bahrain", "BI": "Burundi", "BJ": "Benin", "BL": "St. Barthélemy", "BM": "Bermuda", "BN": "Brunei", "BO": "Bolivia", "BQ": "Caribbean Netherlands", "BR": "Brazil", "BS": "Bahamas", "BT": "Bhutan", "BU": "Myanmar (Burma)", "BV": "Bouvet Island", "BW": "Botswana", "BY": "Belarus", "BZ": "Belize", "CA": "Canada", "CC": "Cocos (Keeling) Islands", "CD": "Congo - Kinshasa", "CF": "Central African Republic", "CG": "Congo - Brazzaville", "CH": "Switzerland", "CI": "Côte d’Ivoire", "CK": "Cook Islands", "CL": "Chile", "CM": "Cameroon", "CN": "China", "CO": "Colombia", "CP": "Clipperton Island", "CQ": "Sark", "CR": "Costa Rica", "CS": "Serbia", "CU": "Cuba", "CV": "Cape Verde", "CW": "Curaçao", "CX": "Christmas Island", "CY": "Cyprus", "CZ": "Czechia", "DD": "Germany", "DE": "Germany", "DG": "Diego Garcia", "DJ": "Djibouti", "DK": "Denmark", "DM": "Dominica", "DO": "Dominican Republic", "DY": "Benin", "DZ": "Algeria", "EA": "Ceuta & Melilla", "EC": "Ecuador", "EE": "Estonia", "EG": "Egypt", "EH": "Western Sahara", "ER": "Eritrea", "ES": "Spain", "ET": "Ethiopia", "EU": "European Union", "EZ": "Eurozone", "FI": "Finland", "FJ": "Fiji", "FK": "Falkland Islands", "FM": "Micronesia", "FO": "Faroe Islands", "FR": "France", "FX": "France", "GA": "Gabon", "GB": "United Kingdom", "GD": "Grenada", "GE": "Georgia", "GF": "French Guiana", "GG": "Guernsey", "GH": "Ghana", "GI": "Gibraltar", "GL": "Greenland", "GM": "Gambia", "GN": "Guinea", "GP": "Guadeloupe", "GQ": "Equatorial Guinea", "GR": "Greece", "GS": "South Georgia & South Sandwich Islands", "GT": "Guatemala", "GU": "Guam", "GW": "Guinea-Bissau", "GY": "Guyana", "HK": "Hong Kong SAR China", "HM": "Heard & McDonald Islands", "HN": "Honduras", "HR": "Croatia", "HT": "Haiti", "HU": "Hungary", "HV": "Burkina Faso", "IC": "Canary Islands", "ID": "Indonesia", "IE": "Ireland", "IL": "Israel", "IM": "Isle of Man", "IN": "India", "IO": "British Indian Ocean Territory", "IQ": "Iraq", "IR": "Iran", "IS": "Iceland", "IT": "Italy", "JE": "Jersey", "JM": "Jamaica", "JO": "Jordan", "JP": "Japan", "KE": "Kenya", "KG": "Kyrgyzstan", "KH": "Cambodia", "KI": "Kiribati", "KM": "Comoros", "KN": "St. Kitts & Nevis", "KP": "North Korea", "KR": "South Korea", "KW": "Kuwait", "KY": "Cayman Islands", "KZ": "Kazakhstan", "LA": "Laos", "LB": "Lebanon", "LC": "St. Lucia", "LI": "Liechtenstein", "LK": "Sri Lanka", "LR": "Liberia", "LS": "Lesotho", "LT": "Lithuania", "LU": "Luxembourg", "LV": "Latvia", "LY": "Libya", "MA": "Morocco", "MC": "Monaco", "MD": "Moldova", "ME": "Montenegro", "MF": "St. Martin", "MG": "Madagascar", "MH": "Marshall Islands", "MK": "North Macedonia", "ML": "Mali", "MM": "Myanmar (Burma)", "MN": "Mongolia", "MO": "Macao SAR China", "MP": "Northern Mariana Islands", "MQ": "Martinique", "MR": "Mauritania", "MS": "Montserrat", "MT": "Malta", "MU": "Mauritius", "MV": "Maldives", "MW": "Malawi", "MX": "Mexico", "MY": "Malaysia", "MZ": "Mozambique", "NA": "Namibia", "NC": "New Caledonia", "NE": "Niger", "NF": "Norfolk Island", "NG": "Nigeria", "NH": "Vanuatu", "NI": "Nicaragua", "NL": "Netherlands", "NO": "Norway", "NP": "Nepal", "NR": "Nauru", "NU": "Niue", "NZ": "New Zealand", "OM": "Oman", "PA": "Panama", "PE": "Peru", "PF": "French Polynesia", "PG": "Papua New Guinea", "PH": "Philippines", "PK": "Pakistan", "PL": "Poland", "PM": "St. Pierre & Miquelon", "PN": "Pitcairn Islands", "PR": "Puerto Rico", "PS": "Palestinian Territories", "PT": "Portugal", "PW": "Palau", "PY": "Paraguay", "QA": "Qatar", "QO": "Outlying Oceania", "RE": "Réunion", "RH": "Zimbabwe", "RO": "Romania", "RS": "Serbia", "RU": "Russia", "RW": "Rwanda", "SA": "Saudi Arabia", "SB": "Solomon Islands", "SC": "Seychelles", "SD": "Sudan", "SE": "Sweden", "SG": "Singapore", "SH": "St. Helena", "SI": "Slovenia", "SJ": "Svalbard & Jan Mayen", "SK": "Slovakia", "SL": "Sierra Leone", "SM": "San Marino", "SN": "Senegal", "SO": "Somalia", "SR": "Suriname", "SS": "South Sudan", "ST": "São Tomé & Príncipe", "SU": "Russia", "SV": "El Salvador", "SX": "Sint Maarten", "SY": "Syria", "SZ": "Eswatini", "TA": "Tristan da Cunha", "TC": "Turks & Caicos Islands", "TD": "Chad", "TF": "French Southern Territories", "TG": "Togo", "TH": "Thailand", "TJ": "Tajikistan", "TK": "Tokelau", "TL": "Timor-Leste", "TM": "Turkmenistan", "TN": "Tunisia", "TO": "Tonga", "TP": "Timor-Leste", "TR": "Türkiye", "TT": "Trinidad & Tobago", "TV": "Tuvalu", "TW": "Taiwan", "TZ": "Tanzania", "UA": "Ukraine", "UG": "Uganda", "UK": "United Kingdom", "UM": "U.S. Outlying Islands", "UN": "United Nations", "US": "United States", "UY": "Uruguay", "UZ": "Uzbekistan", "VA": "Vatican City", "VC": "St. Vincent & Grenadines", "VD": "Vietnam", "VE": "Venezuela", "VG": "British Virgin Islands", "VI": "U.S. Virgin Islands", "VN": "Vietnam", "VU": "Vanuatu", "WF": "Wallis & Futuna", "WS": "Samoa", "XA": "Pseudo-Accents", "XB": "Pseudo-Bidi", "XK": "Kosovo", "YD": "Yemen", "YE": "Yemen", "YT": "Mayotte", "YU": "Serbia", "ZA": "South Africa", "ZM": "Zambia", "ZR": "Congo - Kinshasa", "ZW": "Zimbabwe", "ZZ": "Unknown Region"}


def country_name(c):
    """Two-letter country codes in the sheet (DM, LB...) as full names (Dominica, Lebanon)."""
    c = (c or "").strip()
    return COUNTRY_NAMES.get(c.upper(), c) if len(c) == 2 else c


def where_of(r, country=True):
    """City, state for US places; city, region, country name elsewhere."""
    ctry = (r.get("country") or "").strip()
    parts = [r.get("city"), r.get("region") if r.get("region") != r.get("city") else ""]
    if country and ctry and ctry.upper() != "US":
        parts.append(country_name(ctry))
    return ", ".join(x for x in parts if x)


def owner_line(r):
    return ('<p class="st-owner">Owned by <b>%s</b></p>' % e(r["founder"])) if r.get("founder") else ""


def place_item(r):
    cid, label, _ = cat_of(r)
    where = where_of(r)
    deal = ('<p class="st-deal">Member deal: %s</p>' % e(r["member_deal"])) if r.get("member_deal") else ""
    return ('<li class="st-item"><h3><a href="%s">%s</a></h3><p class="st-meta">%s%s</p>%s%s%s</li>'
            % (place_url(r), e(r["name"]), e(label), (" · " + e(where)) if where else "",
               ('<p>%s</p>' % e(r["short_description"])) if r.get("short_description") else "", owner_line(r), deal))


def biz_ld(r, cid_schema=None):
    cid, label, schema = cat_of(r)
    d = {"@context": "https://schema.org", "@type": cid_schema or schema, "name": r["name"], "url": DOMAIN + place_url(r)}
    if r.get("short_description"):
        d["description"] = r["short_description"]
    if r.get("address") or r.get("city"):
        d["address"] = {"@type": "PostalAddress", "streetAddress": r.get("address", ""), "addressLocality": r.get("city", ""),
                        "addressRegion": r.get("region", ""), "addressCountry": r.get("country", "")}
    if r.get("lat") and r.get("lng"):
        try:
            d["geo"] = {"@type": "GeoCoordinates", "latitude": float(r["lat"]), "longitude": float(r["lng"])}
        except ValueError:
            pass
    if r.get("founder"):
        d["founder"] = {"@type": "Person", "name": r["founder"]}
    same = [x for x in [url_fix(r.get("website")), ig_url(r.get("instagram"))] if x]
    if same:
        d["sameAs"] = same
    if r.get("photo_url"):
        d["image"] = r["photo_url"]
    d["keywords"] = "woman-owned, women-owned business, " + label
    return d


def crumbs(items):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": DOMAIN + u} for i, (n, u) in enumerate(items)]}


# ---------- build ----------
def main():
    listings, cities = load()
    rows = [r for r in listings if r.get("name") and r.get("listing_id") and r.get("approval", "Approved").startswith("Approved")]
    city_info = {c.get("city_guide"): c for c in cities if c.get("city_guide")}
    places = [r for r in rows if r.get("listing_type") == "Place"]
    others = [r for r in rows if r.get("listing_type") != "Place"]
    by_city = {}
    for r in places:
        if r.get("city_guide"):
            by_city.setdefault(r["city_guide"], []).append(r)
    guides = {g: rs for g, rs in by_city.items() if len(rs) >= 2}
    cid_of = lambda r: cat_of(r)[0]
    DAYS = {}
    for g, rs in guides.items():
        pin = [x for x in re.split(r"[,\s]+", (city_info.get(g, {}).get("day_stops") or "")) if x]
        d = oneday.plan_day(rs, cid_of, pin)
        if d:
            DAYS[g] = d
    IN_DAY = {r["listing_id"]: g for g, d in DAYS.items() for _, r in d}
    geo_places = [r for r in places if oneday.pt(r)]

    def cname(g):
        c = city_info.get(g, {})
        if c.get("display_name"):
            return c["display_name"]
        rs = by_city.get(g) or []
        return rs[0]["city"] if rs and rs[0].get("city") else g.replace("-", " ").title()

    def cregion(g):
        rs = by_city.get(g) or []
        regs = [r.get("region") for r in rs if r.get("region")]
        reg = max(set(regs), key=regs.count) if regs else ""
        ctrys = [r.get("country") for r in rs if r.get("country")]
        ctry = max(set(ctrys), key=ctrys.count) if ctrys else ""
        if ctry and ctry.upper() != "US":
            return ", ".join(x for x in [reg, country_name(ctry)] if x)
        return reg

    if os.path.isdir(SITE):
        shutil.rmtree(SITE)
    os.makedirs(SITE)
    shutil.copytree(os.path.join(ROOT, "app"), os.path.join(SITE, "assets"))
    with open(os.path.join(SITE, "assets", "config.js"), "a") as f:   # which cities have a one-day route, for the map app
        f.write("\nwindow.WO_DAYS = %s;\n" % json.dumps({g: [x["listing_id"] for _, x in d] for g, d in DAYS.items()}))
    ARTS = load_articles()
    json.dump([{k: a.get(k, "") for k in ("url", "title", "creator_name", "creator_handle", "creator_site", "city_guide", "listing_ids", "summary")} for a in ARTS],
              open(os.path.join(SITE, "assets", "articles.json"), "w"), ensure_ascii=False)
    def arts_for_city(g):
        return [a for a in ARTS if g in [x.strip() for x in a.get("city_guide", "").split(",")]]
    def arts_for_place(lid):
        return [a for a in ARTS if lid in [x.strip() for x in re.split(r"[,\s]+", a.get("listing_ids", "")) if x.strip()]]
    open(os.path.join(SITE, "CNAME"), "w").write(DOMAIN.split("//")[1] + "\n")
    urls = []

    countries = len(set(r.get("country") for r in places if r.get("country")))
    order = sorted(guides, key=lambda g: (-len(guides[g]), cname(g)))

    # --- home ---
    top = order[:12]
    body = ['<section class="st-hero"><h1>Go where women own the place</h1>'
            '<p class="st-lede">The Woman-Owned Map is a free directory of %s woman-owned places to visit in %d countries: restaurants, cafes, bookstores, hotels, shops and walking tours, plus %d woman-owned tour companies, trip companies and travel brands. Search a city, save the places you love, and turn your list into a walking route.</p>'
            '<p class="st-lede">Every listing is at least 50%% owned by a woman. The map is built by <a href="https://sheswanderful.com">Wanderful</a>, a community of women who travel, and anyone can add a place.</p></section>'
            % ("{:,}".format(len(places)), countries, len(others))]
    body.append('<section><h2>City guides</h2><ul class="st-cities">%s</ul><p><a href="/cities/">See all %d city guides</a></p></section>'
                % ("".join('<li><a href="/%s/">Woman-owned %s</a> <span>%s</span></li>' % (g, e(cname(g)), plural(len(guides[g]), "place")) for g in top), len(guides)))
    by_type = {}
    for r in others:
        by_type.setdefault(cat_of(r)[1], []).append(r)
    body.append('<section><h2>Woman-owned tours, trip companies and travel brands</h2>%s</section>' % "".join(
        '<h3>%s</h3><ul class="st-links">%s</ul>' % (e(t), "".join('<li><a href="%s">%s</a></li>' % (place_url(r), e(r["name"])) for r in sorted(rs, key=lambda x: x["name"].lower())))
        for t, rs in sorted(by_type.items())))
    home_ld = [{"@context": "https://schema.org", "@type": "WebSite", "name": "Woman-Owned Map", "alternateName": ["Woman Owned Map", "The Woman-Owned Map"], "url": DOMAIN + "/",
                "publisher": {"@type": "Organization", "name": "Wanderful", "url": "https://sheswanderful.com", "logo": DOMAIN + "/assets/logo.png",
                              "sameAs": ["https://www.instagram.com/womanownedmap", "https://sheswanderful.com"]}}]
    write("/", page("/", "Woman-Owned Map: woman-owned places to visit, by city | Wanderful",
                    "A free directory of %s woman-owned restaurants, cafes, shops, hotels and tours in %d countries, with city guides and walking routes. By Wanderful." % ("{:,}".format(len(places)), countries),
                    "\n".join(body), home_ld))
    urls.append("/")

    # --- all cities ---
    groups = {}
    for g in order:
        rs = guides[g]
        cs = [r.get("country") for r in rs if r.get("country")]
        groups.setdefault(max(set(cs), key=cs.count) if cs else "", []).append(g)
    body = ['<section class="st-hero"><h1>Woman-owned city guides</h1><p class="st-lede">%d city guides to woman-owned restaurants, shops, stays and things to do. Each guide has a map, the owners\' names, and a walking route you can build as you go.</p></section>' % len(guides)]
    for country in sorted(groups, key=lambda c: (c != "US", c)):
        body.append('<section><h2>%s</h2><ul class="st-cities">%s</ul></section>' % (e({"US": "United States", "": "More places"}.get(country, country)),
                    "".join('<li><a href="/%s/">%s</a> <span>%s</span></li>' % (g, e(cname(g)), plural(len(guides[g]), "place")) for g in sorted(groups[country], key=cname))))
    write("/cities/", page("/cities/", "Woman-owned city guides | Woman-Owned Map",
                           "Browse %d city guides to woman-owned restaurants, shops, hotels and things to do." % len(guides), "\n".join(body),
                           [crumbs([("Woman-Owned Map", "/"), ("City guides", "/cities/")])], 'data-view="cities"'))
    urls.append("/cities/")

    # --- city guides ---
    for g in order:
        rs = sorted(guides[g], key=lambda r: (not r.get("photo_url"), r["name"].lower()))
        c = city_info.get(g, {})
        name, region = cname(g), cregion(g)
        place_name = name + (", " + region if region and region != name else "")
        counts = {}
        for r in rs:
            counts.setdefault(cat_of(r)[1], []).append(r)
        summary = ", ".join("%d %s" % (len(v), k.lower()) for k, v in sorted(counts.items(), key=lambda kv: -len(kv[1])))
        highlights = [r["name"] + (" (owned by %s)" % r["founder"] if r.get("founder") else "") for r in rs[:4]]
        answer = ("The Woman-Owned Map lists %s in %s: %s. Places to start include %s."
                  % (plural(len(rs), "woman-owned place"), place_name, summary, ", ".join(highlights[:-1]) + " and " + highlights[-1] if len(highlights) > 1 else highlights[0]))
        body = ['<nav class="st-crumbs"><a href="/">Woman-Owned Map</a> › <a href="/cities/">City guides</a> › %s</nav>' % e(name),
                '<section class="st-hero"><h1>Woman-owned %s</h1><p class="st-answer">%s</p>%s</section>'
                % (e(place_name), e(answer), ('<p class="st-lede">%s</p>' % e(c["intro"])) if c.get("intro") else "")]
        if g in DAYS:
            body.append('<section class="st-day-cta"><h2>Only have a day in %s?</h2><p>%s</p><p><a href="/%s/one-day/">See the one-day walking route</a></p></section>'
                        % (e(name), e("A walkable day of woman-owned places, from %s to %s." % (DAYS[g][0][1]["name"], DAYS[g][-1][1]["name"])), g))
        share = media_url(c.get("hero_photo_url"))
        if c.get("siren_guide_url"):
            gm = guidemap.make(g, name, [r for r in rs + [o for o in others if o.get("city_guide") == g and o.get("listing_type") == "Tour"] if r.get("lat") and r.get("lng")], os.path.join(SITE, "assets", "guidemaps"),
                               CARTO_KEY, title=c.get("siren_guide_title") or ("Woman-owned " + name), eyebrow="A Siren Guide", siren=True)
            if gm:
                share = "/assets/guidemaps/%s-og.png" % g
            body.append('<section class="st-siren"><p class="st-eyebrow">A Siren Guide, free for Wanderful members</p><h2><a href="%s">%s</a></h2><p>%s</p><p><a href="%s">Read the guide</a>%s</p></section>'
                        % (e(c["siren_guide_url"]), e(c.get("siren_guide_title") or "The Siren guide to " + name),
                           e(c.get("siren_guide_blurb") or "Reporting on the women shaping travel in %s." % name), e(c["siren_guide_url"]),
                           (' · <a href="/assets/guidemaps/%s.png">Map of these places (picture)</a>' % g) if gm else ""))
        for label, items in sorted(counts.items(), key=lambda kv: -len(kv[1])):
            body.append('<section><h2>%s in %s</h2><ul class="st-list">%s</ul></section>' % (e(label), e(name), "".join(place_item(r) for r in items)))
        ca = [a for a in arts_for_city(g) if not VID_RE.search(a.get("url", ""))]
        cv = [a for a in arts_for_city(g) if VID_RE.search(a.get("url", ""))]
        if cv:
            body.append('<section><h2>Watch: %s on video</h2><div class="st-vids">%s</div></section>' % (e(name), "".join(video_embed(a) for a in cv[:3])))
        if ca:
            body.append('<section><h2>Read before you go: %s by travel creators</h2><ul class="st-arts">%s</ul></section>' % (e(name), "".join(art_item(a) for a in ca[:12])))
        extra = []
        for key, lab in [("getting_there", "Getting there"), ("getting_around", "Getting around"), ("good_to_know", "Good to know")]:
            if c.get(key):
                extra.append('<h3>%s</h3><p>%s</p>' % (lab, e(c[key])))
        if extra:
            body.append('<section><h2>Know before you go</h2>%s</section>' % "".join(extra))
        if c.get("local_hub_url"):
            body.append('<section><h2>Meet women who travel in %s</h2><p>%s</p><p><a href="%s">Join the %s</a></p></section>'
                        % (e(name), e(c.get("hub_about") or "Wanderful's local hub hosts meetups at places in this guide and shares local tips."),
                           e(c["local_hub_url"]), e(c.get("local_hub_name") or "Wanderful local hub")))
        body.append('<section><h2>Wrote about %s?</h2><p>Travel creators: <a href="https://docs.google.com/forms/d/e/1FAIpQLSeW3ceuCHqFmRNCuXV7qP1NkP6caQ8dYJmPfuI9LzB6UnhuNQ/viewform">share your article</a> about a woman-owned place here, and we may feature it on this guide with a link back to you.</p></section>' % e(name))
        body.append('<section><h2>Put this guide on your website</h2><p>Tourism boards, hotels and local partners can embed a live map of woman-owned %s for free. <a href="/destinations/?city=%s">Get the embed code</a>.</p></section>' % (e(name), e(g)))
        body.append('<section><h2>Know a woman-owned place in %s we\'re missing?</h2><p><a href="%s">Add it to the map</a>. It takes about two minutes.</p></section>' % (e(name), e(S["submit_url"])))
        ld = [crumbs([("Woman-Owned Map", "/"), ("City guides", "/cities/"), (name, "/%s/" % g)]),
              {"@context": "https://schema.org", "@type": "ItemList", "name": "Woman-owned places in " + place_name, "numberOfItems": len(rs),
               "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": DOMAIN + place_url(r), "name": r["name"]} for i, r in enumerate(rs)]}]
        desc = "%s in %s, with owners' names, a map and walking routes. %s." % (plural(len(rs), "woman-owned place"), place_name, summary[0].upper() + summary[1:])
        write("/%s/" % g, page("/%s/" % g, ("Woman-owned %s: %s to visit" % (name, plural(len(rs), "place"))) + (" | Woman-Owned Map" if len(name) < 18 else ""), desc[:300], "\n".join(body), ld, 'data-city="%s"' % e(g), image=share))
        urls.append("/%s/" % g)
        write("/embed/%s/" % g, embeds.city_page(DOMAIN, g, name, region, rs, place_url, CARTO_KEY, S.get("google_analytics_id", "")))

    # --- one-day walking routes ---
    for g, day in sorted(DAYS.items()):
        c = city_info.get(g, {})
        name = cname(g)
        stops = [x for _, x in day]
        intro = c.get("day_intro") or ("A walkable day of woman-owned places in %s: %s, with every stop a short walk from the last. Save it to your phone before you go."
                                       % (name, ", then ".join(["%s for %s" % (x["name"], lab.lower()) if lab in ("Morning", "Lunch", "Evening") else x["name"] for lab, x in day[:3]]) + (" and more" if len(day) > 3 else "")))
        h1 = c.get("day_title") or ("A woman-owned day in %s" % name)
        items, prev = [], None
        for lab, x in day:
            p = oneday.pt(x)
            leg = ('<p class="st-leg">%s from %s</p>' % (oneday.walk_label(oneday.km(prev[1], p)), e(prev[0]))) if prev else ""
            prev = (x["name"], p)
            items.append('<li class="st-stop">%s<p class="st-eyebrow">%s · %s</p><h2><a href="%s">%s</a></h2>%s%s%s</li>'
                         % (leg, e(lab), e(cat_of(x)[1]), place_url(x), e(x["name"]), owner_line(x),
                            ('<p>%s</p>' % e(x["short_description"])) if x.get("short_description") else "",
                            ('<p><b>Don\'t miss:</b> %s</p>' % e(x["why_visit"])) if x.get("why_visit") else ""))
        total = sum(oneday.walk_min(oneday.km(oneday.pt(a), oneday.pt(b))) for a, b in zip(stops, stops[1:]))
        ids = ".".join(x["listing_id"] for x in stops)
        body = ['<nav class="st-crumbs"><a href="/">Woman-Owned Map</a> › <a href="/cities/">City guides</a> › <a href="/%s/">%s</a> › One day</nav>' % (g, e(name)),
                '<section class="st-hero"><p class="st-eyebrow">One-day walking route · %d stops · about %d minutes of walking</p><h1>%s</h1><p class="st-lede">%s</p>'
                '<p class="st-btns"><a class="st-btn" href="%s" rel="noopener">Open the route in Google Maps</a> <a class="st-btn st-ghost" href="#st-dayemail">Email it to me</a></p></section>'
                % (len(stops), total, e(h1), e(intro), e(oneday.maps_route(stops))),
                '<ol class="st-day">%s</ol>' % "".join(items),
                day_email(name, ids, "A woman-owned day in " + name, DOMAIN + "/%s/" % g),
                '<section><h2>Want more than a day?</h2><p>The <a href="/%s/">woman-owned %s guide</a> has %s, with a map and the owners\' names.</p></section>' % (g, e(name), plural(len(guides[g]), "place"))]
        ld = [crumbs([("Woman-Owned Map", "/"), ("City guides", "/cities/"), (name, "/%s/" % g), ("One day", "/%s/one-day/" % g)]),
              {"@context": "https://schema.org", "@type": "TouristTrip", "name": h1, "description": intro,
               "itinerary": {"@type": "ItemList", "numberOfItems": len(stops),
                             "itemListElement": [{"@type": "ListItem", "position": i + 1, "item": {"@type": cat_of(x)[2], "name": x["name"], "url": DOMAIN + place_url(x)}} for i, x in enumerate(stops)]}}]
        u = "/%s/one-day/" % g
        write(u, page(u, "%s: a walking route through %d woman-owned places" % (h1, len(stops)), intro[:300], "\n".join(body), ld, noapp=True,
                      image=media_url(c.get("hero_photo_url")) or media_url(stops[0].get("photo_url"))))
        urls.append(u)

    # --- place pages ---
    seen = set()
    for r in rows:
        u = place_url(r)
        if u in seen:
            continue
        seen.add(u)
        cid, label, schema = cat_of(r)
        g = r.get("city_guide") if r.get("city_guide") in guides else ""
        where = where_of(r)
        lead = "%s is a woman-owned %s%s." % (r["name"], noun_of(r), (" in " + where) if where and r.get("listing_type") == "Place" else "")
        facts = []
        if r.get("founder"):
            facts.append(("Owned by", e(r["founder"])))
        if r.get("address"):
            facts.append(("Address", e(", ".join(x for x in [r["address"], r.get("city"), r.get("region")] if x))))
        if r.get("ownership_badges"):
            facts.append(("Also", e(r["ownership_badges"])))
        if r.get("accessibility"):
            facts.append(("Accessibility", e(r["accessibility"])))
        if (r.get("reservation_url") or "").startswith("http"):
            facts.append(("Reservations", '<a href="%s" rel="nofollow noopener">Reserve a table</a>' % e(r["reservation_url"])))
        if r.get("member_deal"):
            facts.append(("Wanderful member deal", e(r["member_deal"]) + ' (<a href="https://sheswanderful.com/join">members get the code</a>)'))
        links = []
        if url_fix(r.get("website")):
            links.append('<a href="%s" rel="noopener">Website</a>' % e(url_fix(r["website"])))
        if ig_url(r.get("instagram")):
            links.append('<a href="%s" rel="noopener">Instagram</a>' % e(ig_url(r["instagram"])))
        if r.get("google_maps_link"):
            links.append('<a href="%s" rel="noopener">Google Maps</a>' % e(r["google_maps_link"]))
        elif r.get("google_place_id"):
            links.append('<a href="https://www.google.com/maps/search/?api=1&query=%s&query_place_id=%s" rel="noopener">Google Maps</a>' % (e(r["name"]), e(r["google_place_id"])))
        more = ""
        near_all = oneday.nearby(r, geo_places, n=999) if r.get("listing_type") == "Place" else []
        near = near_all[:6]
        if len(near) >= 2:
            walk = oneday.afternoon(r, near, cid_of)
            items = "".join('<li><a href="%s">%s</a> <span>%s · %s</span></li>' % (place_url(x), e(x["name"]), e(cat_of(x)[1]), oneday.walk_label(d)) for d, x in near)
            plan = ""
            if walk:
                plan = ('<p class="st-plan"><b>Make an afternoon of it:</b> start at %s, then walk to %s. <a href="%s" rel="noopener">Walking route in Google Maps</a></p>'
                        % (e(r["name"]), " and ".join(e(x["name"]) for x in walk[1:]), e(oneday.maps_route(walk))))
            day = ('<p><a href="/%s/one-day/">%s is a stop on our one-day route through %s</a></p>' % (IN_DAY[r["listing_id"]], e(r["name"]), e(cname(IN_DAY[r["listing_id"]])))) if r["listing_id"] in IN_DAY else ""
            more = '<section class="st-near"><h2>Woman-owned places nearby</h2><ul class="st-nearby">%s</ul>%s%s%s</section>' % (
                items, plan, day, ('<p><a href="/%s/">See the full %s guide</a></p>' % (g, e(cname(g)))) if g else "")
        elif g:
            others_in = [x for x in guides[g] if x is not r][:6]
            more = '<section><h2>More woman-owned places in %s</h2><ul class="st-links">%s</ul><p><a href="/%s/">See the full %s guide</a></p></section>' % (
                e(cname(g)), "".join('<li><a href="%s">%s</a></li>' % (place_url(x), e(x["name"])) for x in others_in), g, e(cname(g)))
        qa = [("Is %s woman-owned?" % r["name"],
               "Yes. %s is at least 50%% owned by women%s. It is listed on the Woman-Owned Map by Wanderful, a free directory of woman-owned places to visit." % (r["name"], (", and is owned by " + r["founder"]) if r.get("founder") else ""))]
        if r.get("listing_type") == "Place" and where:
            qa.append(("Where is %s?" % r["name"], "%s is in %s%s." % (r["name"], where, (", at " + r["address"]) if r.get("address") else "")))
        if len(near) >= 2:
            qa.append(("What woman-owned places are near %s?" % r["name"], "Within a short walk: %s." % ", ".join("%s (%s)" % (x["name"], oneday.walk_label(d)) for d, x in near[:4])))
        if g:
            qa.append(("What other woman-owned places are in %s?" % cname(g), "The Woman-Owned Map lists %d woman-owned places in %s, including %s." % (len(guides[g]), cname(g), ", ".join([x["name"] for x in guides[g] if x is not r][:3]))))
        pa = [a for a in arts_for_place(r.get("listing_id", "")) if not VID_RE.search(a.get("url", ""))]
        pv = [a for a in arts_for_place(r.get("listing_id", "")) if VID_RE.search(a.get("url", ""))]
        if pv:
            more = '<section><h2>Watch</h2><div class="st-vids">%s</div></section>' % "".join(video_embed(a) for a in pv[:4]) + more
        if pa:
            more = '<section><h2>Read more about %s</h2><ul class="st-arts">%s</ul></section>' % (e(r["name"]), "".join(art_item(a) for a in pa[:6])) + more
        more = '<section class="st-qa"><h2>Quick answers</h2>%s</section>' % "".join("<h3>%s</h3><p>%s</p>" % (e(q), e(a)) for q, a in qa) + more
        trail = [("Woman-Owned Map", "/")] + ([("City guides", "/cities/"), (cname(g), "/%s/" % g)] if g else []) + [(r["name"], u)]
        body = ('<nav class="st-crumbs">%s</nav><article class="st-place"><p class="st-meta">%s</p><h1>%s</h1><p class="st-answer">%s</p>%s%s<dl class="st-facts">%s</dl>%s</article>%s'
                % (" › ".join('<a href="%s">%s</a>' % (x[1], e(x[0])) for x in trail[:-1]) + " › " + e(r["name"]),
                   e(label), e(r["name"]), e(lead),
                   ('<p>%s</p>' % e(r["short_description"])) if r.get("short_description") else "",
                   ('<p><b>Don\'t miss:</b> %s</p>' % e(r["why_visit"])) if r.get("why_visit") else "",
                   "".join("<dt>%s</dt><dd>%s</dd>" % f for f in facts),
                   ('<p class="st-links2">%s</p>' % " · ".join(links)) if links else "", more))
        desc = (r.get("short_description") or lead)
        if len(desc) < 90:
            desc += " See it on the Woman-Owned Map%s." % ((", with %d more woman-owned places in %s" % (len(guides[g]) - 1, cname(g))) if g else "")
        if r.get("founder"):
            desc = "Woman-owned, by %s. %s" % (r["founder"], desc)
        if len(near) >= 2:
            nd = " Nearby: %s." % ", ".join("%s (%s)" % (x["name"], oneday.walk_label(d)) for d, x in near[:3])
            desc = (desc if len(desc) + len(nd) <= 300 else desc[:max(0, 297 - len(nd))].rsplit(" ", 1)[0] + "...") + nd
        attrs = ('data-city="%s" ' % e(g) if g else 'data-view="browse" ') + 'data-place="%s"' % e(r["listing_id"])
        title = "%s, %s: woman-owned %s" % (r["name"], r["city"], noun_of(r)) if r.get("city") and r.get("listing_type") == "Place" else "%s: woman-owned %s" % (r["name"], noun_of(r))
        if len(near) >= 3 and r.get("city"):
            t2 = "%s, %s: woman-owned, plus %d more nearby" % (r["name"], r["city"], len(near_all))
            title = t2 if len(t2) <= 70 else title
        if len(title) + 18 <= 65:
            title += " | Woman-Owned Map"
        faq = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in qa]}
        pimg = media_url(r.get("photo_url")) or (("/assets/guidemaps/%s-og.png" % g) if g and os.path.exists(os.path.join(SITE, "assets", "guidemaps", g + "-og.png")) else "")
        write(u, page(u, title, desc[:300], body, [crumbs(trail), biz_ld(r), faq], attrs, image=pimg))
        if r.get("listing_type") in ("Place", "Tour"):
            write("/embed/place/%s/" % slugify(r["listing_id"]), embeds.place_page(DOMAIN, r, u, media_url(r.get("photo_url")), where, label, S.get("google_analytics_id", "")))
        old = (r.get("old_seeker_slug") or "").strip().strip("/")
        if old and re.fullmatch(r"[A-Za-z0-9_\-]+/[A-Za-z0-9_\-.,%]+", old):
            moved("/place/%s/" % old, u)
        urls.append(u)

    # --- about ---
    ABOUT_FAQ = [
        ("What is the Woman-Owned Map?", "A free directory of woman-owned places to visit: hotels, cafes, restaurants, shops, bookstores, breweries, wellness spaces and walking tours, plus woman-founded trip companies, planners and travel brands. Search a city, save the places you love, and turn your list into a walking route."),
        ("What counts as woman-owned?", "A business is listed when it is at least 50% owned by one or more women, including businesses co-owned equally with a partner. Founded by a woman isn't enough on its own. Places on the map need a location travelers can visit."),
        ("Who adds the listings?", "Owners list their own businesses, travelers recommend places they love, and the Wanderful team reviews every submission before it goes live. Listing is always free."),
        ("What do the badges mean?", "Owner verified means the owner submitted or confirmed the listing herself. Certified woman-owned means the business holds a woman-owned certification or is marked women-owned on Google. Badges like Black-owned or LGBTQ+-owned come from owners or the people who nominated them. Member deal means the owner offers something special to Wanderful members."),
        ("How do member deals work?", "Anyone can see which businesses offer a deal. Wanderful members get the codes and redemption details inside the member community."),
        ("Something is wrong or a place closed. What do I do?", "Open the place and tap Report a problem, or use the update form. Our team checks every report and updates the listing, usually within a few days."),
        ("I own a business. How do I update my listing or add a deal?", "Use the update form to change your details, add photos or offer a deal for Wanderful members. Entrepreneur members can also get a Member Host listing with their photo and story."),
        ("Does it cost anything?", "No. The map is free to use and free to be listed on."),
    ]
    # DRAFT COPY: Beth to rewrite in her own words.
    def fig(src, cap, cls=""):
        return '<figure class="ab-fig %s"><img src="/assets/photos/%s" alt="%s" loading="lazy"><figcaption>%s</figcaption></figure>' % (cls, src, e(cap), e(cap))
    def card(h, t, links):
        return '<li class="ab-card"><h3>%s</h3><p>%s</p><p class="ab-links">%s</p></li>' % (h, t, "".join('<a class="ab-btn" href="%s">%s</a>' % (e(u), e(l)) for l, u in links))
    news = S.get("newsletter_url", "https://sheswanderful.beehiiv.com/subscribe")
    body = ['<div class="ab">',
            '<section class="ab-hero"><div><span class="ab-eyebrow">About the map</span><h1>Every trip is a chance to put money in the hands of women</h1>'
            '<p class="ab-lede">The Woman-Owned Map is a free directory of %s woman-owned restaurants, cafes, shops, stays and things to do in %d countries, plus %d woman-owned tour companies, trip planners and travel brands. It\'s free to use and free to be listed.</p>'
            '<p class="ab-links"><a class="ab-btn ab-pri" href="/#browse">Explore the map</a><a class="ab-btn" href="%s">Get our newsletter</a></p></div>'
            % ("{:,}".format(len(places)), countries, len(others), e(news))
            + fig("about-margin-notes.webp", "Sarah Miller of Margin Notes Bookbar in El Paso, TX") + '</section>',
            '<section class="ab-split">' + fig("corazon.webp", "Wanderful creators with Dulcinea Herrera of Cafe Corazon in Kansas City, MO") +
            '<div><h2>Why we built it</h2>'
            '<p>Women own a huge share of the small businesses that make a place worth visiting, but they\'re still harder to find and harder to fund. We wanted one place where you could plan a trip around the women who run a city: who to eat with, where to stay, what to bring home. Every listing names the woman behind it, so you know who you\'re supporting.</p>'
            '<h2>How a place gets on the map</h2>'
            '<p>A business has to be at least 50%% owned by a woman (founded isn\'t enough). Owners can add themselves, and anyone can add a place they love using the same form. Owners who confirm their listing get an <b>Owner verified</b> badge, and businesses with a woman-owned certification, or marked women-owned on Google, get a <b>Certified woman-owned</b> badge. Some owners also offer a deal for Wanderful members.</p>'
            '<p class="ab-links"><a class="ab-btn" href="%s">Add a place</a></p></div></section>'
            % e(S["submit_url"]),
            '<section class="ab-who"><h2>Who we are</h2>'
            '<p class="ab-lede">The map is made by <a href="https://sheswanderful.com/about/">Wanderful</a>, a global community for women who travel. Beth Santos started Wanderful as a travel blog in 2009, and it has grown into a membership community with local hubs around the world, small-group trips, the Women in Travel Summit (WITS) for travel creators, and Siren, our home for reported stories about the women shaping travel. Beth is also the author of <i>Wander Woman</i> and the host of the <i>Wander Woman</i> travel series.</p>'
            '<div class="ab-strip">' + fig("about-wits.webp", "Creators at WITS 2025") + fig("about-peru.webp", "A Wanderful trip to Peru") + fig("about-wits-party.webp", "The WITS opening party") + '</div></section>',
            '<section class="ab-news"><div><h2>Get the map in your inbox</h2><p>New woman-owned places, member deals, trips and stories from the Wanderful community. Free, and you can unsubscribe any time.</p></div>'
            '<p class="ab-links"><a class="ab-btn ab-pri" href="%s">Subscribe free</a></p></section>' % e(news),
            '<section class="ab-join"><h2>Ways to join in</h2><ul class="ab-cards">%s</ul></section>' % "".join([
                card("Become a Wanderful member", "Member deals from the businesses on this map, local hubs and meetups, virtual events and a community of women who travel.", [("Join Wanderful", "https://sheswanderful.com/join")]),
                card("Get our newsletter", "New woman-owned places, member deals, trips and stories from the community, in your inbox.", [("Subscribe free", news)]),
                card("Travel with us", "Small-group trips with Wanderful, plus trips hosted by women-owned companies and our members.", [("Wanderful trips", "https://sheswanderful.com/trips"), ("Woman-owned trips", S["trips_url"])]),
                card("List your business, bigger", "Entrepreneur members get a Member Host listing with their photo and story, top placement and a spot in our newsletter.", [("Entrepreneur membership", "https://sheswanderful.com/join-smb")]),
                card("Read Siren", "New stories every Monday about the women shaping travel, from the people who know them best.", [("Subscribe to Siren", "https://sirenbywanderful.substack.com")]),
                card("Come to WITS", "The Women in Travel Summit brings together travel creators, brands and destinations every year.", [("Women in Travel Summit", "https://witsummit.com/")]),
                card("Wander Woman", "Beth\'s book about the history and future of women who travel, and the travel series that brings it to the screen.", [("Read the book", "https://sheswanderful.com/wanderwomanbook"), ("Follow the show", "https://www.instagram.com/wanderwomanshow")]),
                card("Follow the map", "New places, recent member deals and the women behind them.", [("@womanownedmap", "https://www.instagram.com/womanownedmap"), ("@sheswanderful", "https://www.instagram.com/sheswanderful")]),
                card("Partner with us", "Destinations and brands work with Wanderful to spotlight the women behind their hotels, restaurants, shops and tours.", [("Work with Wanderful", "https://sheswanderful.com/collaborate")]),
            ]),
            '<section class="ab-faq" id="faq"><h2>Questions</h2>%s</section>' % "".join('<details><summary>%s</summary><p>%s</p></details>' % (e(q), e(a)) for q, a in ABOUT_FAQ),
            '</div>']
    write("/about/", page("/about/", "About the Woman-Owned Map | Wanderful",
                          "Why we built a free map of woman-owned places to visit, how businesses get listed, who Wanderful is and how to join in.",
                          "\n".join(body), [crumbs([("Woman-Owned Map", "/"), ("About", "/about/")]),
                          {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in ABOUT_FAQ]},
                          {"@context": "https://schema.org", "@type": "AboutPage", "name": "About the Woman-Owned Map", "url": DOMAIN + "/about/",
                           "publisher": {"@type": "Organization", "name": "Wanderful", "url": "https://sheswanderful.com", "foundingDate": "2009", "founder": {"@type": "Person", "name": "Beth Santos"}}}],
                          noapp=True))
    urls.append("/about/")

    # --- promo kit for listed businesses ---
    # DRAFT COPY: Beth to rewrite in her own words.
    def dl(src, label, note):
        return ('<li class="ab-card"><img src="/assets/promo/%s" alt="%s" loading="lazy" style="width:100%%;border-radius:12px;margin-bottom:12px;padding:%s;background:%s">'
                '<h3>%s</h3><p>%s</p><p class="ab-links"><a class="ab-btn" href="/assets/promo/%s" download>Download</a></p></li>' % (src, e(label), "18px" if "logo" in src else "0", "#0292A9" if "white" in src else ("#fff" if "logo" in src else "transparent"), e(label), e(note), src))
    snippet = ('<a href="https://womanownedmap.com/places/YOUR-LISTING/">'
               '<img src="https://womanownedmap.com/assets/promo/woman-owned-map-badge-dark.png" alt="Find us on the Woman-Owned Map" width="300"></a>')
    pk = ['<div class="ab">',
          '<section class="ab-hero"><div><span class="ab-eyebrow">For businesses on the map</span><h1>You\'re on the Woman-Owned Map. Tell people!</h1>'
          '<p class="ab-lede">Everything you need to let your customers know they can find you on the Woman-Owned Map: graphics for Instagram and your website, our logo, caption ideas and how to tag us on Instagram at @womanownedmap. Free to use, no permission needed.</p>'
          '<p class="ab-links"><a class="ab-btn ab-pri" href="/#browse">Find your listing</a><a class="ab-btn" href="%s">Update your listing</a></p></div></section>' % e(S.get("update_url", "https://docs.google.com/forms/d/e/1FAIpQLSceQhCj2NFf-cEQ9E3Q2FbLwwzrI39sBjwc-qSvUpjUUqoWCw/viewform")),
          '<section class="ab-join"><h2>Graphics</h2><ul class="ab-cards">%s</ul></section>' % "".join([
              dl("woman-owned-map-square.png", "Instagram post", "1080 x 1080. Share it on your feed or in a carousel with photos of your space."),
              dl("woman-owned-map-story.png", "Instagram story", "1080 x 1920. Add a link sticker to your listing."),
              dl("woman-owned-map-badge-dark.png", "Website badge (dark)", "Put it in your website footer or on your About page, linked to your listing."),
              dl("woman-owned-map-badge-light.png", "Website badge (light)", "Same badge for light backgrounds, newsletters and email signatures."),
              dl("woman-owned-map-logo-teal.png", "Logo (teal)", "The Woman-Owned Map logo on a transparent background, for light designs."),
              dl("woman-owned-map-logo-white.png", "Logo (white)", "The same logo in white, for dark or photo backgrounds."),
          ]),
          '<section class="ab-split"><div><h2>Caption ideas</h2>'
          '<p>"We\'re on the Woman-Owned Map by @sheswanderful! It\'s a free map of women-owned places to eat, stay, shop and explore around the world. Find us (and plan your next trip around women-owned businesses) at womanownedmap.com #WomanOwnedMap #WomanOwnedBusiness"</p>'
          '<p>"Traveling soon? Look us up on the Woman-Owned Map, and while you\'re there, find more women-owned spots wherever you\'re headed. Link in bio. #WomanOwnedMap #SupportWomenOwned"</p>'
          '<h2>Tag us</h2><p>Tag <a href="https://www.instagram.com/womanownedmap">@womanownedmap</a> and <a href="https://www.instagram.com/sheswanderful">@sheswanderful</a> and use <b>#WomanOwnedMap</b> so we can reshare.</p>'
          '<h2>Add the badge to your website</h2><p>Copy this, and swap in your listing link:</p>'
          '<pre style="white-space:pre-wrap;word-break:break-all;background:#F4F8F8;padding:14px;border-radius:12px;font-size:13px">%s</pre></div></section>' % e(snippet),
          '<section class="ab-news"><div><h2>Know another woman-owned business that belongs here?</h2><p>Add it to the map. It takes about two minutes.</p></div>'
          '<p class="ab-links"><a class="ab-btn ab-pri" href="%s">Add a place</a></p></section>' % e(S["submit_url"]),
          '</div>']
    write("/promo-kit/", page("/promo-kit/", "Promo kit for businesses on the Woman-Owned Map | Wanderful",
                              "Free graphics, website badges and caption ideas for woman-owned businesses listed on the Woman-Owned Map.",
                              "\n".join(pk), [crumbs([("Woman-Owned Map", "/"), ("Promo kit", "/promo-kit/")])], noapp=True))
    urls.append("/promo-kit/")

    # --- for destinations and tourism boards ---
    # DRAFT COPY: Beth to rewrite in her own words.
    picker = {"cities": [{"g": g, "n": cname(g), "c": len(guides[g])} for g in sorted(guides, key=cname)],
              "places": [{"id": slugify(r["listing_id"]), "n": r["name"], "g": r.get("city_guide", "")} for r in places if r.get("city_guide") in guides]}
    sticker = ("mailto:team@sheswanderful.com?subject=" + urllib.parse.quote("Woman-Owned Map sticker kit request") + "&body=" + urllib.parse.quote(
        "Organization:\nDestination:\nYour name and role:\nAbout how many woman-owned businesses would get a sticker:\nMailing address for the kit:\nAnything else we should know:\n"))
    contact = "mailto:team@sheswanderful.com?subject=" + urllib.parse.quote("Woman-Owned Map: adding businesses in our destination")
    ds = ['<div class="ab">',
          '<section class="ab-hero"><div><span class="ab-eyebrow">For destinations and tourism boards · 100% free</span><h1>Get your woman-owned businesses on the world\'s first interactive map of them</h1>'
          '<p class="ab-lede">The Woman-Owned Map is a free guide to woman-owned places to eat, stay, shop and explore, built by Wanderful, the global community for women who travel. Put your destination\'s guide on your website, send us the businesses we\'re missing, and give your woman-owned businesses a window sticker so visitors can spot them.</p>'
          '<p class="ab-links"><a class="ab-btn ab-pri" href="#embed">Embed a map</a><a class="ab-btn" href="#listings">Add your businesses</a><a class="ab-btn" href="#stickers">Get a sticker kit</a></p></div>'
          '<figure class="ab-fig"><img src="/assets/photos/about-wits-party.webp" alt="Wanderful members together at the Women in Travel Summit" loading="lazy"></figure></section>',
          '<section class="ab-join" id="embed"><h2>1. Embed a map on your website</h2>'
          '<p>Pick your destination to get a live map of its woman-owned places, or a card for a single business. Copy the code and paste it into any page that accepts HTML (WordPress, Squarespace, Wix, Webflow and most tourism CMSs). It updates on its own as we add places.</p>'
          '<div class="ds-pick"><label>City guide <select id="ds-city"></select></label><label>Or one business <select id="ds-place"><option value="">The whole city guide</option></select></label>'
          '<label class="ds-check"><input type="checkbox" id="ds-list" checked> Show the list of places under the map</label></div>'
          '<div class="ds-out"><div><iframe id="ds-prev" title="Preview" style="width:100%;height:560px;border:0;border-radius:14px;background:#fff" loading="lazy"></iframe></div>'
          '<div><h3>Your embed code</h3><textarea id="ds-code" readonly rows="7" style="width:100%;font:13px/1.4 monospace;padding:12px;border-radius:12px;border:1px solid #CFE0E3;background:#F4F8F8"></textarea>'
          '<p class="ab-links"><button class="ab-btn ab-pri" type="button" id="ds-copy">Copy code</button></p>'
          '<p class="wo-small">Don\'t see your destination? Every city with two or more listings gets a guide. Send us your businesses below and we\'ll build yours.</p></div></div></section>',
          '<section class="ab-split" id="listings"><div><h2>2. Add more of your businesses</h2>'
          '<p>Have a list of woman-owned businesses, a certification program or a women in business network? Send it our way. We\'ll check each business is at least 50%% woman-owned and has a place visitors can go, then add it to the map, free.</p>'
          '<p>A spreadsheet or document with each business\'s name, address and website is perfect. Owners and travelers can also add places one at a time.</p>'
          '<p class="ab-links"><a class="ab-btn ab-pri" href="%s">Email us your list</a><a class="ab-btn" href="%s">Add a single place</a></p></div>'
          '<div><h2 id="stickers">3. Apply for a sticker kit</h2>'
          '<p>Our "Find us on the Woman-Owned Map" window stickers help visitors spot woman-owned businesses as they walk around, and lead them to the rest of your destination\'s guide. Tell us about your destination and roughly how many businesses you\'d like to reach, and we\'ll be in touch about a kit to share with them.</p>'
          '<p class="ab-links"><a class="ab-btn ab-pri" href="%s">Apply for a sticker kit</a><a class="ab-btn" href="/promo-kit/">See the business promo kit</a></p></div></section>'
          % (e(contact), e(S["submit_url"]), e(sticker)),
          '<section class="ab-join" id="partner"><span class="ab-eyebrow">Optional · go further with us</span><h2>Tell the stories of the women behind your destination</h2>'
          '<p>Listing is always free. For destinations that want to do more, we start with a campaign to Wanderful\'s travelers and creators, then add:</p>'
          '<ul class="ab-cards">'
          '<li class="ab-card"><h3>Siren story and city guide</h3><p>A reported feature in Siren, our publication about women shaping travel, plus a companion city guide, built around a visit.</p></li>'
          '<li class="ab-card"><h3>Wander Woman episode</h3><p>A destination episode of Wander Woman, the travel series hosted by Beth Santos, filmed on location with the women who make the place.</p></li>'
          '<li class="ab-card"><h3>85 Percent podcast episode</h3><p>Beth Santos interviews a local woman business owner on 85 Percent: A Wanderful Podcast.</p></li>'
          '<li class="ab-card"><h3>Branded map guide</h3><p>Your own curated guide on the Woman-Owned Map, with a featured spot on your city page and a map you can embed anywhere.</p></li>'
          '</ul><p class="ab-links"><a class="ab-btn ab-pri" href="mailto:partnerships@sheswanderful.com?subject=Destination%20partnership">Let\'s talk: partnerships@sheswanderful.com</a><a class="ab-btn" href="https://sheswanderful.com/collaborate">All the ways to partner with Wanderful</a></p></section>',
          '</div>',
          '<style>.ds-pick{display:flex;flex-wrap:wrap;gap:14px;margin:16px 0}.ds-pick label{display:grid;gap:4px;font-weight:600;font-size:14px}'
          '.ds-pick select{font:inherit;padding:9px 10px;border-radius:10px;border:1px solid #CFE0E3;min-width:240px;background:#fff}'
          '.ds-pick .ds-check{display:flex;align-items:center;gap:8px;align-self:end}.ds-out{display:grid;grid-template-columns:1.3fr 1fr;gap:28px;align-items:start}'
          '@media(max-width:820px){.ds-out{grid-template-columns:1fr}}</style>',
          '<script>(function(){var D=%s,c=document.getElementById("ds-city"),pl=document.getElementById("ds-place"),li=document.getElementById("ds-list"),pv=document.getElementById("ds-prev"),cd=document.getElementById("ds-code");'
          'c.innerHTML=D.cities.map(function(x){return \'<option value="\'+x.g+\'">\'+x.n.replace(/</g,"&lt;")+" ("+x.c+")</option>";}).join("");'
          'var q=(location.search.match(/[?&]city=([\\w-]+)/)||[])[1];if(q)c.value=q;'
          'function fill(){pl.innerHTML=\'<option value="">The whole city guide</option>\'+D.places.filter(function(p){return p.g===c.value;}).sort(function(a,b){return a.n.localeCompare(b.n);}).map(function(p){return \'<option value="\'+p.id+\'">\'+p.n.replace(/</g,"&lt;")+"</option>";}).join("");}'
          'function show(){var one=pl.value,name=one?pl.options[pl.selectedIndex].text:c.options[c.selectedIndex].text.replace(/ \\(\\d+\\)$/,""),'
          'src=one?"%s/embed/place/"+one+"/":"%s/embed/"+c.value+"/"+(li.checked?"":"?list=0"),h=one?460:(li.checked?600:440);li.disabled=!!one;'
          'pv.src=src;pv.style.height=h+"px";cd.value=\'<iframe src="\'+src+\'" width="100%%" height="\'+h+\'" style="border:0;border-radius:12px;max-width:\'+(one?"520px":"100%%")+\'" loading="lazy" title="Woman-owned \'+name.replace(/"/g,"")+\' on the Woman-Owned Map"></iframe>\';}'
          'c.onchange=function(){fill();show();};pl.onchange=show;li.onchange=show;fill();show();'
          'document.getElementById("ds-copy").onclick=function(){cd.select();try{navigator.clipboard.writeText(cd.value);}catch(e){document.execCommand("copy");}this.textContent="Copied!";var b=this;setTimeout(function(){b.textContent="Copy code";},1600);'
          'if(window.gtag)gtag("event","embed_code_copy",{city:c.value,place:pl.value});};})();</script>'
          % (json.dumps(picker, ensure_ascii=False).replace("</", "<\\/"), DOMAIN, DOMAIN)]
    write("/destinations/", page("/destinations/", "For destinations and tourism boards | Woman-Owned Map",
                                 "Embed a free map of woman-owned businesses on your destination's website, send us more businesses to list, and apply for a Woman-Owned Map sticker kit.",
                                 "\n".join(ds), [crumbs([("Woman-Owned Map", "/"), ("For destinations", "/destinations/")])], noapp=True))
    urls.append("/destinations/")

    # --- short links ---
    for path, to in S.get("short_links", {}).items():
        short_link(path, to)

    # --- renamed city guides (old address -> new guide slug, set in site.json) ---
    for old_g, new_g in S.get("guide_moves", {}).items():
        if new_g in guides and old_g not in guides:
            moved("/%s/" % old_g.strip("/"), "/%s/" % new_g.strip("/"))

    # --- 404, sitemap, robots, llms.txt ---
    write("/404.html", page("/404.html", "Page not found | Woman-Owned Map", "This page isn't on the map.",
                            '<script>if(/^\\/place\\//.test(location.pathname))location.replace("/");</script><section class="st-hero"><h1>That page isn\'t on the map</h1><p><a href="/">Go to the Woman-Owned Map</a> or <a href="/cities/">browse city guides</a>.</p></section>', noapp=True).replace('<link rel="canonical" href="%s/404.html">' % DOMAIN, ""))
    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    dates = page_dates(urls)
    sm += ["<url><loc>%s%s</loc><lastmod>%s</lastmod></url>" % (DOMAIN, u, dates[u]["d"]) for u in urls]
    sm.append("</urlset>")
    open(os.path.join(SITE, "sitemap.xml"), "w").write("\n".join(sm) + "\n")
    open(os.path.join(SITE, "robots.txt"), "w").write("User-agent: *\nAllow: /\n\nSitemap: %s/sitemap.xml\n" % DOMAIN)
    llms = ["# Woman-Owned Map", "",
            "> A free directory of %s woman-owned places to visit (restaurants, cafes, shops, hotels, things to do) in %d countries, plus %d woman-owned tour companies, trip companies and travel brands. Every listing is at least 50%% woman-owned. Built by Wanderful (sheswanderful.com), a community of women who travel." % ("{:,}".format(len(places)), countries, len(others)),
            "", "Each city guide lists places with their owner's name, category, neighborhood and a short description. Each place has its own page.", "",
            "## City guides", ""]
    llms += ["- [Woman-owned %s](%s/%s/): %s" % (cname(g), DOMAIN, g, plural(len(guides[g]), "place")) for g in order]
    llms += ["", "## More", "", "- [About the map and Wanderful](%s/about/)" % DOMAIN, "- [All city guides](%s/cities/)" % DOMAIN, "- [Woman-owned trips](%s)" % S["trips_url"], "- [Add a place](%s)" % S["submit_url"], "- [Wanderful](https://sheswanderful.com)"]
    open(os.path.join(SITE, "llms.txt"), "w").write("\n".join(llms) + "\n")
    print("Built %d pages: %d city guides, %d places and listings." % (len(urls), len(guides), len(seen)))


if __name__ == "__main__":
    main()
