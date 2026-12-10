# Hospital Command Centre (demo)

An HTML dashboard with "Ask the dashboard" powered by Groq. The key stays on the server.
All data is made up.

## Put it online with Render
1. Create a new GitHub repository (for example `hospital-dashboard-web`) and upload
   everything in this folder, keeping `index.html` inside the `static` folder.
2. At https://render.com choose New, then Web Service, and connect the repository.
3. Set:
   - Language: Python 3
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn server:app --threads 4 --timeout 60`
   - Instance type: Free
4. Add environment variables `GROQ_API_KEY` and `APP_PASSWORD`.
5. Deploy and share the link and password.

## Run on your computer
    pip install -r requirements.txt
    set GROQ_API_KEY=your-key        (Mac/Linux: export GROQ_API_KEY=your-key)
    python server.py
Then open http://localhost:8000

## Notes
- Questions, table layout, the query and up to 50 result rows are sent to Groq.
  Use made-up data only unless real data has been approved and protected.
- Daily token figures are the app's own count and reset when the server restarts.
  Set `DAILY_TOKENS` if your Groq limit differs.
- Change `MODEL` in `ask.py` to use another Groq model.
