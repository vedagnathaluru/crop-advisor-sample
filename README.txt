RUN LOCALLY: pip install -r requirements.txt, then python app.py (http://127.0.0.1:5000). Accounts go to users.db (SQLite).

DEPLOY ON RENDER (so accounts are NOT lost):
1. Create a free Postgres database (Neon.tech or Supabase) and copy its connection string.
2. Render > your Web Service > Environment, add:
   DATABASE_URL = the connection string
   SECRET_KEY   = a long random string (e.g. 64 random characters)
3. Build: pip install -r requirements.txt   Start: gunicorn app:app
Without DATABASE_URL the app uses a SQLite file on Render's temporary disk, and every account is erased on each restart or redeploy.

LOGIN: User ID + password (no email). Passwords are stored hashed.
WEATHER: forecast from Open-Meteo, with MET Norway and then wttr.in (3 days) as automatic backups. If weather fails, open /api/weather-check while logged in: it shows which service works from your server and why one fails. Failures are also printed in the Render logs. If both are down, the last saved forecast is shown. Local station readings come from NOAA Aviation Weather METAR stations (airports).
PLACE NAME (English, Hindi, Kannada, Tamil, Telugu): clicking the map shows the place name and address from OpenStreetMap (BigDataCloud as backup), plus a link to open the same point in Google Maps.
OPTIONAL: set WX_CONTACT (your email) on Render so the free weather and place services can identify your app.
CROP DATA: real district-wise Area, Production, Yield (APY) for 10 crops, 1997-98 to 2022-23, in data/yields.csv.gz. Clicking the map finds the real state and district, and the app uses that district's yields (or the state's if the district has too little data). Yield forecasts for later years are straight-line estimates, not official figures. To rebuild the data file from a newer full CSV: python prepare_data.py path/to/full.csv (needs pandas).
Soil needs, water needs, nutrient removal and intercropping rules are still SAMPLE agronomy values: check them with ICAR / your state agriculture university.
