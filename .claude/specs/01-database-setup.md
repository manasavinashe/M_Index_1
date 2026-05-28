# Step 1 — Data Layer Foundation

## 1. Overview

Replace the stub in `database/db.py` with a working SQLite implementation.

This step establishes the **data layer foundation** for the bank statement expense analyzer.

The app's core flow: users upload bank statements (SBI, HDFC, ICICI, etc.) → statements get parsed → transactions are stored and categorized → user sees insights and analytics.

All future features (authentication, statement upload, parsing pipeline, categorization, analytics dashboard) depend on this being correctly implemented.

---

## 2. Depends on

Nothing — this is the first step.

---

## 3. Routes

- No new routes
- Existing placeholder routes in `app.py` remain unchanged

---

## 4. Database Schema

---

### A. users

| Column | Type | Constraints |
| --- | --- | --- |
| id | INTEGER | Primary key, autoincrement |
| name | TEXT | Not null |
| email | TEXT | Unique, not null |
| password_hash | TEXT | Not null |
| created_at | TEXT | Default datetime('now') |

---

### B. statements

Tracks each uploaded bank statement file and its processing state. Most fields below come from the **header block** of the statement file itself (rows 1–19 in an SBI xlsx export) and are populated by the parser in Step 2.

| Column | Type | Constraints |
| --- | --- | --- |
| id | INTEGER | Primary key, autoincrement |
| user_id | INTEGER | Foreign key → users.id, not null |
| bank_name | TEXT | Not null (e.g. "SBI", "HDFC", "ICICI") |
| account_holder_name | TEXT | Nullable (parsed from header) |
| account_number_masked | TEXT | Nullable (e.g. "XXXX1234"; store ONLY masked) |
| ifsc_code | TEXT | Nullable |
| file_name | TEXT | Not null (original filename) |
| file_path | TEXT | Not null (server-side stored path) |
| file_format | TEXT | Not null (one of: 'xlsx', 'xls', 'csv') |
| period_start | TEXT | Nullable (YYYY-MM-DD, from statement header) |
| period_end | TEXT | Nullable (YYYY-MM-DD, from statement header) |
| opening_balance | REAL | Nullable |
| closing_balance | REAL | Nullable |
| total_credits | REAL | Nullable |
| total_debits | REAL | Nullable |
| transaction_count | INTEGER | Default 0 |
| status | TEXT | Not null, default 'pending' (one of: pending, processing, completed, failed) |
| error_message | TEXT | Nullable |
| uploaded_at | TEXT | Default datetime('now') |

**Important:** Never store the full account number, CIF number, or full IFSC if it can be avoided. The masked account number (last 4 digits) is enough for the user to identify which account a statement belongs to. The parser should mask before insert.

---

### C. transactions

One row per parsed transaction line from a statement. Replaces the old `expenses` table.

| Column | Type | Constraints |
| --- | --- | --- |
| id | INTEGER | Primary key, autoincrement |
| user_id | INTEGER | Foreign key → users.id, not null |
| statement_id | INTEGER | Foreign key → statements.id, nullable (nullable so manual entries are also possible later) |
| txn_date | TEXT | Not null (YYYY-MM-DD format) |
| value_date | TEXT | Nullable (YYYY-MM-DD format, when bank actually credited/debited) |
| description | TEXT | Not null (cleaned/normalized description) |
| raw_description | TEXT | Not null (original line from statement, kept verbatim for debugging and re-categorization) |
| counterparty | TEXT | Nullable (extracted payee/payer name, e.g. "Flipkart", "AMAZON S", "Vodafone") |
| amount | REAL | Not null (always positive; sign is implied by txn_type) |
| txn_type | TEXT | Not null, CHECK in ('debit', 'credit') |
| payment_method | TEXT | Not null, CHECK in ('UPI', 'CARD', 'NEFT', 'RTGS', 'IMPS', 'ACH', 'INTEREST', 'CASH', 'CHEQUE', 'OTHER') |
| category | TEXT | Not null, default 'Uncategorized' (see fixed list below) |
| balance_after | REAL | Nullable (running balance from the statement) |
| reference_number | TEXT | Nullable (UTR / cheque no / bank reference / "TRANSFER TO …" string) |
| dedupe_hash | TEXT | Nullable (sha256 of txn_date + amount + raw_description; used to skip duplicate re-uploads) |
| created_at | TEXT | Default datetime('now') |

Indexes to create (inside `init_db`):

- `CREATE INDEX IF NOT EXISTS idx_txn_user_date ON transactions(user_id, txn_date)`
- `CREATE INDEX IF NOT EXISTS idx_txn_statement ON transactions(statement_id)`
- `CREATE INDEX IF NOT EXISTS idx_txn_category ON transactions(user_id, category)`
- `CREATE INDEX IF NOT EXISTS idx_txn_method ON transactions(user_id, payment_method)`
- `CREATE UNIQUE INDEX IF NOT EXISTS idx_txn_dedupe ON transactions(user_id, dedupe_hash) WHERE dedupe_hash IS NOT NULL`

The partial unique index on `dedupe_hash` prevents the same transaction from being inserted twice when a user re-uploads an overlapping statement period.

---

## 5. Functions to Implement (`database/db.py`)

---

### A. `get_db()`

- Opens connection to `spendly.db` in project root
- Sets:
    - `row_factory = sqlite3.Row`
    - `PRAGMA foreign_keys = ON`
- Returns the connection

---

### B. `init_db()`

- Creates all three tables (`users`, `statements`, `transactions`) using `CREATE TABLE IF NOT EXISTS`
- Creates all indexes listed above using `CREATE INDEX IF NOT EXISTS`
- Safe to call multiple times
- Ensures schema is ready before app usage

---

### C. `seed_db()`

- Checks if `users` table already contains data
    - If yes → return early (no duplication)
- Inserts one demo user:
    - name: Demo User
    - email: demo@spendly.com
    - password: demo123 (hashed using `werkzeug`)
- Inserts **one demo statement** linked to the demo user:
    - bank_name: "SBI"
    - account_holder_name: "Demo User"
    - account_number_masked: "XXXX4321"
    - ifsc_code: "SBIN0001069"
    - file_name: "sbi_statement_demo.xlsx"
    - file_path: "uploads/demo/sbi_statement_demo.xlsx"
    - file_format: "xlsx"
    - period_start / period_end: covering the current month
    - status: 'completed'
    - opening_balance, closing_balance, totals: sensible demo numbers consistent with the seeded transactions
- Inserts **10 sample transactions** linked to the demo user and the demo statement. Every row must populate `counterparty`, `payment_method`, and `dedupe_hash`. Mix of:
    - 7 debits, 3 credits
    - At least one of each payment method that the parser will actually emit: UPI, CARD, ACH, RTGS, INTEREST (rest are fine to skip in seed)
    - Realistic Indian-context `raw_description` values resembling real SBI lines:
        - `TO TRANSFER-UPI/DR/123456789012/SWIGGY  /HDFC/swiggy.upi/UPI--`
        - `TO TRANSFER-UPI/DR/123456789013/Flipkart/YESB/wmiamravat/Payme--`
        - `by debit card-OTHPG 124000000001Vodafone Mobile Serv  71313637--`
        - `DEBIT-ACHDr UTIB01873000028707 EMI-HOMELOAN--`
        - `BY TRANSFER-RTGS UTR NO: HDFCR52021080000000000--EMPLOYER NAME`
        - `CREDIT INTEREST---`
    - The `description` column for each row is a cleaned-up version of `raw_description`
    - `counterparty` extracted (e.g. "Swiggy", "Flipkart", "Vodafone", "Employer", null for interest)
    - `balance_after` flows consistently from the statement's opening balance to its closing balance

---

## 6. Changes to `app.py`

- Import:
    - `get_db`
    - `init_db`
    - `seed_db`
- Call `init_db()` and `seed_db()` inside `app.app_context()` on startup
- Ensure DB is ready before routes are used

---

## 7. Files to Change

- `database/db.py` → implement all functions
- `app.py` → add imports and startup calls

---

## 8. Files to Create

- None (the `uploads/` directory used by `file_path` will be created in the upload step, not here)

---

## 9. Dependencies

- No new pip packages for this step
- Use:
    - `sqlite3` (standard library)
    - `werkzeug.security` (already installed)
    - `hashlib` (standard library, for `dedupe_hash`)

---

## 10. Categories (Fixed List)

Use exactly these values for the `category` column. These map well to typical Indian bank statement transactions:

- Food & Dining
- Groceries
- Transport
- Bills & Utilities
- Health & Medical
- Entertainment
- Shopping
- Self/Family Transfers
- Peer Payments
- Income
- ATM / Cash
- Investments
- EMI / Loans
- Fees & Charges
- Other
- Uncategorized

**Notes on the transfer categories** (this matters a lot for analytics):

- `Self/Family Transfers` — large inter-account / inter-family movements (e.g. parent sending money, transfers to your own other account). These should be **excluded from "spending" totals** by default in dashboards.
- `Peer Payments` — small P2P payments to friends (splits, repayments). These are real outflows from the user's perspective.
- `Income` — salary credits, business receipts. Identified by NEFT/RTGS credits from an employer-like payer.
- `Uncategorized` — default when the rules engine cannot confidently classify.

---

## 11. Rules for Implementation

- No ORMs (no SQLAlchemy)
- Use **parameterized queries only**
- Never use string formatting in SQL
- Enable `PRAGMA foreign_keys = ON` on every connection
- Store all money columns (`amount`, `balance_after`, `opening_balance`, `closing_balance`, `total_credits`, `total_debits`) as REAL
- `amount` is always stored as a positive number; direction is carried by `txn_type` ('debit' or 'credit')
- Hash passwords using:

    ```python
    from werkzeug.security import generate_password_hash
    ```

- `seed_db()` must prevent duplicate inserts (idempotent)
- Dates must follow **YYYY-MM-DD format consistently** across `txn_date`, `value_date`, `period_start`, `period_end`
- `txn_type` values restricted to `'debit' | 'credit'` via CHECK constraint
- `payment_method` values restricted to the 10 literals listed above via CHECK constraint
- `status` on `statements` restricted to `'pending' | 'processing' | 'completed' | 'failed'` via CHECK constraint
- `dedupe_hash` computed as `sha256(f"{txn_date}|{amount}|{raw_description}".encode()).hexdigest()` — same formula in every code path that inserts transactions

---

## 12. Expected Behavior

- `get_db()` returns a working connection with:
    - dictionary-like row access
    - foreign key enforcement enabled
- `init_db()`:
    - creates tables and indexes safely
    - does not fail on repeated runs
- `seed_db()`:
    - inserts demo user, demo statement, and demo transactions only once
    - does not duplicate records on multiple runs
- Database enforces:
    - unique email constraint
    - valid foreign key relationships (transactions → statements → users)
    - valid enum-style values on `txn_type`, `payment_method`, `status` via CHECK constraints
    - duplicate-transaction prevention via the partial unique index on `dedupe_hash`

---

## 13. Error Handling Expectations

- Inserting duplicate email → fails (UNIQUE constraint)
- Inserting a transaction with invalid `user_id` or `statement_id` → fails (foreign key constraint)
- Inserting a transaction with `txn_type` other than 'debit' or 'credit' → fails (CHECK constraint)
- Inserting a transaction with `payment_method` outside the allowed list → fails (CHECK constraint)
- Inserting a statement with an invalid `status` → fails (CHECK constraint)
- Inserting a transaction whose `dedupe_hash` already exists for that user → fails (UNIQUE constraint) — the upload pipeline catches this and skips silently
- Invalid queries → raise clear errors for debugging (do not swallow exceptions in `db.py`)

---

## 14. Definition of Done

- [ ] Database file is created on app startup
- [ ] All three tables (`users`, `statements`, `transactions`) exist with correct schema and constraints
- [ ] All five indexes exist (4 regular + 1 partial unique on `dedupe_hash`)
- [ ] Demo user exists with hashed password
- [ ] Demo statement exists, linked to demo user, status = 'completed', file_format = 'xlsx'
- [ ] 10 sample transactions exist across categories and payment methods, linked to demo user and demo statement, with a coherent running balance, at least one credit (income), and populated `counterparty` + `payment_method` + `dedupe_hash` columns
- [ ] No duplicate seed data on repeated runs
- [ ] App starts without errors
- [ ] Foreign key enforcement works
- [ ] CHECK constraints on `txn_type`, `payment_method`, and `status` all work
- [ ] Partial unique index prevents duplicate `dedupe_hash` per user
- [ ] All queries use parameterized SQL

---

## Appendix A — Parser Expectations (for Step 2 reference)

This step does not implement the parser, but the schema above was designed against the realities of actual Indian bank statement xlsx exports. The Step 2 parser will need to handle these quirks. Captured here so the schema choices make sense and so Step 2 has a written reference.

### A.1 SBI xlsx — file structure

- The file extension is `.xlsx` but the inner sheet name often looks like a legacy `.xls` filename (e.g. `20thfeb 6months.xls`). Don't rely on the sheet name.
- Rows 1–19 (approximately) are a **header block** in key-value layout, not the transaction table. Fields present include: Account Name, Address (multi-line), Account Number, Account Description, Branch, IFS Code, MICR Code, CIF No., Balance on <date>, Start Date, End Date, Drawing Power, Interest Rate, MOD Balance, Nomination Registered.
- The transaction table begins at the row whose first cell equals `Txn Date`. The parser should **scan for that row** rather than assume a fixed row index.
- Columns of the transaction table (in this order): `Txn Date | Value Date | Description | Ref No./Cheque No. | Debit | Credit | Balance`.

### A.2 Data-type quirks

- **Dates are Excel serial numbers** (e.g. `44428.0`), not formatted strings. Convert with `pd.to_datetime(serial, unit='D', origin='1899-12-30')` then format as `YYYY-MM-DD`. This applies to `Txn Date`, `Value Date`, `Start Date`, `End Date` in the header.
- **Amounts use Indian comma grouping**: `3,00,000.00` means ₹3,00,000 (three lakhs), not three hundred thousand in Western grouping. Either way, stripping all commas before `float()` gives the correct numeric value.
- **`Debit` and `Credit` are mutually exclusive columns** — exactly one is populated per row. Use this to set `txn_type` directly; do NOT try to infer direction from the description.
- The `Balance` column is the running balance **after** the transaction → maps to `balance_after`.
- Some rows have empty `Ref No./Cheque No.` (mainly card transactions and interest credits).

### A.3 Description prefixes → payment_method mapping

The parser identifies `payment_method` from the prefix of the `Description` field:

| Description prefix | payment_method | txn_type implied |
| --- | --- | --- |
| `TO TRANSFER-UPI/DR/...` | `UPI` | debit |
| `BY TRANSFER-UPI/CR/...` | `UPI` | credit |
| `by debit card-...` (note lowercase) | `CARD` | debit |
| `BY TRANSFER-RTGS UTR NO: ...` | `RTGS` | credit |
| `BY TRANSFER-NEFT ...` | `NEFT` | credit |
| `BY TRANSFER-INB IMPS...` | `IMPS` | credit |
| `DEBIT-ACHDr ...` | `ACH` | debit |
| `CREDIT INTEREST` | `INTEREST` | credit |
| `ATM WDL` / `CASH WDL` | `CASH` | debit |
| anything else | `OTHER` | derived from Debit/Credit column |

Always cross-check against the Debit/Credit column — the column is the source of truth for direction.

### A.4 Counterparty extraction

- **UPI** strings follow the layout `UPI/<DR|CR>/<12-digit-ref>/<8-char name>/<4-char bank>/<vpa or refnum>/<remark>--`. The 8-char name slug is the counterparty (e.g. `Flipkart`, `AMAZON S`, `HIM TREK`). Strip trailing whitespace.
- **Card** strings follow `by debit card-<gateway> <ref><MERCHANT>      <LOCATION>--`. The merchant name is whitespace-padded between the ref and the location. Use a regex like `r'by debit card-\w+ \d+(.+?)\s{2,}(.+?)--'`.
- **RTGS / NEFT** credits often include the payer's full name in the `Ref No./Cheque No.` column after a `/` separator (e.g. `TRANSFER FROM 3199859044307 / YASHSHRI NAVEEN AGRAWAL`). The parser should prefer this over anything in the description.
- **ACH** debits typically don't expose a clean counterparty — store the company code (e.g. `UTIB01873000028707`) as counterparty and rely on later rule-based categorization.
- Recurring same-amount ACH debits at roughly monthly intervals are almost certainly EMIs or insurance premiums — flag them as `EMI / Loans` by default.

### A.5 Dedupe on re-upload

When a user re-uploads a statement that overlaps a previously uploaded period, the parser should:

1. Compute `dedupe_hash = sha256(f"{txn_date}|{amount}|{raw_description}").hexdigest()` for each parsed row.
2. Attempt insert; rely on the partial unique index to reject duplicates with `sqlite3.IntegrityError`.
3. Catch and skip — do not abort the whole import.

### A.6 Privacy

- Never persist the **full** account number, CIF number, or any complete government ID found in the statement. Mask account numbers to last 4 digits before insert.
- The raw statement file itself contains all of this PII — store uploaded files outside the web root, with non-guessable filenames, and access-controlled per user.
- Sample/test statement files committed to the repository must use synthetic data only.