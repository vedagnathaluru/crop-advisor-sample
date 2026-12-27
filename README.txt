RUN LOCALLY: pip install -r requirements.txt, then python app.py (http://127.0.0.1:5000). Accounts go to users.db (SQLite).

DEPLOY ON RENDER (so accounts are NOT lost):
1. Create a free Postgres database (Neon.tech or Supabase) and copy its connection string.
2. Render > your Web Service > Environment, add:
   DATABASE_URL = the connection string
   SECRET_KEY   = a long random string (e.g. 64 random characters)
3. Build: pip install -r requirements.txt   Start: gunicorn app:app
Without DATABASE_URL the app uses a SQLite file on Render's temporary disk, and every account is erased on each restart or redeploy.

LOGIN: User ID + password (no email). Passwords are stored hashed.
WEATHER: forecast from Open-Meteo; local station readings from NOAA Aviation Weather METAR stations (airports).
Crop numbers are SAMPLE data.

REAL DATA: data/apy_compact.csv.gz is built from the official DES crop-wise area-production-yield file (1997-2023 download, years 2011-2023 kept,
10 crops used by the app). To rebuild: python prepare_data.py path/to/crop-wise-area-production-yield.csv
Data ends at 2022-23 (shown as 2023). 2024 to 2026 are forecasts (straight-line trend); the error of the method is checked on 2021-2023.
Place names and district: OpenStreetMap Nominatim (light use only). If it is down, the app falls back to the nearest state.
