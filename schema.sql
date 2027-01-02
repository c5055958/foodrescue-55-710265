-- FoodRescue (SurplusBite) Database Schema
-- Person 1: Core users table

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('customer', 'vendor', 'admin')) DEFAULT 'customer',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Person 2: Surplus food bags, dietary tags, and many-to-many junction table

CREATE TABLE IF NOT EXISTS food_bags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vendor_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    shop_name TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT 'Downtown',
    description TEXT NOT NULL,
    original_price REAL NOT NULL CHECK (original_price > 0),
    discounted_price REAL NOT NULL CHECK (discounted_price > 0),
    quantity_available INTEGER NOT NULL CHECK (quantity_available >= 0),
    pickup_window TEXT NOT NULL,
    pickup_period TEXT NOT NULL CHECK (pickup_period IN ('afternoon', 'evening')) DEFAULT 'evening',
    pickup_instructions TEXT NOT NULL DEFAULT 'Show your reservation code at the counter during the pickup window.',
    image_url TEXT DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'removed')) DEFAULT 'approved',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (vendor_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS dietary_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    slug TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS food_bag_tags (
    food_bag_id INTEGER NOT NULL,
    tag_id INTEGER NOT NULL,
    PRIMARY KEY (food_bag_id, tag_id),
    FOREIGN KEY (food_bag_id) REFERENCES food_bags (id) ON DELETE CASCADE,
    FOREIGN KEY (tag_id) REFERENCES dietary_tags (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_food_bags_vendor_id ON food_bags (vendor_id);
CREATE INDEX IF NOT EXISTS idx_food_bags_status ON food_bags (status);
CREATE INDEX IF NOT EXISTS idx_food_bag_tags_tag_id ON food_bag_tags (tag_id);

-- Person 3: Reservations table linking users and surplus food bags

CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reservation_code TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    food_bag_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    total_price REAL NOT NULL CHECK (total_price >= 0),
    pickup_name TEXT NOT NULL DEFAULT '',
    pickup_phone TEXT DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('Reserved', 'Collected', 'Cancelled')) DEFAULT 'Reserved',
    cancel_reason TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (food_bag_id) REFERENCES food_bags (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_reservations_user_id ON reservations (user_id);
CREATE INDEX IF NOT EXISTS idx_reservations_food_bag_id ON reservations (food_bag_id);
CREATE INDEX IF NOT EXISTS idx_reservations_status ON reservations (status);

-- Person 3: User & vendor notifications table

CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    reservation_id INTEGER,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    alert_type TEXT NOT NULL CHECK (alert_type IN ('info', 'success', 'warning', 'danger')) DEFAULT 'info',
    is_read INTEGER NOT NULL CHECK (is_read IN (0, 1)) DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (reservation_id) REFERENCES reservations (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_notifications_user_id ON notifications (user_id);
CREATE INDEX IF NOT EXISTS idx_notifications_is_read ON notifications (is_read);
