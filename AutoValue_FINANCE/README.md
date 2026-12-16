# AutoValue Full Stack (Thai)

ดู [คู่มือพัฒนา ทดสอบ และเตรียมใช้งาน](docs/ENGINEERING_TH.md) สำหรับโครงสร้างโมดูล การตั้งค่าอีเมล และการกู้คืน

## Requirements
- Python 3.11 or newer
- Windows PowerShell / VS Code

## Install on Windows
Run from the repository root. To try the demo, set the two environment variables below before running the launcher.

```powershell
cd AutoValue_FINANCE
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:AUTOVALUE_DATA_DIR = "$PWD\.local-data"
$env:SEED_DEMO = "1"
.\.venv\Scripts\python.exe start.py
```
Open http://127.0.0.1:8000

If `py` is unavailable, use `python` instead. Using the venv Python directly avoids PowerShell execution policy problems.

## Try it
1. Register at `/register` to sign in automatically. Confirm your email on the dashboard when SMTP is configured.
2. Create a listing at `/cars/new` and upload an image.
3. Edit or delete your own listing via `/dashboard`.
4. Search at `/`.
5. Estimate `Toyota` / `Corolla Altis` / `2021` / `60000` at `/estimate`.

## Password reset email
The login page includes **Forgot password?**. Configure SMTP before users can request a password-reset OTP:
- `SMTP_HOST` and `SMTP_FROM` are required. `SMTP_FROM` defaults to `SMTP_USER`.
- `SMTP_PORT` defaults to `587`; SMTP connections use STARTTLS by default.
- Set `SMTP_USE_SSL=1` for implicit TLS (commonly port `465`).
- Set both `SMTP_USER` and `SMTP_PASSWORD` when the mail server requires authentication.

Set these as environment variables in the hosting service or before starting the app. Do not commit SMTP credentials. OTPs expire after 10 minutes, allow up to five verification attempts, and a successful reset signs the account out of all sessions.

## Market data
`sample_comparables.csv` is **invented DEMO data**, not real market prices. Import licensed comparable listing data with:
```powershell
.\.venv\Scripts\python.exe import_comparables.py your_authorized_data.csv --authorized
```
Required CSV columns: brand,model,trim,year,mileage,price,source,source_url. Never scrape third-party sites without permission. Imports append data; avoid duplicate imports. No live external feeds are configured.

## API
- `GET /api/estimate?brand=Toyota&model=Corolla%20Altis&year=2021&mileage=60000`
- `GET /docs` for FastAPI API documentation.

## Important limitations
- Estimator is a **heuristic comparable-listing model**, not trained ML or verified AI. Year adjustment 6.5% per year and mileage adjustment 0.15% per 1,000 km are demonstration assumptions, not calibrated market coefficients. Minimum 3 comparables. When a trim is supplied, the estimate requires at least three matching entries. Vehicle condition and final transaction prices are outside this model.
- `accident_free` and `original_paint` are seller self-declarations, not verification. `inspected` cannot be set via public UI; requires a future inspector workflow.
- This version targets a single SQLite worker. Configure HTTPS and secure cookies, test SMTP delivery, review upload handling and the privacy policy, and verify off-host backups before deployment. Dashboard email verification is separate from admin approval of sellers.
- Uploaded images are stored locally. Deleted listing images are not automatically removed from disk.
- Passwords are PBKDF2-HMAC-SHA256 hashed and sessions are random server-side tokens.
