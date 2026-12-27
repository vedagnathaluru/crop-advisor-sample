CROP ADVISOR — INDIA-FOCUSED FLASK APP (version 8)

Stack: Flask + PostgreSQL (Neon recommended) + Leaflet + Open-Meteo + OpenStreetMap.
Tested with Python 3.10, Flask 3.0.3, reportlab 4.2.5. Gunicorn serves it on Render.

WHAT CHANGED IN THIS VERSION
1. Crop catalogue
   - The catalogue is now the file data/crops.csv (104 crops), not a list inside app.py.
   - It includes gongura (roselle, ambadi, pulicha keerai) plus the millets, pulses,
     oilseeds, vegetables, spices, fruits, plantation crops, fodder and flowers that
     Indian farmers actually grow.
   - Every crop carries a season, water need, suitable soils, approximate N-P-K removal,
     legume flag, English aliases (paddy, ragi, tur, sarson...) and names in Hindi,
     Kannada, Tamil and Telugu.
   - Any crop that appears in data/apy_compact.csv.gz but is missing from crops.csv is
     added automatically at startup (with no agronomy data, so it is only ranked by
     crop requirement). A crop can no longer silently disappear from the app.
   - To add a crop, add a row to data/crops.csv and redeploy. No code change.

2. Admin panel (exclusive to your admin account)
   - The only admin is the account named by ADMIN_USER and ADMIN_PASSWORD. There is no
     sign-up page, no claim page, no "first user becomes admin" rule and no promotion
     button anywhere: a role can never be set from a request. Every new account is a
     farmer account. If those two variables are unset, the app simply has no admin and
     /admin stays closed to everyone.
   - /admin shows: farmer accounts, blocked accounts, total and last-7-day
     recommendations, states used, demo accounts, admin accounts; latest
     recommendations; what farmers have in common (top crops, previous crops, soil
     types, water, crop by state); the district data file status.
   - Account table with search, per-account record counts and last activity, plus
     Activate / Block / Delete. Delete asks for a tick-box confirmation and removes the
     account's history and soil tests with it. The admin account itself is protected.
   - Each account has its own page (/admin/user/<id>) with its previous crops, saved
     soil tests and full recommendation history, and PDF links.
   - CSV exports: /admin/export/users.csv and /admin/export/history.csv.
   - Sign in at /admin/login. The Admin link only appears for the admin account.

3. Rotation plan accepts any crop
   - The four season boxes are typeable (they also offer suggestions). Anything typed is
     resolved against the catalogue by name, alias or a close spelling; a name that is
     not in the catalogue is still accepted and checked against the general rules only,
     and the app says so instead of inventing nutrient figures.
   - /api/check-rotation returns each step with its notes, a soil-health score and a
     nitrogen balance. Crops outside the catalogue are left out of the nitrogen total
     and the reply is flagged as partial.

4. District land data (soil, water, soil test, previous crop)
   - data/land_data.csv is read at startup and reloaded when the file changes.
     Columns: state,district,soil,water,N,P,K and optionally source,notes.
     A blank district cell makes the row a state-level default. Blank cells stay blank.
     Soil and water values are normalised (rainfed/irrigated, black/red/sandy/clay/loam).
     A missing file, an unreadable file or a missing district never stops the app: it
     falls back to live SoilGrids soil, Open-Meteo rainfall and the state's common soil
     type, each labelled as an estimate.
   - The app shows the district record on the map panel and on the Land data page, with
     the source named on the row, and /api/land-file reports how many rows, states and
     districts are loaded. /api/land-data.csv downloads the file in use.
   - Soil tests: farmers can save their own N, P, K, pH and organic carbon once with a
     date and lab name; the latest test fills every new recommendation. Admins see each
     account's tests.
   - A district average only fills a field the farmer has left as Unknown: a value they typed
     themselves is never overwritten by the district record.
   - Previous crop: prefilled from the farmer's own last saved profile, with the list of
     previous crops they have recorded shown on the Land data page.
   - The bundled file is the sourced dataset: 779 districts across 36 states and UTs.
     Columns beyond the required ones: soil_app, soil_source, soil_year, water_stage_pct,
     water_basis, water_source, water_year, N/P/K with npk_source, soil_test_available and
     notes. See data/land_data_sources.md for every source, the coverage and the gaps.
     Soil: 581 districts carry a soil class (581 of 779); the `soil` column holds the
     ICAR-NBSS&LUP soil-type name (Alluvial, Red-Lateritic, Black-Deep...) and `soil_app`
     maps it into this app's Clay/Loam/Sandy/Black/Red vocabulary where that is
     defensible. Water: 700 districts, from the CGWB stage of groundwater extraction.
     N, P, K come from Soil Health Card district nutrient status, not a field test.
   - Where soil_app is blank the district gets no soil match at all: the farmer sees the
     soil-type name and a note that soil fit was not scored, rather than a guess. A blank
     water value behaves the same way.

5. Language coverage
   - The language switcher now covers the whole interface: navigation, form labels,
     cards, chart legends and axis years, tables, weather, admin notices on the farmer
     pages, and every sentence the server generates (advice, rotation notes, intercrop
     reasons, verdicts, tags, data-level labels).
   - Server sentences travel as {key, params, text}: the browser translates the key and
     falls back to the English text. Add or fix a translation in static/i18n.js only.
   - Crop names are shown in the chosen language (from crops.csv), and local names can
     be typed in any crop box because they are registered as aliases.
   - Languages: English, Hindi, Kannada, Tamil, Telugu (230 strings each).
   - Limitation: the PDF export stays in English (the PDF library has no Indic fonts
     bundled), and the admin panel is English. Have a native speaker read the four
     translations before showing them to farmers.

RENDER ENVIRONMENT VARIABLES
- DATABASE_URL: Neon PostgreSQL connection URL (keep private; never commit it).
- SECRET_KEY: long random secret used to sign login sessions.
- ADMIN_USER: your admin user ID (3-30 lowercase letters/numbers/dot/underscore).
- ADMIN_PASSWORD: your admin password. On startup the app creates this account if it is
  missing and resets its password to this value, so it is always authoritative.
- DEMO_USERNAME / DEMO_PASSWORD: optional clearly marked demo account with sample rows.
Set ADMIN_USER and ADMIN_PASSWORD together. Never put passwords or DATABASE_URL in GitHub.

DEPLOY (replacing the old zip)
1. Upload the contents of this folder to the GitHub repository root, replacing the old
   files. Keep Procfile as: web: gunicorn app:app
2. Keep DATABASE_URL, SECRET_KEY, ADMIN_USER, ADMIN_PASSWORD set in Render.
3. Deploy. The database upgrade only adds missing columns and tables, so existing
   accounts, recommendations and passwords survive.
4. After the deploy, log out and sign in again at /admin/login with ADMIN_USER and
   ADMIN_PASSWORD so the session carries the admin role.
5. If /admin says Forbidden: the account you are signed in as is not the admin, or
   ADMIN_USER/ADMIN_PASSWORD are not set on the service.

LOCAL DEVELOPMENT
python -m venv venv && venv/bin/pip install -r requirements.txt
SECRET_KEY=dev ADMIN_USER=admin ADMIN_PASSWORD=choose-a-strong-one python app.py
Without DATABASE_URL the app uses a local SQLite file (users.db). Do not use SQLite on
Render.

DATA LIMITATIONS (unchanged, and worth keeping in the presentation)
- Yield forecasts are statistical extrapolations from DES district yields that end in
  2022-23. They are indicative, not guarantees. Crops without a usable local series show
  a suitability score only and no yield number.
- District soil, water and nutrient values are district averages from the sources named
  on each row; they are not measurements of the farmer's field. N, P, K are district
  nutrient-status shares, not a soil test.
- Map coordinates do not reveal field-level soil type, soil NPK, irrigation or farm size.
  The app asks the farmer and labels estimates as estimates.
- Weather is short-term planning context, not seasonal climate advice.
- Nominatim, Overpass, SoilGrids, Open-Meteo and map tiles need internet access and can
  be rate-limited.

FILES
app.py            routes, catalogue loading, ranking, rotation and intercrop rules, admin
land.py           live land lookups plus the district file loader and soil-care advice
msgs.py           English templates for every server-generated sentence
data/crops.csv    the crop catalogue (edit this to add crops)
data/land_data.csv  district soil / water / nutrient reference file (779 districts)
data/land_data_sources.md  every source, coverage count and known gap for that file
data/apy_compact.csv.gz  official DES district yields, 2011-2023
templates/        index.html, admin.html, admin_user.html, auth.html
static/app.js     the farmer interface logic
static/i18n.js    Hindi, Kannada, Tamil and Telugu translations
prepare_data.py   rebuilds apy_compact.csv.gz from the DES CSV (needs pandas)
