"""Crop Decision Advisor - SAMPLE version (demo data, replace with real DES/APY CSV later)."""
import csv, difflib, gzip, hmac, json, math, os, random, re, secrets, sqlite3, statistics, threading, time, urllib.request
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)          # correct client IP / https behind Render
_key = os.environ.get("SECRET_KEY")
if not _key:
    print("WARNING: SECRET_KEY is not set. Using a random key, so logins reset on every restart. Set SECRET_KEY on Render.")
    _key = secrets.token_hex(32)
app.secret_key = _key
ON_RENDER = bool(os.environ.get("RENDER"))
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=ON_RENDER,
                  PERMANENT_SESSION_LIFETIME=7 * 24 * 3600, MAX_CONTENT_LENGTH=64 * 1024)

# ---------- database: Postgres if DATABASE_URL is set (permanent), else SQLite file (local use) ----------
DATABASE_URL = os.environ.get("DATABASE_URL")
DB = os.environ.get("DB_PATH", "users.db")
if DATABASE_URL:
    import psycopg2, psycopg2.extras

class Conn:
    def __init__(self):
        self.pg = bool(DATABASE_URL)
        if self.pg: self.c = psycopg2.connect(DATABASE_URL)
        else: self.c = sqlite3.connect(DB); self.c.row_factory = sqlite3.Row
    def execute(self, sql, params=()):
        if self.pg:
            cur = self.c.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute(sql.replace("?", "%s"), params); return cur
        return self.c.execute(sql, params)
    def commit(self): self.c.commit()
    def close(self): self.c.close()

def init_db():
    c = Conn(); pk = "SERIAL PRIMARY KEY" if c.pg else "INTEGER PRIMARY KEY"
    ts = "TIMESTAMP" if c.pg else "TEXT"
    c.execute(f"CREATE TABLE IF NOT EXISTS accounts(id {pk}, username TEXT UNIQUE NOT NULL, pw TEXT NOT NULL, created {ts} DEFAULT CURRENT_TIMESTAMP)")
    c.execute(f"CREATE TABLE IF NOT EXISTS history(id {pk}, user_id INTEGER, state TEXT, soil TEXT, water TEXT, best TEXT, score INTEGER, created {ts} DEFAULT CURRENT_TIMESTAMP)")
    c.commit(); c.close()
init_db()

def db():
    if "db" not in g: g.db = Conn()
    return g.db

@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d: d.close()

# ---------- security helpers ----------
@app.after_request
def secure_headers(r):
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Permissions-Policy"] = "geolocation=(self)"
    r.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com; "
        "style-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com; img-src 'self' data: https://cdnjs.cloudflare.com "
        "https://server.arcgisonline.com https://*.tile.openstreetmap.org; connect-src 'self' https://api.open-meteo.com; frame-ancestors 'none'; form-action 'self'")
    if ON_RENDER: r.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.path.startswith("/api/") or request.path in ("/login", "/register"): r.headers["Cache-Control"] = "no-store"
    return r

@app.before_request
def json_only():
    if request.method == "POST" and request.path.startswith("/api/") and not request.is_json:
        return jsonify(error="JSON required"), 415

def csrf_token():
    if "csrf" not in session: session["csrf"] = secrets.token_hex(16)
    return session["csrf"]
app.jinja_env.globals["csrf_token"] = csrf_token
def csrf_ok():
    sent, real = request.form.get("csrf", ""), session.get("csrf", "")
    return bool(real) and hmac.compare_digest(sent, real)

FAILS = {}   # (ip, key) -> (count, last_time); lock for 15 min after 5 wrong tries
def locked(key):
    n, t = FAILS.get(key, (0, 0))
    if time.time() - t > 900: FAILS.pop(key, None); return False
    return n >= 5
def note_fail(key):
    n, _ = FAILS.get(key, (0, 0)); FAILS[key] = (n + 1, time.time())
DUMMY = generate_password_hash("not-a-real-password")
COMMON = {"password", "12345678", "123456789", "qwertyuiop", "password1", "iloveyou", "11111111", "abcd1234", "00000000", "qwerty123", "password123"}

def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if "uid" not in session:
            if request.path.startswith("/api/"): return jsonify(error="login required"), 401
            return redirect(url_for("login"))
        return f(*a, **k)
    return w

@app.route("/register", methods=["GET", "POST"])
def register():
    err = ""
    if request.method == "POST":
        u, p = request.form.get("username", "").strip().lower(), request.form.get("password", "")
        ip = request.remote_addr
        if not csrf_ok(): err = "Session expired. Please try again."
        elif locked((ip, "register")): err = "Too many attempts. Try again in 15 minutes."
        elif not re.fullmatch(r"[a-z0-9_.]{3,30}", u): err = "User ID must be 3 to 30 letters, numbers, dot or underscore."
        elif len(p) < 8 or len(p) > 128: err = "Password must be 8 to 128 characters."
        elif p.lower() in COMMON or p.lower() == u: err = "That password is too easy to guess. Choose another."
        elif db().execute("SELECT 1 FROM accounts WHERE username=?", (u,)).fetchone(): err = "This User ID is taken. Try another."
        else:
            note_fail((ip, "register"))     # counts creations too: max 5 accounts per IP per 15 min
            q = "INSERT INTO accounts(username,pw) VALUES(?,?)" + (" RETURNING id" if db().pg else "")
            cur = db().execute(q, (u, generate_password_hash(p)))
            uid = cur.fetchone()["id"] if db().pg else cur.lastrowid
            db().commit(); session.clear(); session.permanent = True
            session["uid"], session["name"] = uid, u
            return redirect(url_for("home"))
    return render_template("auth.html", mode="register", err=err)

@app.route("/login", methods=["GET", "POST"])
def login():
    err = ""
    if request.method == "POST":
        u, p = request.form.get("username", "").strip().lower(), request.form.get("password", "")
        k = (request.remote_addr, u)
        if not csrf_ok(): err = "Session expired. Please try again."
        elif locked(k): err = "Too many wrong attempts. Try again in 15 minutes."
        else:
            row = db().execute("SELECT id,username,pw FROM accounts WHERE username=?", (u,)).fetchone()
            ok = check_password_hash(row["pw"] if row else DUMMY, p)
            if row and ok:
                FAILS.pop(k, None); session.clear(); session.permanent = True
                session["uid"], session["name"] = row["id"], row["username"]
                return redirect(url_for("home"))
            note_fail(k); err = "User ID or password is incorrect."
    return render_template("auth.html", mode="login", err=err)

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("login"))

@app.route("/api/history")
@login_required
def history_api():
    rows = db().execute("SELECT state,soil,water,best,score,created FROM history WHERE user_id=? ORDER BY id DESC LIMIT 20", (session["uid"],)).fetchall()
    return jsonify([dict(r) for r in rows])

# ---------- REAL DATA: district-wise Area, Production, Yield (APY), built by prepare_data.py ----------
HERE = os.path.dirname(os.path.abspath(__file__))
DIST, STATE = {}, {}     # (state, district) -> crop -> {year: [area, production]};  state -> crop -> {year: [area, production]}
LAST = 2022              # last crop year in the data (2022-23); set when the file is loaded

DATA_ERROR = None        # set to a message if the data file could not be loaded (the app still starts)

def load_yields():
    global LAST, DATA_ERROR
    path = os.path.join(HERE, "data", "yields.csv.gz")
    try:
        with gzip.open(path, "rt", newline="") as f:
            for r in csv.DictReader(f):
                y, a, p = int(r["year"]), float(r["area"]), float(r["production"])
                for table, key in ((DIST, (r["state"], r["district"])), (STATE, r["state"])):
                    cell = table.setdefault(key, {}).setdefault(r["crop"], {}).setdefault(y, [0.0, 0.0])
                    cell[0] += a; cell[1] += p
        LAST = max(y for crops in STATE.values() for years in crops.values() for y in years)
    except FileNotFoundError:
        DATA_ERROR = "The crop data file (data/yields.csv.gz) is missing from the deployment. Upload the 'data' folder to your repository and redeploy."
    except Exception as e:
        DATA_ERROR = "The crop data file could not be read (%s: %s)." % (type(e).__name__, e)
    if DATA_ERROR:
        DIST.clear(); STATE.clear()
        print("ERROR:", DATA_ERROR, "Looked in:", path)
load_yields()

@app.route("/healthz")
def healthz():
    """Public check: open /healthz on your site to see whether the crop data loaded."""
    return jsonify(ok=DATA_ERROR is None, error=DATA_ERROR, districts=len(DIST), states=len(STATE), last_year=LAST), (200 if not DATA_ERROR else 503)

# state centre points: only used if the place name service is down
CENTRES = {"Andaman And Nicobar Islands": (11.7, 92.7), "Andhra Pradesh": (15.9, 79.7), "Arunachal Pradesh": (28.2, 94.7),
 "Assam": (26.2, 92.9), "Bihar": (25.1, 85.3), "Chandigarh": (30.73, 76.78), "Chhattisgarh": (21.3, 81.9), "Goa": (15.3, 74.1),
 "Gujarat": (22.3, 71.8), "Haryana": (29.1, 76.1), "Himachal Pradesh": (31.9, 77.2), "Jammu And Kashmir": (33.3, 75.3),
 "Jharkhand": (23.6, 85.3), "Karnataka": (15.3, 75.7), "Kerala": (10.5, 76.3), "Ladakh": (34.2, 77.6), "Madhya Pradesh": (23.5, 78.6),
 "Maharashtra": (19.7, 75.7), "Manipur": (24.7, 93.9), "Meghalaya": (25.5, 91.4), "Mizoram": (23.2, 92.8), "Nagaland": (26.1, 94.5),
 "Odisha": (20.5, 84.4), "Puducherry": (11.9, 79.8), "Punjab": (31.0, 75.3), "Rajasthan": (27.0, 74.2), "Sikkim": (27.5, 88.5),
 "Tamil Nadu": (11.1, 78.7), "Telangana": (17.9, 79.1), "The Dadra And Nagar Haveli And Daman And Diu": (20.2, 73.0),
 "Tripura": (23.8, 91.7), "Uttar Pradesh": (26.8, 80.9), "Uttarakhand": (30.1, 79.3), "West Bengal": (23.0, 87.9)}
STATES = {k: v for k, v in CENTRES.items() if k in STATE}

def _norm(t):
    t = (t or "").lower().replace("&", " and ")
    t = re.sub(r"\b(district|division|state)\b", " ", t)
    return re.sub(r"[^a-z]", "", t)
ALIAS = {"orissa": "odisha", "uttaranchal": "uttarakhand", "nctofdelhi": "delhi", "bangalore": "bengaluru", "mysore": "mysuru",
         "belgaum": "belagavi", "gulbarga": "kalaburagi", "bellary": "ballari", "tumkur": "tumakuru", "shimoga": "shivamogga",
         "bijapur": "vijayapura", "chikmagalur": "chikkamagaluru", "bagalkot": "bagalkote", "mangalore": "dakshinakannada",
         "allahabad": "prayagraj", "faizabad": "ayodhya", "gurgaon": "gurugram", "mahbubnagar": "mahabubnagar",
         "ahmadnagar": "ahmednagar", "thanjavur": "thanjavur", "villupuram": "viluppuram"}

def _match(name, options):
    n = _norm(name); n = ALIAS.get(n, n)
    if not n: return None
    table = {_norm(o): o for o in options}
    if n in table: return table[n]
    close = difflib.get_close_matches(n, list(table), n=1, cutoff=0.82)
    return table[close[0]] if close else None

# crop: season, base yield t/ha, water need, soils, N-P-K removal kg/ha, legume?
CROPS = {
 "Rice": ("Kharif", 2.7, "high", ["Clay", "Loam"], (80, 30, 40), False),
 "Wheat": ("Rabi", 3.2, "medium", ["Loam", "Clay"], (90, 40, 40), False),
 "Maize": ("Kharif", 3.0, "medium", ["Loam", "Sandy"], (100, 40, 50), False),
 "Cotton": ("Kharif", 0.5, "medium", ["Black", "Loam"], (90, 30, 50), False),
 "Soybean": ("Kharif", 1.1, "medium", ["Black", "Loam"], (30, 25, 30), True),
 "Chickpea": ("Rabi", 1.0, "low", ["Sandy", "Loam", "Black"], (20, 20, 20), True),
 "Mustard": ("Rabi", 1.4, "low", ["Sandy", "Loam"], (60, 25, 30), False),
 "Bajra": ("Kharif", 1.3, "low", ["Sandy"], (50, 20, 25), False),
 "Groundnut": ("Kharif", 1.6, "low", ["Sandy", "Loam"], (25, 20, 35), True),
 "Moong": ("Zaid", 0.8, "low", ["Sandy", "Loam"], (20, 20, 20), True),
}
INTER = {"Maize": ["Soybean", "Moong"], "Cotton": ["Moong", "Groundnut"], "Wheat": ["Mustard", "Chickpea"],
         "Rice": ["Moong"], "Soybean": ["Maize"], "Chickpea": ["Mustard", "Wheat"],
         "Mustard": ["Chickpea"], "Bajra": ["Moong"], "Groundnut": ["Bajra"], "Moong": ["Maize", "Bajra"]}

def series(table, crop, min_area):
    """[(year, t/ha)] for the last 10 crop years, or None if the crop is not really grown here."""
    pts = sorted((y, p / a) for y, (a, p) in (table.get(crop) or {}).items() if a > 0 and p > 0 and y > LAST - 10)
    if len(pts) < 5: return None
    recent = [a for y, (a, p) in sorted(table[crop].items())[-5:]]
    if sum(recent) / len(recent) < min_area: return None
    med = statistics.median(v for _, v in pts)
    pts = [(y, v) for y, v in pts if med / 4 <= v <= med * 4]        # drop obvious data errors
    return pts if len(pts) >= 5 else None

def forecast(pts, n=3):
    xs, ys = [y for y, _ in pts], [v for _, v in pts]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    a = my - b * mx
    sd = math.sqrt(sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys)) / max(1, len(ys) - 2))
    cap = 1.5 * max(ys)
    return [round(min(cap, max(0.0, a + b * (LAST + 1 + i))), 2) for i in range(n)], round(sd, 2), b / my

def nearest_state(lat, lng):
    return min(STATES, key=lambda s: (STATES[s][0] - lat) ** 2 + (STATES[s][1] - lng) ** 2)

def resolve_region(lat, lng):
    """Real state and district of the clicked point (from the place name service); nearest state if that is down."""
    place = None
    try: place = get_place(lat, lng, "en")
    except Exception: pass
    if place and place.get("country") and "india" not in place["country"].lower():
        return None, None, True                      # clicked outside India
    state = _match(place.get("state"), STATE) if place else None
    district = None
    if state and place.get("district"):
        district = _match(place["district"], [d for (s_, d) in DIST if s_ == state])
    if not state:
        state = nearest_state(lat, lng)
        if (STATES[state][0] - lat) ** 2 + (STATES[state][1] - lng) ** 2 > 64: return None, None, bool(place)   # far from India
    return state, district, bool(place)

@app.route("/")
@login_required
def home():
    return render_template("index.html", user=session["name"])

@app.route("/api/states")
@login_required
def states():
    return jsonify({s: {"lat": v[0], "lng": v[1], "crops": sorted(STATE[s])} for s, v in STATES.items()})

@app.route("/api/recommend", methods=["POST"])
@login_required
def recommend():
    d = request.get_json(force=True)
    lat, lng = float(d["lat"]), float(d["lng"])
    if DATA_ERROR: return jsonify(error=DATA_ERROR), 503
    state, district, found = resolve_region(lat, lng)
    if not state: return jsonify(error="Please click a place inside India."), 404
    soil, water, prev = d.get("soil", "Loam"), d.get("water", "medium"), d.get("previous", "")
    size = float(d.get("size") or 1)
    npk = d.get("npk", {"N": "Medium", "P": "Medium", "K": "Medium"})
    cands = []                                   # (crop, [(year, t/ha)], level)
    if district:                                 # crops actually grown in this district
        for c in CROPS:
            pts = series(DIST.get((state, district), {}), c, 50)
            if pts: cands.append((c, pts, "district"))
    if len(cands) < 3:                           # district unknown or too little data: use the state's figures
        have = {c for c, _, _ in cands}
        for c in CROPS:
            pts = series(STATE.get(state, {}), c, 500) if c not in have else None
            if pts: cands.append((c, pts, "state"))
    if not cands: return jsonify(error="No crop data for this place. Try a place inside India."), 404
    cards = []
    for c, pts, level in cands:
        season, _, need, soils, rem, legume = CROPS[c]
        ys = [v for _, v in pts]; fc, sd, trend = forecast(pts)
        cv = sd / (sum(ys) / len(ys))
        score = 50 + trend * 300 - cv * 120
        score += 18 if soil in soils else -10
        score += {0: 12, 1: 4, 2: -12}[abs(["low", "medium", "high"].index(need) - ["low", "medium", "high"].index(water))]
        if prev == c: score -= 15          # avoid repeating the same crop
        if prev and legume and prev not in INTER.get(c, []) and CROPS.get(prev, (0,)*6)[5] is False: score += 5
        score = max(5, min(98, round(score)))
        tag = "Highly suitable" if score >= 70 else "Moderate" if score >= 50 else "Risky"
        cards.append(dict(crop=c, season=season, score=score, tag=tag, history=[round(v, 2) for v in ys], hist_years=[y for y, _ in pts],
                          forecast=fc, error=sd, level=level, expected=round(fc[0] * size, 2), inter=INTER.get(c, []), removal=rem, legume=legume))
    cards.sort(key=lambda x: -x["score"])
    best = cards[0]
    plan = []
    for season, pool in (("Kharif", [c for c in cards if c["season"] == "Kharif"]),
                         ("Rabi", [c for c in cards if c["season"] == "Rabi"]),
                         ("Zaid", [c for c in cards if c["season"] == "Zaid"])):
        if pool: plan.append(dict(season=season, crop=pool[0]["crop"]))
    # simple rotation rule: put a legume where the previous crop was a cereal/oilseed
    legs = [c["crop"] for c in cards if c["legume"]]
    if prev and legs and not CROPS.get(prev, (0,)*6)[5]:
        plan.append(dict(season="Next break", crop=legs[0] + " (restores nitrogen)"))
    level = {"Low": 0, "Medium": 1, "High": 2}
    advice = []
    for k, name, org in (("N", "Nitrogen", "legume cover crop or farmyard manure"),
                         ("P", "Phosphorus", "compost or bone meal"), ("K", "Potassium", "wood ash or crop residue")):
        if level.get(npk.get(k), 1) == 0: advice.append(f"{name} is low: add {org}.")
    if best["legume"]: advice.append(f"{best['crop']} fixes nitrogen, so the next cereal needs less fertiliser.")
    if not advice: advice.append("Soil nutrients look balanced: maintain with compost and residue mulching.")
    db().execute("INSERT INTO history(user_id,state,soil,water,best,score) VALUES(?,?,?,?,?,?)",
                 (session["uid"], state, soil, water, best["crop"], best["score"])); db().commit()
    return jsonify(state=state, district=district, region=(district + ", " if district else "") + state, place_found=found,
                   cards=cards, rotation=plan, advice=advice, years=list(range(LAST - 9, LAST + 1)),
                   nutrient=dict(crop=best["crop"], removal=dict(zip("NPK", best["removal"]))))


# ---- User-chosen intercropping and rotation checks (rule-based, SAMPLE agronomy rules) ----
FAMILY = {"Rice": "cereal", "Wheat": "cereal", "Maize": "cereal", "Bajra": "cereal", "Soybean": "legume",
          "Chickpea": "legume", "Groundnut": "legume", "Moong": "legume", "Mustard": "oilseed", "Cotton": "fibre"}
N_FIXED = 40   # kg N/ha a legume adds to the soil (sample value)

@app.route("/api/crops")
@login_required
def crops_api():
    return jsonify({c: dict(season=v[0], family=FAMILY[c]) for c, v in CROPS.items()})

def pair_rule(a, b):
    if a == b: return "Poor", "Same crop twice: competes for the same nutrients and shares pests."
    if b in INTER.get(a, []) or a in INTER.get(b, []):
        return "Good", "A proven combination: different root depth and little competition."
    fa, fb = FAMILY[a], FAMILY[b]
    if fa == "legume" and fb != "legume":
        return "Good", f"{a} adds nitrogen that {b} can use."
    if fb == "legume" and fa != "legume":
        return "Good", f"{b} adds nitrogen that {a} can use."
    if fa == fb:
        return "Poor", f"Both are {fa} crops: they compete for the same nutrients and share diseases."
    if CROPS[a][4][0] >= 80 and CROPS[b][4][0] >= 80:
        return "Poor", "Both take a lot of nitrogen, so each will starve the other."
    if CROPS[a][2] != CROPS[b][2]:
        return "Fair", "Different water needs: possible, but irrigation must suit both."
    return "Fair", "No strong benefit or conflict. Works with good spacing."

@app.route("/api/check-intercrop", methods=["POST"])
@login_required
def check_intercrop():
    chosen = [c for c in dict.fromkeys((request.get_json(force=True).get("crops") or [])) if c in CROPS][:4]
    if len(chosen) < 2: return jsonify(error="Pick at least 2 crops"), 400
    pairs, pts = [], {"Good": 2, "Fair": 1, "Poor": 0}
    for i in range(len(chosen)):
        for j in range(i + 1, len(chosen)):
            r, why = pair_rule(chosen[i], chosen[j]); pairs.append(dict(a=chosen[i], b=chosen[j], rating=r, reason=why))
    pct = round(100 * sum(pts[x["rating"]] for x in pairs) / (2 * len(pairs)))
    verdict = "Works well together" if pct >= 70 else "Workable with care" if pct >= 40 else "Not recommended"
    seasons = {CROPS[c][0] for c in chosen}
    note = "" if len(seasons) == 1 else "These crops belong to different seasons, so they will not be in the field at the same time. Check the overlap."
    return jsonify(pairs=pairs, score=pct, verdict=verdict, note=note,
                   tip="Add a legume such as Moong or Soybean to improve this mix." if not any(FAMILY[c] == "legume" for c in chosen) else "")

@app.route("/api/check-rotation", methods=["POST"])
@login_required
def check_rotation():
    d = request.get_json(force=True)
    seq = [(sl, d.get(sl.lower())) for sl in ("Kharif", "Rabi", "Zaid") if d.get(sl.lower()) in CROPS]
    if not seq: return jsonify(error="Pick at least one crop"), 400
    steps, n_balance, score = [], 0, 70
    order = ([("Before", d["previous"])] if d.get("previous") in CROPS else []) + seq
    for k, (slot, c) in enumerate(order):
        season, _, _, _, rem, legume = CROPS[c]; notes = []
        if slot != "Before" and season != slot:
            notes.append(f"{c} is normally a {season} crop, not {slot}."); score -= 10
        if k and FAMILY[c] == FAMILY[order[k - 1][1]] and FAMILY[c] != "legume":
            notes.append(f"Follows another {FAMILY[c]} crop: nutrients drop and pests build up."); score -= 15
        if k and c == order[k - 1][1]:
            notes.append("Same crop two seasons in a row."); score -= 10
        if slot != "Before":
            n_balance += rem[0] - (N_FIXED if legume else 0)
        if legume: notes.append(f"Fixes about {N_FIXED} kg N/ha for the next crop."); score += 8
        steps.append(dict(slot=slot, crop=c, notes=notes or ["Fits well here."]))
    score = max(5, min(98, score))
    verdict = "Healthy rotation" if score >= 70 else "Acceptable" if score >= 50 else "Weak rotation"
    legs = any(FAMILY[c] == "legume" for _, c in seq)
    tips = []
    if not legs: tips.append("Add a legume (Moong, Chickpea, Soybean or Groundnut) to rebuild nitrogen.")
    if n_balance > 120: tips.append("Soil nitrogen will fall a lot: add compost or farmyard manure.")
    return jsonify(steps=steps, score=score, verdict=verdict, tips=tips,
                   nitrogen=dict(removed=sum(CROPS[c][4][0] for _, c in seq), net=n_balance))

WX_CACHE = {}
UA = "CropAdvisor/1.0 (student project; " + os.environ.get("WX_CONTACT", "no-contact-set") + ")"

def fetch_json(url, timeout=5, tries=2):
    """GET a JSON URL. Retries once, so a short network hiccup never becomes an error."""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except Exception as e:
            last = e
            if i + 1 < tries: time.sleep(0.4 * (i + 1))
    raise last

def wx_open_meteo(lat, lng):
    url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&current=temperature_2m,relative_humidity_2m,wind_speed_10m"
           "&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max&timezone=auto&forecast_days=7") % (lat, lng)
    w = fetch_json(url)
    if not w.get("current") or not w.get("daily"): raise ValueError("empty reply")
    return dict(current=w["current"], daily=w["daily"])

def wx_met_no(lat, lng):
    """Backup source: MET Norway (free, worldwide). Converted to the same shape as Open-Meteo."""
    w = fetch_json("https://api.met.no/weatherapi/locationforecast/2.0/compact?lat=%.4f&lon=%.4f" % (lat, lng), timeout=6, tries=1)
    series = w["properties"]["timeseries"]
    off = 5.5 if 68 <= lng <= 98 else round(lng / 15.0)          # local time offset (hours) for grouping into days
    first = series[0]["data"]["instant"]["details"]
    cur = dict(temperature_2m=first.get("air_temperature"), relative_humidity_2m=first.get("relative_humidity"),
               wind_speed_10m=round(first["wind_speed"] * 3.6, 1) if first.get("wind_speed") is not None else None)
    days = {}
    for e in series:
        t = datetime.strptime(e["time"], "%Y-%m-%dT%H:%M:%SZ") + timedelta(hours=off)
        d = days.setdefault(t.date().isoformat(), dict(t=[], rain=0.0))
        temp = e["data"]["instant"]["details"].get("air_temperature")
        if temp is not None: d["t"].append(temp)
        nxt = e["data"].get("next_1_hours") or e["data"].get("next_6_hours")   # hourly first, then 6-hourly: no double count
        if nxt: d["rain"] += (nxt.get("details") or {}).get("precipitation_amount") or 0
    keys = [k for k in sorted(days) if days[k]["t"]][:7]
    if not keys: raise ValueError("empty reply")
    daily = dict(time=keys, temperature_2m_max=[round(max(days[k]["t"]), 1) for k in keys],
                 temperature_2m_min=[round(min(days[k]["t"]), 1) for k in keys],
                 precipitation_sum=[round(days[k]["rain"], 1) for k in keys], precipitation_probability_max=[None] * len(keys))
    return dict(current=cur, daily=daily)

def wx_wttr(lat, lng):
    """Third backup: wttr.in (free, 3-day forecast). Converted to the same shape."""
    w = fetch_json("https://wttr.in/%.4f,%.4f?format=j1" % (lat, lng), timeout=6, tries=1)
    c = w["current_condition"][0]
    cur = dict(temperature_2m=float(c["temp_C"]), relative_humidity_2m=float(c["humidity"]), wind_speed_10m=float(c["windspeedKmph"]))
    days = w["weather"]
    daily = dict(time=[d["date"] for d in days], temperature_2m_max=[float(d["maxtempC"]) for d in days],
                 temperature_2m_min=[float(d["mintempC"]) for d in days],
                 precipitation_sum=[round(sum(float(h.get("precipMM") or 0) for h in d.get("hourly", [])), 1) for d in days],
                 precipitation_probability_max=[max([int(h.get("chanceofrain") or 0) for h in d.get("hourly", [])] or [0]) for d in days])
    return dict(current=cur, daily=daily)

WX_SOURCES = (("Open-Meteo", wx_open_meteo), ("MET Norway", wx_met_no), ("wttr.in", wx_wttr))

def wx_summary(out):
    rain = round(sum(x or 0 for x in out["daily"]["precipitation_sum"]), 1)
    out["rain_total"] = rain
    out["tip"] = ("Good rain expected this week: delay irrigation and watch for waterlogging." if rain > 30 else
                  "Dry week ahead: plan irrigation before sowing." if rain < 5 else
                  "Light rain expected: keep irrigation moderate.")
    return out

@app.route("/api/weather")
@login_required
def weather_api():
    try:
        lat, lng = float(request.args["lat"]), float(request.args["lng"])
        assert -90 <= lat <= 90 and -180 <= lng <= 180
    except Exception:
        return jsonify(error="bad location"), 400
    wk = (round(lat, 1), round(lng, 1)); hit = WX_CACHE.get(wk)
    if hit and time.time() - hit[0] < 600: return jsonify(hit[1])
    for name, fn in WX_SOURCES:                  # next source only if the one before it fails
        try:
            out = wx_summary(fn(lat, lng)); out["source"] = name
            if len(WX_CACHE) > 500: WX_CACHE.pop(next(iter(WX_CACHE)))
            WX_CACHE[wk] = (time.time(), out)
            return jsonify(out)
        except Exception as e:
            print("weather source %s failed: %s %s" % (name, type(e).__name__, str(e)[:150]), flush=True)    # shows in Render logs
            continue
    if hit:     # all services are down: show the last good forecast instead of an error
        return jsonify(dict(hit[1], stale=True, saved=int(hit[0])))
    return jsonify(error="weather unavailable"), 502

@app.route("/api/weather-check")
@login_required
def weather_check():
    """Open this while logged in to see which weather service works from your server, and why one fails."""
    res = {}
    for name, fn in WX_SOURCES:
        t = time.time()
        try:
            fn(12.97, 77.59); res[name] = dict(ok=True, seconds=round(time.time() - t, 1))
        except Exception as e:
            res[name] = dict(ok=False, seconds=round(time.time() - t, 1), error=(type(e).__name__ + " " + str(getattr(e, "code", "")) + " " + str(e))[:160])
    return jsonify(res)

# ---------- place name for a clicked point (like the address line in Google Maps) ----------
PLACE_CACHE = {}; GEO_LOCK = threading.Lock(); GEO_LAST = [0.0]
LANGS = {"en", "hi", "kn", "ta", "te"}

def _join(parts):
    seen, out = set(), []
    for p in parts:
        p = (p or "").strip()
        if p and p.lower() not in seen: seen.add(p.lower()); out.append(p)
    return out

def place_nominatim(lat, lng, lang):
    """OpenStreetMap Nominatim (free). Its policy allows 1 request per second, so calls are spaced out."""
    with GEO_LOCK:
        wait = 1.1 - (time.time() - GEO_LAST[0])
        if wait > 0: time.sleep(wait)
        GEO_LAST[0] = time.time()
        d = fetch_json("https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=18&addressdetails=1&accept-language=%s&lat=%.6f&lon=%.6f" % (lang, lat, lng),
                       timeout=6, tries=1)
    a = d.get("address") or {}
    if d.get("error") or not a: raise ValueError("no address")
    local = a.get("hamlet") or a.get("village") or a.get("suburb") or a.get("neighbourhood") or a.get("town") or a.get("city") or a.get("municipality")
    town = a.get("town") or a.get("city") or a.get("municipality")
    district = a.get("state_district") or a.get("county")
    state_pin = (a.get("state") or "") + (" " + a["postcode"] if a.get("postcode") else "")
    parts = _join([a.get("road"), local, town, a.get("county"), a.get("state_district"), state_pin, a.get("country")])
    return dict(title=local or a.get("road") or district or a.get("state") or parts[0], address=", ".join(parts),
                state=a.get("state"), district=district, postcode=a.get("postcode"), country=a.get("country"), source="OpenStreetMap")

def place_bigdatacloud(lat, lng, lang):
    """Backup place-name service (free, no key)."""
    d = fetch_json("https://api.bigdatacloud.net/data/reverse-geocode-client?latitude=%.6f&longitude=%.6f&localityLanguage=%s" % (lat, lng, lang), timeout=6, tries=1)
    state_pin = (d.get("principalSubdivision") or "") + (" " + d["postcode"] if d.get("postcode") else "")
    parts = _join([d.get("locality"), d.get("city"), state_pin, d.get("countryName")])
    if not parts: raise ValueError("no address")
    return dict(title=d.get("locality") or d.get("city") or parts[0], address=", ".join(parts),
                state=d.get("principalSubdivision"), district=None, postcode=d.get("postcode"), country=d.get("countryName"), source="BigDataCloud")

def get_place(lat, lng, lang="en"):
    """Place name for a point (cached). Returns a dict, or None if both services are down."""
    key = (round(lat, 5), round(lng, 5), lang); hit = PLACE_CACHE.get(key)
    if hit: return hit
    for fn in (place_nominatim, place_bigdatacloud):
        try:
            out = fn(lat, lng, lang)
            if len(PLACE_CACHE) > 2000: PLACE_CACHE.pop(next(iter(PLACE_CACHE)))
            PLACE_CACHE[key] = out
            return out
        except Exception:
            continue
    return None

@app.route("/api/place")
@login_required
def place_api():
    try:
        lat, lng = float(request.args["lat"]), float(request.args["lng"])
        assert -90 <= lat <= 90 and -180 <= lng <= 180
    except Exception:
        return jsonify(error="bad location"), 400
    lang = request.args.get("lang", "en"); lang = lang if lang in LANGS else "en"
    out = get_place(lat, lng, lang)
    return jsonify(out) if out else (jsonify(error="place unavailable"), 502)

STATION_CACHE = {}
def _km(a, b, c, d):
    p = math.pi / 180
    x = math.sin((c - a) * p / 2) ** 2 + math.cos(a * p) * math.cos(c * p) * math.sin((d - b) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(x))

@app.route("/api/station")
@login_required
def station_api():
    """Latest observation from the nearest weather station (METAR from NOAA Aviation Weather Center, worldwide, no key)."""
    try:
        lat, lng = float(request.args["lat"]), float(request.args["lng"])
        assert -90 <= lat <= 90 and -180 <= lng <= 180
    except Exception:
        return jsonify(error="bad location"), 400
    key = (round(lat, 1), round(lng, 1)); hit = STATION_CACHE.get(key)
    if hit and time.time() - hit[0] < 600: return jsonify(hit[1])
    best = None
    try:
        for pad in (1.5, 3.5):
            url = "https://aviationweather.gov/api/data/metar?bbox=%.3f,%.3f,%.3f,%.3f&format=json&hours=3" % (lat - pad, lng - pad, lat + pad, lng + pad)
            req = urllib.request.Request(url, headers={"User-Agent": "CropAdvisor/1.0 (student project)"})
            with urllib.request.urlopen(req, timeout=8) as r:
                rows = json.loads(r.read() or b"[]")
            latest = {}
            for o in rows:
                if o.get("temp") is None or o.get("lat") is None: continue
                if o["icaoId"] not in latest or o.get("obsTime", 0) > latest[o["icaoId"]].get("obsTime", 0): latest[o["icaoId"]] = o
            if latest:
                best = min(latest.values(), key=lambda o: _km(lat, lng, o["lat"], o["lon"])); break
    except Exception:
        return jsonify(error="station service unavailable"), 502
    if not best: return jsonify(error="no station nearby"), 404
    t, dp = best["temp"], best.get("dewp")
    hum = None
    if dp is not None:
        e = lambda x: math.exp(17.625 * x / (243.04 + x)); hum = round(100 * e(dp) / e(t))
    out = dict(name=str(best.get("name") or best["icaoId"])[:60], icao=best["icaoId"], distance_km=round(_km(lat, lng, best["lat"], best["lon"])),
               observed=best.get("obsTime"), temp=t, humidity=hum,
               wind_kmh=round(best["wspd"] * 1.852) if isinstance(best.get("wspd"), (int, float)) else None,
               wind_dir=best.get("wdir") if isinstance(best.get("wdir"), (int, float)) else None,
               pressure=best.get("altim"), visibility=str(best.get("visib")) if best.get("visib") is not None else None)
    STATION_CACHE[key] = (time.time(), out)
    return jsonify(out)

if __name__ == "__main__":
    app.run(debug=True)
