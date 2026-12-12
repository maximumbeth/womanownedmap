"""Embeddable pages for other websites (tourism boards, hotels, partners, the businesses themselves).

  /embed/<city>/          a live map of a city guide with a list of places
  /embed/place/<id>/      a small card for one business

Both are plain, self-contained pages meant to sit in an <iframe>. They are noindexed and kept out of the sitemap.
Options in the iframe link: ?list=0 hides the list under the city map.
"""
import json
from html import escape as _esc

COLORS = {"Stays": "#0292A9", "Food and drink": "#C7577A", "Shops": "#B7791F", "Things to do": "#4B5FA8",
          "Wellness and beauty": "#5E8C6A", "Tours and activities": "#0D5B66", "Experiences": "#0D5B66"}


def e(x):
    return _esc(str(x or ""), quote=True)


HEAD = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>%(title)s</title><meta name="robots" content="noindex"><link rel="canonical" href="%(canon)s">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Figtree:wght@400;600;700&family=Gloock&display=swap">
%(extra)s<style>
*{box-sizing:border-box}html,body{margin:0;height:100%%}body{font-family:Figtree,system-ui,sans-serif;color:#0D2B32;background:#FBF7F1}
a{color:#0D5B66}.eb-top{display:flex;align-items:center;gap:12px;padding:10px 14px;background:#0D2B32;color:#fff;border-left:5px solid #F6A3B8}
.eb-top img{width:30px;height:30px;border-radius:50%%;background:#fff}.eb-top b{font-family:Gloock,Georgia,serif;font-weight:400;font-size:20px;display:block;line-height:1.1}
.eb-top small{color:#C8DDE2;font-size:12px}.eb-top a{margin-left:auto;color:#F6A3B8;font-weight:700;font-size:13px;text-decoration:none;white-space:nowrap}
.eb-foot{font-size:11px;color:#557079;padding:6px 14px}.eb-foot a{color:#557079}
</style>%(ga)s</head><body>"""


def _ga(gid):
    if not gid:
        return ""
    return ('<script async src="https://www.googletagmanager.com/gtag/js?id=%s"></script><script>window.dataLayer=window.dataLayer||[];'
            'function gtag(){dataLayer.push(arguments);}gtag("js",new Date());gtag("config","%s",{page_location:location.href,embed_host:document.referrer||"direct"});</script>') % (gid, gid)


def city_page(domain, slug, city, region, rows, place_url, carto_key, gid=""):
    pts = []
    for r in rows:
        try:
            lat, lng = float(r["lat"]), float(r["lng"])
        except (KeyError, ValueError, TypeError):
            continue
        pts.append({"n": r["name"], "c": COLORS.get(r.get("category", ""), "#0D2B32"), "k": r.get("category", ""),
                    "la": lat, "lo": lng, "u": domain + place_url(r), "o": r.get("founder", ""),
                    "d": (r.get("short_description") or "")[:180]})
    full = "%s/%s/" % (domain, slug)
    tiles = "https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png" + ("?key=" + carto_key if carto_key else "")
    html = HEAD % dict(title=e("Woman-owned " + city + " | Woman-Owned Map"), canon=e(full), ga=_ga(gid),
                       extra='<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">'
                             '<style>.eb-wrap{display:flex;flex-direction:column;height:100%}#m{flex:1 1 60%;min-height:240px}'
                             '.eb-list{flex:1 1 40%;overflow:auto;padding:8px 14px;margin:0;list-style:none;border-top:1px solid #E5DED2}'
                             '.eb-list li{padding:10px 0;border-bottom:1px solid #EFE9DF}.eb-list a{font-weight:700;text-decoration:none;color:#0D2B32}'
                             '.eb-list i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:7px}.eb-list p{margin:3px 0 0;font-size:13px;color:#3E5A61}'
                             '.eb-pin{width:16px;height:16px;border-radius:50%;border:3px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.35)}'
                             '.leaflet-popup-content{font-family:Figtree,sans-serif;font-size:13px}.leaflet-popup-content b{font-size:15px}'
                             'body.nolist .eb-list{display:none}</style>')
    html += ('<div class="eb-wrap"><header class="eb-top"><img src="%s/assets/logo.png" alt=""><div><b>Woman-owned %s</b><small>%d places%s</small></div>'
             '<a href="%s?utm_source=embed" target="_blank" rel="noopener">Open the full guide ↗</a></header><div id="m"></div><ul class="eb-list" id="l"></ul>'
             '<div class="eb-foot">From the <a href="%s/?utm_source=embed" target="_blank" rel="noopener">Woman-Owned Map</a> by Wanderful · every place is at least 50%% woman-owned</div></div>'
             % (domain, e(city), len(pts), (" · " + e(region)) if region and region != city else "", e(full), domain))
    html += ('<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script><script>'
             'var P=%s,T=%s;if(/[?&]list=0/.test(location.search))document.body.className="nolist";'
             'function h(s){return String(s||"").replace(/[&<>"]/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;"}[c];});}'
             'var m=L.map("m",{scrollWheelZoom:false});L.tileLayer(T,{subdomains:"abcd",maxZoom:19,attribution:\'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a>\'}).addTo(m);'
             'var b=[];P.forEach(function(p){b.push([p.la,p.lo]);L.marker([p.la,p.lo],{icon:L.divIcon({className:"",html:\'<div class="eb-pin" style="background:\'+p.c+\'"></div>\',iconSize:[16,16]})})'
             '.addTo(m).bindPopup("<b>"+h(p.n)+"</b><br>"+(p.o?"Owned by "+h(p.o)+"<br>":"")+\'<a href="\'+p.u+\'?utm_source=embed" target="_blank" rel="noopener">See it on the map</a>\');});'
             'if(b.length>1)m.fitBounds(b,{padding:[30,30]});else if(b.length)m.setView(b[0],15);'
             'document.getElementById("l").innerHTML=P.map(function(p){return \'<li><i style="background:\'+p.c+\'"></i><a href="\'+p.u+\'?utm_source=embed" target="_blank" rel="noopener">\'+h(p.n)+"</a>"+(p.o?" <small>\\u00b7 owned by "+h(p.o)+"</small>":"")+(p.d?"<p>"+h(p.d)+"</p>":"")+"</li>";}).join("");'
             'm.on("focus",function(){m.scrollWheelZoom.enable();});'
             '</script></body></html>') % (json.dumps(pts, ensure_ascii=False).replace("</", "<\\/"), json.dumps(tiles))
    return html


def place_page(domain, r, url, photo, where, label, gid=""):
    full = domain + url
    maps = r.get("google_maps_link") or ("https://www.google.com/maps/search/?api=1&query=" + "+".join(
        x for x in [r.get("name", ""), r.get("address", ""), r.get("city", "")] if x).replace(" ", "+"))
    html = HEAD % dict(title=e(r["name"] + " | Woman-Owned Map"), canon=e(full), ga=_ga(gid),
                       extra='<style>.eb-card{max-width:520px;margin:0 auto;background:#fff;border-radius:16px;overflow:hidden;border:1px solid #E5DED2}'
                             '.eb-card>img{display:block;width:100%;aspect-ratio:16/9;object-fit:cover}.eb-in{padding:16px 18px}'
                             '.eb-meta{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:#C7577A;font-weight:700;margin:0}'
                             '.eb-in h1{font-family:Gloock,Georgia,serif;font-weight:400;font-size:28px;margin:4px 0}.eb-in p{font-size:15px;line-height:1.45;margin:6px 0}'
                             '.eb-btns{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}.eb-btns a{padding:9px 14px;border-radius:999px;font-weight:700;font-size:14px;text-decoration:none;border:1.5px solid #0D2B32;color:#0D2B32}'
                             '.eb-btns a.pri{background:#0D2B32;color:#fff}.eb-badge{display:flex;align-items:center;gap:8px;padding:10px 18px;background:#0D2B32;color:#fff;font-size:13px;text-decoration:none}'
                             '.eb-badge img{width:22px;height:22px;border-radius:50%;background:#fff}.eb-badge b{color:#F6A3B8}</style>')
    html += '<div class="eb-card">'
    if photo:
        html += '<img src="%s" alt="%s" loading="lazy">' % (e(photo), e(r["name"]))
    html += ('<div class="eb-in"><p class="eb-meta">%s%s</p><h1>%s</h1>%s%s<div class="eb-btns">'
             '<a class="pri" href="%s?utm_source=embed" target="_blank" rel="noopener">See it on the Woman-Owned Map</a><a href="%s" target="_blank" rel="noopener">Directions</a></div></div>'
             '<a class="eb-badge" href="%s/?utm_source=embed" target="_blank" rel="noopener"><img src="%s/assets/logo.png" alt=""><span><b>Woman-owned</b> · listed on the Woman-Owned Map by Wanderful</span></a></div></body></html>'
             % (e(label), (" · " + e(where)) if where else "", e(r["name"]),
                ('<p><b>Owned by %s</b></p>' % e(r["founder"])) if r.get("founder") else "",
                ('<p>%s</p>' % e(r["short_description"])) if r.get("short_description") else "",
                e(full), e(maps), domain, domain))
    return html
