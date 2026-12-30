import os
import sqlite3
from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from db import get_db_connection, init_db

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "foodrescue-dev-secret-key-2027")

# Ensure SQLite database and seeded accounts exist on startup
init_db()


@app.route("/")
def index():
    """Render the FoodRescue landing page."""
    return render_template("index.html")


@app.route("/browse")
def browse():
    """Browse and filter available surplus food bags using SQL JOIN queries."""
    q = request.args.get("q", "").strip()
    location = request.args.get("location", "").strip()
    pickup = request.args.get("pickup", "all").strip()
    sort = request.args.get("sort", "soonest").strip()
    max_price_raw = request.args.get("max_price", "").strip()

    selected_tags = [t.strip().lower() for t in request.args.getlist("tags") if t.strip()]
    single_tag = request.args.get("tag", "").strip().lower()
    if single_tag and single_tag not in selected_tags:
        selected_tags.append(single_tag)

    max_price = None
    if max_price_raw:
        try:
            parsed_price = float(max_price_raw)
            if parsed_price > 0:
                max_price = parsed_price
        except ValueError:
            max_price = None

    conditions = ["fb.status = 'approved'", "fb.quantity_available > 0"]
    params = []

    if q:
        like_q = f"%{q}%"
        conditions.append("(fb.title LIKE ? OR fb.shop_name LIKE ? OR fb.description LIKE ? OR fb.location LIKE ?)")
        params.extend([like_q, like_q, like_q, like_q])

    if location:
        like_loc = f"%{location}%"
        conditions.append("(fb.location LIKE ? OR fb.shop_name LIKE ?)")
        params.extend([like_loc, like_loc])

    if max_price is not None:
        conditions.append("fb.discounted_price <= ?")
        params.append(max_price)

    if pickup in ("afternoon", "evening"):
        conditions.append("fb.pickup_period = ?")
        params.append(pickup)

    if selected_tags:
        placeholders = ", ".join(["?"] * len(selected_tags))
        conditions.append(
            f"""EXISTS (
                SELECT 1
                FROM food_bag_tags fbt_filter
                JOIN dietary_tags dt_filter ON fbt_filter.tag_id = dt_filter.id
                WHERE fbt_filter.food_bag_id = fb.id
                  AND dt_filter.slug IN ({placeholders})
            )"""
        )
        params.extend(selected_tags)

    order_map = {
        "soonest": "fb.pickup_period ASC, fb.pickup_window ASC, fb.id ASC",
        "price_asc": "fb.discounted_price ASC, fb.id ASC",
        "newest": "fb.created_at DESC, fb.id DESC",
    }
    order_clause = order_map.get(sort, order_map["soonest"])
    where_clause = " AND ".join(conditions)

    query = f"""
        SELECT
            fb.*,
            GROUP_CONCAT(dt.name, '||') AS tag_names
        FROM food_bags fb
        LEFT JOIN food_bag_tags fbt ON fb.id = fbt.food_bag_id
        LEFT JOIN dietary_tags dt ON fbt.tag_id = dt.id
        WHERE {where_clause}
        GROUP BY fb.id
        ORDER BY {order_clause}
    """

    conn = get_db_connection()
    rows = conn.execute(query, params).fetchall()
    all_tags = conn.execute("SELECT id, name, slug FROM dietary_tags ORDER BY name ASC").fetchall()
    conn.close()

    bags = []
    for row in rows:
        bag = dict(row)
        bag["tags"] = row["tag_names"].split("||") if row["tag_names"] else []
        bags.append(bag)

    return render_template(
        "browse.html",
        bags=bags,
        all_tags=all_tags,
        filters={
            "q": q,
            "location": location,
            "tags": selected_tags,
            "max_price": max_price if max_price is not None else 25,
            "has_max_price": max_price is not None,
            "pickup": pickup if pickup in ("all", "afternoon", "evening") else "all",
            "sort": sort if sort in order_map else "soonest",
        },
    )


@app.route("/bag/<int:bag_id>")
def bag_detail(bag_id):
    """Render full details, pickup instructions, and reservation summary for a food bag."""
    conn = get_db_connection()
    row = conn.execute(
        """
        SELECT
            fb.*,
            u.full_name AS vendor_name,
            GROUP_CONCAT(dt.name, '||') AS tag_names
        FROM food_bags fb
        JOIN users u ON fb.vendor_id = u.id
        LEFT JOIN food_bag_tags fbt ON fb.id = fbt.food_bag_id
        LEFT JOIN dietary_tags dt ON fbt.tag_id = dt.id
        WHERE fb.id = ? AND fb.status != 'removed'
        GROUP BY fb.id
        """,
        (bag_id,),
    ).fetchone()
    conn.close()

    if row is None:
        flash("Surplus food bag not found.", "warning")
        return redirect(url_for("browse"))

    bag = dict(row)
    bag["tags"] = row["tag_names"].split("||") if row["tag_names"] else []
    savings_pct = (
        round((1 - (bag["discounted_price"] / bag["original_price"])) * 100)
        if bag["original_price"] > 0
        else 0
    )

    return render_template("bag_detail.html", bag=bag, savings_pct=max(0, savings_pct))


@app.route("/register", methods=["GET", "POST"])
def register():
    """Register a new customer or vendor account."""
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        role = request.form.get("role", "customer").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        form_data = {"full_name": full_name, "email": email, "role": role}

        if len(full_name) < 2:
            flash("Please enter your full name (at least 2 characters).", "danger")
            return render_template("register.html", form_data=form_data)
        if "@" not in email or "." not in email:
            flash("Please enter a valid email address.", "danger")
            return render_template("register.html", form_data=form_data)
        if role not in ("customer", "vendor"):
            flash("Invalid account type selected.", "danger")
            return render_template("register.html", form_data=form_data)
        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "danger")
            return render_template("register.html", form_data=form_data)
        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("register.html", form_data=form_data)

        conn = get_db_connection()
        try:
            conn.execute(
                "INSERT INTO users (full_name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                (full_name, email, generate_password_hash(password), role),
            )
            conn.commit()
            flash("Registration successful! Please log in.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("An account with that email already exists.", "warning")
            return render_template("register.html", form_data=form_data)
        finally:
            conn.close()

    return render_template("register.html", form_data={})


@app.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an existing user and store session details."""
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = get_db_connection()
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["user_name"] = user["full_name"]
            session["user_role"] = user["role"]
            flash(f"Welcome back, {user['full_name']}!", "success")
            return redirect(url_for("index"))

        flash("Invalid email or password.", "danger")
        return render_template("login.html", email=email)

    return render_template("login.html", email="")


@app.route("/logout")
def logout():
    """Clear the user session and redirect to the landing page."""
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
