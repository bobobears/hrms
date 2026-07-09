#!/usr/bin/env python3
"""初始化 SQLite 数据库 — 员工档案表 + 用户表"""
import sqlite3
import os
import hashlib

DB_PATH = os.path.join(os.path.dirname(__file__), "hrms.db")

SCHEMA = """
-- 员工档案表
CREATE TABLE IF NOT EXISTS employees (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id     TEXT UNIQUE NOT NULL,
    name            TEXT NOT NULL,
    gender          TEXT NOT NULL,
    birth_date      TEXT NOT NULL,
    id_card         TEXT,
    phone           TEXT NOT NULL,
    email           TEXT,
    department      TEXT NOT NULL,
    position        TEXT NOT NULL,
    hire_date       TEXT NOT NULL,
    employment_type TEXT NOT NULL,
    political_status TEXT,
    party_date      TEXT,
    education       TEXT,
    school          TEXT,
    major           TEXT,
    qualification   TEXT,
    practice_cert_no    TEXT,
    register_cert_no    TEXT,
    practice_scope      TEXT,
    emergency_contact TEXT,
    emergency_phone TEXT,
    status          TEXT NOT NULL DEFAULT '在职',
    resign_date     TEXT,
    resign_reason   TEXT,
    remarks         TEXT,
    bank_name       TEXT,
    branch_name     TEXT,
    card_number     TEXT,
    cardholder      TEXT,
    card_effective_date TEXT,
    contract_type TEXT DEFAULT NULL,
    admin_dept TEXT DEFAULT '',
    admin_position TEXT DEFAULT '',
    admin_level TEXT DEFAULT '',
    tech_dept TEXT DEFAULT '',
    tech_position TEXT DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- 用户表
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    username    TEXT UNIQUE NOT NULL,
    password    TEXT NOT NULL,          -- SHA256 哈希
    display_name TEXT NOT NULL DEFAULT '',
    role        TEXT NOT NULL DEFAULT 'viewer',  -- admin / editor / viewer
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)

    # 种子：创建内置超级管理员 admin，如不存在
    cur = conn.execute("SELECT COUNT(*) FROM users WHERE username='admin'")
    if cur.fetchone()[0] == 0:
        pw_hash = hashlib.sha256("admin123".encode()).hexdigest()
        conn.execute(
            "INSERT INTO users (username, password, display_name, role) VALUES (?, ?, ?, ?)",
            ("admin", pw_hash, "系统管理员", "admin")
        )
        conn.commit()
        print("✅ 默认管理员已创建: admin / admin123")

    conn.commit()
    conn.close()
    print(f"✅ 数据库初始化完成: {DB_PATH}")

if __name__ == "__main__":
    init_db()
