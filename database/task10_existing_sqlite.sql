-- UPAY BICARES Task 10: run once on an existing SQLite database after taking a backup.
CREATE TABLE IF NOT EXISTS core_companysettings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_name VARCHAR(160) NOT NULL DEFAULT 'UPAY BICARES PVT LTD',
    tagline VARCHAR(200) NOT NULL DEFAULT 'Small Support • Brighter Tomorrow',
    logo VARCHAR(100) NOT NULL DEFAULT '',
    updated_at DATETIME NOT NULL
);
INSERT OR IGNORE INTO core_companysettings (id, company_name, tagline, logo, updated_at)
VALUES (1, 'UPAY BICARES PVT LTD', 'Small Support • Brighter Tomorrow', '', CURRENT_TIMESTAMP);
