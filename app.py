"""Crop Decision Advisor - SAMPLE version (demo data, replace with real DES/APY CSV later)."""
import hmac, json, math, os, random, re, secrets, sqlite3, time, urllib.request
from functools import wraps
from flask import Flask, g, jsonify, redirect, render_template, request, session, url_for, make_response
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)          # correct client IP / https behind Render
ON_RENDER = bool(os.environ.get("RENDER"))
_key = os.environ.get("SECRET_KEY")
if ON_RENDER and not _key:
    raise RuntimeError("SECRET_KEY is required on Render. Add a stable SECRET_KEY in the service Environment settings.")
if not _key:
    # Local development only. Set SECRET_KEY locally if you need sessions to survive app restarts.
    _key = "local-development-only-change-this-key"
app.secret_key = _key
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=ON_RENDER,
                  PERMANENT_SESSION_LIFETIME=7 * 24 * 3600, MAX_CONTENT_LENGTH=64 * 1024)

# ---------- database: Postgres if DATABASE_URL is set (permanent), else SQLite file (local use) ----------
DATABASE_URL = os.environ.get("DATABASE_URL")
DB = os.environ.get("DB_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "users.db"))
if ON_RENDER and not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is required on Render. Connect a PostgreSQL database (for example Neon) so accounts and history are persistent.")
if DATABASE_URL:
    # Neon and some providers supply postgres://; psycopg2 accepts the same connection URL.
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
    # Backward-compatible schema upgrades; existing accounts and recommendations are preserved.
    def add_column(table, name, definition):
        if c.pg:
            c.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {definition}")
        else:
            cols = [r["name"] for r in c.execute(f"PRAGMA table_info({table})").fetchall()]
            if name not in cols: c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
    for name, definition in (("role", "TEXT DEFAULT 'user'"), ("is_demo", "INTEGER DEFAULT 0"), ("blocked", "INTEGER DEFAULT 0")):
        add_column("accounts", name, definition)
    for name, definition in (("district", "TEXT"), ("location_label", "TEXT"), ("latitude", "REAL"), ("longitude", "REAL"),
                             ("farm_size_ha", "REAL"), ("previous_crop", "TEXT"), ("inputs_json", "TEXT"), ("results_json", "TEXT")):
        add_column("history", name, definition)
    admin_user = os.environ.get("ADMIN_USER", "").strip().lower()
    admin_password = os.environ.get("ADMIN_PASSWORD", "")
    if admin_user and admin_password:
        existing = c.execute("SELECT id FROM accounts WHERE username=?", (admin_user,)).fetchone()
        if not existing:
            c.execute("INSERT INTO accounts(username,pw,role,is_demo) VALUES(?,?,?,0)", (admin_user, generate_password_hash(admin_password), "admin"))
        else:
            # Keep the configured Render password authoritative for the reserved admin account.
            c.execute("UPDATE accounts SET pw=?,role='admin',is_demo=0 WHERE username=?",
                      (generate_password_hash(admin_password), admin_user))
    if admin_user and admin_password:   # only one admin: remove the role from all others
        c.execute("UPDATE accounts SET role='user' WHERE role='admin' AND username<>?", (admin_user,))
    demo_user = os.environ.get("DEMO_USERNAME", "").strip().lower()
    demo_password = os.environ.get("DEMO_PASSWORD", "")
    if demo_user and demo_password and demo_user != admin_user:
        demo = c.execute("SELECT id FROM accounts WHERE username=?", (demo_user,)).fetchone()
        if not demo:
            q = "INSERT INTO accounts(username,pw,role,is_demo) VALUES(?,?,?,1)" + (" RETURNING id" if c.pg else "")
            cur = c.execute(q, (demo_user, generate_password_hash(demo_password), "user"))
            demo_id = cur.fetchone()["id"] if c.pg else cur.lastrowid
            c.execute("INSERT INTO history(user_id,state,soil,water,best,score,district,location_label,latitude,longitude,farm_size_ha,previous_crop,inputs_json,results_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (demo_id,"Karnataka","Loam","medium","Finger millet",76,"Bengaluru Urban","Demo location — Bengaluru, Karnataka",12.9716,77.5946,1.0,"Maize",json.dumps({"demo":True}),json.dumps({"demo":True,"best":"Finger millet","score":76})))
    if demo_user and demo_password and demo_user != admin_user:
        row = c.execute("SELECT id FROM accounts WHERE username=? AND is_demo=1", (demo_user,)).fetchone()
        if row and c.execute("SELECT COUNT(*) AS n FROM history WHERE user_id=?", (row["id"],)).fetchone()["n"] < 3:
            for st, soil, water, crop, score, dist, la, ln in (("Punjab","Loam","high","Wheat",82,"Ludhiana",30.85,75.80), ("Rajasthan","Sandy","low","Bajra",74,"Jodhpur",26.40,73.05)):
                c.execute("INSERT INTO history(user_id,state,soil,water,best,score,district,location_label,latitude,longitude) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          (row["id"], st, soil, water, crop, score, dist, f"Sample record: {dist}, {st}", la, ln))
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
def drop_blocked():
    if "uid" in session and request.endpoint != "static":
        row = db().execute("SELECT username,blocked,role FROM accounts WHERE id=?", (session["uid"],)).fetchone()
        if not row or row["blocked"] or row["username"] != session.get("name", row["username"]): session.clear()
        else: session["role"] = row["role"] or "user"

@app.route("/admin/user/<int:uid>/<action>", methods=["POST"])
def admin_user_action(uid, action):
    if session.get("role") != "admin" or not csrf_ok(): return "Forbidden", 403
    row = db().execute("SELECT role FROM accounts WHERE id=?", (uid,)).fetchone()
    if not row or row["role"] == "admin" or action not in ("block", "unblock", "delete"): return "Not allowed", 400
    c = db()
    if action == "delete":
        if not request.form.get("sure"): return "Tick the box to confirm deletion.", 400
        c.execute("DELETE FROM history WHERE user_id=?", (uid,)); c.execute("DELETE FROM accounts WHERE id=?", (uid,))
    else:
        c.execute("UPDATE accounts SET blocked=? WHERE id=?", (1 if action == "block" else 0, uid))
    c.commit()
    return redirect(url_for("admin_dashboard"))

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
        elif u and u == os.environ.get("ADMIN_USER", "").strip().lower(): err = "This account ID is reserved."
        elif u and u == os.environ.get("DEMO_USERNAME", "").strip().lower(): err = "This account ID is reserved."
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
            session["uid"], session["name"], session["role"], session["is_demo"] = uid, u, "user", False
            return redirect(url_for("home"))
    return render_template("auth.html", mode="register", err=err)

@app.route("/admin/login", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():
    err = ""
    admin_page = request.path == "/admin/login"
    if request.method == "POST":
        u, p = request.form.get("username", "").strip().lower(), request.form.get("password", "")
        k = (request.remote_addr, u)
        if not csrf_ok(): err = "Session expired. Please try again."
        elif locked(k): err = "Too many wrong attempts. Try again in 15 minutes."
        else:
            row = db().execute("SELECT id,username,pw,role,is_demo FROM accounts WHERE username=?", (u,)).fetchone()
            ok = check_password_hash(row["pw"] if row else DUMMY, p)
            if row and ok and (not admin_page or row["role"] == "admin"):
                FAILS.pop(k, None); session.clear(); session.permanent = True
                session["uid"], session["name"], session["role"], session["is_demo"] = row["id"], row["username"], (row["role"] or "user"), bool(row["is_demo"])
                return redirect(url_for("admin_dashboard" if admin_page else "home"))
            note_fail(k); err = "User ID or password is incorrect."
    return render_template("auth.html", mode="login", admin_page=admin_page, err=err)

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("login"))

@app.route("/api/farm-defaults")
@login_required
def farm_defaults():
    # Reuse the farmer's own last-confirmed farm profile; never borrow another account's data.
    row = db().execute("SELECT soil,water,farm_size_ha,previous_crop,inputs_json FROM history WHERE user_id=? ORDER BY id DESC LIMIT 1",
                       (session["uid"],)).fetchone()
    if not row: return jsonify(found=False)
    try: inputs = json.loads(row["inputs_json"] or "{}")
    except Exception: inputs = {}
    return jsonify(found=True, soil=row["soil"] or "Unknown", water=row["water"] or "unknown",
                   farm_size_ha=row["farm_size_ha"], previous_crop=row["previous_crop"] or "",
                   npk=inputs.get("npk", {"N":"Unknown","P":"Unknown","K":"Unknown"}))

@app.route("/api/history")
@login_required
def history_api():
    rows = db().execute("SELECT id,state,district,location_label,latitude,longitude,soil,water,best,score,created FROM history WHERE user_id=? ORDER BY id DESC LIMIT 100", (session["uid"],)).fetchall()
    return jsonify([dict(r) for r in rows])
@app.route("/admin")
@login_required
def admin_dashboard():
    if session.get("role") != "admin": return "Forbidden", 403
    users = db().execute("SELECT id,username,role,is_demo,created,blocked FROM accounts ORDER BY created DESC").fetchall()
    stats = db().execute("SELECT COUNT(*) AS n FROM accounts WHERE COALESCE(is_demo,0)=0").fetchone()
    recs = db().execute("SELECT COUNT(*) AS n FROM history h JOIN accounts a ON a.id=h.user_id WHERE COALESCE(a.is_demo,0)=0").fetchone()
    demo_recs = db().execute("SELECT COUNT(*) AS n FROM history h JOIN accounts a ON a.id=h.user_id WHERE COALESCE(a.is_demo,0)=1").fetchone()
    real = "FROM history h JOIN accounts a ON a.id=h.user_id WHERE COALESCE(a.is_demo,0)=0"
    groups = []
    for title, col in (("Most recommended crops", "h.best"), ("Previous crops farmers reported", "h.previous_crop"),
                       ("Soil types", "h.soil"), ("Water availability", "h.water"), ("Recommended crop by state", "h.state || ' : ' || h.best")):
        rows = db().execute(f"SELECT {col} AS item, COUNT(DISTINCT h.user_id) AS farmers, COUNT(*) AS n {real} AND COALESCE({col},'')<>'' GROUP BY {col} ORDER BY farmers DESC, n DESC LIMIT 10").fetchall()
        groups.append((title, rows))
    history = db().execute(f"SELECT h.id, a.username, h.created, h.district, h.state, h.previous_crop, h.best, h.soil, h.water, h.farm_size_ha {real} ORDER BY a.username, h.id DESC LIMIT 500").fetchall()
    return render_template("admin.html", groups=groups, history=history, users=users, total_users=stats["n"], total_recs=recs["n"], demo_recs=demo_recs["n"])

@app.route("/api/history/<int:record_id>/pdf")
@login_required
def history_pdf(record_id):
    row = db().execute("SELECT h.*,a.username FROM history h JOIN accounts a ON a.id=h.user_id WHERE h.id=?", (record_id,)).fetchone()
    if not row: return "Not found", 404
    if row["user_id"] != session["uid"] and session.get("role") != "admin": return "Forbidden", 403
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        import io
        buf=io.BytesIO(); pdf=canvas.Canvas(buf,pagesize=A4); y=800
        pdf.setFont("Helvetica-Bold",16); pdf.drawString(50,y,"Crop Advisor - Recommendation Report"); y-=35
        pdf.setFont("Helvetica",11)
        fields=[("Account",row["username"]),("Date",str(row["created"])),("Location",row["location_label"] or row["state"] or "Not recorded"),
                ("District",row["district"] or "Not available"),("State",row["state"] or "Not available"),("Soil input",row["soil"] or "Not recorded"),
                ("Water input",row["water"] or "Not recorded"),("Recommended crop",row["best"] or "Not available"),("Suitability score",str(row["score"] or "Not available"))]
        for k,v in fields:
            pdf.drawString(55,y,(k+": "+str(v))[:105]); y-=23
        try:
            details=json.loads(row["results_json"] or "{}")
            pdf.setFont("Helvetica-Bold",12); pdf.drawString(55,y,"Other ranked crop options"); y-=22
            pdf.setFont("Helvetica",10)
            for item in details.get("cards",[])[:8]:
                pdf.drawString(60,y,(str(item.get("crop"))+" — score "+str(item.get("score"))+"/100")[:100]); y-=17
                if y<130: pdf.showPage(); y=800; pdf.setFont("Helvetica",10)
        except Exception: pass
        pdf.setFont("Helvetica-Oblique",9); pdf.drawString(55,90,"Decision-support estimate. Verify soil, irrigation and local agronomic advice before planting.")
        pdf.save(); response=make_response(buf.getvalue()); response.headers["Content-Type"]="application/pdf"; response.headers["Content-Disposition"]=f"attachment; filename=crop-advisor-{record_id}.pdf"; return response
    except ImportError: return "PDF service is not installed", 503

YEARS = list(range(2011, 2024))   # year the crop season ends: 2023 means 2022-23

# ---- SAMPLE DATA (not real). Real version: load district-wise APY CSV with pandas ----
STATES = {  # fallback centres, used only if the place-name service is down
 "Punjab": (30.9, 75.8), "Uttar Pradesh": (26.8, 80.9), "Maharashtra": (19.7, 75.7), "Karnataka": (15.3, 75.7),
 "West Bengal": (23.0, 87.9), "Gujarat": (22.3, 71.8), "Tamil Nadu": (11.1, 78.7), "Rajasthan": (27.0, 74.2),
 "Andhra Pradesh": (15.9, 79.7), "Telangana": (17.9, 79.1), "Madhya Pradesh": (23.5, 78.0), "Bihar": (25.6, 85.6),
 "Odisha": (20.5, 84.4), "Haryana": (29.1, 76.1), "Kerala": (10.4, 76.5), "Assam": (26.4, 92.9),
 "Chhattisgarh": (21.3, 82.0), "Jharkhand": (23.6, 85.6), "Uttarakhand": (30.1, 79.2), "Himachal Pradesh": (31.9, 77.2)}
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
# Expanded India-oriented catalogue. Crops without a matching DES yield series are
# scored using transparent agronomic heuristics and are NOT given fabricated yield forecasts.
CROP_EXTRA = {
 "Sorghum": ("Kharif", 1.2, "low", ["Black", "Loam"], (70, 25, 25), False),
 "Finger millet": ("Kharif", 1.5, "low", ["Red", "Loam", "Sandy"], (40, 20, 20), False),
 "Pigeon pea": ("Kharif", 0.9, "low", ["Black", "Loam", "Sandy"], (20, 20, 20), True),
 "Lentil": ("Rabi", 0.8, "low", ["Loam", "Clay"], (20, 20, 15), True),
 "Field pea": ("Rabi", 1.0, "low", ["Loam", "Clay"], (25, 20, 20), True),
 "Sunflower": ("Kharif", 1.0, "medium", ["Black", "Loam"], (60, 30, 30), False),
 "Sesame": ("Kharif", 0.5, "low", ["Sandy", "Loam"], (35, 20, 20), False),
 "Safflower": ("Rabi", 0.8, "low", ["Black", "Loam"], (40, 20, 20), False),
 "Jute": ("Kharif", 2.0, "high", ["Loam", "Clay"], (60, 30, 30), False),
 "Sugarcane": ("Annual", 70.0, "high", ["Loam", "Clay"], (150, 60, 60), False),
 "Potato": ("Rabi", 20.0, "medium", ["Loam", "Sandy"], (120, 60, 100), False),
 "Onion": ("Rabi", 15.0, "medium", ["Loam", "Sandy"], (100, 50, 50), False),
 "Tomato": ("Rabi", 25.0, "medium", ["Loam", "Sandy"], (100, 50, 50), False),
 "Chilli": ("Kharif", 2.0, "medium", ["Loam", "Black"], (100, 50, 50), False),
 "Turmeric": ("Kharif", 5.0, "high", ["Loam", "Clay"], (100, 50, 100), False),
 "Ginger": ("Kharif", 4.0, "high", ["Loam", "Clay"], (100, 50, 50), False),
 "Banana": ("Annual", 35.0, "high", ["Loam", "Clay"], (200, 60, 300), False),
 "Mango": ("Perennial", 8.0, "medium", ["Loam", "Sandy"], (100, 50, 100), False),
 "Coconut": ("Perennial", 8.0, "high", ["Loam", "Sandy"], (500, 300, 1200), False),
 "Arecanut": ("Perennial", 3.0, "high", ["Loam", "Clay"], (100, 40, 140), False),
 "Coffee": ("Perennial", 1.0, "high", ["Loam", "Clay"], (100, 40, 100), False),
 "Tea": ("Perennial", 2.0, "high", ["Loam", "Clay"], (150, 40, 100), False),
}
CROPS.update(CROP_EXTRA)
INTER = {"Maize": ["Soybean", "Moong"], "Cotton": ["Moong", "Groundnut"], "Wheat": ["Mustard", "Chickpea"],
         "Rice": ["Moong"], "Soybean": ["Maize"], "Chickpea": ["Mustard", "Wheat"],
         "Mustard": ["Chickpea"], "Bajra": ["Moong"], "Groundnut": ["Bajra"], "Moong": ["Maize", "Bajra"]}

# ---------- real data: official DES district-wise yields (see prepare_data.py) ----------
import csv, difflib, gzip
DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "apy_compact.csv.gz")
DIST, STATE_AGG, DISTRICTS = {}, {}, {}
def load_data():
    with gzip.open(DATA_FILE, "rt") as f:
        for r in csv.DictReader(f):
            s_, d_, c_, y_ = r["state"], r["district"], r["crop"], int(r["year"]); a_, p_ = float(r["area"]), float(r["production"])
            DIST.setdefault((s_, d_, c_), {})[y_] = (a_, p_)
            e = STATE_AGG.setdefault((s_, c_), {}).setdefault(y_, [0.0, 0.0]); e[0] += a_; e[1] += p_
            DISTRICTS.setdefault(s_, set()).add(d_)
load_data()

def series(points):
    """{year: (area, production)} -> yield (t/ha) for every year in YEARS, or None if the data is too thin."""
    ys = {y: p / a for y, (a, p) in points.items() if a > 0 and y in YEARS}
    if len(ys) < 8 or not any(y >= 2021 for y in ys): return None
    known, out = sorted(ys), []
    for y in YEARS:
        if y in ys: out.append(ys[y]); continue
        lo, hi = [k for k in known if k < y], [k for k in known if k > y]
        if lo and hi: out.append(ys[lo[-1]] + (ys[hi[0]] - ys[lo[-1]]) * (y - lo[-1]) / (hi[0] - lo[-1]))
        else: out.append(ys[lo[-1]] if lo else ys[hi[0]])
    return [round(v, 3) for v in out]

def _fit(ys):
    n = len(ys); mx, my = (n - 1) / 2, sum(ys) / n
    b = sum((x - mx) * (y - my) for x, y in enumerate(ys)) / sum((x - mx) ** 2 for x in range(n))
    return my - b * mx, b

def forecast(ys, n=3):
    a, b = _fit(ys); my = sum(ys) / len(ys)
    sd = math.sqrt(sum((y - (a + b * x)) ** 2 for x, y in enumerate(ys)) / max(1, len(ys) - 2))
    out = [round(max(0, a + b * (len(ys) + i)), 2) for i in range(n)]
    if _avg_error(ys) < _trend_error(ys): out = [round(sum(ys[-3:]) / 3, 2)] * n   # recent average tested better
    return out, round(sd, 2), b / my

def _avg_error(ys):
    m, te = sum(ys[-6:-3]) / 3, ys[-3:]
    return round(100 * sum(abs(m - t) for t in te) / sum(te), 1)

def backtest(ys):
    return min(_trend_error(ys), _avg_error(ys))

def _trend_error(ys):
    """Train on all but the last 3 real years, predict them, return the error as % of the actual yield."""
    tr, te = ys[:-3], ys[-3:]; a, b = _fit(tr)
    return round(100 * sum(abs(a + b * (len(tr) + i) - t) for i, t in enumerate(te)) / sum(te), 1)

def _norm(t): return re.sub(r"[^a-z ]", "", (t or "").lower().replace("&", "and")).replace(" district", "").replace(" zila", "").strip()
def _best(name, options, cutoff):
    m = {_norm(o): o for o in options}; n = _norm(name)
    if n in m: return m[n]
    c = difflib.get_close_matches(n, list(m), 1, cutoff)
    return m[c[0]] if c else None

PLACE_CACHE = {}
def resolve(lat, lng):
    """Map click -> state and district of the official data (OpenStreetMap Nominatim, with a fallback)."""
    key = (round(lat, 2), round(lng, 2))
    if key in PLACE_CACHE and time.time() - PLACE_CACHE[key][0] < 3600: return PLACE_CACHE[key][1]
    res = dict(state=None, district=None, level=None, label="", approx=False)
    try:
        url = "https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=10&addressdetails=1&accept-language=en&lat=%s&lon=%s" % (lat, lng)
        req = urllib.request.Request(url, headers={"User-Agent": "CropAdvisor/1.0 (student project)"})
        with urllib.request.urlopen(req, timeout=8) as r: j = json.loads(r.read())
        ad = j.get("address", {})
        if ad.get("country_code", "in") != "in": res["label"] = "Outside India"
        else:
            res["label"] = ", ".join((j.get("display_name") or "").split(", ")[:4])
            st = _best(ad.get("state"), DISTRICTS, 0.8)
            if st:
                res["state"] = st
                dist = _best_multi([ad.get(k) for k in ("state_district", "county", "district", "city", "town") if ad.get(k)], DISTRICTS[st])
                res["district"], res["level"] = dist, ("district" if dist else "state")
    except Exception:
        near = min(STATES, key=lambda s_: (STATES[s_][0] - lat) ** 2 + (STATES[s_][1] - lng) ** 2)
        if near in DISTRICTS: res.update(state=near, level="state", approx=True, label=near)
    PLACE_CACHE[key] = (time.time(), res)
    return res

def _best_multi(cands, options):
    for cutoff in (1.0, 0.75):
        for c in cands:
            m = _best(c, options, cutoff)
            if m: return m
    return None

@app.route("/api/place")
@login_required
def place_api():
    try: lat, lng = float(request.args["lat"]), float(request.args["lng"])
    except Exception: return jsonify(error="bad location"), 400
    return jsonify(resolve(lat, lng))

@app.route("/")
@login_required
def home():
    return render_template("index.html", user=session["name"], is_admin=session.get("role")=="admin", is_demo=session.get("is_demo",False))

@app.route("/api/states")
@login_required
def states():
    return jsonify({s: {"lat": v[0], "lng": v[1], "crops": list(CROPS)} for s, v in STATES.items() if s in DISTRICTS})

@app.route("/api/recommend", methods=["POST"])
@login_required
def recommend():
    d = request.get_json(force=True)
    try: lat, lng = float(d["lat"]), float(d["lng"])
    except Exception: return jsonify(error="bad location"), 400
    if not (-90 <= lat <= 90 and -180 <= lng <= 180): return jsonify(error="Invalid coordinates"), 400
    if not (6.5 <= lat <= 37.8 and 68.0 <= lng <= 97.5): return jsonify(error="Choose a location within India."), 400
    place = resolve(lat, lng); state = place["state"]
    if not state: return jsonify(error="No crop data for this place. Pick a location inside India."), 404
    try: stop = land.land(lat, lng)["blocked"]
    except Exception: stop = None
    if stop: return jsonify(error=f"This spot is {stop}, not farmland."), 422
    soil, water, prev = d.get("soil", "Loam"), d.get("water", "medium"), d.get("previous", "")
    size = float(d.get("size") or 1)          # hectares
    npk = d.get("npk", {"N": "Medium", "P": "Medium", "K": "Medium"})
    cards = []
    for c, meta in CROPS.items():
        season, _, need, soils, rem, legume = meta
        ys, used = None, "district"
        if place["district"]: ys = series(DIST.get((state, place["district"], c), {}))
        if ys is None: ys, used = series(STATE_AGG.get((state, c), {})), "state"
        if ys is None:
            # New catalogue entries are ranked from stated crop/soil/water requirements only.
            # No synthetic yield history or forecast is created.
            score = 58 + (12 if soil in soils else (-2 if soil == "Unknown" else -8)) + (0 if water == "unknown" else ({"low":8,"medium":4,"high":0}[need] if water=="low" else (6 if need in ("medium","low") else -4)))
            if prev == c: score -= 15
            score=max(5,min(85,round(score)))
            cards.append(dict(crop=c,season=season,score=score,tag="Indicative fit",history=[],forecast=[],error=None,mae_pct=None,level="heuristic",expected=None,inter=INTER.get(c,[]),removal=rem,legume=legume, basis="Crop requirement heuristic; local yield series unavailable"))
            continue
        fc, sd, trend = forecast(ys, n=1); mae = backtest(ys)
        cv = min(sd / (sum(ys) / len(ys)), 0.6); trend = max(-0.06, min(0.06, trend))
        score = 50 + trend * 300 - cv * 120
        score += (18 if soil in soils else (-2 if soil == "Unknown" else -10))
        if water != "unknown": score += {0: 12, 1: 4, 2: -12}[abs(["low", "medium", "high"].index(need) - ["low", "medium", "high"].index(water))]
        if prev == c: score -= 15          # avoid repeating the same crop
        if prev and legume and prev not in INTER.get(c, []) and CROPS.get(prev, (0,)*6)[5] is False: score += 5
        score = max(5, min(98, round(score)))
        tag = "Highly suitable" if score >= 70 else "Moderate" if score >= 50 else "Risky"
        cards.append(dict(crop=c, season=season, score=score, tag=tag, history=ys, forecast=fc, error=sd, mae_pct=mae, level=used,
                          expected=round(fc[0] * size, 2), inter=INTER.get(c, []), removal=rem, legume=legume))
    if not cards: return jsonify(error="No crop data for this place."), 404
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
    # Farmer-facing soil-care advice. Avoid translating unknown soil-test values into false diagnoses.
    advice = [
        "Add well-decomposed farmyard manure or mature compost before planting; mix it into the topsoil.",
        "Keep healthy crop residues on the field as mulch where practical; avoid burning them.",
        "Consider a locally suitable green-manure crop between main crops and incorporate it before the next sowing.",
        "Use vermicompost or government-supported organic inputs only when available and labelled for agricultural use.",
        "Use wood ash only in small, locally advised amounts where soil is not already alkaline; do not apply fresh chopped wood as fertiliser."
    ]
    if best["legume"]:
        advice.insert(0, f"{best['crop']} is a legume: its root nodules can help add nitrogen to the farm system when properly nodulated.")
    advice.append("For exact nutrient doses, use a soil-test result or advice from your local Krishi Vigyan Kendra / agriculture officer.")
    db().execute("INSERT INTO history(user_id,state,soil,water,best,score,district,location_label,latitude,longitude,farm_size_ha,previous_crop,inputs_json,results_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (session["uid"], state, soil, water, best["crop"], best["score"], place.get("district"), place.get("label"), lat, lng, size, prev,
                  json.dumps({"water":water,"soil":soil,"npk":npk,"farm_size_ha":size,"previous_crop":prev}), json.dumps({"best":best["crop"],"score":best["score"],"cards":cards[:10]}))); db().commit()
    return jsonify(state=state, cards=cards, rotation=plan, advice=advice, years=YEARS, label=place["label"], district=place["district"], level=place["level"],
                   nutrient=dict(crop=best["crop"]))


# ---- User-chosen intercropping and rotation checks (rule-based, SAMPLE agronomy rules) ----
FAMILY = {"Rice": "cereal", "Wheat": "cereal", "Maize": "cereal", "Bajra": "cereal", "Sorghum": "cereal", "Finger millet": "cereal", "Soybean": "legume",
          "Chickpea": "legume", "Groundnut": "legume", "Moong": "legume", "Pigeon pea": "legume", "Lentil": "legume", "Field pea": "legume", "Mustard": "oilseed", "Sunflower": "oilseed", "Sesame": "oilseed", "Safflower": "oilseed", "Cotton": "fibre", "Jute": "fibre"}
for _crop in CROPS: FAMILY.setdefault(_crop, "horticulture" if CROPS[_crop][0] in ("Annual", "Perennial") or _crop in {"Potato","Onion","Tomato","Chilli","Turmeric","Ginger"} else "other")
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

@app.route("/api/weather")
@login_required
def weather_api():
    try:
        lat, lng = float(request.args["lat"]), float(request.args["lng"])
        url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&current=temperature_2m,relative_humidity_2m,wind_speed_10m"
               "&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max&timezone=auto&forecast_days=7") % (lat, lng)
        wk = (round(lat, 1), round(lng, 1)); hit = WX_CACHE.get(wk)
        if hit and time.time() - hit[0] < 600: return jsonify(hit[1])
        req = urllib.request.Request(url, headers={"User-Agent": "CropAdvisor/1.0 (student project)"})
        with urllib.request.urlopen(req, timeout=10) as r:
            w = json.loads(r.read())
        rain = round(sum(x or 0 for x in w["daily"]["precipitation_sum"]), 1)
        tip = ("Good rain expected this week: delay irrigation and watch for waterlogging." if rain > 30 else
               "Dry week ahead: plan irrigation before sowing." if rain < 5 else
               "Light rain expected: keep irrigation moderate.")
        out = dict(current=w["current"], daily=w["daily"], rain_total=rain, tip=tip)
        WX_CACHE[wk] = (time.time(), out)
        return jsonify(out)
    except Exception as e:
        return jsonify(error="weather unavailable", detail=type(e).__name__ + " " + str(getattr(e, "code", ""))), 502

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

import land
land.register(app, login_required, CROPS, pair_rule, resolve)

if __name__ == "__main__":
    app.run(debug=False)
