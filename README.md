# LifeFlow Blood Donor Coordination

LifeFlow is a Python-only Streamlit application backed by SQLite. Its interface, validation, account handling, donor search, request workflows, dashboards, and reports are implemented in Python. SQLite uses SQL as its query syntax; the application runs those queries through Python's built-in `sqlite3` module.

## Requirements

- Python 3.10 or newer
- `pip`

## Install and run

From the project directory, create and activate a virtual environment, then install the Python packages:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open the local URL printed by Streamlit, normally `http://localhost:8501`. On macOS or Linux, create a virtual environment with `python3 -m venv .venv`, then run `.venv/bin/python -m pip install -r requirements.txt` and `.venv/bin/python -m streamlit run app.py`.

The SQLite database is created as `lifeflow.sqlite3` in the project directory on first run. Set `LIFEFLOW_DB_PATH` in the process environment to use another local path. The `.env.example` file documents supported variables but is not loaded by the app. Do not put the database in a publicly served folder or commit it to source control.

## First administrator

Public registration allows donor and recipient accounts only. To create the first administrator, set a private one-time setup key in the process environment before launching Streamlit. Use a unique random value, keep it out of source control, and do not reuse an example secret.

```powershell
$env:LIFEFLOW_ADMIN_SETUP_KEY = "replace-with-a-private-random-value"
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Use the **Initial administrator setup** panel on the sign-in page. Administrator passwords must be at least 12 characters. The setup key is compared server-side; only the first administrator can be created through this process. After setup, remove the environment variable and restart the app.

## Features

- Registration and login with PBKDF2-HMAC-SHA256 password hashes and per-password random salts
- Donor registration, profile editing, self-reported availability, emergency preference, and recorded donation date
- Donor search by blood group, city, neighborhood/name, availability, and urgency preference
- Blood request submission, status tracking, informational donor candidates, and donor responses
- Donor, requester, and administrator dashboards
- Administrator request/user/donor management, suspension, inventory summaries, and JSON/CSV downloads
- SQLite constraints, parameterized queries, role and ownership checks, and server-side validation

## Security and coordination notes

- Passwords are never stored as plain text. The application uses Python's standard-library PBKDF2 implementation.
- Public donor search masks names and phone numbers. Direct donor contact details become available to the request owner only after the donor submits a response; administrators can view them.
- Patient request details are visible only to the requester and administrators. Public active-request views omit patient and contact details.
- Administrator accounts cannot be self-selected during public registration. Admin-only operations enforce the user's stored role in the database layer.
- No SMS, email, hospital, identity-verification, or clinical service is connected. A recorded request is not broadcast externally.
- Blood group, donation history, health declarations, availability, and requests are self-reported and unverified. Compatibility suggestions use basic red-cell ABO/Rh rules and do not replace hospital blood bank eligibility screening, antibody testing, or crossmatching. This application is not an emergency medical service.

## Tests

Run the workflow tests with the Python standard library:

```powershell
python -m unittest discover -s tests -v
```

Tests use temporary SQLite files and do not modify the application's persistent database.