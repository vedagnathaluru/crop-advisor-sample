"""Land facts from public sources and from the district reference file.

Honesty rules: anything that is not known stays Unknown, and nothing is
invented. Every district row carries the source named in data/land_data.csv;
a blank cell means "no reliable data", never zero.
"""
import csv, os, json, time, datetime, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from flask import jsonify, request
from msgs import m

HERE = os.path.dirname(os.path.abspath(__file__))
LAND_FILE = os.path.join(HERE, "data", "land_data.csv")
CACHE = {}
POOL = ThreadPoolExecutor(16)


def _get(url, data=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "CropAdvisor/1.0 (student project)"})
    with urllib.request.urlopen(req, timeout=6) as r:
        return json.loads(r.read())


def _osm(lat, lng):
    q = (f'[out:json][timeout:5];(way(around:30,{lat},{lng})["building"];nwr(around:30,{lat},{lng})'
         f'["amenity"~"^(police|school|college|hospital|bank|fuel|marketplace|bus_station|townhall|place_of_worship)$"];);'
         f'out ids 1;is_in({lat},{lng})->.a;(area.a["landuse"~"^(residential|commercial|industrial|retail|construction)$"];'
         f'area.a["natural"="water"];area.a["amenity"];);out tags;')
    els = _get("https://overpass-api.de/api/interpreter", urllib.parse.urlencode({"data": q}).encode())["elements"]
    if any(e.get("tags", {}).get("natural") == "water" for e in els):
        return "water"
    return "a building or built-up area" if els else None


def _place(lat, lng):   # backup: what is mapped exactly at this point
    j = _get(f"https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=18&lat={lat}&lon={lng}")
    box = [float(x) for x in j.get("boundingbox", [0, 0, 0, 0])]
    inside = box[0] - .0003 <= lat <= box[1] + .0003 and box[2] - .0003 <= lng <= box[3] + .0003
    if inside and (j.get("category") in ("building", "amenity", "shop", "office") or
                   (j.get("type") in ("residential", "commercial", "industrial", "retail", "construction")
                    and j.get("category") == "landuse")):
        return "a building or built-up area"
    return None


def blocked(lat, lng):
    """What makes this spot unfarmable, or None. Raises only if it could not check."""
    jobs, hit, failed = [POOL.submit(_osm, lat, lng), POOL.submit(_place, lat, lng)], None, 0
    for job in jobs:
        try:
            hit = hit or job.result()
        except Exception:
            failed += 1
    if not hit and failed == 2:
        raise RuntimeError("no building check")
    return hit


def soil(lat, lng):
    """SoilGrids 250 m model estimate, 0-15 cm."""
    j = _get("https://rest.isric.org/soilgrids/v2.0/properties/query?" + urllib.parse.urlencode(
        [("lat", lat), ("lon", lng), ("value", "mean")] +
        [("property", p) for p in ("clay", "sand", "phh2o", "soc")] +
        [("depth", "0-5cm"), ("depth", "5-15cm")]))
    v = {}
    for layer in j["properties"]["layers"]:
        d = [(x["values"]["mean"], 1 if x["label"] == "0-5cm" else 2)
             for x in layer["depths"] if x["values"]["mean"] is not None]
        if d:
            v[layer["name"]] = sum(a * w for a, w in d) / sum(w for _, w in d)
    if len(v) < 4:
        return None
    clay, sand, oc = v["clay"] / 10, v["sand"] / 10, v["soc"] / 100
    texture = "Clay" if clay >= 35 else "Sandy" if sand >= 60 else "Loam"
    try:   # soil class: Vertisols are black soils; these other classes are usually red (estimate)
        k = _get(f"https://rest.isric.org/soilgrids/v2.0/classification/query?lat={lat}&lon={lng}&number_classes=1")["wrb_class_name"]
        texture = "Black" if k == "Vertisols" else "Red" if k in ("Nitisols", "Lixisols", "Acrisols") else texture
    except Exception:
        pass
    return dict(texture=texture, clay=round(clay), sand=round(sand),
                ph=round(v["phh2o"] / 10, 1), oc=round(oc, 2),
                N="Low" if oc < 0.5 else "Medium" if oc <= 0.75 else "High")


# ---------------------------------------------------------------- district file
SOIL_WORDS = {"black": "Black", "black soil": "Black", "vertisol": "Black", "vertisols": "Black",
              "red": "Red", "red soil": "Red", "red sandy": "Red", "red loam": "Red",
              "laterite": "Red", "lateritic": "Red",
              "sandy": "Sandy", "sandy soil": "Sandy", "desert": "Sandy", "arid": "Sandy",
              "clay": "Clay", "clayey": "Clay", "heavy": "Clay",
              "loam": "Loam", "loamy": "Loam", "sandy loam": "Loam", "alluvial": "Loam",
              "alluvium": "Loam", "deltaic": "Clay", "coastal alluvial": "Sandy"}
WATER_WORDS = {"low": "low", "rainfed": "low", "rain-fed": "low", "rain fed": "low", "dry": "low",
               "scarce": "low", "medium": "medium", "moderate": "medium", "mid": "medium",
               "high": "high", "irrigated": "high", "assured": "high", "canal": "high",
               "abundant": "high", "well": "high", "borewell": "high"}


def _norm(t):
    return " ".join(str(t or "").strip().lower().split())


def _soil_word(v):
    t = _norm(v)
    if not t:
        return ""
    if t in SOIL_WORDS:
        return SOIL_WORDS[t]
    for k, out in SOIL_WORDS.items():          # "deep black cotton soil" -> Black
        if k in t:
            return out
    return str(v).strip().title()


def _water_word(v):
    t = _norm(v)
    if not t:
        return ""
    if t in WATER_WORDS:
        return WATER_WORDS[t]
    for k, out in WATER_WORDS.items():
        if k in t:
            return out
    return t


class LandData:
    """data/land_data.csv -> district rows, with state rows as a fallback.

    Required columns: state,district,soil,water,N,P,K. The sourced file also carries
    soil_app (the district soil mapped into this app's Clay/Loam/Sandy/Black/Red
    vocabulary where that is defensible), soil_source, water_source, npk_source,
    soil_test_available and notes. A blank cell means "no reliable value", never zero:
    a blank soil_app means the district gets no soil match at all rather than a guess.
    """

    TEXT = ("state", "district", "soil", "soil_app", "water", "N", "P", "K",
            "notes", "soil_test_available")

    def __init__(self, path=LAND_FILE):
        self.path = path
        self.by_district = {}
        self.by_state = {}
        self.states = set()
        self.mtime = None
        self.error = None
        self.rows = 0
        self.reload(force=True)

    def _stat(self):
        try:
            return os.stat(self.path).st_mtime
        except OSError:
            return None

    def reload(self, force=False):
        mt = self._stat()
        if not force and mt == self.mtime:
            return
        self.mtime = mt
        self.by_district, self.by_state, self.states = {}, {}, set()
        self.rows, self.error = 0, None
        if mt is None:
            self.error = "data/land_data.csv is not present"
            return
        try:
            with open(self.path, encoding="utf-8-sig", newline="") as f:
                for raw in csv.DictReader(f):
                    row = {k: (raw.get(k) or "").strip() for k in self.TEXT}
                    if not row["state"]:
                        continue
                    row["soil_app"] = _soil_word(row["soil_app"])     # already app vocabulary
                    row["water"] = _water_word(row["water"])
                    for k in ("N", "P", "K"):
                        if row[k].lower() in ("low", "medium", "high"):
                            row[k] = row[k].title()
                    row["source"] = (raw.get("soil_source") or "").strip()
                    row["water_source"] = (raw.get("water_source") or "").strip()
                    row["npk_source"] = (raw.get("npk_source") or "").strip()
                    if not any(row[k] for k in ("soil", "soil_app", "water", "N", "P", "K")):
                        continue                    # an all-blank row carries no information
                    st, di = _norm(row["state"]), _norm(row["district"])
                    self.states.add(st)
                    self.rows += 1
                    if di and di not in ("all", "*", "state"):
                        self.by_district[(st, di)] = row
                    else:
                        self.by_state[st] = row
        except Exception as e:                      # a broken file must never stop the app
            self.error = f"{type(e).__name__}: {e}"
            self.by_district, self.by_state = {}, {}

    def lookup(self, state, district):
        """Return (row, scope) where scope is 'district', 'state' or None."""
        self.reload()
        st, di = _norm(state), _norm(district)
        if not st:
            return None, None
        if di:
            hit = self.by_district.get((st, di))
            if hit:
                return hit, "district"
        hit = self.by_state.get(st)
        return (hit, "state") if hit else (None, None)

    def coverage(self):
        """Per state: districts, how many have a soil class, a water value, both, NPK."""
        self.reload()
        out = {}
        for (st, di), r in self.by_district.items():
            c = out.setdefault(st, {"state": r["state"], "districts": 0, "soil": 0, "water": 0,
                                    "npk": 0, "both": 0})
            c["districts"] += 1
            c["soil"] += 1 if r["soil_app"] else 0
            c["water"] += 1 if r["water"] else 0
            c["npk"] += 1 if (r["N"] and r["P"] and r["K"]) else 0
            c["both"] += 1 if (r["soil_app"] and r["water"]) else 0
        for st, r in self.by_state.items():
            c = out.setdefault(st, {"state": r["state"], "districts": 0, "soil": 0, "water": 0,
                                    "npk": 0, "both": 0})
            c["state_row"] = True
        return out


MINE = LandData()


def district_data():
    """Backwards-compatible helper: {(state, district): row}."""
    MINE.reload()
    return MINE.by_district


SOIL_DOWN = [0]


def live_soil(lat, lng):   # do not keep waiting on a service that just failed
    if time.time() - SOIL_DOWN[0] < 600:
        raise RuntimeError("soil service down")
    try:
        return soil(lat, lng)
    except Exception:
        SOIL_DOWN[0] = time.time()
        raise


def rainfall(lat, lng):
    y = datetime.date.today().year - 1
    j = _get(f"https://archive-api.open-meteo.com/v1/archive?latitude={lat}&longitude={lng}"
             f"&start_date={y-4}-01-01&end_date={y}-12-31&daily=precipitation_sum&timezone=auto")
    return round(sum(x or 0 for x in j["daily"]["precipitation_sum"]) / 5)


def land(lat, lng):
    key = (round(lat, 4), round(lng, 4))
    if key in CACHE and time.time() - CACHE[key][0] < 3600:
        return CACHE[key][1]
    out, ok = dict(blocked=None, soil=None, rain_mm=None, water="unknown", notes=[]), True
    jobs = {n: POOL.submit(f, lat, lng) for n, f in (("blocked", blocked), ("soil", live_soil), ("rain_mm", rainfall))}
    for name, job in jobs.items():
        try:
            out[name] = job.result()
        except Exception:
            ok = False
            out["notes"].append(m({"blocked": "ln_building", "soil": "ln_soil", "rain_mm": "ln_rain"}[name]))
        if out["blocked"]:
            break
    r = out["rain_mm"]
    if r is not None:
        out["water"] = "low" if r < 600 else "medium" if r <= 1100 else "high"
    if ok:
        CACHE[key] = (time.time(), out)
    return out


# Broad, commonly dominant soil by state: a fallback only, never a field test.
TYPICAL = {"Karnataka": "Red", "Tamil Nadu": "Red", "Telangana": "Red", "Andhra Pradesh": "Red",
           "Jharkhand": "Red", "Odisha": "Red", "Kerala": "Red", "Goa": "Red", "Chhattisgarh": "Red",
           "Maharashtra": "Black", "Madhya Pradesh": "Black", "Gujarat": "Black",
           "Rajasthan": "Sandy", "Punjab": "Loam", "Haryana": "Loam", "Uttar Pradesh": "Loam",
           "Bihar": "Loam", "West Bengal": "Loam", "Assam": "Loam", "Uttarakhand": "Loam",
           "Himachal Pradesh": "Loam", "Jammu And Kashmir": "Loam", "Puducherry": "Clay"}


def organic(s, removal, legume, ha):
    """Soil-care actions for a crop, as translatable messages."""
    n, p, k = removal
    low = not s or s["oc"] < 0.5
    fym = 10 if low else 7.5 if s["oc"] <= 0.75 else 5
    tips = [m("adv_compost", tonnes=round(fym * ha, 1), ha=f"{ha:g}"),
            m("adv_bio_legume" if legume else "adv_bio_other")]
    if n >= 80 and not legume:
        tips.append(m("adv_heavy_n"))
    if p >= 40:
        tips.append(m("adv_high_p"))
    if k >= 50:
        tips.append(m("adv_high_k"))
    if s and s["ph"] < 5.5:
        tips.append(m("adv_acidic"))
    if s and s["ph"] > 8.5:
        tips.append(m("adv_alkaline"))
    return tips


def register(app, login_required, crops, pair_rule, resolve):
    def point():
        lat, lng = float(request.args["lat"]), float(request.args["lng"])
        if not (6.5 <= lat <= 37.8 and 68 <= lng <= 97.5):
            raise ValueError
        return lat, lng

    def crop_of(name):
        return crops.get(name) or {}

    @app.route("/api/land")
    @login_required
    def land_api():
        try:
            lat, lng = point()
        except Exception:
            return jsonify(error="Choose a location within India."), 400
        c, row, scope, wall = request.args.get("crop"), None, None, None
        try:
            p = resolve(lat, lng)
            row, scope = MINE.lookup(p["state"], p.get("district"))
        except Exception:
            p = {}
        if row:
            job = POOL.submit(blocked, lat, lng)
            try:
                wall = job.result()
            except Exception:
                pass
            out = dict(blocked=wall, soil=None, rain_mm=None,
                       water=row.get("water") or "unknown", notes=[], scope=scope,
                       district={k: row.get(k) or "" for k in ("soil_app", "N", "P", "K")},
                       soil_name=row.get("soil") or "", soil_class=row.get("soil_app") or "",
                       source=row.get("source") or "", water_source=row.get("water_source") or "",
                       npk_source=row.get("npk_source") or "", soil_test=row.get("soil_test_available") or "",
                       notes_text=row.get("notes") or "")
            if scope == "district":
                out["notes"].append(m("ln_district"))
            elif scope == "state":
                out["notes"].append(m("ln_state"))
        else:
            out = land(lat, lng)
            out["scope"] = None
        if not out.get("soil") and not out.get("blocked") and not row:
            try:
                typical = TYPICAL.get(resolve(lat, lng)["state"])
                if typical:
                    out["typical"] = typical
                    out["notes"].append(m("ln_typical", soil=typical))
            except Exception:
                pass
        crop = crop_of(c)
        if crop and not out.get("blocked"):
            try:
                ha = max(0.01, min(1000, float(request.args.get("size") or 1)))
            except ValueError:
                ha = 1
            out["organic"] = organic(out.get("soil"), crop.get("removal", (0, 0, 0)), crop.get("legume", False), ha)
        return jsonify(out)

    @app.route("/api/check")
    @login_required
    def check():
        try:
            return jsonify(blocked=blocked(*point()))
        except Exception:
            return jsonify(blocked=None)

    @app.route("/api/companions")
    @login_required
    def companions():
        c = request.args.get("crop")
        if c not in crops:
            return jsonify(error="Unknown crop"), 400
        rows = []
        for o in crops:
            if o == c or crops[o].get("family") != crops[c].get("family"):
                continue
            rating, why = pair_rule(c, o)
            rows.append(dict(crop=o, rating=rating, reason=why))
        return jsonify(sorted([r for r in rows if r["rating"] != "Poor"],
                              key=lambda r: r["rating"] != "Good")[:6])

    @app.route("/api/district")
    @login_required
    def district_api():
        """What the district file knows about this point (or the state fallback)."""
        try:
            lat, lng = point()
        except Exception:
            return jsonify(error="Choose a location within India."), 400
        p = resolve(lat, lng)
        row, scope = MINE.lookup(p["state"], p.get("district"))
        return jsonify(state=p["state"], district=p.get("district"), scope=scope,
                       soil=(row or {}).get("soil") or "", soil_class=(row or {}).get("soil_app") or "",
                       water=(row or {}).get("water") or "",
                       npk={k: (row or {}).get(k) or "" for k in ("N", "P", "K")},
                       source=(row or {}).get("source") or "",
                       water_source=(row or {}).get("water_source") or "",
                       npk_source=(row or {}).get("npk_source") or "",
                       soil_test=(row or {}).get("soil_test_available") or "",
                       notes=(row or {}).get("notes") or "",
                       file_rows=MINE.rows, file_error=MINE.error)
