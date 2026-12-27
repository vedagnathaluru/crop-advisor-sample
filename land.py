"""Land facts from public sources. Anything unavailable stays Unknown; nothing is invented."""
import json, time, datetime, urllib.request, urllib.parse
from flask import jsonify, request
CACHE = {}
def _get(url, data=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "CropAdvisor/1.0 (student project)"})
    with urllib.request.urlopen(req, timeout=12) as r: return json.loads(r.read())

def blocked(lat, lng):
    """'building/town', 'water' or None (OpenStreetMap). Raises if the service fails."""
    q = f'[out:json][timeout:10];way(around:25,{lat},{lng})["building"];out ids 1;is_in({lat},{lng})->.a;(area.a["landuse"~"^(residential|commercial|industrial|retail|construction)$"];area.a["natural"="water"];);out tags;'
    els = _get("https://overpass-api.de/api/interpreter", urllib.parse.urlencode({"data": q}).encode())["elements"]
    if any(e.get("tags", {}).get("natural") == "water" for e in els): return "water"
    return "building/town" if els else None

def soil(lat, lng):
    """SoilGrids 250 m model estimate, 0-15 cm."""
    j = _get("https://rest.isric.org/soilgrids/v2.0/properties/query?" + urllib.parse.urlencode(
        [("lat", lat), ("lon", lng), ("value", "mean")] + [("property", p) for p in ("clay", "sand", "phh2o", "soc")] + [("depth", "0-5cm"), ("depth", "5-15cm")]))
    v = {}
    for layer in j["properties"]["layers"]:
        d = [(x["values"]["mean"], 1 if x["label"] == "0-5cm" else 2) for x in layer["depths"] if x["values"]["mean"] is not None]
        if d: v[layer["name"]] = sum(a * w for a, w in d) / sum(w for _, w in d)
    if len(v) < 4: return None
    clay, sand, oc = v["clay"] / 10, v["sand"] / 10, v["soc"] / 100
    texture = "Clay" if clay >= 35 else "Sandy" if sand >= 60 else "Loam"
    try:   # soil class: Vertisols are black soils; these other classes are usually red (estimate)
        k = _get(f"https://rest.isric.org/soilgrids/v2.0/classification/query?lat={lat}&lon={lng}&number_classes=1")["wrb_class_name"]
        texture = "Black" if k == "Vertisols" else "Red" if k in ("Nitisols", "Lixisols", "Acrisols") else texture
    except Exception: pass
    return dict(texture=texture, clay=round(clay), sand=round(sand),
                ph=round(v["phh2o"] / 10, 1), oc=round(oc, 2), N="Low" if oc < 0.5 else "Medium" if oc <= 0.75 else "High")

def rainfall(lat, lng):
    y = datetime.date.today().year - 1
    j = _get(f"https://archive-api.open-meteo.com/v1/archive?latitude={lat}&longitude={lng}&start_date={y-4}-01-01&end_date={y}-12-31&daily=precipitation_sum&timezone=auto")
    return round(sum(x or 0 for x in j["daily"]["precipitation_sum"]) / 5)

def land(lat, lng):
    key = (round(lat, 4), round(lng, 4))
    if key in CACHE and time.time() - CACHE[key][0] < 3600: return CACHE[key][1]
    out, ok = dict(blocked=None, soil=None, rain_mm=None, water="unknown", notes=[]), True
    for name, fn in (("blocked", blocked), ("soil", soil), ("rain_mm", rainfall)):
        try: out[name] = fn(lat, lng)
        except Exception: ok = False; out["notes"].append({"blocked": "Could not check for buildings.", "soil": "Soil service unavailable.", "rain_mm": "Rainfall service unavailable."}[name])
        if out["blocked"]: break
    r = out["rain_mm"]
    if r is not None: out["water"] = "low" if r < 600 else "medium" if r <= 1100 else "high"
    if ok: CACHE[key] = (time.time(), out)
    return out

def organic(s, removal, legume, ha):
    n, p, k = removal
    low = not s or s["oc"] < 0.5
    fym = 10 if low else 7.5 if s["oc"] <= 0.75 else 5
    tips = [f"Farmyard manure or compost: about {fym*ha:.1f} tonnes for {ha:g} ha, 2-3 weeks before sowing.",
            ("Treat seed with Rhizobium" if legume else "Apply Azotobacter or Azospirillum") + " and PSB biofertiliser."]
    if n >= 80 and not legume: tips.append("Heavy nitrogen user: grow dhaincha or sunhemp first and plough it in, or add neem cake.")
    if p >= 40: tips.append("High phosphorus need: add PROM or rock phosphate compost (rock phosphate works best in acidic soil).")
    if k >= 50: tips.append("High potassium need: recycle crop residue as mulch and use potash-mobilising biofertiliser.")
    if s and s["ph"] < 5.5: tips.append("Soil looks acidic: confirm with a test, then apply agricultural lime.")
    if s and s["ph"] > 8.5: tips.append("Soil looks alkaline: confirm with a test, then ask about gypsum.")
    return tips

def register(app, login_required, crops, pair_rule):
    def point():
        lat, lng = float(request.args["lat"]), float(request.args["lng"])
        if not (6.5 <= lat <= 37.8 and 68 <= lng <= 97.5): raise ValueError
        return lat, lng

    @app.route("/api/land")
    @login_required
    def land_api():
        try: lat, lng = point()
        except Exception: return jsonify(error="Choose a location within India."), 400
        out = dict(land(lat, lng)); c = request.args.get("crop")
        if c in crops and not out["blocked"]:
            try: ha = max(0.01, min(1000, float(request.args.get("size") or 1)))
            except ValueError: ha = 1
            out["organic"] = organic(out["soil"], crops[c][4], crops[c][5], ha)
        return jsonify(out)

    @app.route("/api/companions")
    @login_required
    def companions():
        c = request.args.get("crop")
        if c not in crops: return jsonify(error="Unknown crop"), 400
        rows = [dict(crop=o, rating=pair_rule(c, o)[0], reason=pair_rule(c, o)[1]) for o in crops if o != c and crops[o][0] == crops[c][0]]
        return jsonify(sorted([r for r in rows if r["rating"] != "Poor"], key=lambda r: r["rating"] != "Good")[:6])
