import csv
import io
import os
import random
import sqlite3
from flask import Flask, Response, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from db import get_db_connection, init_db

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "foodrescue-dev-secret-key-2027")

# Ensure SQLite database and seeded accounts exist on startup
init_db()


def _create_notification(conn, user_id, title, message, alert_type="info", reservation_id=None):
    """Persist an in-app notification alert for a user."""
    conn.execute(
        """
        INSERT INTO notifications (user_id, reservation_id, title, message, alert_type)
        VALUES (?, ?, ?, ?, ?)
        """,
        (user_id, reservation_id, title, message, alert_type),
    )


@app.context_processor
def inject_unread_notifications():
    """Make unread notification count available to all templates."""
    user_id = session.get("user_id")
    if not user_id:
        return {"unread_notifications_count": 0}
    conn = get_db_connection()
    count = conn.execute(
        "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
        (user_id,),
    ).fetchone()[0]
    conn.close()
    return {"unread_notifications_count": count}


@app.route("/")
def index():
    """Render the FoodRescue landing page with featured surplus food bags."""
    conn = get_db_connection()
    rows = conn.execute(
        """
        SELECT
            fb.*,
            GROUP_CONCAT(dt.name, '||') AS tag_names
        FROM food_bags fb
        LEFT JOIN food_bag_tags fbt ON fb.id = fbt.food_bag_id
        LEFT JOIN dietary_tags dt ON fbt.tag_id = dt.id
        WHERE fb.status = 'approved' AND fb.quantity_available > 0
        GROUP BY fb.id
        ORDER BY fb.id ASC
        LIMIT 3
        """
    ).fetchall()
    conn.close()

    featured_bags = []
    for row in rows:
        bag = dict(row)
        bag["tags"] = row["tag_names"].split("||") if row["tag_names"] else []
        featured_bags.append(bag)

    return render_template("index.html", featured_bags=featured_bags)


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


def _validate_surplus_form(form, is_edit=False):
    """Validate and normalize surplus food bag form submission."""
    title = form.get("title", "").strip()
    shop_name = form.get("shop_name", "").strip()
    location = form.get("location", "").strip()
    description = form.get("description", "").strip()
    pickup_window = form.get("pickup_window", "").strip()
    pickup_period = form.get("pickup_period", "evening").strip()
    pickup_instructions = (
        form.get("pickup_instructions", "").strip()
        or "Show your reservation code at the counter during the pickup window."
    )
    image_url = form.get("image_url", "").strip()
    selected_tag_ids = []
    for raw_id in form.getlist("tags"):
        try:
            selected_tag_ids.append(int(raw_id))
        except ValueError:
            continue

    form_data = {
        "title": title,
        "shop_name": shop_name,
        "location": location,
        "description": description,
        "original_price": form.get("original_price", "").strip(),
        "discounted_price": form.get("discounted_price", "").strip(),
        "quantity_available": form.get("quantity_available", "").strip(),
        "pickup_window": pickup_window,
        "pickup_period": pickup_period,
        "pickup_instructions": pickup_instructions,
        "image_url": image_url,
        "tag_ids": selected_tag_ids,
    }

    errors = []
    if len(title) < 3:
        errors.append("Food bag title must be at least 3 characters.")
    if len(shop_name) < 2:
        errors.append("Shop name must be at least 2 characters.")
    if len(location) < 2:
        errors.append("Neighborhood or address must be at least 2 characters.")
    if len(description) < 10:
        errors.append("Description must be at least 10 characters.")
    if len(pickup_window) < 4:
        errors.append("Please provide a clear pickup time window.")
    if pickup_period not in ("afternoon", "evening"):
        errors.append("Please choose a valid pickup period.")
    if image_url and not image_url.startswith(("http://", "https://", "/")):
        errors.append("Image URL must start with http://, https://, or /.")

    try:
        original_price = round(float(form_data["original_price"]), 2)
        if original_price <= 0:
            errors.append("Original price must be greater than zero.")
    except ValueError:
        original_price = None
        errors.append("Please enter a valid original price.")

    try:
        discounted_price = round(float(form_data["discounted_price"]), 2)
        if discounted_price <= 0:
            errors.append("Discounted price must be greater than zero.")
    except ValueError:
        discounted_price = None
        errors.append("Please enter a valid discounted price.")

    if original_price is not None and discounted_price is not None and discounted_price >= original_price:
        errors.append("Discounted price must be lower than the original price.")

    try:
        quantity_available = int(form_data["quantity_available"])
        min_qty = 0 if is_edit else 1
        if quantity_available < min_qty:
            errors.append(f"Quantity available must be at least {min_qty}.")
    except ValueError:
        quantity_available = None
        errors.append("Quantity available must be a whole number.")

    cleaned = None
    if not errors:
        cleaned = {
            "title": title,
            "shop_name": shop_name,
            "location": location,
            "description": description,
            "original_price": original_price,
            "discounted_price": discounted_price,
            "quantity_available": quantity_available,
            "pickup_window": pickup_window,
            "pickup_period": pickup_period,
            "pickup_instructions": pickup_instructions,
            "image_url": image_url,
            "tag_ids": selected_tag_ids,
        }

    return cleaned, form_data, errors


@app.route("/post-surplus", methods=["GET", "POST"])
def post_surplus():
    """Allow logged-in vendors (or admins) to publish a new surplus food bag."""
    if not session.get("user_id"):
        flash("Please sign in as a Food Vendor to post surplus bags.", "warning")
        return redirect(url_for("login"))

    if session.get("user_role") not in ("vendor", "admin"):
        flash("Only registered Food Vendors can post surplus listings.", "danger")
        return redirect(url_for("index"))

    conn = get_db_connection()
    all_tags = conn.execute("SELECT id, name, slug FROM dietary_tags ORDER BY name ASC").fetchall()

    if request.method == "POST":
        cleaned, form_data, errors = _validate_surplus_form(request.form, is_edit=False)
        if errors:
            conn.close()
            for err in errors:
                flash(err, "danger")
            return render_template(
                "surplus_form.html",
                all_tags=all_tags,
                form_data=form_data,
                is_edit=False,
            )

        cursor = conn.execute(
            """
            INSERT INTO food_bags (
                vendor_id, title, shop_name, location, description,
                original_price, discounted_price, quantity_available,
                pickup_window, pickup_period, pickup_instructions, image_url, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'approved')
            """,
            (
                session["user_id"],
                cleaned["title"],
                cleaned["shop_name"],
                cleaned["location"],
                cleaned["description"],
                cleaned["original_price"],
                cleaned["discounted_price"],
                cleaned["quantity_available"],
                cleaned["pickup_window"],
                cleaned["pickup_period"],
                cleaned["pickup_instructions"],
                cleaned["image_url"],
            ),
        )
        bag_id = cursor.lastrowid
        for tag_id in cleaned["tag_ids"]:
            conn.execute(
                "INSERT OR IGNORE INTO food_bag_tags (food_bag_id, tag_id) VALUES (?, ?)",
                (bag_id, tag_id),
            )
        conn.commit()
        conn.close()

        flash("Surplus food bag published successfully!", "success")
        return redirect(url_for("bag_detail", bag_id=bag_id))

    conn.close()
    default_form = {
        "shop_name": session.get("user_name", ""),
        "pickup_period": "evening",
        "quantity_available": 3,
        "tag_ids": [],
    }
    return render_template("surplus_form.html", all_tags=all_tags, form_data=default_form, is_edit=False)


@app.route("/edit-surplus/<int:bag_id>", methods=["GET", "POST"])
def edit_surplus(bag_id):
    """Allow the owning vendor (or admin) to edit an existing surplus food bag."""
    if not session.get("user_id"):
        flash("Please sign in to edit surplus listings.", "warning")
        return redirect(url_for("login"))

    conn = get_db_connection()
    bag = conn.execute(
        "SELECT * FROM food_bags WHERE id = ? AND status != 'removed'",
        (bag_id,),
    ).fetchone()

    if bag is None:
        conn.close()
        flash("Surplus food bag not found.", "warning")
        return redirect(url_for("browse"))

    if session.get("user_role") != "admin" and bag["vendor_id"] != session["user_id"]:
        conn.close()
        flash("You do not have permission to edit this listing.", "danger")
        return redirect(url_for("bag_detail", bag_id=bag_id))

    all_tags = conn.execute("SELECT id, name, slug FROM dietary_tags ORDER BY name ASC").fetchall()

    if request.method == "POST":
        cleaned, form_data, errors = _validate_surplus_form(request.form, is_edit=True)
        if errors:
            conn.close()
            for err in errors:
                flash(err, "danger")
            return render_template(
                "surplus_form.html",
                all_tags=all_tags,
                form_data=form_data,
                is_edit=True,
                bag_id=bag_id,
            )

        conn.execute(
            """
            UPDATE food_bags
            SET title = ?, shop_name = ?, location = ?, description = ?,
                original_price = ?, discounted_price = ?, quantity_available = ?,
                pickup_window = ?, pickup_period = ?, pickup_instructions = ?, image_url = ?
            WHERE id = ?
            """,
            (
                cleaned["title"],
                cleaned["shop_name"],
                cleaned["location"],
                cleaned["description"],
                cleaned["original_price"],
                cleaned["discounted_price"],
                cleaned["quantity_available"],
                cleaned["pickup_window"],
                cleaned["pickup_period"],
                cleaned["pickup_instructions"],
                cleaned["image_url"],
                bag_id,
            ),
        )
        conn.execute("DELETE FROM food_bag_tags WHERE food_bag_id = ?", (bag_id,))
        for tag_id in cleaned["tag_ids"]:
            conn.execute(
                "INSERT OR IGNORE INTO food_bag_tags (food_bag_id, tag_id) VALUES (?, ?)",
                (bag_id, tag_id),
            )
        conn.commit()
        conn.close()

        flash("Surplus food bag updated successfully!", "success")
        return redirect(url_for("bag_detail", bag_id=bag_id))

    existing_tag_ids = [
        row["tag_id"]
        for row in conn.execute(
            "SELECT tag_id FROM food_bag_tags WHERE food_bag_id = ?", (bag_id,)
        ).fetchall()
    ]
    conn.close()

    form_data = {
        "title": bag["title"],
        "shop_name": bag["shop_name"],
        "location": bag["location"],
        "description": bag["description"],
        "original_price": f"{bag['original_price']:.2f}",
        "discounted_price": f"{bag['discounted_price']:.2f}",
        "quantity_available": bag["quantity_available"],
        "pickup_window": bag["pickup_window"],
        "pickup_period": bag["pickup_period"],
        "pickup_instructions": bag["pickup_instructions"],
        "image_url": bag["image_url"] or "",
        "tag_ids": existing_tag_ids,
    }
    return render_template(
        "surplus_form.html",
        all_tags=all_tags,
        form_data=form_data,
        is_edit=True,
        bag_id=bag_id,
    )


def _generate_reservation_code(conn):
    """Return a unique short reservation code such as SB-4821."""
    for _ in range(25):
        code = f"SB-{random.randint(1000, 9999)}"
        exists = conn.execute(
            "SELECT 1 FROM reservations WHERE reservation_code = ?", (code,)
        ).fetchone()
        if not exists:
            return code
    return f"SB-{random.randint(10000, 99999)}"


@app.route("/reserve/<int:bag_id>", methods=["POST"])
def reserve_bag(bag_id):
    """Validate available stock, create a reservation, and decrement bag quantity."""
    if not session.get("user_id"):
        flash("Please sign in to reserve a surplus food bag.", "warning")
        return redirect(url_for("login"))

    raw_qty = request.form.get("quantity", "1").strip()
    pickup_name = request.form.get("pickup_name", "").strip() or session.get("user_name", "")
    pickup_phone = request.form.get("pickup_phone", "").strip()

    try:
        quantity = int(raw_qty)
    except ValueError:
        flash("Please select a valid reservation quantity.", "danger")
        return redirect(url_for("bag_detail", bag_id=bag_id))

    if quantity < 1:
        flash("Reservation quantity must be at least 1.", "danger")
        return redirect(url_for("bag_detail", bag_id=bag_id))

    if len(pickup_name) < 2:
        flash("Please enter a valid name for pickup.", "danger")
        return redirect(url_for("bag_detail", bag_id=bag_id))

    conn = get_db_connection()
    bag = conn.execute(
        "SELECT id, vendor_id, title, discounted_price, quantity_available, status FROM food_bags WHERE id = ?",
        (bag_id,),
    ).fetchone()

    if bag is None or bag["status"] != "approved":
        conn.close()
        flash("This surplus food bag is no longer available.", "warning")
        return redirect(url_for("browse"))

    # Atomic stock check and decrement to prevent overselling
    updated = conn.execute(
        """
        UPDATE food_bags
        SET quantity_available = quantity_available - ?
        WHERE id = ? AND status = 'approved' AND quantity_available >= ?
        """,
        (quantity, bag_id, quantity),
    )
    if updated.rowcount != 1:
        conn.rollback()
        conn.close()
        flash(
            f"Sorry, only {bag['quantity_available']} bag(s) remaining. Please adjust your quantity.",
            "danger",
        )
        return redirect(url_for("bag_detail", bag_id=bag_id))

    total_price = round(bag["discounted_price"] * quantity, 2)
    code = _generate_reservation_code(conn)
    cursor = conn.execute(
        """
        INSERT INTO reservations (
            reservation_code, user_id, food_bag_id, quantity,
            total_price, pickup_name, pickup_phone, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'Reserved')
        """,
        (code, session["user_id"], bag_id, quantity, total_price, pickup_name, pickup_phone),
    )
    reservation_id = cursor.lastrowid

    _create_notification(
        conn,
        session["user_id"],
        "Reservation Confirmed",
        f"Order #{code} for {quantity}x {bag['title']} (£{total_price:.2f}) has been reserved.",
        alert_type="success",
        reservation_id=reservation_id,
    )
    if bag["vendor_id"] != session["user_id"]:
        _create_notification(
            conn,
            bag["vendor_id"],
            "New Customer Order",
            f"{pickup_name} reserved {quantity}x {bag['title']} (Order #{code}, £{total_price:.2f}).",
            alert_type="info",
            reservation_id=reservation_id,
        )

    conn.commit()
    conn.close()

    flash(
        f"Order confirmed! Pickup code #{code} for {quantity}x {bag['title']} (£{total_price:.2f}). Notification sent.",
        "success",
    )
    return redirect(url_for("dashboard"))


@app.route("/dashboard")
def dashboard():
    """Render the User & Vendor Dashboard with reservations and surplus listings tabs."""
    if not session.get("user_id"):
        flash("Please sign in to access your dashboard.", "warning")
        return redirect(url_for("login"))

    user_id = session["user_id"]
    user_role = session.get("user_role", "customer")
    is_vendor_or_admin = user_role in ("vendor", "admin")

    conn = get_db_connection()
    my_reservations = conn.execute(
        """
        SELECT
            r.*,
            fb.title AS bag_title,
            fb.shop_name,
            fb.pickup_window,
            fb.location,
            fb.description AS bag_description,
            fb.pickup_instructions,
            fb.discounted_price,
            fb.original_price,
            fb.image_url
        FROM reservations r
        JOIN food_bags fb ON r.food_bag_id = fb.id
        WHERE r.user_id = ?
        ORDER BY r.created_at DESC, r.id DESC
        """,
        (user_id,),
    ).fetchall()

    my_listings = []
    incoming_reservations = []
    if is_vendor_or_admin:
        if user_role == "admin":
            my_listings = conn.execute(
                """
                SELECT
                    fb.*,
                    COUNT(r.id) AS reservation_count
                FROM food_bags fb
                LEFT JOIN reservations r ON fb.id = r.food_bag_id
                WHERE fb.status != 'removed'
                GROUP BY fb.id
                ORDER BY fb.created_at DESC, fb.id DESC
                """
            ).fetchall()
            incoming_reservations = conn.execute(
                """
                SELECT
                    r.*,
                    fb.title AS bag_title,
                    fb.shop_name,
                    fb.pickup_window,
                    u.full_name AS customer_name,
                    u.email AS customer_email
                FROM reservations r
                JOIN food_bags fb ON r.food_bag_id = fb.id
                JOIN users u ON r.user_id = u.id
                ORDER BY r.created_at DESC, r.id DESC
                """
            ).fetchall()
        else:
            my_listings = conn.execute(
                """
                SELECT
                    fb.*,
                    COUNT(r.id) AS reservation_count
                FROM food_bags fb
                LEFT JOIN reservations r ON fb.id = r.food_bag_id
                WHERE fb.vendor_id = ? AND fb.status != 'removed'
                GROUP BY fb.id
                ORDER BY fb.created_at DESC, fb.id DESC
                """,
                (user_id,),
            ).fetchall()
            incoming_reservations = conn.execute(
                """
                SELECT
                    r.*,
                    fb.title AS bag_title,
                    fb.shop_name,
                    fb.pickup_window,
                    u.full_name AS customer_name,
                    u.email AS customer_email
                FROM reservations r
                JOIN food_bags fb ON r.food_bag_id = fb.id
                JOIN users u ON r.user_id = u.id
                WHERE fb.vendor_id = ?
                ORDER BY r.created_at DESC, r.id DESC
                """,
                (user_id,),
            ).fetchall()

    conn.close()

    requested_tab = request.args.get("tab", "").strip()
    active_tab = requested_tab if requested_tab in ("reservations", "listings") else "reservations"
    if not is_vendor_or_admin:
        active_tab = "reservations"

    return render_template(
        "dashboard.html",
        my_reservations=my_reservations,
        my_listings=my_listings,
        incoming_reservations=incoming_reservations,
        is_vendor_or_admin=is_vendor_or_admin,
        active_tab=active_tab,
    )


@app.route("/reservation/<int:reservation_id>/cancel", methods=["POST"])
def cancel_reservation(reservation_id):
    """Allow a customer (or admin) to cancel their own reserved order with a reason and restore stock."""
    if not session.get("user_id"):
        flash("Please sign in to cancel a reservation.", "warning")
        return redirect(url_for("login"))

    cancel_reason = request.form.get("cancel_reason", "").strip()
    if len(cancel_reason) < 3:
        flash("Please provide a short reason for cancelling this order (at least 3 characters).", "danger")
        return redirect(url_for("dashboard"))

    conn = get_db_connection()
    row = conn.execute(
        """
        SELECT r.*, fb.vendor_id, fb.title AS bag_title
        FROM reservations r
        JOIN food_bags fb ON r.food_bag_id = fb.id
        WHERE r.id = ?
        """,
        (reservation_id,),
    ).fetchone()

    if row is None:
        conn.close()
        flash("Reservation not found.", "warning")
        return redirect(url_for("dashboard"))

    if session.get("user_role") != "admin" and row["user_id"] != session["user_id"]:
        conn.close()
        flash("You do not have permission to cancel this order.", "danger")
        return redirect(url_for("dashboard"))

    if row["status"] != "Reserved":
        conn.close()
        flash(f"Order #{row['reservation_code']} cannot be cancelled because it is {row['status']}.", "warning")
        return redirect(url_for("dashboard"))

    conn.execute(
        "UPDATE food_bags SET quantity_available = quantity_available + ? WHERE id = ?",
        (row["quantity"], row["food_bag_id"]),
    )
    conn.execute(
        "UPDATE reservations SET status = 'Cancelled', cancel_reason = ? WHERE id = ?",
        (cancel_reason, reservation_id),
    )

    _create_notification(
        conn,
        row["user_id"],
        "Order Cancelled",
        f"You cancelled order #{row['reservation_code']} ({row['quantity']}x {row['bag_title']}). Reason: {cancel_reason}",
        alert_type="warning",
        reservation_id=reservation_id,
    )
    if row["vendor_id"] != row["user_id"]:
        _create_notification(
            conn,
            row["vendor_id"],
            "Customer Cancelled Order",
            f"{row['pickup_name'] or 'Customer'} cancelled order #{row['reservation_code']} ({row['quantity']}x {row['bag_title']}). Reason: {cancel_reason}. Stock restored.",
            alert_type="warning",
            reservation_id=reservation_id,
        )

    conn.commit()
    conn.close()

    flash(
        f"Alert: Order #{row['reservation_code']} ({row['bag_title']}) cancelled. Reason: {cancel_reason}",
        "warning",
    )
    return redirect(url_for("dashboard"))


@app.route("/reservation/<int:reservation_id>/status", methods=["POST"])
def update_reservation_status(reservation_id):
    """Allow the owning vendor or admin to update a reservation's status."""
    if not session.get("user_id"):
        flash("Please sign in to manage reservations.", "warning")
        return redirect(url_for("login"))

    new_status = request.form.get("status", "").strip()
    cancel_reason = request.form.get("cancel_reason", "").strip()
    if new_status not in ("Reserved", "Collected", "Cancelled"):
        flash("Invalid reservation status selected.", "danger")
        return redirect(url_for("dashboard", tab="listings"))

    if new_status == "Cancelled" and len(cancel_reason) < 3:
        flash("Please provide a short cancellation reason (at least 3 characters).", "danger")
        return redirect(url_for("dashboard", tab="listings"))

    conn = get_db_connection()
    row = conn.execute(
        """
        SELECT r.*, fb.vendor_id, fb.title AS bag_title
        FROM reservations r
        JOIN food_bags fb ON r.food_bag_id = fb.id
        WHERE r.id = ?
        """,
        (reservation_id,),
    ).fetchone()

    if row is None:
        conn.close()
        flash("Reservation not found.", "warning")
        return redirect(url_for("dashboard", tab="listings"))

    if session.get("user_role") != "admin" and row["vendor_id"] != session["user_id"]:
        conn.close()
        flash("You do not have permission to update this reservation.", "danger")
        return redirect(url_for("dashboard"))

    old_status = row["status"]
    if old_status != new_status:
        if old_status != "Cancelled" and new_status == "Cancelled":
            conn.execute(
                "UPDATE food_bags SET quantity_available = quantity_available + ? WHERE id = ?",
                (row["quantity"], row["food_bag_id"]),
            )
        elif old_status == "Cancelled" and new_status in ("Reserved", "Collected"):
            dec = conn.execute(
                "UPDATE food_bags SET quantity_available = quantity_available - ? WHERE id = ? AND quantity_available >= ?",
                (row["quantity"], row["food_bag_id"], row["quantity"]),
            )
            if dec.rowcount != 1:
                conn.rollback()
                conn.close()
                flash("Not enough stock remaining to reopen this cancelled reservation.", "danger")
                return redirect(url_for("dashboard", tab="listings"))

        updated_reason = cancel_reason if new_status == "Cancelled" else ""
        conn.execute(
            "UPDATE reservations SET status = ?, cancel_reason = ? WHERE id = ?",
            (new_status, updated_reason, reservation_id),
        )

        if new_status == "Cancelled":
            _create_notification(
                conn,
                row["user_id"],
                "Order Cancelled by Shop",
                f"Order #{row['reservation_code']} ({row['bag_title']}) was cancelled by the shop. Reason: {cancel_reason}",
                alert_type="danger",
                reservation_id=reservation_id,
            )
            _create_notification(
                conn,
                row["vendor_id"],
                "Order Cancelled",
                f"You cancelled order #{row['reservation_code']} ({row['bag_title']}). Reason: {cancel_reason}. {row['quantity']}x bag(s) returned to stock.",
                alert_type="warning",
                reservation_id=reservation_id,
            )
            flash_msg = f"Alert: Order #{row['reservation_code']} cancelled. Reason: {cancel_reason}"
            flash_cat = "warning"
        elif new_status == "Collected":
            _create_notification(
                conn,
                row["user_id"],
                "Order Collected",
                f"Order #{row['reservation_code']} ({row['bag_title']}) is marked Collected. Enjoy your meal!",
                alert_type="success",
                reservation_id=reservation_id,
            )
            flash_msg = f"Order #{row['reservation_code']} marked as Collected. Customer notified."
            flash_cat = "success"
        else:
            _create_notification(
                conn,
                row["user_id"],
                "Order Status Updated",
                f"Order #{row['reservation_code']} ({row['bag_title']}) status was updated to Reserved.",
                alert_type="info",
                reservation_id=reservation_id,
            )
            flash_msg = f"Order #{row['reservation_code']} updated to Reserved."
            flash_cat = "info"

        conn.commit()
        flash(flash_msg, flash_cat)

    conn.close()
    return redirect(url_for("dashboard", tab="listings"))


@app.route("/delete-surplus/<int:bag_id>", methods=["POST"])
def delete_surplus(bag_id):
    """Soft-delete a vendor's surplus listing so reservation history remains intact."""
    if not session.get("user_id"):
        flash("Please sign in to manage surplus listings.", "warning")
        return redirect(url_for("login"))

    conn = get_db_connection()
    bag = conn.execute("SELECT id, title, vendor_id FROM food_bags WHERE id = ?", (bag_id,)).fetchone()

    if bag is None:
        conn.close()
        flash("Surplus listing not found.", "warning")
        return redirect(url_for("dashboard", tab="listings"))

    if session.get("user_role") != "admin" and bag["vendor_id"] != session["user_id"]:
        conn.close()
        flash("You do not have permission to delete this listing.", "danger")
        return redirect(url_for("dashboard"))

    conn.execute("UPDATE food_bags SET status = 'removed' WHERE id = ?", (bag_id,))
    _create_notification(
        conn,
        session["user_id"],
        "Surplus Listing Removed",
        f"Your surplus listing '{bag['title']}' was removed from the marketplace.",
        alert_type="warning",
    )
    conn.commit()
    conn.close()

    flash(f"Alert: Listing '{bag['title']}' has been removed.", "warning")
    return redirect(url_for("dashboard", tab="listings"))


@app.route("/notifications")
def notifications_page():
    """Render the user's in-app notification center with Unread and Read tabs."""
    if not session.get("user_id"):
        flash("Please sign in to view your notifications.", "warning")
        return redirect(url_for("login"))

    conn = get_db_connection()
    items = conn.execute(
        """
        SELECT
            n.*,
            r.reservation_code,
            r.quantity AS order_qty,
            r.total_price,
            r.status AS order_status,
            r.cancel_reason,
            fb.title AS bag_title,
            fb.shop_name,
            fb.pickup_window,
            fb.location
        FROM notifications n
        LEFT JOIN reservations r ON n.reservation_id = r.id
        LEFT JOIN food_bags fb ON r.food_bag_id = fb.id
        WHERE n.user_id = ?
        ORDER BY n.created_at DESC, n.id DESC
        """,
        (session["user_id"],),
    ).fetchall()
    conn.close()

    unread_notifications = [item for item in items if item["is_read"] == 0]
    read_notifications = [item for item in items if item["is_read"] == 1]

    requested_tab = request.args.get("tab", "").strip().lower()
    active_tab = requested_tab if requested_tab in ("unread", "read") else "unread"

    return render_template(
        "notifications.html",
        unread_notifications=unread_notifications,
        read_notifications=read_notifications,
        active_tab=active_tab,
    )


@app.route("/notifications/<int:notif_id>/read", methods=["POST"])
def mark_notification_read(notif_id):
    """Mark a single notification as read."""
    if not session.get("user_id"):
        return redirect(url_for("login"))

    conn = get_db_connection()
    conn.execute(
        "UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?",
        (notif_id, session["user_id"]),
    )
    conn.commit()
    conn.close()
    return redirect(url_for("notifications_page", tab="unread"))


@app.route("/notifications/read-all", methods=["POST"])
def mark_all_notifications_read():
    """Mark all notifications for the current user as read."""
    if not session.get("user_id"):
        return redirect(url_for("login"))

    conn = get_db_connection()
    conn.execute(
        "UPDATE notifications SET is_read = 1 WHERE user_id = ? AND is_read = 0",
        (session["user_id"],),
    )
    conn.commit()
    conn.close()
    flash("All notifications marked as read.", "info")
    return redirect(url_for("notifications_page", tab="read"))


@app.route("/admin")
def admin_panel():
    """Render the Admin Panel with marketplace metrics and listing moderation queue."""
    if not session.get("user_id"):
        flash("Please sign in as an administrator to access the Admin Panel.", "warning")
        return redirect(url_for("login"))

    if session.get("user_role") != "admin":
        flash("Administrator access is required to view this page.", "danger")
        return redirect(url_for("index"))

    conn = get_db_connection()
    total_users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    total_vendors = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'vendor'").fetchone()[0]
    active_listings = conn.execute("SELECT COUNT(*) FROM food_bags WHERE status = 'approved'").fetchone()[0]
    pending_listings = conn.execute("SELECT COUNT(*) FROM food_bags WHERE status = 'pending'").fetchone()[0]
    total_reservations = conn.execute("SELECT COUNT(*) FROM reservations").fetchone()[0]
    collected_reservations = conn.execute(
        "SELECT COUNT(*) FROM reservations WHERE status = 'Collected'"
    ).fetchone()[0]
    non_cancelled_reservations = conn.execute(
        "SELECT COUNT(*) FROM reservations WHERE status != 'Cancelled'"
    ).fetchone()[0]

    completion_rate = (
        round((collected_reservations / non_cancelled_reservations) * 100)
        if non_cancelled_reservations > 0
        else 0
    )

    listings = conn.execute(
        """
        SELECT fb.*, u.full_name AS vendor_name
        FROM food_bags fb
        JOIN users u ON fb.vendor_id = u.id
        ORDER BY CASE fb.status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END,
                 fb.created_at DESC, fb.id DESC
        """
    ).fetchall()

    users_list = conn.execute(
        "SELECT id, full_name, email, role, created_at FROM users ORDER BY created_at DESC, id DESC"
    ).fetchall()
    conn.close()

    stats = {
        "total_users": total_users,
        "total_vendors": total_vendors,
        "active_listings": active_listings,
        "pending_listings": pending_listings,
        "total_reservations": total_reservations,
        "completion_rate": completion_rate,
    }
    return render_template("admin.html", stats=stats, listings=listings, users_list=users_list)


@app.route("/admin/listing/<int:bag_id>/approve", methods=["POST"])
def admin_approve_listing(bag_id):
    """Approve a surplus listing for display in the marketplace."""
    if session.get("user_role") != "admin":
        flash("Administrator access is required for this action.", "danger")
        return redirect(url_for("index"))

    conn = get_db_connection()
    conn.execute("UPDATE food_bags SET status = 'approved' WHERE id = ?", (bag_id,))
    conn.commit()
    conn.close()

    flash("Listing approved and published to the marketplace.", "success")
    return redirect(url_for("admin_panel"))


@app.route("/admin/listing/<int:bag_id>/remove", methods=["POST"])
def admin_remove_listing(bag_id):
    """Remove a surplus listing from the marketplace moderation queue."""
    if session.get("user_role") != "admin":
        flash("Administrator access is required for this action.", "danger")
        return redirect(url_for("index"))

    conn = get_db_connection()
    conn.execute("UPDATE food_bags SET status = 'removed' WHERE id = ?", (bag_id,))
    conn.commit()
    conn.close()

    flash("Listing removed from the marketplace.", "warning")
    return redirect(url_for("admin_panel"))


@app.route("/export-csv")
def export_csv():
    """Export vendor surplus listings or reservations as a downloadable CSV file."""
    if not session.get("user_id"):
        flash("Please sign in to export CSV reports.", "warning")
        return redirect(url_for("login"))

    user_role = session.get("user_role", "customer")
    if user_role not in ("vendor", "admin"):
        flash("CSV exports are available to Food Vendors and Administrators.", "danger")
        return redirect(url_for("dashboard"))

    export_type = request.args.get("type", "listings").strip().lower()
    output = io.StringIO()
    writer = csv.writer(output)
    conn = get_db_connection()

    if export_type == "reservations":
        writer.writerow([
            "Reservation Code",
            "Surplus Bag",
            "Shop Name",
            "Customer Name",
            "Customer Email",
            "Pickup Name",
            "Pickup Phone",
            "Quantity",
            "Total Price (GBP)",
            "Status",
            "Created At",
        ])
        if user_role == "admin":
            rows = conn.execute(
                """
                SELECT r.reservation_code, fb.title, fb.shop_name, u.full_name, u.email,
                       r.pickup_name, r.pickup_phone, r.quantity, r.total_price, r.status, r.created_at
                FROM reservations r
                JOIN food_bags fb ON r.food_bag_id = fb.id
                JOIN users u ON r.user_id = u.id
                ORDER BY r.created_at DESC
                """
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT r.reservation_code, fb.title, fb.shop_name, u.full_name, u.email,
                       r.pickup_name, r.pickup_phone, r.quantity, r.total_price, r.status, r.created_at
                FROM reservations r
                JOIN food_bags fb ON r.food_bag_id = fb.id
                JOIN users u ON r.user_id = u.id
                WHERE fb.vendor_id = ?
                ORDER BY r.created_at DESC
                """,
                (session["user_id"],),
            ).fetchall()
        for row in rows:
            writer.writerow(list(row))
        filename = "surplusbite_reservations.csv"
    else:
        writer.writerow([
            "ID",
            "Title",
            "Shop Name",
            "Location",
            "Original Price (GBP)",
            "Discounted Price (GBP)",
            "Quantity Available",
            "Pickup Window",
            "Pickup Period",
            "Status",
            "Created At",
        ])
        if user_role == "admin":
            rows = conn.execute(
                """
                SELECT id, title, shop_name, location, original_price, discounted_price,
                       quantity_available, pickup_window, pickup_period, status, created_at
                FROM food_bags
                ORDER BY created_at DESC
                """
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, title, shop_name, location, original_price, discounted_price,
                       quantity_available, pickup_window, pickup_period, status, created_at
                FROM food_bags
                WHERE vendor_id = ?
                ORDER BY created_at DESC
                """,
                (session["user_id"],),
            ).fetchall()
        for row in rows:
            writer.writerow(list(row))
        filename = "surplusbite_listings.csv"

    conn.close()
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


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
