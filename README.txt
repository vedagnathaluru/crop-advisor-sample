CROP ADVISOR — SETUP AND PERSISTENT DATA

LOCAL RUN (Windows / laptop)
1. Extract this folder.
2. Open Command Prompt in the crop-advisor folder.
3. Create and activate a virtual environment (optional but recommended):
   py -m venv .venv
   .venv\\Scripts\\activate
4. Install dependencies:
   pip install -r requirements.txt
5. Run:
   python app.py
6. Open http://127.0.0.1:5000

On your own laptop, SQLite stores accounts and recommendation history in
crop-advisor/users.db. Do not delete this file if you want to keep local records.
The local SECRET_KEY is a development default; set SECRET_KEY in your environment
for a stable local session key if desired.

RECOMMENDED EXAMINER DEMO (online, data persists across deploys)
Use:
- Render: hosts the Flask website.
- Neon PostgreSQL: stores registered accounts and recommendation history permanently.
  You can use another managed PostgreSQL provider such as Supabase as well.

A. Create a PostgreSQL database in Neon.
   1. Create a Neon account and a project.
   2. Copy its PostgreSQL connection string. Keep it private.
   3. If Neon offers pooled and direct connection strings, use the pooled string
      for a web service unless your provider's instructions say otherwise.

B. Configure the Render web service.
   1. Open your Render Web Service.
   2. Open Environment.
   3. Add DATABASE_URL = your Neon PostgreSQL connection string.
   4. Add SECRET_KEY = a long, random, private value (at least 32 random bytes).
      Generate one locally with:
      python -c "import secrets; print(secrets.token_hex(32))"
   5. Save changes and redeploy.

C. Render settings:
   Build Command: pip install -r requirements.txt
   Start Command: gunicorn app:app

IMPORTANT
- Do not put database passwords or SECRET_KEY in GitHub or in source code.
- Do not commit users.db to GitHub.
- On Render, this version intentionally refuses to start if DATABASE_URL or
  SECRET_KEY is missing. This prevents a misleading deployment that silently
  stores accounts in temporary local storage or resets sessions on restart.
- Existing SQLite accounts are not automatically copied into PostgreSQL.
  Create a fresh examiner/demo account after connecting Neon.
- Each user sees only their own recommendation history after logging in.
- Test persistence by registering, generating a recommendation, logging out,
  logging back in, and checking My history. Then redeploy and test again.

PROJECT NOTES
- The application uses Flask.
- Passwords are stored as password hashes, not plain text.
- The history table stores state, soil, water, best crop, score and timestamp.
- Crop yield history is sourced from the included APY dataset; some agronomy
  compatibility/rotation rules are illustrative project rules. Explain this
  distinction honestly during the viva.
