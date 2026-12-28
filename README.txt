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

LATEST FARMER-UX AND ADMIN FIXES
- Existing configured admin accounts now have their password hash synchronised from ADMIN_PASSWORD at startup. After deployment, log out and sign in again with ADMIN_USER / ADMIN_PASSWORD to refresh the session role.
- On selecting a map location, the form can prefill soil, water, previous crop, farm size and any saved soil-test entries from that same user's latest saved farm profile. These are prior farmer-confirmed values, not measurements for the newly selected field; the farmer must confirm or edit them.
- A first-time user still needs to provide farm size and confirm irrigation/previous-crop information. The bundled dataset does not contain reliable field-level soil tests, irrigation access, previous-crop or farm-boundary data. Farm area can be measured by drawing the field boundary on the map.
- Intercropping companion suggestions now render for every ranked crop in the catalogue, not just the first five. The user-choice compatibility checker remains limited to a practical set of up to four crops.
- Rotation season selectors are prefilled from the automatic suggested plan and remain editable.
- Nutrition recovery now uses farmer-friendly soil-care guidance (mature compost, farmyard manure, green manure, crop-residue mulch and cautious use of wood ash); it does not claim to diagnose nutrient deficiency without a soil test.
- Yield forecast display is reduced to one indicative year. It is not a guaranteed harvest. Crops without sufficient historical yield records show no numerical yield forecast.
- The prominent district-data notice has been removed from the main interface; data provenance and limitations remain documented here for transparency.
