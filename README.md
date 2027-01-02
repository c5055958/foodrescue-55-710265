# FoodRescue (SurplusBite)

Local surplus food marketplace built with **HTML, CSS, Bootstrap 5, Python, Flask, and SQLite**.

## Setup & Run Locally
```powershell
pip install -r requirements.txt
python app.py
```
Open `http://127.0.0.1:5000` in your browser.

## Default Seeded Accounts
* **Admin:** `admin@foodrescue.co.uk` / `Admin123!`
* **Customer:** `customer@foodrescue.co.uk` / `Customer123!`
* **Vendor:** `vendor@foodrescue.co.uk` / `Vendor123!`

## Key Routes
* `/` — Landing page with search and featured surplus food bags
* `/register`, `/login`, `/logout` — Account authentication with hashed passwords
* `/browse` — Search and filter bags by keyword, location, dietary tags, max price, and pickup window
* `/bag/<id>` — Food bag details, pickup instructions, and reservation form
* `/post-surplus`, `/edit-surplus/<id>` — Vendor surplus listing creation and editing
* `/reserve/<id>` — Stock-validated food bag reservation with instant alerts
* `/reservation/<id>/cancel`, `/reservation/<id>/status` — Customer/vendor cancellation with reason note and stock restoration
* `/dashboard` — Customer reservations (with View Order & Cancel Order popups) and vendor listings/incoming orders management
* `/notifications` — In-app Notification Center with Unread/Read tabs and detailed alert popups
* `/admin` — Admin-only marketplace overview, moderation queue, and user directory
* `/export-csv` — Vendor/admin CSV export (`?type=listings` or `?type=reservations`)
