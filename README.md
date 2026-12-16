# Hospital Command Centre (demo)

A simulated 200-bed secondary hospital: 18 department pages, a Predictive Centre,
an Action Centre and "Ask the dashboard" powered by Groq. All data is made up.

## Update an existing Render deployment
Upload these to the same GitHub repository (they replace the old files):

    ask.py  database.py  insights.py  modules.py  server.py
    requirements.txt  README.md  .gitignore  static/index.html

Render redeploys by itself. Settings and keys stay the same:
- Build: `pip install -r requirements.txt`
- Start: `gunicorn server:app --threads 4 --timeout 60`
- Environment: `GROQ_API_KEY`, `APP_PASSWORD` (optional `DAILY_TOKENS`)

## Where to change things
- `modules.py`: figures, demo targets, charts, tables, sample questions
- `database.py`: the simulated records
- `insights.py`: alert rules and forecasts
- `ask.py`: the Groq model and question handling

## Limits of this demo
- Targets and forecasts are for demonstration, not clinical or financial standards.
- No individual user accounts or role-based access: one shared password.
- Actions are cleared when the server restarts.
- A question takes three or more Groq requests, so the free tier allows only a few a minute.
- Questions, table layouts, queries and result rows are sent to Groq. Use made-up data
  only, unless real data has been approved and protected.
- The model can write a wrong query. Check important answers.

## Prepared records (version 11)
`hospital.db.gz` holds the simulated hospital. The server unpacks it in about a second, so there is no build wait and every
visitor sees the same figures. To create a new set, run `python make_prepared_records.py` and upload the new `hospital.db.gz`.
If the file is missing, the server builds the records itself (about 40 s on Render's free plan).
