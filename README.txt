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
