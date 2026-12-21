# BrightPath – From Marks to Mastery

BrightPath is a beginner-friendly Flask and SQLite demonstration for topic-based quizzes, transparent learning-gap analysis, recommendations, and progress tracking. All displayed performance values come from saved attempts; there is no machine-learning claim.

## Requirements

- Windows 10/11
- Python 3.10 or later
- VS Code (optional but recommended)

## Setup on Windows

Open this project folder in VS Code, then open a PowerShell terminal in the folder.

1. Create and activate a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks activation for this terminal, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` and activate again.

2. Install dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

3. Set a development secret key (use a unique random value outside local demos):

   ```powershell
   $env:BRIGHTPATH_SECRET_KEY = "replace-this-with-a-long-random-secret"
   ```

   The SQLite database is automatically initialized and seeded on first application startup at `instance/brightpath.db`. Initialization is safe to repeat and does not duplicate seed content.

4. Start the server:

   ```powershell
   python -m flask --app app run --debug
   ```

5. Open <http://127.0.0.1:5000>.

## Student account

Choose **Create account** on the landing page and register with your name, email, and a password of at least eight characters. Registration signs you in automatically. There is no hard-coded demo password; you can use any email you control for a local demonstration.

## Admin account

With the virtual environment active, run `python -m flask --app app create-admin` and follow the prompts. Admin users can add questions at `/admin`. Do not use a real password for a local demo.

## Tests

Run `python -m pytest` from the project folder. Tests use a temporary SQLite database and do not alter your local demo data.

## Learning analytics

Attempt scores are calculated on the server from the selected answers. Topic bands are configurable in `analytics/performance.py`: below 60% is Needs Practice, 60–79.9% is Improving, and 80% or higher is Strong. Topic trends compare the latest two attempts. Recommendations use each topic's stored guidance and score band.

## Project structure

- `app.py` – routes, authentication, role checks, quiz submission, and admin CLI
- `database.py` – SQLite schema and idempotent seed data
- `analytics/performance.py` – transparent performance bands and recommendation rules
- `templates/` – Jinja2 pages
- `static/` – responsive styling and quiz/chart scripts
- `tests/test_app.py` – end-to-end route and scoring tests

## Notes

The app is intended for local education and hackathon demonstrations. Set a strong `BRIGHTPATH_SECRET_KEY` for deployment, serve over HTTPS, and review production security and privacy requirements before hosting student data.
