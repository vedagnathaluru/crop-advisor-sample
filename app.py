"""Crop Decision Advisor - India-focused Flask app.

Run: python app.py   (SQLite locally; Postgres when DATABASE_URL is set)
Deploy: see README.txt
"""
import csv, difflib, gzip, hmac, io, json, math, os, re, secrets, sqlite3, time, urllib.request
from functools import wraps
from flask import Flask, g, jsonify, redirect, render_template, request, session, url_for, make_response
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
from msgs import m

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)          # correct client IP / https behind Render
ON_RENDER = bool(os.environ.get("RENDER"))
_key = os.environ.get("SECRET_KEY")
if ON_RENDER and not _key:
    raise RuntimeError("SECRET_KEY is required on Render. Add a stable SECRET_KEY in the service Environment settings.")
if not _key:
    _key = "local-development-only-change-this-key"     # local development only
app.secret_key = _key
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=ON_RENDER,
                  PERMANENT_SESSION_LIFETIME=7 * 24 * 3600, MAX_CONTENT_LENGTH=64 * 1024)

# ---------- database: Postgres if DATABASE_URL is set (permanent), else SQLite file (local use) ----------
DATABASE_URL = os.environ.get("DATABASE_URL")
DB = os.environ.get("DB_PATH", os.path.join(HERE, "users.db"))
if ON_RENDER and not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is required on Render. Connect a PostgreSQL database (for example Neon).")
if DATABASE_URL:
    import psycopg2, psycopg2.extras


class Conn:
    def __init__(self):
        self.pg = bool(DATABASE_URL)
        if self.pg:
            self.c = psycopg2.connect(DATABASE_URL)
        else:
            self.c = sqlite3.connect(DB)
            self.c.row_factory = sqlite3.Row

    def execute(self, sql, params=()):
        if self.pg:
            cur = self.c.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute(sql.replace("?", "%s"), params)
            return cur
        return self.c.execute(sql, params)

    def commit(self):
        self.c.commit()

    def close(self):
        self.c.close()


def init_db():
    """Several gunicorn workers boot at once; make startup idempotent and retry, never fatal."""
    for attempt in range(4):
        try:
            _init_db_once()
            return
        except Exception as e:
            print(f"[crop-advisor] database init attempt {attempt + 1} failed: {type(e).__name__}: {e}", flush=True)
            time.sleep(0.7)
    print("[crop-advisor] database init kept failing; the app will start but the database may be incomplete.", flush=True)


def _init_db_once():
    c = Conn()
    pk = "SERIAL PRIMARY KEY" if c.pg else "INTEGER PRIMARY KEY"
    ts = "TIMESTAMP" if c.pg else "TEXT"
    c.execute(f"CREATE TABLE IF NOT EXISTS accounts(id {pk}, username TEXT UNIQUE NOT NULL, pw TEXT NOT NULL, created {ts} DEFAULT CURRENT_TIMESTAMP)")
    c.execute(f"CREATE TABLE IF NOT EXISTS history(id {pk}, user_id INTEGER, state TEXT, soil TEXT, water TEXT, best TEXT, score INTEGER, created {ts} DEFAULT CURRENT_TIMESTAMP)")
    c.execute(f"CREATE TABLE IF NOT EXISTS soil_tests(id {pk}, user_id INTEGER, N TEXT, P TEXT, K TEXT, ph TEXT, oc TEXT, "
              f"taken_on TEXT, source TEXT, created {ts} DEFAULT CURRENT_TIMESTAMP)")

    # Backward-compatible schema upgrades; existing accounts and recommendations are preserved.
    def add_column(table, name, definition):
        if c.pg:
            c.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {definition}")
        else:
            cols = [r["name"] for r in c.execute(f"PRAGMA table_info({table})").fetchall()]
            if name not in cols:
                try:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
                except Exception:
                    pass          # another worker added it first

    for name, definition in (("role", "TEXT DEFAULT 'user'"), ("is_demo", "INTEGER DEFAULT 0"),
                             ("blocked", "INTEGER DEFAULT 0"), ("last_seen", ts)):
        add_column("accounts", name, definition)
    for name, definition in (("district", "TEXT"), ("location_label", "TEXT"), ("latitude", "REAL"), ("longitude", "REAL"),
                             ("farm_size_ha", "REAL"), ("previous_crop", "TEXT"), ("inputs_json", "TEXT"), ("results_json", "TEXT")):
        add_column("history", name, definition)

    admin_user = os.environ.get("ADMIN_USER", "").strip().lower()
    admin_password = os.environ.get("ADMIN_PASSWORD", "")
    if admin_user and admin_password:
        existing = c.execute("SELECT id FROM accounts WHERE username=?", (admin_user,)).fetchone()
        if not existing:
            c.execute("INSERT INTO accounts(username,pw,role,is_demo) VALUES(?,?,?,0)" + (" ON CONFLICT (username) DO NOTHING" if c.pg else " ON CONFLICT(username) DO NOTHING"),
                      (admin_user, generate_password_hash(admin_password), "admin"))
        else:
            # Keep the configured Render password authoritative for the reserved admin account.
            c.execute("UPDATE accounts SET pw=?,role='admin',is_demo=0 WHERE username=?",
                      (generate_password_hash(admin_password), admin_user))
        c.execute("UPDATE accounts SET role='user' WHERE role='admin' AND username<>?", (admin_user,))

    # --- admin is exclusive to the account named by ADMIN_USER / ADMIN_PASSWORD ---
    # There is deliberately no sign-up, claim page, promotion button or first-user fallback that
    # can create an admin, and no request can set a role. With those variables unset this
    # deployment simply has no admin account and /admin stays closed to everyone.
    if not c.execute("SELECT id FROM accounts WHERE role='admin'").fetchone():
        print("[crop-advisor] ADMIN_USER / ADMIN_PASSWORD are not set, so this deployment has no admin "
              "account and /admin stays closed to everyone.", flush=True)

    demo_user = os.environ.get("DEMO_USERNAME", "").strip().lower()
    demo_password = os.environ.get("DEMO_PASSWORD", "")
    if demo_user and demo_password and demo_user != admin_user:
        demo = c.execute("SELECT id FROM accounts WHERE username=?", (demo_user,)).fetchone()
        if not demo:
            q = "INSERT INTO accounts(username,pw,role,is_demo) VALUES(?,?,?,1) ON CONFLICT(username) DO NOTHING"
            c.execute(q, (demo_user, generate_password_hash(demo_password), "user"))
            row = c.execute("SELECT id FROM accounts WHERE username=?", (demo_user,)).fetchone()
            demo_id = row["id"] if row else None
            if demo_id is None:
                c.commit(); c.close(); return
            c.execute("INSERT INTO history(user_id,state,soil,water,best,score,district,location_label,latitude,longitude,farm_size_ha,previous_crop,inputs_json,results_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (demo_id, "Karnataka", "Loam", "medium", "Finger millet", 76, "Bengaluru Urban",
                       "Demo location - Bengaluru, Karnataka", 12.9716, 77.5946, 1.0, "Maize",
                       json.dumps({"demo": True}), json.dumps({"demo": True, "best": "Finger millet", "score": 76})))
        row = c.execute("SELECT id FROM accounts WHERE username=? AND is_demo=1", (demo_user,)).fetchone()
        if row and c.execute("SELECT COUNT(*) AS n FROM history WHERE user_id=?", (row["id"],)).fetchone()["n"] < 3:
            for st, soil, water, crop, score, dist, la, ln in (("Punjab", "Loam", "high", "Wheat", 82, "Ludhiana", 30.85, 75.80),
                                                              ("Rajasthan", "Sandy", "low", "Bajra", 74, "Jodhpur", 26.40, 73.05)):
                c.execute("INSERT INTO history(user_id,state,soil,water,best,score,district,location_label,latitude,longitude) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          (row["id"], st, soil, water, crop, score, dist, f"Sample record: {dist}, {st}", la, ln))
    c.commit()
    c.close()


init_db()


def db():
    if "db" not in g:
        g.db = Conn()
    return g.db


@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d:
        d.close()


# ---------- security helpers ----------
@app.after_request
def secure_headers(r):
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Permissions-Policy"] = "geolocation=(self)"
    r.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com; "
        "style-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com; img-src 'self' data: https://cdnjs.cloudflare.com "
        "https://server.arcgisonline.com https://*.tile.openstreetmap.org; connect-src 'self' https://api.open-meteo.com; "
        "frame-ancestors 'none'; form-action 'self'")
    if ON_RENDER:
        r.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.path.startswith("/api/") or request.path in ("/login", "/register", "/admin/login"):
        r.headers["Cache-Control"] = "no-store"
    return r


@app.before_request
def drop_blocked():
    if "uid" in session and request.endpoint != "static":
        row = db().execute("SELECT username,blocked,role FROM accounts WHERE id=?", (session["uid"],)).fetchone()
        if not row or row["blocked"] or row["username"] != session.get("name", row["username"]):
            session.clear()
            if request.path.startswith("/api/"):
                return jsonify(error="login required"), 401
            return redirect(url_for("login"))
        session["role"] = row["role"] or "user"
        now = time.time()
        if now - session.get("seen", 0) > 300:          # one light write per 5 minutes per session
            session["seen"] = now
            try:
                db().execute("UPDATE accounts SET last_seen=? WHERE id=?", (time.strftime("%Y-%m-%d %H:%M:%S"), session["uid"]))
                db().commit()
            except Exception:
                pass


@app.before_request
def json_only():
    if request.method == "POST" and request.path.startswith("/api/") and not request.is_json:
        return jsonify(error="JSON required"), 415


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


app.jinja_env.globals["csrf_token"] = csrf_token


def csrf_ok():
    sent, real = request.form.get("csrf", ""), session.get("csrf", "")
    return bool(real) and hmac.compare_digest(sent, real)


FAILS = {}   # (ip, key) -> (count, last_time); lock for 15 min after 5 wrong tries


def locked(key):
    n, t = FAILS.get(key, (0, 0))
    if time.time() - t > 900:
        FAILS.pop(key, None)
        return False
    return n >= 5


def note_fail(key):
    n, _ = FAILS.get(key, (0, 0))
    FAILS[key] = (n + 1, time.time())


DUMMY = generate_password_hash("not-a-real-password")
COMMON = {"password", "12345678", "123456789", "qwertyuiop", "password1", "iloveyou", "11111111",
          "abcd1234", "00000000", "qwerty123", "password123"}


def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if "uid" not in session:
            if request.path.startswith("/api/"):
                return jsonify(error="login required"), 401
            return redirect(url_for("login"))
        return f(*a, **k)
    return w


def admin_required(f):
    @wraps(f)
    def w(*a, **k):
        if "uid" not in session:
            return redirect("/admin/login")
        if session.get("role") != "admin":
            return "Forbidden", 403
        return f(*a, **k)
    return w


def admin_count():
    return db().execute("SELECT COUNT(*) AS n FROM accounts WHERE role='admin'").fetchone()["n"]


# ---------- accounts ----------
@app.route("/register", methods=["GET", "POST"])
def register():
    err = ""
    if request.method == "POST":
        u, p = request.form.get("username", "").strip().lower(), request.form.get("password", "")
        ip = request.remote_addr
        if not csrf_ok():
            err = "Session expired. Please try again."
        elif u and u == os.environ.get("ADMIN_USER", "").strip().lower():
            err = "This account ID is reserved."
        elif u and u == os.environ.get("DEMO_USERNAME", "").strip().lower():
            err = "This account ID is reserved."
        elif locked((ip, "register")):
            err = "Too many attempts. Try again in 15 minutes."
        elif not re.fullmatch(r"[a-z0-9_.]{3,30}", u):
            err = "User ID must be 3 to 30 letters, numbers, dot or underscore."
        elif len(p) < 8 or len(p) > 128:
            err = "Password must be 8 to 128 characters."
        elif p.lower() in COMMON or p.lower() == u:
            err = "That password is too easy to guess. Choose another."
        elif db().execute("SELECT 1 FROM accounts WHERE username=?", (u,)).fetchone():
            err = "This User ID is taken. Try another."
        else:
            note_fail((ip, "register"))     # counts creations too: max 5 accounts per IP per 15 min
            # Every account created here is a farmer account. Role is never taken from a request.
            q = "INSERT INTO accounts(username,pw,role) VALUES(?,?,?)" + (" RETURNING id" if db().pg else "")
            cur = db().execute(q, (u, generate_password_hash(p), "user"))
            uid = cur.fetchone()["id"] if db().pg else cur.lastrowid
            db().commit()
            session.clear()
            session.permanent = True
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
        if not csrf_ok():
            err = "Session expired. Please try again."
        elif locked(k):
            err = "Too many wrong attempts. Try again in 15 minutes."
        else:
            row = db().execute("SELECT id,username,pw,role,is_demo FROM accounts WHERE username=?", (u,)).fetchone()
            ok = check_password_hash(row["pw"] if row else DUMMY, p)
            if row and ok and (not admin_page or row["role"] == "admin"):
                FAILS.pop(k, None)
                session.clear()
                session.permanent = True
                session["uid"], session["name"], session["role"], session["is_demo"] = row["id"], row["username"], (row["role"] or "user"), bool(row["is_demo"])
                return redirect(url_for("admin_dashboard" if admin_page else "home"))
            note_fail(k)
            err = "User ID or password is incorrect."
    return render_template("auth.html", mode="login", admin_page=admin_page, err=err)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------- admin ----------
@app.route("/admin")
@admin_required
def admin_dashboard():
    c = db()
    q = (request.args.get("q") or "").strip().lower()
    users = c.execute("SELECT id,username,role,is_demo,created,blocked,last_seen FROM accounts ORDER BY id").fetchall()
    counts = {}
    for r in c.execute("SELECT user_id, COUNT(*) AS n, MAX(created) AS last FROM history GROUP BY user_id").fetchall():
        counts[r["user_id"]] = (r["n"], r["last"])
    rows = []
    for u in users:
        n, last = counts.get(u["id"], (0, None))
        if q and q not in (u["username"] or "").lower():
            continue
        rows.append(dict(id=u["id"], username=u["username"], role=u["role"] or "user", is_demo=bool(u["is_demo"]),
                         blocked=bool(u["blocked"]), created=u["created"], last_seen=u["last_seen"],
                         recs=n, last_rec=last))
    total_users = c.execute("SELECT COUNT(*) AS n FROM accounts WHERE COALESCE(is_demo,0)=0").fetchone()["n"]
    blocked_n = c.execute("SELECT COUNT(*) AS n FROM accounts WHERE COALESCE(blocked,0)=1 AND COALESCE(is_demo,0)=0").fetchone()["n"]
    demo_n = c.execute("SELECT COUNT(*) AS n FROM accounts WHERE COALESCE(is_demo,0)=1").fetchone()["n"]
    admins = c.execute("SELECT COUNT(*) AS n FROM accounts WHERE role='admin'").fetchone()["n"]
    real = "FROM history h JOIN accounts a ON a.id=h.user_id WHERE COALESCE(a.is_demo,0)=0"
    recs = c.execute(f"SELECT COUNT(*) AS n {real}").fetchone()["n"]
    week = c.execute(f"SELECT COUNT(*) AS n {real} AND h.created >= ?",
                     (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 7 * 86400)),)).fetchone()["n"]
    states = c.execute(f"SELECT COUNT(DISTINCT h.state) AS n {real}").fetchone()["n"]
    groups = []
    for title, col in (("Most recommended crops", "h.best"), ("Previous crops farmers reported", "h.previous_crop"),
                       ("Soil types", "h.soil"), ("Water availability", "h.water"),
                       ("Recommended crop by state", "h.state || ' : ' || h.best")):
        groups.append((title, c.execute(
            f"SELECT {col} AS item, COUNT(DISTINCT h.user_id) AS farmers, COUNT(*) AS n {real} AND COALESCE({col},'')<>'' "
            f"GROUP BY {col} ORDER BY farmers DESC, n DESC LIMIT 10").fetchall()))
    recent = c.execute(f"SELECT h.id, a.username, h.created, h.district, h.state, h.best, h.score {real} ORDER BY h.id DESC LIMIT 15").fetchall()
    coverage = land.MINE.coverage()
    return render_template("admin.html", rows=rows, q=q, groups=groups, recent=recent,
                           total_users=total_users, blocked_n=blocked_n, demo_n=demo_n, admins=admins,
                           total_recs=recs, week_recs=week, state_n=states,
                           land_rows=land.MINE.rows, land_error=land.MINE.error,
                           land_states=len(coverage), land_districts=sum(v["districts"] for v in coverage.values()))


@app.route("/admin/user/<int:uid>")
@admin_required
def admin_user(uid):
    c = db()
    u = c.execute("SELECT id,username,role,is_demo,created,blocked,last_seen FROM accounts WHERE id=?", (uid,)).fetchone()
    if not u:
        return "Not found", 404
    hist = c.execute("SELECT id,created,state,district,location_label,soil,water,best,score,farm_size_ha,previous_crop,inputs_json "
                     "FROM history WHERE user_id=? ORDER BY id DESC LIMIT 300", (uid,)).fetchall()
    tests = c.execute("SELECT id,created,N,P,K,ph,oc,taken_on,source FROM soil_tests WHERE user_id=? ORDER BY id DESC LIMIT 50",
                      (uid,)).fetchall()
    prev = {}
    for h in hist:
        if h["previous_crop"]:
            prev[h["previous_crop"]] = prev.get(h["previous_crop"], 0) + 1
    return render_template("admin_user.html", u=u, hist=hist, tests=tests, prev=sorted(prev.items(), key=lambda x: -x[1]),
                           is_self=(u["id"] == session.get("uid")))


@app.route("/admin/user/<int:uid>/<action>", methods=["POST"])
@admin_required
def admin_user_action(uid, action):
    if not csrf_ok():
        return "Forbidden", 403
    row = db().execute("SELECT role FROM accounts WHERE id=?", (uid,)).fetchone()
    if not row or action not in ("block", "activate", "delete"):
        return "Not allowed", 400
    if row["role"] == "admin":
        return "The admin account cannot be blocked or deleted from this panel.", 400
    c = db()
    if action == "delete":
        if not request.form.get("sure"):
            return "Tick the box to confirm deletion.", 400
        c.execute("DELETE FROM history WHERE user_id=?", (uid,))
        c.execute("DELETE FROM soil_tests WHERE user_id=?", (uid,))
        c.execute("DELETE FROM accounts WHERE id=?", (uid,))
    else:
        c.execute("UPDATE accounts SET blocked=? WHERE id=?", (1 if action == "block" else 0, uid))
        if action == "block" and uid == session.get("uid"):
            c.commit()
            session.clear()
            return redirect(url_for("login"))
    c.commit()
    back = request.form.get("back") or ""
    if not back.startswith("/admin"):
        back = url_for("admin_dashboard")
    return redirect(back)


def _csv(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    out = make_response(buf.getvalue())
    out.headers["Content-Type"] = "text/csv; charset=utf-8"
    out.headers["Content-Disposition"] = 'attachment; filename="' + header[0].replace(" ", "-") + '.csv"'
    return out


@app.route("/admin/export/users.csv")
@admin_required
def admin_export_users():
    c = db()
    rows = c.execute("SELECT a.id,a.username,a.role,COALESCE(a.is_demo,0),COALESCE(a.blocked,0),a.created,a.last_seen,"
                     "(SELECT COUNT(*) FROM history h WHERE h.user_id=a.id) AS recs,"
                     "(SELECT MAX(h.created) FROM history h WHERE h.user_id=a.id) AS last_rec "
                     "FROM accounts a ORDER BY a.id").fetchall()
    return _csv(["user_id", "username", "role", "demo", "blocked", "created", "last_seen", "recommendations", "last_recommendation"],
                [[r["id"], r["username"], r["role"], r[3], r[4], r["created"], r["last_seen"], r["recs"], r["last_rec"]] for r in rows])


@app.route("/admin/export/history.csv")
@admin_required
def admin_export_history():
    rows = db().execute("SELECT h.id,a.username,h.created,h.state,h.district,h.location_label,h.soil,h.water,h.best,h.score,"
                        "h.farm_size_ha,h.previous_crop FROM history h JOIN accounts a ON a.id=h.user_id ORDER BY h.id DESC").fetchall()
    return _csv(["record", "username", "created", "state", "district", "location", "soil", "water", "best_crop", "score",
                 "farm_ha", "previous_crop"],
                [[r["id"], r["username"], r["created"], r["state"], r["district"], r["location_label"], r["soil"],
                  r["water"], r["best"], r["score"], r["farm_size_ha"], r["previous_crop"]] for r in rows])


@app.route("/api/land-data.csv")
@login_required
def land_data_csv():
    """Download the district reference file currently loaded (or its template)."""
    try:
        with open(land.LAND_FILE, "rb") as f:
            body = f.read()
    except OSError:
        body = b"state,district,soil,water,N,P,K,source,notes\n"
    out = make_response(body)
    out.headers["Content-Type"] = "text/csv; charset=utf-8"
    out.headers["Content-Disposition"] = 'attachment; filename="land_data.csv"'
    return out


# ---------- crop catalogue: read from data/crops.csv, never a fixed list in code ----------
CROP_FILE = os.path.join(HERE, "data", "crops.csv")
CROPS, ALIAS = {}, {}
SEASONS = ("Kharif", "Rabi", "Zaid")
FALLBACK_CROPS = {   # only used if data/crops.csv is missing, so the app still starts
    "Rice": ("cereal", "Kharif", "high", ["Clay", "Loam"], (80, 30, 40), False),
    "Wheat": ("cereal", "Rabi", "medium", ["Loam", "Clay"], (90, 40, 40), False),
    "Maize": ("cereal", "Kharif", "medium", ["Loam", "Sandy"], (100, 40, 50), False),
    "Cotton": ("fibre", "Kharif", "medium", ["Black", "Loam"], (90, 30, 50), False),
    "Soybean": ("oilseed", "Kharif", "medium", ["Black", "Loam"], (30, 25, 30), True),
    "Chickpea": ("pulse", "Rabi", "low", ["Sandy", "Loam", "Black"], (20, 20, 20), True),
    "Mustard": ("oilseed", "Rabi", "low", ["Sandy", "Loam"], (60, 25, 30), False),
    "Bajra": ("cereal", "Kharif", "low", ["Sandy", "Red"], (50, 20, 25), False),
    "Groundnut": ("oilseed", "Kharif", "low", ["Sandy", "Loam"], (25, 20, 35), True),
    "Moong": ("pulse", "Zaid", "low", ["Sandy", "Loam"], (20, 20, 20), True),
}


def _num(v, default=0):
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return default


def add_crop(name, family, season, water, soils, removal, legume, aliases=(), names=None, source="catalogue"):
    name = " ".join(str(name).split())
    if not name:
        return None
    CROPS[name] = dict(crop=name, family=(family or "other").strip().lower(),
                       season=(season or "Any").strip(), water=(water or "unknown").strip().lower(),
                       soils=list(soils), removal=tuple(removal), legume=bool(legume),
                       aliases=list(aliases), names=dict(names or {}), source=source, known=True)
    ALIAS.setdefault(name.lower(), name)
    for a in aliases:
        ALIAS.setdefault(" ".join(str(a).split()).lower(), name)
    for v in (names or {}).values():
        if v:
            ALIAS.setdefault(str(v).strip().lower(), name)
    return CROPS[name]


def load_crops():
    CROPS.clear()
    ALIAS.clear()
    try:
        with open(CROP_FILE, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                add_crop(r.get("crop"), r.get("family"), r.get("season"), r.get("water"),
                         [s.strip() for s in (r.get("soils") or "").split(";") if s.strip()],
                         (_num(r.get("n")), _num(r.get("p")), _num(r.get("k"))),
                         (r.get("legume") or "").strip().lower() in ("yes", "true", "1", "y"),
                         [a.strip() for a in (r.get("aliases") or "").split(";") if a.strip()],
                         {k: (r.get(k) or "").strip() for k in ("hi", "kn", "ta", "te")})
        if not CROPS:
            raise ValueError("empty catalogue")
    except Exception as e:
        print(f"[crop-advisor] data/crops.csv could not be read ({e}); using the built-in fallback list.", flush=True)
        CROPS.clear()
        ALIAS.clear()
        for n, v in FALLBACK_CROPS.items():
            add_crop(n, v[0], v[1], v[2], v[3], v[4], v[5])


load_crops()


def resolve_crop(text):
    """Any crop name a farmer types -> (catalogue name or the typed text, is_known)."""
    raw = " ".join(str(text or "").split())
    if not raw:
        return None, False
    low = raw.lower()
    if low in ALIAS:
        return ALIAS[low], True
    for suffix in (" crop", " seeds", " grain"):
        if low.endswith(suffix) and low[: -len(suffix)] in ALIAS:
            return ALIAS[low[: -len(suffix)]], True
    hit = difflib.get_close_matches(low, list(ALIAS), 1, 0.84)
    if hit:
        return ALIAS[hit[0]], True
    return raw[:60], False


def crop_obj(text):
    """Catalogue entry, or an honest placeholder for a crop nobody has recorded."""
    name, known = resolve_crop(text)
    if not name:
        return None
    if known:
        return CROPS[name]
    return dict(crop=name, family="unknown", season="Any", water="unknown", soils=[], removal=(0, 0, 0),
                legume=False, aliases=[], names={}, source="typed", known=False)


# ---------- real data: official DES district-wise yields (see prepare_data.py) ----------
DATA_FILE = os.path.join(HERE, "data", "apy_compact.csv.gz")
YEARS = list(range(2011, 2024))   # year the crop season ends: 2023 means 2022-23
DIST, STATE_AGG, DISTRICTS, DATA_CROPS = {}, {}, {}, set()


def load_data():
    with gzip.open(DATA_FILE, "rt") as f:
        for r in csv.DictReader(f):
            s_, d_, c_, y_ = r["state"], r["district"], r["crop"], int(r["year"])
            a_, p_ = float(r["area"]), float(r["production"])
            DIST.setdefault((s_, d_, c_), {})[y_] = (a_, p_)
            e = STATE_AGG.setdefault((s_, c_), {}).setdefault(y_, [0.0, 0.0])
            e[0] += a_
            e[1] += p_
            DISTRICTS.setdefault(s_, set()).add(d_)
            DATA_CROPS.add(c_)


load_data()

# Every crop that appears in the yield file must be selectable, even if the
# catalogue has not been updated yet. Such a crop gets no invented agronomy.
for _c in sorted(DATA_CROPS):
    if _c not in CROPS:
        add_crop(_c, "other", "Any", "unknown", [], (0, 0, 0), False, source="yield data file")
        print(f"[crop-advisor] Crop '{_c}' is in the yield file but not in data/crops.csv; added without agronomy data.", flush=True)

import land   # noqa: E402  (needs HERE, msgs)
land.register  # keep linters quiet about the late import

STATES = {  # fallback centres, used only if the place-name service is down
    "Punjab": (30.9, 75.8), "Uttar Pradesh": (26.8, 80.9), "Maharashtra": (19.7, 75.7), "Karnataka": (15.3, 75.7),
    "West Bengal": (23.0, 87.9), "Gujarat": (22.3, 71.8), "Tamil Nadu": (11.1, 78.7), "Rajasthan": (27.0, 74.2),
    "Andhra Pradesh": (15.9, 79.7), "Telangana": (17.9, 79.1), "Madhya Pradesh": (23.5, 78.0), "Bihar": (25.6, 85.6),
    "Odisha": (20.5, 84.4), "Haryana": (29.1, 76.1), "Kerala": (10.4, 76.5), "Assam": (26.4, 92.9),
    "Chhattisgarh": (21.3, 82.0), "Jharkhand": (23.6, 85.6), "Uttarakhand": (30.1, 79.2), "Himachal Pradesh": (31.9, 77.2)}

# Intercropping pairs that are widely recommended; everything else is judged by family and nutrient rules.
INTER = {"Maize": ["Soybean", "Moong", "Cowpea", "Urad"], "Cotton": ["Moong", "Groundnut", "Cowpea", "Urad"],
         "Wheat": ["Mustard", "Chickpea", "Lentil"], "Rice": ["Moong", "Urad", "Sesame"],
         "Soybean": ["Maize", "Sorghum"], "Chickpea": ["Mustard", "Wheat", "Safflower"],
         "Mustard": ["Chickpea", "Lentil"], "Bajra": ["Moong", "Cowpea", "Cluster bean"],
         "Groundnut": ["Bajra", "Sorghum", "Castor"], "Moong": ["Maize", "Bajra", "Cotton"],
         "Sugarcane": ["Moong", "Urad", "Cowpea"], "Turmeric": ["Moong", "Cowpea"],
         "Banana": ["Cowpea", "Moong"], "Coconut": ["Cowpea", "Banana"],
         "Sorghum": ["Pigeon pea", "Cowpea", "Groundnut"], "Pigeon pea": ["Sorghum", "Groundnut", "Sesame"],
         "Chilli": ["Moong", "Cowpea"], "Onion": ["Groundnut"], "Finger millet": ["Pigeon pea", "Cowpea"],
         "Gongura": ["Maize", "Pigeon pea"], "Castor": ["Groundnut", "Moong"]}
N_FIXED = 40   # kg N/ha a legume adds to the soil (sample value)
FAMILY_EN = {k: k for k in ("cereal", "pulse", "oilseed", "fibre", "sugar", "tuber", "vegetable", "fruit",
                            "spice", "plantation", "fodder", "flower", "other", "unknown")}


def fam_msg(family):
    key = "fam_" + (family if family in FAMILY_EN else "unknown")
    return {"key": key, "params": {}, "text": family if family in FAMILY_EN else "unrecorded"}


def pair_rule(A, B):
    """(rating, message) for growing two crops together."""
    a, b = A["crop"], B["crop"]
    if a == b:
        return "Poor", m("pr_same")
    if b in INTER.get(a, []) or a in INTER.get(b, []):
        return "Good", m("pr_proven")
    if not A.get("known", True) or not B.get("known", True):
        return "Fair", m("pr_custom", crop=a if not A.get("known", True) else b)
    fa, fb = A["family"], B["family"]
    if A["legume"] and not B["legume"]:
        return "Good", m("pr_legume_a", a=a, b=b)
    if B["legume"] and not A["legume"]:
        return "Good", m("pr_legume_b", a=a, b=b)
    if fa == fb:
        return "Poor", m("pr_family", family=fa, family_key="fam_" + (fa if fa in FAMILY_EN else "unknown"))
    if A["removal"][0] >= 80 and B["removal"][0] >= 80:
        return "Poor", m("pr_nitrogen")
    if A["water"] != B["water"]:
        return "Fair", m("pr_water")
    return "Fair", m("pr_neutral")


def series(points):
    """{year: (area, production)} -> yield (t/ha) for every year in YEARS, or None if the data is too thin."""
    ys = {y: p / a for y, (a, p) in points.items() if a > 0 and y in YEARS}
    if len(ys) < 8 or not any(y >= 2021 for y in ys):
        return None
    known, out = sorted(ys), []
    for y in YEARS:
        if y in ys:
            out.append(ys[y])
            continue
        lo, hi = [k for k in known if k < y], [k for k in known if k > y]
        if lo and hi:
            out.append(ys[lo[-1]] + (ys[hi[0]] - ys[lo[-1]]) * (y - lo[-1]) / (hi[0] - lo[-1]))
        else:
            out.append(ys[lo[-1]] if lo else ys[hi[0]])
    return [round(v, 3) for v in out]


def _fit(ys):
    n = len(ys)
    mx, my = (n - 1) / 2, sum(ys) / n
    b = sum((x - mx) * (y - my) for x, y in enumerate(ys)) / sum((x - mx) ** 2 for x in range(n))
    return my - b * mx, b


def forecast(ys, n=3):
    a, b = _fit(ys)
    my = sum(ys) / len(ys)
    sd = math.sqrt(sum((y - (a + b * x)) ** 2 for x, y in enumerate(ys)) / max(1, len(ys) - 2))
    out = [round(max(0, a + b * (len(ys) + i)), 2) for i in range(n)]
    if _avg_error(ys) < _trend_error(ys):
        out = [round(sum(ys[-3:]) / 3, 2)] * n   # recent average tested better
    return out, round(sd, 2), b / my


def _avg_error(ys):
    m_, te = sum(ys[-6:-3]) / 3, ys[-3:]
    return round(100 * sum(abs(m_ - t) for t in te) / sum(te), 1)


def _trend_error(ys):
    tr, te = ys[:-3], ys[-3:]
    a, b = _fit(tr)
    return round(100 * sum(abs(a + b * (len(tr) + i) - t) for i, t in enumerate(te)) / sum(te), 1)


def backtest(ys):
    return min(_trend_error(ys), _avg_error(ys))


def _normname(t):
    return re.sub(r"[^a-z ]", "", (t or "").lower().replace("&", "and")).replace(" district", "").replace(" zila", "").strip()


def _best(name, options, cutoff):
    m_ = {_normname(o): o for o in options}
    n = _normname(name)
    if n in m_:
        return m_[n]
    c = difflib.get_close_matches(n, list(m_), 1, cutoff)
    return m_[c[0]] if c else None


PLACE_CACHE = {}


def resolve(lat, lng):
    """Map click -> state and district of the official data (OpenStreetMap Nominatim, with a fallback)."""
    key = (round(lat, 2), round(lng, 2))
    if key in PLACE_CACHE and time.time() - PLACE_CACHE[key][0] < 3600:
        return PLACE_CACHE[key][1]
    res = dict(state=None, district=None, level=None, label="", approx=False)
    try:
        # Two tries: the place-name service is rate limited, and one timeout would silently
        # drop the farmer to state-level data instead of their own district.
        j = None
        url = ("https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=10&addressdetails=1"
               "&accept-language=en&lat=%s&lon=%s") % (lat, lng)
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "CropAdvisor/1.0 (student project)"})
                with urllib.request.urlopen(req, timeout=12) as r:
                    j = json.loads(r.read())
                break
            except Exception:
                if attempt:
                    raise
                time.sleep(0.6)
        ad = j.get("address", {})
        if ad.get("country_code", "in") != "in":
            res["label"] = "Outside India"
        else:
            res["label"] = ", ".join((j.get("display_name") or "").split(", ")[:4])
            st = _best(ad.get("state"), DISTRICTS, 0.8)
            if st:
                res["state"] = st
                dist = _best_multi([ad.get(k) for k in ("state_district", "county", "district", "city", "town") if ad.get(k)],
                                   DISTRICTS[st])
                res["district"], res["level"] = dist, ("district" if dist else "state")
    except Exception:
        near = min(STATES, key=lambda s_: (STATES[s_][0] - lat) ** 2 + (STATES[s_][1] - lng) ** 2)
        if near in DISTRICTS:
            res.update(state=near, level="state", approx=True, label=near)
    PLACE_CACHE[key] = (time.time(), res)
    return res


def _best_multi(cands, options):
    for cutoff in (1.0, 0.75):
        for c in cands:
            hit = _best(c, options, cutoff)
            if hit:
                return hit
    return None


@app.route("/")
@login_required
def home():
    return render_template("index.html", user=session["name"], is_admin=session.get("role") == "admin",
                           is_demo=session.get("is_demo", False), crop_count=len(CROPS),
                           land_rows=land.MINE.rows)


@app.route("/api/states")
@login_required
def states():
    return jsonify({s: {"lat": v[0], "lng": v[1]} for s, v in STATES.items() if s in DISTRICTS})


@app.route("/api/crops")
@login_required
def crops_api():
    """The whole catalogue, so the browser never keeps its own copy of the crop list."""
    out = {}
    for c, v in CROPS.items():
        out[c] = dict(season=v["season"], family=v["family"], water=v["water"], soils=v["soils"],
                      legume=v["legume"], aliases=v["aliases"], names=v["names"], known=v["known"],
                      source=v["source"])
    return jsonify(out)


@app.route("/api/place")
@login_required
def place_api():
    try:
        lat, lng = float(request.args["lat"]), float(request.args["lng"])
    except Exception:
        return jsonify(error="bad location"), 400
    return jsonify(resolve(lat, lng))


@app.route("/api/recommend", methods=["POST"])
@login_required
def recommend():
    d = request.get_json(force=True)
    try:
        lat, lng = float(d["lat"]), float(d["lng"])
    except Exception:
        return jsonify(error="bad location"), 400
    if not (6.5 <= lat <= 37.8 and 68.0 <= lng <= 97.5):
        return jsonify(error="Choose a location within India."), 400
    place = resolve(lat, lng)
    state = place["state"]
    if not state:
        return jsonify(error="No crop data for this place. Pick a location inside India."), 404
    try:
        stop = land.land(lat, lng)["blocked"]
    except Exception:
        stop = None
    if stop:
        return jsonify(error=f"This spot is {stop}, not farmland."), 422
    soil, water, prev = d.get("soil", "Loam"), d.get("water", "medium"), d.get("previous", "")
    try:
        size = max(0.001, min(10000.0, float(d.get("size") or 1)))
    except (TypeError, ValueError):
        size = 1.0
    npk = d.get("npk", {"N": "Medium", "P": "Medium", "K": "Medium"})
    prev_obj = crop_obj(prev) if prev else None
    cards = []
    for c, meta in CROPS.items():
        season, need, soils, rem, legume = meta["season"], meta["water"], meta["soils"], meta["removal"], meta["legume"]
        ys, used = None, "district"
        if place["district"]:
            ys = series(DIST.get((state, place["district"], c), {}))
        if ys is None:
            ys, used = series(STATE_AGG.get((state, c), {})), "state"
        if ys is None:
            # Catalogue crops without a usable local yield series are ranked from stated
            # crop requirements only. No synthetic yield history or forecast is created.
            score = 58
            if soil != "Unknown" and soils:
                score += 12 if soil in soils else -8
            if water != "unknown" and need in ("low", "medium", "high"):
                score += {"low": 8, "medium": 4, "high": 0}[need] if water == "low" else (6 if need in ("medium", "low") else -4)
            if prev_obj and prev_obj["crop"] == c:
                score -= 15
            score = max(5, min(85, round(score)))
            cards.append(dict(crop=c, season=season, score=score, tag="t_high" if score >= 70 else "t_mod" if score >= 50 else "t_risky",
                              history=[], forecast=[], error=None, mae_pct=None, level="heuristic", expected=None,
                              inter=INTER.get(c, []), removal=rem, legume=legume, soils=soils,
                              basis=m("lv_heur")))
            continue
        fc, sd, trend = forecast(ys, n=1)
        cv = min(sd / (sum(ys) / len(ys)), 0.6)
        trend = max(-0.06, min(0.06, trend))
        score = 50 + trend * 300 - cv * 120
        if soil != "Unknown" and soils:
            score += 18 if soil in soils else -10
        if water != "unknown" and need in ("low", "medium", "high"):
            score += {0: 12, 1: 4, 2: -12}[abs(["low", "medium", "high"].index(need) - ["low", "medium", "high"].index(water))]
        if prev_obj and prev_obj["crop"] == c:
            score -= 15          # avoid repeating the same crop
        if prev_obj and legume and not prev_obj["legume"]:
            score += 5
        score = max(5, min(98, round(score)))
        cards.append(dict(crop=c, season=season, score=score, tag="t_high" if score >= 70 else "t_mod" if score >= 50 else "t_risky",
                          history=ys, forecast=fc, error=sd, mae_pct=backtest(ys), level=used,
                          expected=round(fc[0] * size, 2), inter=INTER.get(c, []), removal=rem, legume=legume,
                          soils=soils, basis=None))
    if not cards:
        return jsonify(error="No crop data for this place."), 404
    # A crop with no local yield series must never be shown as the best choice over one
    # that has real local data: ranking is a claim, so evidence wins over a bare fit score.
    backed = [c["score"] for c in cards if c["history"]]
    if backed:
        cap = max(5, min(backed) - 1)
        for c in cards:
            if not c["history"]:
                c["score"] = min(c["score"], cap)
                # the label must follow the number it is shown with
                c["tag"] = "t_high" if c["score"] >= 70 else "t_mod" if c["score"] >= 50 else "t_risky"
    cards.sort(key=lambda x: -x["score"])
    best = cards[0]
    plan = []
    for season in SEASONS:
        pool = [c for c in cards if c["season"] == season]
        if pool:
            plan.append(dict(season=season, crop=pool[0]["crop"]))
    legs = [c["crop"] for c in cards if c["legume"]]
    if prev_obj and legs and not prev_obj["legume"]:
        plan.append(dict(season="Break", crop=legs[0], restores=True))
    advice = []
    if best["legume"]:
        advice.append(m("adv_legume_crop", crop=best["crop"]))
    advice += [m("adv_general_1"), m("adv_general_2"), m("adv_general_3"), m("adv_general_4"), m("adv_general_5"), m("adv_soiltest")]
    db().execute("INSERT INTO history(user_id,state,soil,water,best,score,district,location_label,latitude,longitude,farm_size_ha,previous_crop,inputs_json,results_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (session["uid"], state, soil, water, best["crop"], best["score"], place.get("district"), place.get("label"),
                  lat, lng, size, prev,
                  json.dumps({"water": water, "soil": soil, "npk": npk, "farm_size_ha": size, "previous_crop": prev}),
                  json.dumps({"best": best["crop"], "score": best["score"], "cards": cards[:10]})))
    db().commit()
    return jsonify(state=state, cards=cards, rotation=plan, advice=advice, years=YEARS, label=place["label"],
                   district=place.get("district"), level=place.get("level"), nutrient=dict(crop=best["crop"]),
                   crop_count=len(CROPS), soil_unknown=(soil == "Unknown"))


@app.route("/api/check-intercrop", methods=["POST"])
@login_required
def check_intercrop():
    raw = request.get_json(force=True).get("crops") or []
    chosen, seen = [], set()
    for item in raw:
        obj = crop_obj(item)
        if obj and obj["crop"] not in seen:
            seen.add(obj["crop"])
            chosen.append(obj)
    chosen = chosen[:4]
    if len(chosen) < 2:
        return jsonify(error="Pick at least 2 crops"), 400
    pairs, pts = [], {"Good": 2, "Fair": 1, "Poor": 0}
    for i in range(len(chosen)):
        for j in range(i + 1, len(chosen)):
            rating, why = pair_rule(chosen[i], chosen[j])
            pairs.append(dict(a=chosen[i]["crop"], b=chosen[j]["crop"], rating=rating, reason=why))
    pct = round(100 * sum(pts[x["rating"]] for x in pairs) / (2 * len(pairs)))
    verdict = "v_works" if pct >= 70 else "v_workable" if pct >= 40 else "v_notrec"
    seasons = {c["season"] for c in chosen if c["season"] in SEASONS}
    note = "" if len(seasons) <= 1 else m("inter_seasons")
    return jsonify(pairs=pairs, score=pct, verdict=verdict, note=note,
                   tip=m("tip_inter_legume") if not any(c["legume"] for c in chosen) else "",
                   custom=[c["crop"] for c in chosen if not c.get("known", True)])


@app.route("/api/check-rotation", methods=["POST"])
@login_required
def check_rotation():
    d = request.get_json(force=True)
    order = []
    prev = crop_obj(d.get("previous")) if d.get("previous") else None
    if prev:
        order.append(("Before", prev))
    for slot in SEASONS:
        obj = crop_obj(d.get(slot.lower()))
        if obj:
            order.append((slot, obj))
    if not any(s != "Before" for s, _ in order):
        return jsonify(error="Type or pick at least one crop"), 400
    steps, score, removed, custom = [], 70, 0, []
    for k, (slot, c) in enumerate(order):
        notes = []
        if not c.get("known", True):
            custom.append(c["crop"])
            notes.append(m("rn_custom", crop=c["crop"]))
            notes.append(m("rn_unknown_family", crop=c["crop"]))
        else:
            if slot != "Before" and c["season"] in SEASONS and c["season"] != slot:
                notes.append(m("rn_season", crop=c["crop"], season=c["season"], slot=slot))
                score -= 10
            if slot != "Before" and c["season"] in ("Annual", "Perennial"):
                notes.append(m("rn_perennial", crop=c["crop"]))
            if c["family"] == "other":
                notes.append(m("rn_unknown_family", crop=c["crop"]))
            if k:
                before = order[k - 1][1]
                if before["family"] == c["family"] and not c["legume"] and c["family"] not in ("other", "unknown"):
                    notes.append(m("rn_family", family=c["family"], family_key="fam_" + c["family"]))
                    score -= 15
                if before["crop"] == c["crop"]:
                    notes.append(m("rn_same"))
                    score -= 10
            if c["legume"]:
                notes.append(m("rn_legume", n=N_FIXED))
                score += 8
        if slot != "Before" and c.get("known", True):
            removed += c["removal"][0]
        steps.append(dict(slot=slot, crop=c["crop"], family=c["family"], legume=c["legume"],
                          known=c.get("known", True), notes=notes or [m("rn_fits")]))
    score = max(5, min(98, score))
    verdict = "v_healthy" if score >= 70 else "v_acceptable" if score >= 50 else "v_weak"
    net = sum(c["removal"][0] - (N_FIXED if c["legume"] else 0) for s, c in order if s != "Before" and c.get("known", True))
    tips = []
    if not any(c["legume"] for s, c in order if s != "Before"):
        tips.append(m("tip_add_legume"))
    if net > 120:
        tips.append(m("tip_n_fall"))
    if custom:
        tips.append(m("tip_custom_unknown"))
    return jsonify(steps=steps, score=score, verdict=verdict, tips=tips,
                   nitrogen=dict(removed=removed, net=net, partial=bool(custom)))


# ---------- farmer's own saved facts ----------
@app.route("/api/farm-defaults")
@login_required
def farm_defaults():
    """Reuse the farmer's own last-confirmed farm profile; never borrow another account's data."""
    row = db().execute("SELECT soil,water,farm_size_ha,previous_crop,inputs_json FROM history WHERE user_id=? ORDER BY id DESC LIMIT 1",
                       (session["uid"],)).fetchone()
    test = db().execute("SELECT N,P,K,ph,oc,taken_on,created FROM soil_tests WHERE user_id=? ORDER BY id DESC LIMIT 1",
                        (session["uid"],)).fetchone()
    prev = []
    for r in db().execute("SELECT previous_crop, COUNT(*) AS n, MAX(id) AS last FROM history WHERE user_id=? AND COALESCE(previous_crop,'')<>'' "
                          "GROUP BY previous_crop ORDER BY last DESC LIMIT 8", (session["uid"],)).fetchall():
        prev.append(dict(crop=r["previous_crop"], n=r["n"]))
    if not row:
        return jsonify(found=False, prev_crops=prev, soil_test=dict(test) if test else None)
    try:
        inputs = json.loads(row["inputs_json"] or "{}")
    except Exception:
        inputs = {}
    npk = {"N": "Unknown", "P": "Unknown", "K": "Unknown"}
    if test:
        npk = {k: (test[k] or "Unknown") for k in ("N", "P", "K")}
    else:
        npk.update(inputs.get("npk", {}) or {})
    return jsonify(found=True, soil=row["soil"] or "Unknown", water=row["water"] or "unknown",
                   farm_size_ha=row["farm_size_ha"], previous_crop=row["previous_crop"] or "",
                   npk=npk, prev_crops=prev, soil_test=dict(test) if test else None)


@app.route("/api/soil-tests", methods=["GET", "POST"])
@login_required
def soil_tests():
    c = db()
    if request.method == "GET":
        rows = c.execute("SELECT id,N,P,K,ph,oc,taken_on,source,created FROM soil_tests WHERE user_id=? ORDER BY id DESC LIMIT 50",
                         (session["uid"],)).fetchall()
        return jsonify(tests=[dict(r) for r in rows])
    d = request.get_json(force=True)
    grade = lambda v: v if v in ("Low", "Medium", "High") else "Unknown"
    npk = d.get("npk") or {}
    vals = (grade(npk.get("N")), grade(npk.get("P")), grade(npk.get("K")),
            str(d.get("ph") or "")[:10], str(d.get("oc") or "")[:10],
            str(d.get("taken_on") or "")[:20], str(d.get("source") or "")[:120])
    if not any(vals[:5]):
        return jsonify(error="Enter at least one soil-test value"), 400
    c.execute("INSERT INTO soil_tests(user_id,N,P,K,ph,oc,taken_on,source) VALUES(?,?,?,?,?,?,?,?)",
              (session["uid"],) + vals)
    c.commit()
    row = c.execute("SELECT id,N,P,K,ph,oc,taken_on,source,created FROM soil_tests WHERE user_id=? ORDER BY id DESC LIMIT 1",
                    (session["uid"],)).fetchone()
    return jsonify(saved=True, test=dict(row))


@app.route("/api/soil-tests/<int:tid>", methods=["DELETE"])
@login_required
def soil_test_delete(tid):
    db().execute("DELETE FROM soil_tests WHERE id=? AND user_id=?", (tid, session["uid"]))
    db().commit()
    return jsonify(deleted=True)


@app.route("/api/history")
@login_required
def history_api():
    rows = db().execute("SELECT id,state,district,location_label,latitude,longitude,soil,water,best,score,created,previous_crop,farm_size_ha "
                        "FROM history WHERE user_id=? ORDER BY id DESC LIMIT 100", (session["uid"],)).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/history/<int:record_id>/pdf")
@login_required
def history_pdf(record_id):
    row = db().execute("SELECT h.*,a.username FROM history h JOIN accounts a ON a.id=h.user_id WHERE h.id=?", (record_id,)).fetchone()
    if not row:
        return "Not found", 404
    if row["user_id"] != session["uid"] and session.get("role") != "admin":
        return "Forbidden", 403
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        pdf = canvas.Canvas(buf, pagesize=A4)
        y = 800
        pdf.setFont("Helvetica-Bold", 16)
        pdf.drawString(50, y, "Crop Advisor - Recommendation Report")
        y -= 35
        pdf.setFont("Helvetica", 11)
        fields = [("Account", row["username"]), ("Date", str(row["created"])),
                  ("Location", row["location_label"] or row["state"] or "Not recorded"),
                  ("District", row["district"] or "Not available"), ("State", row["state"] or "Not available"),
                  ("Soil input", row["soil"] or "Not recorded"), ("Water input", row["water"] or "Not recorded"),
                  ("Previous crop", row["previous_crop"] or "Not recorded"),
                  ("Farm size (ha)", row["farm_size_ha"] if row["farm_size_ha"] else "Not recorded"),
                  ("Recommended crop", row["best"] or "Not available"),
                  ("Suitability score", str(row["score"] or "Not available"))]
        for k, v in fields:
            pdf.drawString(55, y, (k + ": " + str(v))[:105])
            y -= 23
        try:
            details = json.loads(row["results_json"] or "{}")
            pdf.setFont("Helvetica-Bold", 12)
            pdf.drawString(55, y, "Other ranked crop options")
            y -= 22
            pdf.setFont("Helvetica", 10)
            for item in details.get("cards", [])[:8]:
                pdf.drawString(60, y, (str(item.get("crop")) + " - score " + str(item.get("score")) + "/100")[:100])
                y -= 17
                if y < 130:
                    pdf.showPage()
                    y = 800
                    pdf.setFont("Helvetica", 10)
        except Exception:
            pass
        pdf.setFont("Helvetica-Oblique", 9)
        pdf.drawString(55, 90, "Decision-support estimate. Verify soil, irrigation and local agronomic advice before planting.")
        pdf.save()
        response = make_response(buf.getvalue())
        response.headers["Content-Type"] = "application/pdf"
        response.headers["Content-Disposition"] = f"attachment; filename=crop-advisor-{record_id}.pdf"
        return response
    except ImportError:
        return "PDF service is not installed", 503


# ---------- weather ----------
WX_CACHE, STATION_CACHE = {}, {}


@app.route("/api/weather")
@login_required
def weather_api():
    try:
        lat, lng = float(request.args["lat"]), float(request.args["lng"])
        url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s&current=temperature_2m,relative_humidity_2m,"
               "wind_speed_10m&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max"
               "&timezone=auto&forecast_days=7") % (lat, lng)
        wk = (round(lat, 1), round(lng, 1))
        hit = WX_CACHE.get(wk)
        if hit and time.time() - hit[0] < 600:
            return jsonify(hit[1])
        req = urllib.request.Request(url, headers={"User-Agent": "CropAdvisor/1.0 (student project)"})
        with urllib.request.urlopen(req, timeout=10) as r:
            w = json.loads(r.read())
        rain = round(sum(x or 0 for x in w["daily"]["precipitation_sum"]), 1)
        tip = m("wx_wet") if rain > 30 else m("wx_dry") if rain < 5 else m("wx_light")
        out = dict(current=w["current"], daily=w["daily"], rain_total=rain, tip=tip)
        WX_CACHE[wk] = (time.time(), out)
        return jsonify(out)
    except Exception as e:
        return jsonify(error="weather unavailable", detail=type(e).__name__ + " " + str(getattr(e, "code", ""))), 502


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
    key = (round(lat, 1), round(lng, 1))
    hit = STATION_CACHE.get(key)
    if hit and time.time() - hit[0] < 600:
        return jsonify(hit[1])
    best = None
    try:
        for pad in (1.5, 3.5):
            url = ("https://aviationweather.gov/api/data/metar?bbox=%.3f,%.3f,%.3f,%.3f&format=json&hours=3"
                   % (lat - pad, lng - pad, lat + pad, lng + pad))
            req = urllib.request.Request(url, headers={"User-Agent": "CropAdvisor/1.0 (student project)"})
            with urllib.request.urlopen(req, timeout=8) as r:
                rows = json.loads(r.read() or b"[]")
            latest = {}
            for o in rows:
                if o.get("temp") is None or o.get("lat") is None:
                    continue
                if o["icaoId"] not in latest or o.get("obsTime", 0) > latest[o["icaoId"]].get("obsTime", 0):
                    latest[o["icaoId"]] = o
            if latest:
                best = min(latest.values(), key=lambda o: _km(lat, lng, o["lat"], o["lon"]))
                break
    except Exception:
        return jsonify(error="station service unavailable"), 502
    if not best:
        return jsonify(error="no station nearby"), 404
    t, dp = best["temp"], best.get("dewp")
    hum = None
    if dp is not None:
        e = lambda x: math.exp(17.625 * x / (243.04 + x))
        hum = round(100 * e(dp) / e(t))
    out = dict(name=str(best.get("name") or best["icaoId"])[:60], icao=best["icaoId"],
               distance_km=round(_km(lat, lng, best["lat"], best["lon"])), observed=best.get("obsTime"), temp=t, humidity=hum,
               wind_kmh=round(best["wspd"] * 1.852) if isinstance(best.get("wspd"), (int, float)) else None,
               wind_dir=best.get("wdir") if isinstance(best.get("wdir"), (int, float)) else None,
               pressure=best.get("altim"), visibility=str(best.get("visib")) if best.get("visib") is not None else None)
    STATION_CACHE[key] = (time.time(), out)
    return jsonify(out)


@app.route("/api/land-file")
@login_required
def land_file_api():
    """How much of the district reference file is loaded, and whether it read cleanly."""
    cov = land.MINE.coverage()
    return jsonify(rows=land.MINE.rows, error=land.MINE.error, states=len(cov),
                   districts=sum(v["districts"] for v in cov.values()),
                   with_soil=sum(v["soil"] for v in cov.values()),
                   with_water=sum(v["water"] for v in cov.values()))


land.register(app, login_required, CROPS, pair_rule, resolve)

if __name__ == "__main__":
    app.run(debug=False, port=int(os.environ.get("PORT", 5000)))
