"""Crop Decision Advisor - SAMPLE version (demo data, replace with real DES/APY CSV later)."""
import hmac, json, math, os, random, re, secrets, sqlite3, time, urllib.request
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
        "https://server.arcgisonline.com https://*.tile.openstreetmap.org; connect-src 'self'; frame-ancestors 'none'; form-action 'self'")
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
YEARS = list(range(2019, 2025))

# ---- SAMPLE DATA (not real). Real version: load district-wise APY CSV with pandas ----
STATES = {  # name: (lat, lng)
 "Punjab": (30.9, 75.8), "Uttar Pradesh": (26.8, 80.9), "Maharashtra": (19.7, 75.7),
 "Karnataka": (15.3, 75.7), "West Bengal": (23.0, 87.9), "Gujarat": (22.3, 71.8),
 "Tamil Nadu": (11.1, 78.7), "Rajasthan": (27.0, 74.2)}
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
STATE_CROPS = {s: random.Random(s).sample(list(CROPS), 7) for s in STATES}
INTER = {"Maize": ["Soybean", "Moong"], "Cotton": ["Moong", "Groundnut"], "Wheat": ["Mustard", "Chickpea"],
         "Rice": ["Moong"], "Soybean": ["Maize"], "Chickpea": ["Mustard", "Wheat"],
         "Mustard": ["Chickpea"], "Bajra": ["Moong"], "Groundnut": ["Bajra"], "Moong": ["Maize", "Bajra"]}

def history(state, crop):
    r = random.Random(state + crop)
    base = CROPS[crop][1] * r.uniform(0.85, 1.15)
    return [round(base * (1 + 0.02 * i + r.uniform(-0.06, 0.06)), 2) for i in range(len(YEARS))]

def forecast(ys, n=3):
    xs = list(range(len(ys))); mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    a = my - b * mx
    resid = [y - (a + b * x) for x, y in zip(xs, ys)]
    sd = math.sqrt(sum(e * e for e in resid) / max(1, len(ys) - 2))
    return [round(a + b * (len(ys) + i), 2) for i in range(n)], round(sd, 2), b / my

def nearest_state(lat, lng):
    return min(STATES, key=lambda s: (STATES[s][0] - lat) ** 2 + (STATES[s][1] - lng) ** 2)

@app.route("/")
@login_required
def home():
    return render_template("index.html", user=session["name"])

@app.route("/api/states")
@login_required
def states():
    return jsonify({s: {"lat": v[0], "lng": v[1], "crops": STATE_CROPS[s]} for s, v in STATES.items()})

@app.route("/api/recommend", methods=["POST"])
@login_required
@login_required
@login_required
def recommend():
    d = request.get_json(force=True)
    state = nearest_state(float(d["lat"]), float(d["lng"]))
    soil, water, prev = d.get("soil", "Loam"), d.get("water", "medium"), d.get("previous", "")
    size = float(d.get("size") or 1)
    npk = d.get("npk", {"N": "Medium", "P": "Medium", "K": "Medium"})
    cards = []
    for c in STATE_CROPS[state]:
        season, _, need, soils, rem, legume = CROPS[c]
        ys = history(state, c); fc, sd, trend = forecast(ys)
        cv = sd / (sum(ys) / len(ys))
        score = 50 + trend * 300 - cv * 120
        score += 18 if soil in soils else -10
        score += {0: 12, 1: 4, 2: -12}[abs(["low", "medium", "high"].index(need) - ["low", "medium", "high"].index(water))]
        if prev == c: score -= 15          # avoid repeating the same crop
        if prev and legume and prev not in INTER.get(c, []) and CROPS.get(prev, (0,)*6)[5] is False: score += 5
        score = max(5, min(98, round(score)))
        tag = "Highly suitable" if score >= 70 else "Moderate" if score >= 50 else "Risky"
        cards.append(dict(crop=c, season=season, score=score, tag=tag, history=ys, forecast=fc, error=sd,
                          expected=round(fc[0] * size, 2), inter=INTER.get(c, []), removal=rem, legume=legume))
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
    return jsonify(state=state, cards=cards, rotation=plan, advice=advice, years=YEARS,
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

@app.route("/api/weather")
@login_required
def weather_api():
    try:
        lat, lng = float(request.args["lat"]), float(request.args["lng"])
        url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&current=temperature_2m,relative_humidity_2m,wind_speed_10m"
               "&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max&timezone=auto&forecast_days=7") % (lat, lng)
        with urllib.request.urlopen(url, timeout=8) as r:
            w = json.loads(r.read())
        rain = round(sum(x or 0 for x in w["daily"]["precipitation_sum"]), 1)
        tip = ("Good rain expected this week: delay irrigation and watch for waterlogging." if rain > 30 else
               "Dry week ahead: plan irrigation before sowing." if rain < 5 else
               "Light rain expected: keep irrigation moderate.")
        return jsonify(current=w["current"], daily=w["daily"], rain_total=rain, tip=tip)
    except Exception:
        return jsonify(error="weather unavailable"), 502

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
