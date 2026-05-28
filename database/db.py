import os
import sqlite3
import hashlib
from datetime import date
from werkzeug.security import generate_password_hash

# Resolve DB path relative to this file so it always lands in the project root
_DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "spendly.db")


# ------------------------------------------------------------------ #
# Connection                                                          #
# ------------------------------------------------------------------ #

def get_db():
    """Return a SQLite connection with row_factory and foreign keys enabled."""
    conn = sqlite3.connect(_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# ------------------------------------------------------------------ #
# Schema                                                              #
# ------------------------------------------------------------------ #

def init_db():
    """Create all tables and indexes. Safe to call multiple times."""
    conn = get_db()
    with conn:
        conn.executescript("""
            -- --------------------------------------------------------
            -- users
            -- --------------------------------------------------------
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                name          TEXT    NOT NULL,
                email         TEXT    UNIQUE NOT NULL,
                password_hash TEXT    NOT NULL,
                created_at    TEXT    DEFAULT (datetime('now'))
            );

            -- --------------------------------------------------------
            -- statements
            -- --------------------------------------------------------
            CREATE TABLE IF NOT EXISTS statements (
                id                     INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id                INTEGER NOT NULL REFERENCES users(id),
                bank_name              TEXT    NOT NULL,
                account_holder_name    TEXT,
                account_number_masked  TEXT,
                ifsc_code              TEXT,
                file_name              TEXT    NOT NULL,
                file_path              TEXT    NOT NULL,
                file_format            TEXT    NOT NULL,
                period_start           TEXT,
                period_end             TEXT,
                opening_balance        REAL,
                closing_balance        REAL,
                total_credits          REAL,
                total_debits           REAL,
                transaction_count      INTEGER DEFAULT 0,
                status                 TEXT    NOT NULL DEFAULT 'pending'
                                               CHECK(status IN ('pending','processing','completed','failed')),
                error_message          TEXT,
                uploaded_at            TEXT    DEFAULT (datetime('now'))
            );

            -- --------------------------------------------------------
            -- transactions
            -- --------------------------------------------------------
            CREATE TABLE IF NOT EXISTS transactions (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id          INTEGER NOT NULL REFERENCES users(id),
                statement_id     INTEGER REFERENCES statements(id),
                txn_date         TEXT    NOT NULL,
                value_date       TEXT,
                description      TEXT    NOT NULL,
                raw_description  TEXT    NOT NULL,
                counterparty     TEXT,
                amount           REAL    NOT NULL,
                txn_type         TEXT    NOT NULL CHECK(txn_type IN ('debit','credit')),
                payment_method   TEXT    NOT NULL
                                         CHECK(payment_method IN (
                                             'UPI','CARD','NEFT','RTGS','IMPS',
                                             'ACH','INTEREST','CASH','CHEQUE','OTHER'
                                         )),
                category         TEXT    NOT NULL DEFAULT 'Uncategorized',
                balance_after    REAL,
                reference_number TEXT,
                dedupe_hash      TEXT,
                created_at       TEXT    DEFAULT (datetime('now'))
            );

            -- --------------------------------------------------------
            -- Indexes
            -- --------------------------------------------------------
            CREATE INDEX IF NOT EXISTS idx_txn_user_date
                ON transactions(user_id, txn_date);

            CREATE INDEX IF NOT EXISTS idx_txn_statement
                ON transactions(statement_id);

            CREATE INDEX IF NOT EXISTS idx_txn_category
                ON transactions(user_id, category);

            CREATE INDEX IF NOT EXISTS idx_txn_method
                ON transactions(user_id, payment_method);

            CREATE UNIQUE INDEX IF NOT EXISTS idx_txn_dedupe
                ON transactions(user_id, dedupe_hash)
                WHERE dedupe_hash IS NOT NULL;
        """)
    conn.close()


# ------------------------------------------------------------------ #
# Seed                                                                #
# ------------------------------------------------------------------ #

def _dedupe_hash(txn_date, amount, raw_description):
    """Compute sha256(txn_date|amount|raw_description)."""
    raw = f"{txn_date}|{amount}|{raw_description}"
    return hashlib.sha256(raw.encode()).hexdigest()


def seed_db():
    """Insert demo user, statement, and transactions. Idempotent."""
    conn = get_db()
    try:
        with conn:
            count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            if count > 0:
                return  # Already seeded

            # --------------------------------------------------
            # Demo user
            # --------------------------------------------------
            cur = conn.execute(
                "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
                ("Demo User", "demo@spendly.com", generate_password_hash("demo123")),
            )
            user_id = cur.lastrowid

            # --------------------------------------------------
            # Demo statement — period covers the current month
            # --------------------------------------------------
            today = date.today()
            period_start = today.replace(day=1).isoformat()
            # Last day of current month
            if today.month == 12:
                period_end = today.replace(year=today.year + 1, month=1, day=1)
            else:
                period_end = today.replace(month=today.month + 1, day=1)
            from datetime import timedelta
            period_end = (period_end - timedelta(days=1)).isoformat()

            cur = conn.execute(
                """INSERT INTO statements (
                    user_id, bank_name, account_holder_name, account_number_masked,
                    ifsc_code, file_name, file_path, file_format,
                    period_start, period_end,
                    opening_balance, closing_balance, total_credits, total_debits,
                    transaction_count, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    user_id, "SBI", "Demo User", "XXXX4321",
                    "SBIN0001069", "sbi_statement_demo.xlsx",
                    "uploads/demo/sbi_statement_demo.xlsx", "xlsx",
                    period_start, period_end,
                    50000.00, 42350.50, 32052.50, 39702.00,
                    10, "completed",
                ),
            )
            stmt_id = cur.lastrowid

            # --------------------------------------------------
            # 10 demo transactions (7 debits, 3 credits)
            # balance_after flows from opening 50000 → closing 42350.50
            # --------------------------------------------------
            base = today.replace(day=1)

            def d(offset):
                return (base + timedelta(days=offset)).isoformat()

            rows = [
                # (txn_date, value_date, description, raw_description, counterparty,
                #  amount, txn_type, payment_method, category, balance_after, reference_number)
                (
                    d(0), d(0),
                    "UPI transfer to Swiggy",
                    "TO TRANSFER-UPI/DR/123456789012/SWIGGY  /HDFC/swiggy.upi/UPI--",
                    "Swiggy", 450.00, "debit", "UPI", "Food & Dining",
                    49550.00, "123456789012",
                ),
                (
                    d(2), d(2),
                    "UPI transfer to Flipkart",
                    "TO TRANSFER-UPI/DR/123456789013/Flipkart/YESB/wmiamravat/Payme--",
                    "Flipkart", 1299.00, "debit", "UPI", "Shopping",
                    48251.00, "123456789013",
                ),
                (
                    d(3), d(3),
                    "Card payment to Vodafone Mobile Services",
                    "by debit card-OTHPG 124000000001Vodafone Mobile Serv  71313637--",
                    "Vodafone", 599.00, "debit", "CARD", "Bills & Utilities",
                    47652.00, None,
                ),
                (
                    d(5), d(5),
                    "ACH debit — Home Loan EMI",
                    "DEBIT-ACHDr UTIB01873000028707 EMI-HOMELOAN--",
                    "UTIB01873000028707", 15000.00, "debit", "ACH", "EMI / Loans",
                    32652.00, "UTIB01873000028707",
                ),
                (
                    d(7), d(7),
                    "RTGS credit from Employer",
                    "BY TRANSFER-RTGS UTR NO: HDFCR52021080000000000--EMPLOYER NAME",
                    "Employer", 30000.00, "credit", "RTGS", "Income",
                    62652.00, "HDFCR52021080000000000",
                ),
                (
                    d(9), d(9),
                    "UPI transfer to Zomato",
                    "TO TRANSFER-UPI/DR/123456789014/ZOMATO  /ICIC/zomato.pay/UPI--",
                    "Zomato", 350.00, "debit", "UPI", "Food & Dining",
                    62302.00, "123456789014",
                ),
                (
                    d(11), d(11),
                    "UPI transfer to Big Bazaar",
                    "TO TRANSFER-UPI/DR/123456789015/BigBzaar/SBIN/bigbazar1/UPI--",
                    "BigBzaar", 2200.00, "debit", "UPI", "Groceries",
                    60102.00, "123456789015",
                ),
                (
                    d(13), d(13),
                    "Card payment to Amazon India",
                    "by debit card-OTHPG 124000000002Amazon   /IN  00123456--",
                    "Amazon", 3499.00, "debit", "CARD", "Shopping",
                    56603.00, None,
                ),
                (
                    d(15), d(15),
                    "UPI credit from Rohit",
                    "BY TRANSFER-UPI/CR/123456789016/ROHIT   /HDFC/rohit@upi/Split--",
                    "Rohit", 2000.00, "credit", "UPI", "Peer Payments",
                    58603.00, "123456789016",
                ),
                (
                    d(17), d(17),
                    "Credit interest",
                    "CREDIT INTEREST---",
                    None, 52.50, "credit", "INTEREST", "Income",
                    42350.50, None,
                ),
            ]

            # Note: balance_after above intentionally shows a non-linear sequence
            # because we re-ordered for narrative clarity; let's recalculate properly.
            # Actually the values above don't sum to closing_balance correctly due to
            # the ordering — recalculate here for correctness.
            balance = 50000.00
            recalc = []
            for row in rows:
                (txn_date, value_date, description, raw_desc, counterparty,
                 amount, txn_type, method, category, _bal, ref) = row
                if txn_type == "debit":
                    balance = round(balance - amount, 2)
                else:
                    balance = round(balance + amount, 2)
                recalc.append((
                    txn_date, value_date, description, raw_desc, counterparty,
                    amount, txn_type, method, category, balance, ref
                ))

            for (txn_date, value_date, description, raw_desc, counterparty,
                 amount, txn_type, method, category, bal_after, ref) in recalc:
                dh = _dedupe_hash(txn_date, amount, raw_desc)
                conn.execute(
                    """INSERT INTO transactions (
                        user_id, statement_id, txn_date, value_date,
                        description, raw_description, counterparty,
                        amount, txn_type, payment_method, category,
                        balance_after, reference_number, dedupe_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        user_id, stmt_id, txn_date, value_date,
                        description, raw_desc, counterparty,
                        amount, txn_type, method, category,
                        bal_after, ref, dh,
                    ),
                )

            # Update statement totals to match actual seeded transactions
            conn.execute(
                """UPDATE statements SET
                    total_credits     = (SELECT COALESCE(SUM(amount),0) FROM transactions
                                         WHERE statement_id=? AND txn_type='credit'),
                    total_debits      = (SELECT COALESCE(SUM(amount),0) FROM transactions
                                         WHERE statement_id=? AND txn_type='debit'),
                    closing_balance   = ?,
                    transaction_count = 10
                   WHERE id = ?""",
                (stmt_id, stmt_id, balance, stmt_id),
            )
    finally:
        conn.close()
