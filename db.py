import os
import sqlite3
from werkzeug.security import generate_password_hash

DATABASE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "foodrescue.db")
SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")


def get_db_connection():
    """Return a SQLite connection with row_factory set to sqlite3.Row."""
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db():
    """Initialize the database using schema.sql and seed default accounts if empty."""
    conn = get_db_connection()
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())

    # Seed default admin, demo customer, and vendor if no users exist
    existing = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if existing == 0:
        conn.execute(
            "INSERT INTO users (full_name, email, password_hash, role) VALUES (?, ?, ?, ?)",
            ("FoodRescue Admin", "admin@foodrescue.co.uk", generate_password_hash("Admin123!"), "admin"),
        )
        conn.execute(
            "INSERT INTO users (full_name, email, password_hash, role) VALUES (?, ?, ?, ?)",
            ("Demo Customer", "customer@foodrescue.co.uk", generate_password_hash("Customer123!"), "customer"),
        )
        conn.execute(
            "INSERT INTO users (full_name, email, password_hash, role) VALUES (?, ?, ?, ?)",
            ("Green Bakery Vendor", "vendor@foodrescue.co.uk", generate_password_hash("Vendor123!"), "vendor"),
        )
        conn.commit()

    # Seed dietary tags if empty
    tag_count = conn.execute("SELECT COUNT(*) FROM dietary_tags").fetchone()[0]
    if tag_count == 0:
        tags = [
            ("Vegan", "vegan"),
            ("Halal", "halal"),
            ("Gluten-Free", "gluten-free"),
            ("Vegetarian", "vegetarian"),
            ("Dairy-Free", "dairy-free"),
        ]
        conn.executemany(
            "INSERT INTO dietary_tags (name, slug) VALUES (?, ?)",
            tags,
        )
        conn.commit()

    # Seed sample surplus food bags and M:N tag mappings if empty
    bag_count = conn.execute("SELECT COUNT(*) FROM food_bags").fetchone()[0]
    if bag_count == 0:
        vendor_row = conn.execute(
            "SELECT id FROM users WHERE role = 'vendor' ORDER BY id ASC LIMIT 1"
        ).fetchone()
        vendor_id = vendor_row["id"] if vendor_row else 1

        sample_bags = [
            (
                vendor_id,
                "Artisan Pastry Surprise Bag",
                "Hearthstone Bakery",
                "214 Maplewood Ave, Downtown",
                "Each surprise bag includes a curated assortment of 4-6 freshly baked morning pastries, such as butter croissants, almond danishes, pain au chocolat, or a half-loaf of country sourdough.",
                18.00,
                5.99,
                3,
                "Today, 5:30 PM - 7:00 PM",
                "evening",
                "Enter through the main bakery door and show your reservation code at the side counter. Please bring a reusable tote bag if you have one.",
                "https://lh3.googleusercontent.com/aida/ALJJyrCLe1ITxTy47ZeizW9pdwwolRmQwCh1YA2s8wycJSOnPd9UkiWeOlZuaKLRODOgirztDwvc967zrpZVvPcycLzvkxAggvh1e9G4Lz-9aAy5DM8OT7V0ErahuaVlHENoGN1OV_izDdog2e4M51eK2LRGSzzpdPobb-73EUJRVGJMH7oDHU6WwB56bBDHqM_PB8r9d0gGFntQOS2PTpIrZd7096JaDfQ7Gpo-fEzHopfsRRoLguHNDg2plLQ10TA",
                "approved",
                ["vegetarian"],
            ),
            (
                vendor_id,
                "Harvest Vegan Grain Bowl Box",
                "Green Leaf Bistro",
                "88 High Street, City Centre",
                "Two freshly prepared plant-based grain bowls with roasted sweet potato, crispy chickpeas, kale, and tahini lemon dressing.",
                19.50,
                6.50,
                5,
                "Today, 6:00 PM - 7:30 PM",
                "evening",
                "Collect from the express pickup shelf near the front window. Mention SurplusBite upon arrival.",
                "https://lh3.googleusercontent.com/aida/ALJJyrDQgpN-Vgw0f6qQ7jYSRDPUpMa51w5Fg8KUcdRtHEDqntCdB9Qg7a1Cmh9HYCUz_eqb7wLBUbr__hcQKoNaWss6NXPFkWJR_LOWZf0pU6j1shT6p9lS2LyE-jUGgGTTIPpDBTEJVaw3EJZI-Aj4V4r4DuDPj7U5a46-8RKDm9iPgsO3vl7x0YKuAVp7kGZSiIHMVb_mRp9l6nYWp7SUrzXSzY2vJDXSmtqpvSIPwecrdxpr-91BK46-",
                "approved",
                ["vegan", "gluten-free"],
            ),
            (
                vendor_id,
                "Mediterranean Grill Dinner Bag",
                "Saffron & Cedar Grill",
                "42 Westgate Road, West End",
                "Generous dinner rescue box with charcoal-grilled chicken shawarma wraps, saffron basmati rice, and garlic herb dip.",
                24.00,
                7.99,
                2,
                "Today, 7:30 PM - 8:45 PM",
                "evening",
                "Ask for the kitchen pickup counter and present your reservation confirmation.",
                "https://lh3.googleusercontent.com/aida/ALJJyrDF--9DpUlB50UjHGDwKD74MhMzUaZ3LW0wPq60WH6mIAIHvfBINNGw6o_Go1D-heZso1S0TOXlo0ru-r9ch1qVwgyFhX84acUltd9rCHO6TwFw6Zla5RNBNbQtNIpjBr040DoZSQj0qkbvnKmwYT30fAVJOigxOPNmH-jf0tRG2777NzvtdGikZ931u0k3PrAWQV-bbm6pH7sD2_AqPX3fiF5ZJiLeqfIpRk1nJfmj9xfXj0Rj-Wg4tw",
                "approved",
                ["halal"],
            ),
            (
                vendor_id,
                "Quinoa & Squash Salad Pack",
                "Harvest Bowl Co.",
                "19 Orchard Lane, Downtown",
                "Light afternoon surplus pack containing two seasonal quinoa, roasted squash, and toasted pumpkin seed salad bowls.",
                15.00,
                4.99,
                4,
                "Today, 3:30 PM - 5:00 PM",
                "afternoon",
                "Pick up at the cashier desk before 5:00 PM.",
                "https://lh3.googleusercontent.com/aida/ALJJyrAjgmwK8RRLeXiKMVuX0sEK4aI61HjEWGFt2lt36opSSe6UM4C6g0-O8WMpWnfa3MpHjKxyI2eKGTThokmIO0a7IuehuKwd2-b9plJ_90tiD2P1v2ncHNabqo0Cq_n3yvIwnkpAFswyD_Bu5J7e139GJN-fSTt7aDexq1WfA2Ce3pEqQTtjRBPnYv05UNHtxSFslVwHoa1xd2GI7wLhYgn5wzWK0U_hjoPusoHoHJZxEtNi12JAtwttWWodHPlSFQ",
                "approved",
                ["gluten-free", "vegan"],
            ),
            (
                vendor_id,
                "Focaccia & Tart Cafe Box",
                "Cornerstone Cafe",
                "56 Station Road, Midtown",
                "Assortment of freshly pressed rosemary focaccia sandwiches and two seasonal fruit tarts baked earlier today.",
                16.50,
                5.49,
                6,
                "Today, 4:00 PM - 5:30 PM",
                "afternoon",
                "Ring the side cafe bell or speak to a barista at the pastry counter.",
                "https://lh3.googleusercontent.com/aida/ALJJyrDkyWzLuH9cw8r6dgeP9vv78qxiHMBGudfAHdJt8o-sPPo0DojIywhVkasSzloyID66w-6XFeNLHEOdt4TDpNSvH8yVfZfHQzUzVuz3UVq5pyk1JWuDP58iG7Kjhd2JxYYHeF7I4Y-5WgmDhboP5RgUcl_c42_f1Z5_UnY7X49Kpn5bJx4ZFnQgeo28Pj6SxSWYGxXxbxHyPvj7alj-f4IjakZrmFGbUuARnzBSG_7HJmu9bRbSGt-h",
                "approved",
                ["vegetarian"],
            ),
            (
                vendor_id,
                "Evening Sushi & Edamame Bento",
                "Sakura Market",
                "105 Arundel Street, City Centre",
                "Freshly rolled salmon and avocado maki platter paired with steamed sea-salt edamame and pickled ginger.",
                25.00,
                8.50,
                4,
                "Today, 7:00 PM - 8:30 PM",
                "evening",
                "Show your order at the sushi counter chilled display before closing.",
                "https://lh3.googleusercontent.com/aida/ALJJyrDZrSgY49Te3jQiLJ9sRQ-ryq92o1v-ELoX-ZyeRBQHW9jjMhsZSWgUXhAk6sdaMuTocCBFTae9qIO8lxyJ8k79eMswAATDxLMY-8c2koJdTyBrDqC-X96T6aYh-X0EIaWf1qcrdPdwSBZPCtnd74uyFVPZIv5v12B5t7M_dbk56GyhxMOBkI64dLYQRc2eX45ITx-x8oTT4wc9dVHIKZH00YeURp4os9W7azp2jbZEvN4Nk2ma1xER2uyD",
                "approved",
                ["gluten-free", "dairy-free"],
            ),
        ]

        tag_lookup = {
            row["slug"]: row["id"]
            for row in conn.execute("SELECT id, slug FROM dietary_tags").fetchall()
        }

        for bag in sample_bags:
            tag_slugs = bag[-1]
            cursor = conn.execute(
                """
                INSERT INTO food_bags (
                    vendor_id, title, shop_name, location, description,
                    original_price, discounted_price, quantity_available,
                    pickup_window, pickup_period, pickup_instructions, image_url, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                bag[:-1],
            )
            bag_id = cursor.lastrowid
            for slug in tag_slugs:
                if slug in tag_lookup:
                    conn.execute(
                        "INSERT INTO food_bag_tags (food_bag_id, tag_id) VALUES (?, ?)",
                        (bag_id, tag_lookup[slug]),
                    )
        conn.commit()
    conn.close()
