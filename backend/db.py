from contextlib import contextmanager
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import sqlite3


DB_PATH = Path(__file__).parent / "claims.db"
POLICIES_JSON_PATH = Path(__file__).parent / "policies.json"

DEFAULT_POLICY_OWNERS = {
    "POL-VEH-1042": "aarav",
    "POL-VEH-2088": "priya",
    "POL-HLT-3190": "rohan",
    "POL-VEH-9999": "aarav",
}


def hash_password(password: str) -> str:
    """Hash passwords using SHA-256 with a fixed application salt for demo auth."""
    return hashlib.sha256(f"smartclaim::{password}".encode("utf-8")).hexdigest()


@contextmanager
def get_connection(db_path: Path = DB_PATH):
    """Open, commit/rollback, and cleanly close a SQLite connection."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db(db_path: Path = DB_PATH) -> None:
    """Create relational tables, apply column migrations, and seed demo users/policies."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                total_claims INTEGER NOT NULL DEFAULT 0,
                settled_claims INTEGER NOT NULL DEFAULT 0,
                total_payout_received INTEGER NOT NULL DEFAULT 0,
                last_claim_at TEXT,
                created_at TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS policies (
                policy_id TEXT PRIMARY KEY,
                owner_username TEXT NOT NULL,
                holder_name TEXT NOT NULL,
                claim_category TEXT NOT NULL,
                plan_name TEXT NOT NULL,
                status TEXT NOT NULL,
                valid_from TEXT NOT NULL,
                valid_to TEXT NOT NULL,
                coverage_limit INTEGER NOT NULL,
                deductible INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS claims (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                claim_code TEXT UNIQUE NOT NULL,
                created_at TEXT NOT NULL,
                policy_id TEXT NOT NULL,
                submitted_by TEXT NOT NULL DEFAULT 'aarav',
                holder_name TEXT NOT NULL DEFAULT 'Walk-in Customer',
                coverage_limit INTEGER NOT NULL,
                deductible INTEGER NOT NULL DEFAULT 0,
                claim_category TEXT NOT NULL,
                raw_text TEXT NOT NULL,
                ai_engine TEXT NOT NULL,
                claim_summary TEXT NOT NULL,
                damage_or_issue TEXT NOT NULL,
                estimated_cost TEXT NOT NULL,
                parsed_cost_value INTEGER,
                net_payout_estimate INTEGER,
                approved_payout INTEGER,
                settled_at TEXT,
                incident_date TEXT NOT NULL,
                completeness_score INTEGER NOT NULL,
                risk_status TEXT NOT NULL,
                recommended_route TEXT NOT NULL,
                reviewer_status TEXT NOT NULL,
                reviewer_notes TEXT NOT NULL,
                full_payload_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS claim_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                claim_code TEXT NOT NULL,
                file_name TEXT NOT NULL,
                file_type TEXT NOT NULL,
                file_path TEXT NOT NULL,
                uploaded_by TEXT NOT NULL,
                uploaded_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS claim_audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                claim_code TEXT NOT NULL,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                details TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

        user_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(users)").fetchall()
        }
        user_migrations = {
            "phone": "TEXT NOT NULL DEFAULT ''",
            "address": "TEXT NOT NULL DEFAULT ''",
            "total_claims": "INTEGER NOT NULL DEFAULT 0",
            "settled_claims": "INTEGER NOT NULL DEFAULT 0",
            "total_payout_received": "INTEGER NOT NULL DEFAULT 0",
            "last_claim_at": "TEXT",
            "created_at": "TEXT NOT NULL DEFAULT ''",
        }
        for col_name, col_def in user_migrations.items():
            if col_name not in user_cols:
                conn.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")

        existing_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(claims)").fetchall()
        }
        migrations = {
            "submitted_by": "TEXT NOT NULL DEFAULT 'aarav'",
            "holder_name": "TEXT NOT NULL DEFAULT 'Walk-in Customer'",
            "deductible": "INTEGER NOT NULL DEFAULT 0",
            "net_payout_estimate": "INTEGER",
            "approved_payout": "INTEGER",
            "settled_at": "TEXT",
        }
        for col_name, col_def in migrations.items():
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE claims ADD COLUMN {col_name} {col_def}")

        _seed_demo_users(conn)
        _seed_demo_policies(conn)
        conn.execute("DELETE FROM policies WHERE claim_category = 'Travel Insurance'")


def _seed_demo_users(conn: sqlite3.Connection) -> None:
    """Seed sample customer and adjuster accounts if users table is empty."""
    count = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
    if count > 0:
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    demo_users = [
        (
            "aarav",
            hash_password("demo123"),
            "customer",
            "Aarav Sharma",
            "aarav@example.com",
            "+91 98765 43210",
            "Indiranagar, Bengaluru",
            now,
        ),
        (
            "priya",
            hash_password("demo123"),
            "customer",
            "Priya Nair",
            "priya@example.com",
            "+91 98201 11223",
            "Kothrud, Pune",
            now,
        ),
        (
            "rohan",
            hash_password("demo123"),
            "customer",
            "Rohan Verma",
            "rohan@example.com",
            "+91 98111 44556",
            "Sector 18, Noida",
            now,
        ),
        (
            "adjuster",
            hash_password("admin123"),
            "adjuster",
            "Vikram Rao (Adjuster)",
            "adjuster@smartclaim.ai",
            "+91 80 4000 1000",
            "SmartClaim HQ",
            now,
        ),
    ]
    conn.executemany(
        """
        INSERT INTO users (
            username, password_hash, role, full_name, email, phone, address, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        demo_users,
    )


def _seed_demo_policies(conn: sqlite3.Connection) -> None:
    """Seed policies table from policies.json if empty."""
    count = conn.execute("SELECT COUNT(*) AS cnt FROM policies").fetchone()["cnt"]
    if count > 0 or not POLICIES_JSON_PATH.exists():
        return
    registry = json.loads(POLICIES_JSON_PATH.read_text(encoding="utf-8"))
    for pid, p in registry.items():
        conn.execute(
            """
            INSERT INTO policies (
                policy_id, owner_username, holder_name, claim_category,
                plan_name, status, valid_from, valid_to, coverage_limit, deductible
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                p["policy_id"],
                DEFAULT_POLICY_OWNERS.get(pid, "aarav"),
                p["holder_name"],
                p["claim_category"],
                p["plan_name"],
                p["status"],
                p["valid_from"],
                p["valid_to"],
                int(p["coverage_limit"]),
                int(p["deductible"]),
            ),
        )


def _safe_user_row(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    data = dict(row)
    data.pop("password_hash", None)
    return data


def authenticate_user(username: str, password: str, db_path: Path = DB_PATH) -> dict | None:
    """Verify username and password, returning safe user profile dict or None."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE LOWER(username) = LOWER(?)",
            (username.strip(),),
        ).fetchone()
    if row is None or row["password_hash"] != hash_password(password):
        return None
    return _safe_user_row(row)


def get_user_by_username(username: str, db_path: Path = DB_PATH) -> dict | None:
    """Fetch a safe user profile by username."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE LOWER(username) = LOWER(?)",
            (username.strip(),),
        ).fetchone()
    return _safe_user_row(row)


def list_users_db(role: str | None = None, db_path: Path = DB_PATH) -> list[dict]:
    """List saved user accounts (without password hashes) and their claim stats."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        if role:
            rows = conn.execute(
                "SELECT * FROM users WHERE role = ? ORDER BY id DESC",
                (role,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM users ORDER BY id DESC").fetchall()
    return [_safe_user_row(r) for r in rows if r is not None]


def register_user_db(
    username: str,
    password: str,
    role: str,
    full_name: str,
    email: str,
    phone: str = "",
    address: str = "",
    starter_category: str = "Vehicle Insurance",
    db_path: Path = DB_PATH,
) -> tuple[dict, dict | None]:
    """Register a new customer or adjuster and auto-issue a starter policy for customers."""
    init_db(db_path)
    clean_username = username.strip().lower()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    with get_connection(db_path) as conn:
        existing = conn.execute(
            "SELECT 1 FROM users WHERE LOWER(username) = LOWER(?)",
            (clean_username,),
        ).fetchone()
        if existing is not None:
            raise ValueError(f"Username '{clean_username}' is already taken.")

        conn.execute(
            """
            INSERT INTO users (
                username, password_hash, role, full_name, email, phone, address, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_username,
                hash_password(password),
                role,
                full_name.strip(),
                email.strip(),
                phone.strip(),
                address.strip(),
                now,
            ),
        )

    starter_policy = None
    if role == "customer":
        prefix_map = {
            "Vehicle Insurance": ("VEH", "Comprehensive Motor Protect", 100000, 2000),
            "Health Insurance": ("HLT", "Family Floater Mediclaim", 150000, 5000),
        }
        code, plan, limit_val, ded_val = prefix_map.get(
            starter_category, prefix_map["Vehicle Insurance"]
        )
        suffix = abs(hash(clean_username)) % 9000 + 1000
        pid = f"POL-{code}-{suffix}"
        while get_policy_db(pid, db_path) is not None:
            suffix += 1
            pid = f"POL-{code}-{suffix}"

        today = date.today()
        starter_policy = create_policy_db(
            {
                "policy_id": pid,
                "owner_username": clean_username,
                "holder_name": full_name.strip(),
                "claim_category": starter_category,
                "plan_name": plan,
                "status": "Active",
                "valid_from": today.isoformat(),
                "valid_to": (today + timedelta(days=365)).isoformat(),
                "coverage_limit": limit_val,
                "deductible": ded_val,
            },
            db_path=db_path,
        )

    return get_user_by_username(clean_username, db_path), starter_policy


def update_user_profile_db(
    username: str,
    full_name: str,
    email: str,
    phone: str,
    address: str,
    db_path: Path = DB_PATH,
) -> dict | None:
    """Update a user's saved contact details in SQLite."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE users
            SET full_name = ?, email = ?, phone = ?, address = ?
            WHERE LOWER(username) = LOWER(?)
            """,
            (full_name.strip(), email.strip(), phone.strip(), address.strip(), username.strip()),
        )
    return get_user_by_username(username, db_path)


def sync_user_claim_stats(username: str, db_path: Path = DB_PATH) -> None:
    """Persist updated claim counts and settled payout totals onto the user's record."""
    if not username:
        return
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_claims,
                SUM(CASE WHEN reviewer_status IN ('Approved', 'Rejected') THEN 1 ELSE 0 END) AS settled_claims,
                SUM(CASE WHEN reviewer_status = 'Approved' THEN COALESCE(approved_payout, 0) ELSE 0 END) AS total_payout_received,
                MAX(created_at) AS last_claim_at
            FROM claims
            WHERE LOWER(submitted_by) = LOWER(?)
            """,
            (username.strip(),),
        ).fetchone()
        conn.execute(
            """
            UPDATE users
            SET total_claims = ?,
                settled_claims = ?,
                total_payout_received = ?,
                last_claim_at = ?
            WHERE LOWER(username) = LOWER(?)
            """,
            (
                int(row["total_claims"] or 0),
                int(row["settled_claims"] or 0),
                int(row["total_payout_received"] or 0),
                row["last_claim_at"],
                username.strip(),
            ),
        )


def list_policies_db(owner_username: str | None = None, db_path: Path = DB_PATH) -> list[dict]:
    """List policies from SQLite, optionally filtered by owner_username."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        if owner_username:
            rows = conn.execute(
                "SELECT * FROM policies WHERE LOWER(owner_username) = LOWER(?) ORDER BY policy_id",
                (owner_username.strip(),),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM policies ORDER BY policy_id").fetchall()
    return [dict(r) for r in rows]


def get_policy_db(policy_id: str, db_path: Path = DB_PATH) -> dict | None:
    """Fetch one policy record from SQLite (case-insensitive)."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM policies WHERE LOWER(policy_id) = LOWER(?)",
            (policy_id.strip(),),
        ).fetchone()
    return dict(row) if row else None


def create_policy_db(policy: dict, db_path: Path = DB_PATH) -> dict:
    """Insert a new policy record into SQLite."""
    init_db(db_path)
    pid = policy["policy_id"].strip().upper()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO policies (
                policy_id, owner_username, holder_name, claim_category,
                plan_name, status, valid_from, valid_to, coverage_limit, deductible
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pid,
                policy.get("owner_username", "aarav").strip().lower(),
                policy["holder_name"].strip(),
                policy["claim_category"],
                policy["plan_name"].strip(),
                policy.get("status", "Active"),
                policy["valid_from"],
                policy["valid_to"],
                int(policy["coverage_limit"]),
                int(policy["deductible"]),
            ),
        )
    return get_policy_db(pid, db_path)


def update_policy_db(policy_id: str, updates: dict, db_path: Path = DB_PATH) -> dict | None:
    """Update status, validity end date, coverage limit, or deductible for a policy."""
    existing = get_policy_db(policy_id, db_path)
    if existing is None:
        return None
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE policies
            SET status = ?, valid_to = ?, coverage_limit = ?, deductible = ?
            WHERE policy_id = ?
            """,
            (
                updates.get("status", existing["status"]),
                updates.get("valid_to", existing["valid_to"]),
                int(updates.get("coverage_limit", existing["coverage_limit"])),
                int(updates.get("deductible", existing["deductible"])),
                existing["policy_id"],
            ),
        )
    return get_policy_db(existing["policy_id"], db_path)


def _next_claim_code(conn: sqlite3.Connection) -> str:
    """Generate a readable sequential Claim ID such as CLM-2026-0001."""
    row = conn.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM claims").fetchone()
    next_num = int(row["max_id"]) + 1
    year = datetime.now().year
    return f"CLM-{year}-{next_num:04d}"


def add_audit_log(
    claim_code: str,
    actor: str,
    action: str,
    details: str,
    db_path: Path = DB_PATH,
) -> None:
    """Append an immutable timestamped audit entry for a claim."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO claim_audit_logs (claim_code, actor, action, details, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                claim_code,
                actor,
                action,
                details,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )


def add_claim_document(
    claim_code: str,
    file_name: str,
    file_type: str,
    file_path: str,
    uploaded_by: str,
    db_path: Path = DB_PATH,
) -> None:
    """Record an uploaded PDF/TXT/image attachment for a claim."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO claim_documents (
                claim_code, file_name, file_type, file_path, uploaded_by, uploaded_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                claim_code,
                file_name,
                file_type,
                file_path,
                uploaded_by,
                datetime.now().strftime("%Y-%m-%d %H:%M"),
            ),
        )


def find_duplicate_claims(
    policy_id: str,
    incident_date: str,
    exclude_claim_code: str | None = None,
    db_path: Path = DB_PATH,
) -> list[str]:
    """Return existing Claim IDs sharing the same Policy ID and incident date."""
    if not policy_id or not incident_date:
        return []
    normalized_date = incident_date.strip().lower()
    if normalized_date in {"not specified", "yesterday", "today", "recently"}:
        return []
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT claim_code FROM claims
            WHERE LOWER(policy_id) = LOWER(?) AND LOWER(incident_date) = LOWER(?)
            ORDER BY id DESC
            """,
            (policy_id.strip(), incident_date.strip()),
        ).fetchall()
    return [
        row["claim_code"]
        for row in rows
        if row["claim_code"] != exclude_claim_code
    ]


def save_claim(record: dict, db_path: Path = DB_PATH) -> str:
    """Insert a newly triaged claim into SQLite and sync the user's saved stats."""
    init_db(db_path)
    submitted_by = record.get("submitted_by", "aarav")
    with get_connection(db_path) as conn:
        claim_code = _next_claim_code(conn)
        conn.execute(
            """
            INSERT INTO claims (
                claim_code, created_at, policy_id, submitted_by, holder_name,
                coverage_limit, deductible, claim_category, raw_text,
                ai_engine, claim_summary, damage_or_issue, estimated_cost,
                parsed_cost_value, net_payout_estimate, approved_payout,
                settled_at, incident_date, completeness_score, risk_status,
                recommended_route, reviewer_status, reviewer_notes,
                full_payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                claim_code,
                datetime.now().strftime("%Y-%m-%d %H:%M"),
                record["policy_id"],
                submitted_by,
                record.get("holder_name", "Walk-in Customer"),
                record["coverage_limit"],
                record.get("deductible", 0),
                record["claim_category"],
                record["raw_text"],
                record["ai_engine"],
                record["claim_summary"],
                record["damage_or_issue"],
                record["estimated_cost"],
                record["parsed_cost_value"],
                record.get("net_payout_estimate"),
                None,
                None,
                record["incident_date"],
                record["completeness_score"],
                record["risk_status"],
                record["recommended_route"],
                "Pending Review",
                "",
                json.dumps(record["full_payload"], indent=2),
            ),
        )
    sync_user_claim_stats(submitted_by, db_path)
    return claim_code


def list_claims(
    submitted_by: str | None = None, db_path: Path = DB_PATH
) -> list[dict]:
    """Return saved claims ordered newest-first, optionally filtered by user."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        if submitted_by:
            rows = conn.execute(
                "SELECT * FROM claims WHERE LOWER(submitted_by) = LOWER(?) ORDER BY id DESC",
                (submitted_by.strip(),),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM claims ORDER BY id DESC").fetchall()
    return [dict(row) for row in rows]


def get_claim_details(claim_code: str, db_path: Path = DB_PATH) -> dict | None:
    """Return a single claim along with customer contact snapshot, documents, and audit timeline."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        claim_row = conn.execute(
            "SELECT * FROM claims WHERE claim_code = ?",
            (claim_code,),
        ).fetchone()
        if claim_row is None:
            return None
        docs = conn.execute(
            "SELECT * FROM claim_documents WHERE claim_code = ? ORDER BY id ASC",
            (claim_code,),
        ).fetchall()
        logs = conn.execute(
            "SELECT * FROM claim_audit_logs WHERE claim_code = ? ORDER BY id ASC",
            (claim_code,),
        ).fetchall()
    result = dict(claim_row)
    owner = get_user_by_username(result["submitted_by"], db_path)
    result["customer_details"] = owner
    result["full_payload"] = json.loads(result["full_payload_json"])
    result["documents"] = [dict(d) for d in docs]
    result["audit_logs"] = [dict(l) for l in logs]
    return result


def update_claim_after_followup(
    claim_code: str,
    raw_text: str,
    completeness_score: int,
    recommended_route: str,
    net_payout_estimate: int | None,
    full_payload: dict,
    db_path: Path = DB_PATH,
) -> None:
    """Update a claim after the customer uploads follow-up evidence."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE claims
            SET raw_text = ?, completeness_score = ?, recommended_route = ?,
                net_payout_estimate = ?, reviewer_status = 'Pending Review',
                full_payload_json = ?
            WHERE claim_code = ?
            """,
            (
                raw_text,
                completeness_score,
                recommended_route,
                net_payout_estimate,
                json.dumps(full_payload, indent=2),
                claim_code,
            ),
        )


def update_claim_decision(
    claim_code: str,
    reviewer_status: str,
    reviewer_notes: str,
    approved_payout: int | None = None,
    db_path: Path = DB_PATH,
) -> None:
    """Update the human adjuster's decision, notes, and sync user lifetime claim stats."""
    init_db(db_path)
    settled_at = (
        datetime.now().strftime("%Y-%m-%d %H:%M")
        if reviewer_status in {"Approved", "Rejected"}
        else None
    )
    submitted_by = None
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT submitted_by FROM claims WHERE claim_code = ?",
            (claim_code,),
        ).fetchone()
        if row:
            submitted_by = row["submitted_by"]
        conn.execute(
            """
            UPDATE claims
            SET reviewer_status = ?, reviewer_notes = ?,
                approved_payout = ?, settled_at = COALESCE(?, settled_at)
            WHERE claim_code = ?
            """,
            (reviewer_status, reviewer_notes, approved_payout, settled_at, claim_code),
        )
    if submitted_by:
        sync_user_claim_stats(submitted_by, db_path)
