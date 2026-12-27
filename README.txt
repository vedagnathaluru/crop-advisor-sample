CROP ADVISOR — INDIA-FOCUSED REBUILD

Stack: Flask + PostgreSQL (Neon recommended) + Leaflet + Open-Meteo + OpenStreetMap.

RENDER ENVIRONMENT VARIABLES
- DATABASE_URL: Neon PostgreSQL connection URL (keep private; do not commit it).
- SECRET_KEY: long random secret used to sign login sessions.
- ADMIN_USER: reserved admin username (3-30 lowercase letters/numbers/dot/underscore).
- ADMIN_PASSWORD: strong admin password. On startup, the app creates this account if missing and ensures it has the admin role.
- DEMO_USERNAME: optional reserved demo username.
- DEMO_PASSWORD: optional demo password. When both demo variables are set, a clearly marked demo account and one sample recommendation are created if absent.

Set ADMIN_USER and ADMIN_PASSWORD together. Set DEMO_USERNAME and DEMO_PASSWORD together. Do not put passwords or DATABASE_URL in GitHub.

DEPLOY
1. Upload the contents of this folder to the GitHub repository root.
2. Keep Procfile as: web: gunicorn app:app
3. Set the environment variables above in Render.
4. Deploy. Existing accounts and history are retained; database startup adds missing columns only.

FEATURES
- User registration/login and account-isolated recommendation history.
- Admin dashboard: registered users, real-user recommendation total, demo recommendation count.
- Recommendation records include timestamp, state/district/location label, coordinates, inputs and ranked results.
- PDF export for a user's own record; admins may export any record.
- Optional environment-configured demo account with sample history.
- Expanded India crop catalogue. Crops with official district/state yield series use those series. Additional crops are clearly labelled as indicative crop-fit heuristics and are not assigned invented yield forecasts.
- Map click resolves the available Indian state/district, retrieves weather, and drives location-specific ranking from available agricultural yield records.

IMPORTANT DATA LIMITATIONS
- Map coordinates do not reliably reveal field-level soil type, soil NPK, irrigation access, previous crop or farm size. The app asks the farmer for these when unknown; do not treat defaults as measured facts.
- Weather forecast is short-term planning context, not a substitute for seasonal climate normals or an agronomist's advice.
- Yield data in the bundled APY compact file is historical and ends in 2022-23. Forecasts are statistical extrapolations, not guarantees.
- New catalogue crops without usable APY series receive an indicative suitability score only; yield forecast is explicitly unavailable.
- Nominatim/OpenStreetMap, Open-Meteo and map tiles require internet access and may be rate-limited or unavailable.

LOCAL DEVELOPMENT
Install requirements with: pip install -r requirements.txt
Set SECRET_KEY, then run: python app.py
For local use without DATABASE_URL, SQLite is used. Do not use SQLite for Render production.
