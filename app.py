import os
import json
import csv
import io
from datetime import datetime, date, timedelta
from functools import wraps
from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, g, jsonify, Response
)
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Where the SQLite file lives. Override with DATABASE_PATH (e.g. a mounted volume).
DB_PATH = os.environ.get('DATABASE_PATH') or os.path.join(BASE_DIR, 'data', 'operix.db')
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)


def _load_secret_key():
    """Use SECRET_KEY / SESSION_SECRET if set; otherwise create one once and
    keep it next to the database so sessions survive restarts and the key is
    never a hard-coded string in the source."""
    key = os.environ.get('SECRET_KEY') or os.environ.get('SESSION_SECRET')
    if key:
        return key
    key_file = os.path.join(os.path.dirname(DB_PATH), '.secret_key')
    try:
        with open(key_file) as f:
            return f.read().strip()
    except FileNotFoundError:
        import secrets
        key = secrets.token_hex(32)
        with open(key_file, 'w') as f:
            f.write(key)
        try:
            os.chmod(key_file, 0o600)
        except OSError:
            pass
        return key


app.secret_key = _load_secret_key()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SECURE', '').lower() in ('1', 'true', 'yes'),
    PERMANENT_SESSION_LIFETIME=timedelta(days=14),
)

# ---------------------------------------------------------------------------
# DB
# ---------------------------------------------------------------------------

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA journal_mode=WAL')
        g.db.execute('PRAGMA foreign_keys=ON')
    return g.db

@app.teardown_appcontext
def close_db(exc):
    db = g.pop('db', None)
    if db is not None:
        db.close()

def init_db():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            username   TEXT    NOT NULL UNIQUE,
            email      TEXT    NOT NULL UNIQUE,
            password   TEXT    NOT NULL,
            created_at TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS employees (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id           INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name              TEXT    NOT NULL,
            position          TEXT    NOT NULL,
            department        TEXT    NOT NULL,
            salary            REAL    NOT NULL DEFAULT 0,
            joining_date      TEXT    NOT NULL,
            performance_score REAL    DEFAULT 75,
            attendance        INTEGER DEFAULT 95,
            created_at        TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS clients (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name          TEXT    NOT NULL,
            email         TEXT,
            phone         TEXT,
            notes         TEXT,
            priority      TEXT    DEFAULT 'normal',
            last_contact  TEXT,
            follow_up_date TEXT,
            created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS sales (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            client_id   INTEGER REFERENCES clients(id) ON DELETE SET NULL,
            client_name TEXT    NOT NULL,
            amount      REAL    NOT NULL DEFAULT 0,
            sale_date   TEXT    NOT NULL,
            description TEXT,
            created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS notifications (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            message    TEXT    NOT NULL,
            type       TEXT    DEFAULT 'info',
            is_read    INTEGER DEFAULT 0,
            created_at TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS settings (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id      INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
            company_name TEXT    DEFAULT 'My Company',
            currency     TEXT    DEFAULT 'USD',
            created_at   TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            employee_id INTEGER REFERENCES employees(id) ON DELETE SET NULL,
            title       TEXT    NOT NULL,
            description TEXT,
            priority    TEXT    DEFAULT 'medium',
            due_date    TEXT,
            status      TEXT    DEFAULT 'pending',
            created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS feedback (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title       TEXT    NOT NULL,
            description TEXT,
            category    TEXT    DEFAULT 'General',
            status      TEXT    DEFAULT 'open',
            priority    TEXT    DEFAULT 'medium',
            admin_reply TEXT,
            created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
            resolved_at TEXT
        );

        CREATE TABLE IF NOT EXISTS satisfaction_surveys (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            ease_rating INTEGER NOT NULL,
            recommend_rating INTEGER NOT NULL,
            missing_feature TEXT,
            created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS roadmap_items (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title       TEXT    NOT NULL,
            description TEXT,
            status      TEXT    DEFAULT 'planned',
            votes       INTEGER DEFAULT 0,
            created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS invoices (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            invoice_number TEXT    NOT NULL,
            client_id      INTEGER REFERENCES clients(id) ON DELETE SET NULL,
            client_name    TEXT    NOT NULL,
            client_email   TEXT,
            invoice_date   TEXT    NOT NULL,
            due_date       TEXT    NOT NULL,
            currency       TEXT    DEFAULT 'USD',
            notes          TEXT,
            status         TEXT    DEFAULT 'draft',
            subtotal       REAL    DEFAULT 0,
            tax_total      REAL    DEFAULT 0,
            total          REAL    DEFAULT 0,
            paid_at        TEXT,
            created_at     TEXT    NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS invoice_items (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_id  INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
            name        TEXT    NOT NULL,
            quantity    REAL    NOT NULL DEFAULT 1,
            unit_price  REAL    NOT NULL DEFAULT 0,
            tax_percent REAL    DEFAULT 0,
            total       REAL    DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS payments (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_id   INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
            user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            amount       REAL    NOT NULL,
            payment_date TEXT    NOT NULL,
            method       TEXT    DEFAULT 'Bank Transfer',
            notes        TEXT,
            created_at   TEXT    NOT NULL DEFAULT (datetime('now'))
        );
    ''')

    # Idempotent migrations
    migrations = [
        "ALTER TABLE employees ADD COLUMN performance_score REAL DEFAULT 75",
        "ALTER TABLE employees ADD COLUMN attendance INTEGER DEFAULT 95",
        "ALTER TABLE clients   ADD COLUMN priority TEXT DEFAULT 'normal'",
        "ALTER TABLE clients   ADD COLUMN last_contact TEXT",
        "ALTER TABLE clients   ADD COLUMN follow_up_date TEXT",
        "ALTER TABLE tasks     ADD COLUMN description TEXT",
        "ALTER TABLE tasks     ADD COLUMN priority TEXT DEFAULT 'medium'",
        "ALTER TABLE tasks     ADD COLUMN due_date TEXT",
    ]
    for stmt in migrations:
        try:
            db.execute(stmt)
        except Exception:
            pass

    # Normalise legacy 'done' status to 'completed'
    try:
        db.execute("UPDATE tasks SET status='completed' WHERE status='done'")
    except Exception:
        pass

    db.commit()
    db.close()

# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in to access this page.', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

def current_user():
    if 'user_id' not in session:
        return None
    return get_db().execute('SELECT * FROM users WHERE id=?', (session['user_id'],)).fetchone()

CURRENCY_SYMBOLS = {'USD': '$', 'INR': '\u20b9', 'EUR': '\u20ac', 'GBP': '\u00a3', 'AUD': 'A$', 'CAD': 'C$'}


def cur_symbol(code):
    return CURRENCY_SYMBOLS.get((code or 'USD').upper(), (code or '$'))


def user_cur(uid=None):
    """Currency symbol for the given (or current) user."""
    uid = uid or session.get('user_id')
    if uid:
        row = get_db().execute('SELECT currency FROM settings WHERE user_id=?', (uid,)).fetchone()
        if row and row['currency']:
            return cur_symbol(row['currency'])
    return '$'


@app.context_processor
def inject_currency():
    """Make the user's saved currency available to every template as CUR."""
    code = 'USD'
    uid = session.get('user_id')
    if uid:
        try:
            row = get_db().execute('SELECT currency FROM settings WHERE user_id=?', (uid,)).fetchone()
            if row and row['currency']:
                code = row['currency']
        except Exception:
            pass
    return {'CUR': cur_symbol(code), 'CUR_CODE': code, 'cur_symbol': cur_symbol,
            'CURRENCY_SYMBOLS': CURRENCY_SYMBOLS}


def get_settings(uid):
    db = get_db()
    s = db.execute('SELECT * FROM settings WHERE user_id=?', (uid,)).fetchone()
    if not s:
        db.execute('INSERT OR IGNORE INTO settings (user_id) VALUES (?)', (uid,))
        db.commit()
        s = db.execute('SELECT * FROM settings WHERE user_id=?', (uid,)).fetchone()
    return s

def push_notification(uid, message, ntype='info'):
    db = get_db()
    db.execute('INSERT INTO notifications (user_id, message, type) VALUES (?,?,?)',
               (uid, message, ntype))
    db.commit()

def _unread(uid):
    try:
        return get_db().execute(
            'SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0', (uid,)
        ).fetchone()[0]
    except Exception:
        return 0

# ---------------------------------------------------------------------------
# Business logic helpers
# ---------------------------------------------------------------------------

def compute_productivity_scores(uid):
    """Returns list of dicts with per-employee productivity data."""
    db = get_db()
    today = date.today().isoformat()
    rows = db.execute('''
        SELECT e.id, e.name, e.department, e.position,
            COUNT(t.id)                                                   AS assigned,
            SUM(CASE WHEN t.status='completed' THEN 1 ELSE 0 END)        AS completed,
            SUM(CASE WHEN t.status IN ('pending','in_progress')
                      AND t.due_date IS NOT NULL
                      AND t.due_date < ?        THEN 1 ELSE 0 END)       AS overdue
        FROM employees e
        LEFT JOIN tasks t ON t.employee_id=e.id AND t.user_id=e.user_id
        WHERE e.user_id=?
        GROUP BY e.id
        ORDER BY e.name
    ''', (today, uid)).fetchall()
    result = []
    for r in rows:
        assigned  = r['assigned']  or 0
        completed = r['completed'] or 0
        overdue   = r['overdue']   or 0
        score     = round(completed / assigned * 100) if assigned > 0 else 0
        result.append({
            'id':           r['id'],
            'name':         r['name'],
            'department':   r['department'],
            'position':     r['position'],
            'assigned':     assigned,
            'completed':    completed,
            'overdue':      overdue,
            'productivity': score,
        })
    result.sort(key=lambda x: x['productivity'], reverse=True)
    return result

def compute_health_score(uid):
    """
    40% Sales Performance
    30% Employee Productivity
    30% Client Activity
    """
    db = get_db()
    today      = date.today()
    this_month = today.strftime('%Y-%m')
    last_month = (today.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')

    rev_this = db.execute(
        "SELECT COALESCE(SUM(amount),0) FROM sales "
        "WHERE user_id=? AND strftime('%Y-%m',sale_date)=?",
        (uid, this_month)
    ).fetchone()[0] or 0
    rev_last = db.execute(
        "SELECT COALESCE(SUM(amount),0) FROM sales "
        "WHERE user_id=? AND strftime('%Y-%m',sale_date)=?",
        (uid, last_month)
    ).fetchone()[0] or 0

    # 40 pts: Sales Growth
    if rev_last == 0:
        sales_score = 25 if rev_this > 0 else 10
    else:
        growth = (rev_this - rev_last) / rev_last
        sales_score = min(40, max(0, int(20 + growth * 20)))

    # 30 pts: Employee Productivity (avg task completion rate)
    prod_data = compute_productivity_scores(uid)
    if prod_data:
        with_tasks = [p for p in prod_data if p['assigned'] > 0]
        if with_tasks:
            avg_prod = sum(p['productivity'] for p in with_tasks) / len(with_tasks)
        else:
            # No tasks assigned yet — base on performance_score
            avg_perf = db.execute(
                'SELECT AVG(performance_score) FROM employees WHERE user_id=?', (uid,)
            ).fetchone()[0] or 0
            avg_prod = avg_perf
        prod_score = int(avg_prod * 0.30)
    else:
        prod_score = 0

    # 30 pts: Client Activity
    client_count  = db.execute('SELECT COUNT(*) FROM clients WHERE user_id=?', (uid,)).fetchone()[0]
    client_score  = min(30, client_count * 3)

    total = sales_score + prod_score + client_score
    return min(100, max(0, total))

def get_ai_insights(uid):
    db = get_db()
    today      = date.today()
    this_month = today.strftime('%Y-%m')
    last_month = (today.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
    insights   = []

    # Revenue insight
    rev_this = db.execute(
        "SELECT COALESCE(SUM(amount),0) FROM sales "
        "WHERE user_id=? AND strftime('%Y-%m',sale_date)=?",
        (uid, this_month)
    ).fetchone()[0] or 0
    rev_last = db.execute(
        "SELECT COALESCE(SUM(amount),0) FROM sales "
        "WHERE user_id=? AND strftime('%Y-%m',sale_date)=?",
        (uid, last_month)
    ).fetchone()[0] or 0
    if rev_last > 0:
        pct  = round((rev_this - rev_last) / rev_last * 100, 1)
        sign = '+' if pct >= 0 else ''
        insights.append({'icon': '📈' if pct >= 0 else '📉',
                         'text': f'Revenue {sign}{pct}% vs last month',
                         'trend': 'up' if pct >= 0 else 'down'})
    elif rev_this > 0:
        insights.append({'icon': '📈',
                         'text': f'First sales this month — {user_cur(uid)}{rev_this:,.0f} recorded',
                         'trend': 'up'})
    else:
        insights.append({'icon': '💡',
                         'text': 'No sales recorded yet this month — time to close some deals!',
                         'trend': 'neutral'})

    # Top client
    top = db.execute(
        "SELECT client_name, SUM(amount) AS total FROM sales "
        "WHERE user_id=? GROUP BY client_name ORDER BY total DESC LIMIT 1",
        (uid,)
    ).fetchone()
    if top:
        insights.append({'icon': '🏆',
                         'text': f'{top["client_name"]} is your top client ({user_cur(uid)}{top["total"]:,.0f})',
                         'trend': 'up'})

    # Task overdue
    overdue_cnt = db.execute(
        "SELECT COUNT(*) FROM tasks WHERE user_id=? AND status!='completed' "
        "AND due_date IS NOT NULL AND due_date < ?",
        (uid, today.isoformat())
    ).fetchone()[0]
    if overdue_cnt > 0:
        insights.append({'icon': '⚠️',
                         'text': f'{overdue_cnt} overdue task{"s" if overdue_cnt > 1 else ""} need attention',
                         'trend': 'down'})

    # Task completion this week
    week_start = (today - timedelta(days=today.weekday())).isoformat()
    done_week  = db.execute(
        "SELECT COUNT(*) FROM tasks WHERE user_id=? AND status='completed' AND due_date>=?",
        (uid, week_start)
    ).fetchone()[0]
    if done_week > 0:
        insights.append({'icon': '✅',
                         'text': f'{done_week} task{"s" if done_week > 1 else ""} completed this week — great work!',
                         'trend': 'up'})

    # Follow-up due
    due = db.execute(
        "SELECT COUNT(*) FROM clients WHERE user_id=? "
        "AND follow_up_date IS NOT NULL AND follow_up_date <= ?",
        (uid, today.isoformat())
    ).fetchone()[0]
    if due > 0:
        insights.append({'icon': '🔔',
                         'text': f'{due} client follow-up{"s" if due > 1 else ""} due today or overdue',
                         'trend': 'down'})

    # Employee count
    emp_count = db.execute('SELECT COUNT(*) FROM employees WHERE user_id=?', (uid,)).fetchone()[0]
    if emp_count > 0:
        avg_score = db.execute(
            'SELECT AVG(performance_score) FROM employees WHERE user_id=?', (uid,)
        ).fetchone()[0] or 0
        insights.append({'icon': '👥',
                         'text': f'{emp_count} team member{"s" if emp_count > 1 else ""} — avg performance {avg_score:.0f}/100',
                         'trend': 'neutral'})

    return insights[:5]

def seed_demo_tasks(uid):
    """Auto-generate sample tasks if the user has none."""
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    existing = db.execute('SELECT COUNT(*) FROM tasks WHERE user_id=?', (uid,)).fetchone()[0]
    if existing > 0:
        db.close()
        return
    today = date.today()
    emp   = db.execute('SELECT id FROM employees WHERE user_id=? LIMIT 1', (uid,)).fetchone()
    eid   = emp['id'] if emp else None
    demos = [
        (uid, eid,  'Follow up with Client ABC',
         'Schedule a follow-up call to discuss Q3 contract renewal.',
         'high',   (today + timedelta(days=1)).isoformat(),  'pending'),
        (uid, None, 'Update Monthly Sales Report',
         'Compile sales data and generate the monthly performance report.',
         'medium', (today + timedelta(days=3)).isoformat(),  'in_progress'),
        (uid, eid,  'Review Employee Performance',
         'Conduct quarterly performance reviews for all team members.',
         'medium', (today + timedelta(days=7)).isoformat(),  'pending'),
        (uid, None, 'Prepare Business Analytics Report',
         'Analyse KPIs and prepare the quarterly business analytics deck.',
         'low',    (today + timedelta(days=5)).isoformat(),  'pending'),
        (uid, eid,  'Onboard New Team Member',
         'Prepare onboarding checklist and schedule introductory sessions.',
         'high',   (today - timedelta(days=1)).isoformat(),  'pending'),
    ]
    db.executemany(
        'INSERT INTO tasks (user_id,employee_id,title,description,priority,due_date,status) '
        'VALUES (?,?,?,?,?,?,?)',
        demos
    )
    db.commit()
    db.close()

def get_task_stats(uid):
    db = get_db()
    today = date.today().isoformat()
    total     = db.execute('SELECT COUNT(*) FROM tasks WHERE user_id=?', (uid,)).fetchone()[0]
    pending   = db.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND status='pending'", (uid,)).fetchone()[0]
    in_prog   = db.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND status='in_progress'", (uid,)).fetchone()[0]
    completed = db.execute("SELECT COUNT(*) FROM tasks WHERE user_id=? AND status='completed'", (uid,)).fetchone()[0]
    overdue   = db.execute(
        "SELECT COUNT(*) FROM tasks WHERE user_id=? AND status!='completed' "
        "AND due_date IS NOT NULL AND due_date < ?",
        (uid, today)
    ).fetchone()[0]
    due_today = db.execute(
        "SELECT COUNT(*) FROM tasks WHERE user_id=? AND status!='completed' AND due_date=?",
        (uid, today)
    ).fetchone()[0]
    week_start = (date.today() - timedelta(days=date.today().weekday())).isoformat()
    done_week  = db.execute(
        "SELECT COUNT(*) FROM tasks WHERE user_id=? AND status='completed' AND due_date>=?",
        (uid, week_start)
    ).fetchone()[0]
    return dict(total=total, pending=pending, in_progress=in_prog,
                completed=completed, overdue=overdue,
                due_today=due_today, done_week=done_week)

# ---------------------------------------------------------------------------
# PUBLIC: Landing Page
# ---------------------------------------------------------------------------

@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return render_template('landing.html')

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        identifier = request.form.get('identifier', '').strip()
        password   = request.form.get('password', '')
        if not identifier or not password:
            flash('Please fill in all fields.', 'danger')
            return render_template('login.html')
        db   = get_db()
        user = db.execute(
            'SELECT * FROM users WHERE email=? OR username=?',
            (identifier, identifier)
        ).fetchone()
        if user and check_password_hash(user['password'], password):
            session['user_id']  = user['id']
            session['username'] = user['username']
            flash(f'Welcome back, {user["username"]}!', 'success')
            return redirect(url_for('dashboard'))
        flash('Invalid credentials. Please try again.', 'danger')
    return render_template('login.html')

@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        username  = request.form.get('username', '').strip()
        email     = request.form.get('email', '').strip().lower()
        password  = request.form.get('password', '')
        password2 = request.form.get('password2', '')
        errors = []
        if not all([username, email, password]):
            errors.append('All fields are required.')
        if password != password2:
            errors.append('Passwords do not match.')
        if len(password) < 6:
            errors.append('Password must be at least 6 characters.')
        if errors:
            for e in errors:
                flash(e, 'danger')
            return render_template('signup.html')
        db = get_db()
        if db.execute('SELECT id FROM users WHERE email=? OR username=?', (email, username)).fetchone():
            flash('An account with that email or username already exists.', 'danger')
            return render_template('signup.html')
        pw_hash = generate_password_hash(password)
        db.execute('INSERT INTO users (username,email,password) VALUES (?,?,?)', (username, email, pw_hash))
        db.commit()
        flash('Account created! Please log in.', 'success')
        return redirect(url_for('login'))
    return render_template('signup.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.', 'info')
    return redirect(url_for('login'))

# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@app.route('/dashboard')
@login_required
def dashboard():
    db  = get_db()
    uid = session['user_id']

    # Seed demo tasks for new users
    seed_demo_tasks(uid)

    emp_count    = db.execute('SELECT COUNT(*) FROM employees WHERE user_id=?', (uid,)).fetchone()[0]
    client_count = db.execute('SELECT COUNT(*) FROM clients   WHERE user_id=?', (uid,)).fetchone()[0]
    sale_count   = db.execute('SELECT COUNT(*) FROM sales     WHERE user_id=?', (uid,)).fetchone()[0]
    revenue      = db.execute('SELECT COALESCE(SUM(amount),0) FROM sales WHERE user_id=?', (uid,)).fetchone()[0]

    monthly = db.execute('''
        SELECT strftime('%Y-%m', sale_date) AS month, SUM(amount) AS total
        FROM   sales WHERE user_id=? AND sale_date >= date('now','-6 months')
        GROUP  BY month ORDER BY month
    ''', (uid,)).fetchall()

    recent_sales = db.execute('''
        SELECT s.*, c.name AS cname FROM sales s
        LEFT JOIN clients c ON s.client_id=c.id
        WHERE s.user_id=? ORDER BY s.created_at DESC LIMIT 5
    ''', (uid,)).fetchall()

    top_clients = db.execute('''
        SELECT client_name, SUM(amount) AS total FROM sales
        WHERE user_id=? GROUP BY client_name ORDER BY total DESC LIMIT 5
    ''', (uid,)).fetchall()

    health_score = compute_health_score(uid)
    ai_insights  = get_ai_insights(uid)
    sett         = get_settings(uid)
    unread_count = _unread(uid)

    follow_ups = db.execute(
        "SELECT * FROM clients WHERE user_id=? AND follow_up_date IS NOT NULL "
        "AND follow_up_date<=? ORDER BY follow_up_date LIMIT 3",
        (uid, date.today().isoformat())
    ).fetchall()

    top_employees = db.execute(
        'SELECT * FROM employees WHERE user_id=? ORDER BY performance_score DESC LIMIT 5',
        (uid,)
    ).fetchall()

    # Task stats for dashboard
    task_stats = get_task_stats(uid)

    # Invoice stats for dashboard
    today_iso = date.today().isoformat()
    week_end  = (date.today() + timedelta(days=7)).isoformat()
    inv_outstanding = db.execute(
        "SELECT COALESCE(SUM(total),0) FROM invoices WHERE user_id=? AND status IN ('sent','overdue')", (uid,)
    ).fetchone()[0] or 0
    inv_due_week = db.execute(
        "SELECT COUNT(*) FROM invoices WHERE user_id=? AND status IN ('sent','draft') AND due_date BETWEEN ? AND ?",
        (uid, today_iso, week_end)
    ).fetchone()[0]
    inv_collected = db.execute(
        "SELECT COALESCE(SUM(total),0) FROM invoices WHERE user_id=? AND status='paid'", (uid,)
    ).fetchone()[0] or 0
    # Auto-mark overdue
    db.execute(
        "UPDATE invoices SET status='overdue' WHERE user_id=? AND status='sent' AND due_date < ?",
        (uid, today_iso)
    )
    db.commit()

    # Recent tasks
    recent_tasks = db.execute('''
        SELECT t.*, e.name AS emp_name
        FROM tasks t LEFT JOIN employees e ON t.employee_id=e.id
        WHERE t.user_id=? ORDER BY t.created_at DESC LIMIT 6
    ''', (uid,)).fetchall()

    # Generate task-related notifications
    today = date.today().isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    # Tasks due tomorrow
    due_tomorrow = db.execute(
        "SELECT t.title FROM tasks t WHERE t.user_id=? AND t.status!='completed' AND t.due_date=?",
        (uid, tomorrow)
    ).fetchall()
    for t in due_tomorrow:
        existing = db.execute(
            "SELECT id FROM notifications WHERE user_id=? AND message LIKE ? AND created_at>=date('now','-1 day')",
            (uid, f'%{t["title"][:30]}%due tomorrow%')
        ).fetchone()
        if not existing:
            push_notification(uid, f'Task due tomorrow: "{t["title"]}"', 'warning')

    # Newly overdue tasks
    newly_overdue = db.execute(
        "SELECT t.title FROM tasks t WHERE t.user_id=? AND t.status!='completed' "
        "AND t.due_date IS NOT NULL AND t.due_date=date('now','-1 day')",
        (uid,)
    ).fetchall()
    for t in newly_overdue:
        existing = db.execute(
            "SELECT id FROM notifications WHERE user_id=? AND message LIKE ? AND created_at>=date('now','-1 day')",
            (uid, f'%{t["title"][:30]}%overdue%')
        ).fetchone()
        if not existing:
            push_notification(uid, f'Task overdue: "{t["title"]}" was due yesterday', 'danger')

    return render_template('dashboard.html',
        user=current_user(), emp_count=emp_count, client_count=client_count,
        sale_count=sale_count, revenue=revenue, monthly=monthly,
        recent_sales=recent_sales, top_clients=top_clients,
        health_score=health_score, ai_insights=ai_insights,
        sett=sett, unread_count=unread_count,
        follow_ups=follow_ups, top_employees=top_employees,
        task_stats=task_stats, recent_tasks=recent_tasks,
        today=date.today().isoformat(),
        inv_outstanding=inv_outstanding,
        inv_due_week=inv_due_week,
        inv_collected=inv_collected,
    )

# ---------------------------------------------------------------------------
# Chart data
# ---------------------------------------------------------------------------

@app.route('/chart-data')
@login_required
def chart_data():
    db  = get_db()
    uid = session['user_id']
    rows = db.execute('''
        SELECT strftime('%b %Y', sale_date) AS label, SUM(amount) AS total
        FROM   sales WHERE user_id=? AND sale_date >= date('now','-6 months')
        GROUP  BY strftime('%Y-%m', sale_date) ORDER BY sale_date
    ''', (uid,)).fetchall()
    return jsonify({'labels': [r['label'] for r in rows],
                    'values': [r['total'] for r in rows]})

@app.route('/analytics-data')
@login_required
def analytics_data():
    db  = get_db()
    uid = session['user_id']

    rev = db.execute('''
        SELECT strftime('%b %Y', sale_date) AS label, SUM(amount) AS total
        FROM sales WHERE user_id=? AND sale_date >= date('now','-12 months')
        GROUP BY strftime('%Y-%m', sale_date) ORDER BY sale_date
    ''', (uid,)).fetchall()

    cl_growth = db.execute('''
        SELECT strftime('%b %Y', created_at) AS label, COUNT(*) AS count
        FROM clients WHERE user_id=? AND created_at >= date('now','-12 months')
        GROUP BY strftime('%Y-%m', created_at) ORDER BY created_at
    ''', (uid,)).fetchall()

    emp_growth = db.execute('''
        SELECT strftime('%b %Y', created_at) AS label, COUNT(*) AS count
        FROM employees WHERE user_id=? AND created_at >= date('now','-12 months')
        GROUP BY strftime('%Y-%m', created_at) ORDER BY created_at
    ''', (uid,)).fetchall()

    sales_trend = db.execute('''
        SELECT strftime('%b %Y', sale_date) AS label, COUNT(*) AS count
        FROM sales WHERE user_id=? AND sale_date >= date('now','-12 months')
        GROUP BY strftime('%Y-%m', sale_date) ORDER BY sale_date
    ''', (uid,)).fetchall()

    return jsonify({
        'revenue':    {'labels': [r['label'] for r in rev],        'values': [r['total'] for r in rev]},
        'clients':    {'labels': [r['label'] for r in cl_growth],  'values': [r['count'] for r in cl_growth]},
        'employees':  {'labels': [r['label'] for r in emp_growth], 'values': [r['count'] for r in emp_growth]},
        'salesTrend': {'labels': [r['label'] for r in sales_trend],'values': [r['count'] for r in sales_trend]},
    })

# ---------------------------------------------------------------------------
# Task Management
# ---------------------------------------------------------------------------

@app.route('/tasks')
@login_required
def tasks():
    db     = get_db()
    uid    = session['user_id']
    status = request.args.get('status', '').strip()
    q      = request.args.get('q', '').strip()
    today  = date.today().isoformat()

    query  = '''
        SELECT t.*, e.name AS emp_name
        FROM tasks t LEFT JOIN employees e ON t.employee_id=e.id
        WHERE t.user_id=?
    '''
    params = [uid]

    if status == 'overdue':
        query  += " AND t.status!='completed' AND t.due_date IS NOT NULL AND t.due_date < ?"
        params += [today]
    elif status:
        query  += ' AND t.status=?'
        params += [status]

    if q:
        query  += ' AND (t.title LIKE ? OR t.description LIKE ?)'
        params += [f'%{q}%', f'%{q}%']

    query += ' ORDER BY CASE t.priority WHEN "high" THEN 1 WHEN "medium" THEN 2 ELSE 3 END, t.due_date ASC NULLS LAST, t.created_at DESC'

    task_list = db.execute(query, params).fetchall()
    emps      = db.execute('SELECT id,name FROM employees WHERE user_id=? ORDER BY name', (uid,)).fetchall()
    stats     = get_task_stats(uid)

    return render_template('tasks.html',
        user=current_user(), tasks=task_list, employees=emps,
        task_stats=stats, status_filter=status, q=q,
        today=today, unread_count=_unread(uid)
    )

@app.route('/tasks/add', methods=['POST'])
@login_required
def task_add():
    uid   = session['user_id']
    title = request.form.get('title', '').strip()
    if not title:
        flash('Task title is required.', 'danger')
        return redirect(url_for('tasks'))

    desc    = request.form.get('description', '').strip() or None
    priority= request.form.get('priority', 'medium')
    due     = request.form.get('due_date', '') or None
    status  = request.form.get('status', 'pending')
    eid     = request.form.get('employee_id') or None

    db = get_db()
    db.execute(
        'INSERT INTO tasks (user_id,employee_id,title,description,priority,due_date,status) '
        'VALUES (?,?,?,?,?,?,?)',
        (uid, eid, title, desc, priority, due, status)
    )
    db.commit()

    if eid:
        emp = db.execute('SELECT name FROM employees WHERE id=?', (eid,)).fetchone()
        if emp:
            push_notification(uid, f'Task assigned to {emp["name"]}: "{title}"', 'info')

    flash(f'Task "{title}" created.', 'success')
    return redirect(url_for('tasks'))

@app.route('/tasks/edit/<int:tid>', methods=['GET', 'POST'])
@login_required
def task_edit(tid):
    db  = get_db()
    uid = session['user_id']
    t   = db.execute('SELECT * FROM tasks WHERE id=? AND user_id=?', (tid, uid)).fetchone()
    if not t:
        flash('Task not found.', 'danger')
        return redirect(url_for('tasks'))

    emps = db.execute('SELECT id,name FROM employees WHERE user_id=? ORDER BY name', (uid,)).fetchall()

    if request.method == 'POST':
        title    = request.form.get('title', '').strip()
        desc     = request.form.get('description', '').strip() or None
        priority = request.form.get('priority', 'medium')
        due      = request.form.get('due_date', '') or None
        status   = request.form.get('status', 'pending')
        eid      = request.form.get('employee_id') or None

        if not title:
            flash('Task title is required.', 'danger')
            return render_template('task_form.html', user=current_user(), task=t,
                                   employees=emps, unread_count=_unread(uid))

        db.execute(
            'UPDATE tasks SET title=?,description=?,priority=?,due_date=?,status=?,employee_id=? '
            'WHERE id=? AND user_id=?',
            (title, desc, priority, due, status, eid, tid, uid)
        )
        db.commit()

        if status == 'completed' and t['status'] != 'completed':
            push_notification(uid, f'Task completed: "{title}"', 'success')

        flash(f'Task "{title}" updated.', 'success')
        return redirect(url_for('tasks'))

    return render_template('task_form.html', user=current_user(), task=t,
                           employees=emps, unread_count=_unread(uid))

@app.route('/tasks/complete/<int:tid>', methods=['POST'])
@login_required
def task_complete(tid):
    uid = session['user_id']
    db  = get_db()
    t   = db.execute('SELECT title FROM tasks WHERE id=? AND user_id=?', (tid, uid)).fetchone()
    if t:
        db.execute("UPDATE tasks SET status='completed' WHERE id=? AND user_id=?", (tid, uid))
        db.commit()
        push_notification(uid, f'Task completed: "{t["title"]}"', 'success')
        flash('Task marked as completed.', 'success')
    return redirect(request.referrer or url_for('tasks'))

@app.route('/tasks/status/<int:tid>', methods=['POST'])
@login_required
def task_status(tid):
    uid    = session['user_id']
    db     = get_db()
    new_st = request.form.get('status', 'pending')
    if new_st not in ('pending', 'in_progress', 'completed'):
        new_st = 'pending'
    db.execute('UPDATE tasks SET status=? WHERE id=? AND user_id=?', (new_st, tid, uid))
    db.commit()
    return redirect(request.referrer or url_for('tasks'))

@app.route('/tasks/delete/<int:tid>', methods=['POST'])
@login_required
def task_delete(tid):
    uid = session['user_id']
    db  = get_db()
    db.execute('DELETE FROM tasks WHERE id=? AND user_id=?', (tid, uid))
    db.commit()
    flash('Task deleted.', 'success')
    return redirect(request.referrer or url_for('tasks'))

# ---------------------------------------------------------------------------
# Employee Management
# ---------------------------------------------------------------------------

@app.route('/employees')
@login_required
def employees():
    db  = get_db()
    uid = session['user_id']
    q    = request.args.get('q', '').strip()
    dept = request.args.get('dept', '').strip()
    query  = 'SELECT * FROM employees WHERE user_id=?'
    params = [uid]
    if q:
        query += ' AND (name LIKE ? OR position LIKE ?)'
        params += [f'%{q}%', f'%{q}%']
    if dept:
        query += ' AND department=?'
        params += [dept]
    query += ' ORDER BY name'
    emps  = db.execute(query, params).fetchall()
    depts = db.execute('SELECT DISTINCT department FROM employees WHERE user_id=? ORDER BY department', (uid,)).fetchall()
    return render_template('employees.html',
        user=current_user(), employees=emps, departments=depts,
        q=q, selected_dept=dept, unread_count=_unread(uid))

@app.route('/employees/add', methods=['GET', 'POST'])
@login_required
def employee_add():
    if request.method == 'POST':
        name   = request.form.get('name', '').strip()
        pos    = request.form.get('position', '').strip()
        dept   = request.form.get('department', '').strip()
        salary = request.form.get('salary', '0').strip()
        jdate  = request.form.get('joining_date', '').strip()
        perf   = request.form.get('performance_score', '75').strip()
        attend = request.form.get('attendance', '95').strip()
        if not all([name, pos, dept, jdate]):
            flash('Please fill in all required fields.', 'danger')
            return render_template('employee_form.html', user=current_user(), action='Add',
                                   emp=request.form, unread_count=_unread(session['user_id']))
        try:   salary = float(salary)
        except: salary = 0.0
        try:   perf = float(perf)
        except: perf = 75.0
        try:   attend = int(attend)
        except: attend = 95
        db = get_db()
        db.execute(
            'INSERT INTO employees (user_id,name,position,department,salary,joining_date,performance_score,attendance) '
            'VALUES (?,?,?,?,?,?,?,?)',
            (session['user_id'], name, pos, dept, salary, jdate, perf, attend)
        )
        db.commit()
        push_notification(session['user_id'], f'New employee "{name}" added to {dept}', 'success')
        flash(f'Employee "{name}" added.', 'success')
        return redirect(url_for('employees'))
    return render_template('employee_form.html', user=current_user(), action='Add',
                           emp={}, unread_count=_unread(session['user_id']))

@app.route('/employees/edit/<int:eid>', methods=['GET', 'POST'])
@login_required
def employee_edit(eid):
    db  = get_db()
    uid = session['user_id']
    emp = db.execute('SELECT * FROM employees WHERE id=? AND user_id=?', (eid, uid)).fetchone()
    if not emp:
        flash('Employee not found.', 'danger')
        return redirect(url_for('employees'))
    if request.method == 'POST':
        name   = request.form.get('name', '').strip()
        pos    = request.form.get('position', '').strip()
        dept   = request.form.get('department', '').strip()
        salary = request.form.get('salary', '0').strip()
        jdate  = request.form.get('joining_date', '').strip()
        perf   = request.form.get('performance_score', '75').strip()
        attend = request.form.get('attendance', '95').strip()
        if not all([name, pos, dept, jdate]):
            flash('Please fill in all required fields.', 'danger')
            return render_template('employee_form.html', user=current_user(), action='Edit',
                                   emp=request.form, unread_count=_unread(uid))
        try:   salary = float(salary)
        except: salary = 0.0
        try:   perf = float(perf)
        except: perf = 75.0
        try:   attend = int(attend)
        except: attend = 95
        db.execute(
            'UPDATE employees SET name=?,position=?,department=?,salary=?,joining_date=?,performance_score=?,attendance=? '
            'WHERE id=? AND user_id=?',
            (name, pos, dept, salary, jdate, perf, attend, eid, uid)
        )
        db.commit()
        flash(f'Employee "{name}" updated.', 'success')
        return redirect(url_for('employees'))
    return render_template('employee_form.html', user=current_user(), action='Edit',
                           emp=emp, unread_count=_unread(uid))

@app.route('/employees/delete/<int:eid>', methods=['POST'])
@login_required
def employee_delete(eid):
    db  = get_db()
    uid = session['user_id']
    emp = db.execute('SELECT name FROM employees WHERE id=? AND user_id=?', (eid, uid)).fetchone()
    if emp:
        db.execute('DELETE FROM employees WHERE id=? AND user_id=?', (eid, uid))
        db.commit()
        flash(f'Employee "{emp["name"]}" deleted.', 'success')
    return redirect(url_for('employees'))

# ---------------------------------------------------------------------------
# Performance & Productivity
# ---------------------------------------------------------------------------

@app.route('/performance')
@login_required
def performance():
    db  = get_db()
    uid = session['user_id']
    emps = db.execute(
        'SELECT *, (performance_score * 0.6 + attendance * 0.4) AS composite '
        'FROM employees WHERE user_id=? ORDER BY composite DESC',
        (uid,)
    ).fetchall()

    productivity = compute_productivity_scores(uid)

    recent_tasks = db.execute('''
        SELECT t.*, e.name AS emp_name
        FROM tasks t LEFT JOIN employees e ON t.employee_id=e.id
        WHERE t.user_id=? ORDER BY t.created_at DESC LIMIT 20
    ''', (uid,)).fetchall()

    task_stats = get_task_stats(uid)

    return render_template('performance.html',
        user=current_user(), employees=emps,
        productivity=productivity, tasks=recent_tasks,
        task_stats=task_stats, unread_count=_unread(uid),
        today=date.today().isoformat())

# ---------------------------------------------------------------------------
# Client Management
# ---------------------------------------------------------------------------

@app.route('/clients')
@login_required
def clients():
    db       = get_db()
    uid      = session['user_id']
    q        = request.args.get('q', '').strip()
    priority = request.args.get('priority', '').strip()
    query    = 'SELECT * FROM clients WHERE user_id=?'
    params   = [uid]
    if q:
        query  += ' AND (name LIKE ? OR email LIKE ? OR phone LIKE ?)'
        params += [f'%{q}%', f'%{q}%', f'%{q}%']
    if priority:
        query  += ' AND priority=?'
        params += [priority]
    query += ' ORDER BY CASE priority WHEN "high" THEN 1 WHEN "normal" THEN 2 WHEN "low" THEN 3 ELSE 4 END, name'
    cls   = db.execute(query, params).fetchall()
    today = date.today().isoformat()
    return render_template('clients.html', user=current_user(), clients=cls, q=q,
                           selected_priority=priority, today=today, unread_count=_unread(uid))

@app.route('/clients/add', methods=['GET', 'POST'])
@login_required
def client_add():
    if request.method == 'POST':
        name      = request.form.get('name', '').strip()
        email     = request.form.get('email', '').strip()
        phone     = request.form.get('phone', '').strip()
        notes     = request.form.get('notes', '').strip()
        priority  = request.form.get('priority', 'normal')
        last_c    = request.form.get('last_contact', '') or None
        follow_up = request.form.get('follow_up_date', '') or None
        if not name:
            flash('Client name is required.', 'danger')
            return render_template('client_form.html', user=current_user(), action='Add',
                                   cl=request.form, unread_count=_unread(session['user_id']))
        db = get_db()
        db.execute(
            'INSERT INTO clients (user_id,name,email,phone,notes,priority,last_contact,follow_up_date) '
            'VALUES (?,?,?,?,?,?,?,?)',
            (session['user_id'], name, email, phone, notes, priority, last_c, follow_up)
        )
        db.commit()
        push_notification(session['user_id'], f'New client "{name}" added', 'info')
        flash(f'Client "{name}" added.', 'success')
        return redirect(url_for('clients'))
    return render_template('client_form.html', user=current_user(), action='Add',
                           cl={}, unread_count=_unread(session['user_id']))

@app.route('/clients/edit/<int:cid>', methods=['GET', 'POST'])
@login_required
def client_edit(cid):
    db  = get_db()
    uid = session['user_id']
    cl  = db.execute('SELECT * FROM clients WHERE id=? AND user_id=?', (cid, uid)).fetchone()
    if not cl:
        flash('Client not found.', 'danger')
        return redirect(url_for('clients'))
    if request.method == 'POST':
        name      = request.form.get('name', '').strip()
        email     = request.form.get('email', '').strip()
        phone     = request.form.get('phone', '').strip()
        notes     = request.form.get('notes', '').strip()
        priority  = request.form.get('priority', 'normal')
        last_c    = request.form.get('last_contact', '') or None
        follow_up = request.form.get('follow_up_date', '') or None
        if not name:
            flash('Client name is required.', 'danger')
            return render_template('client_form.html', user=current_user(), action='Edit',
                                   cl=request.form, unread_count=_unread(uid))
        db.execute(
            'UPDATE clients SET name=?,email=?,phone=?,notes=?,priority=?,last_contact=?,follow_up_date=? '
            'WHERE id=? AND user_id=?',
            (name, email, phone, notes, priority, last_c, follow_up, cid, uid)
        )
        db.commit()
        flash(f'Client "{name}" updated.', 'success')
        return redirect(url_for('clients'))
    return render_template('client_form.html', user=current_user(), action='Edit',
                           cl=cl, unread_count=_unread(uid))

@app.route('/clients/delete/<int:cid>', methods=['POST'])
@login_required
def client_delete(cid):
    db  = get_db()
    uid = session['user_id']
    cl  = db.execute('SELECT name FROM clients WHERE id=? AND user_id=?', (cid, uid)).fetchone()
    if cl:
        db.execute('DELETE FROM clients WHERE id=? AND user_id=?', (cid, uid))
        db.commit()
        flash(f'Client "{cl["name"]}" deleted.', 'success')
    return redirect(url_for('clients'))

# ---------------------------------------------------------------------------
# Sales Management
# ---------------------------------------------------------------------------

@app.route('/sales')
@login_required
def sales():
    db    = get_db()
    uid   = session['user_id']
    q     = request.args.get('q', '').strip()
    month = request.args.get('month', '').strip()
    query  = 'SELECT * FROM sales WHERE user_id=?'
    params = [uid]
    if q:
        query  += ' AND (client_name LIKE ? OR description LIKE ?)'
        params += [f'%{q}%', f'%{q}%']
    if month:
        query  += " AND strftime('%Y-%m',sale_date)=?"
        params += [month]
    query += ' ORDER BY sale_date DESC'
    sl = db.execute(query, params).fetchall()
    monthly = db.execute('''
        SELECT strftime('%Y-%m',sale_date) AS month, COUNT(*) AS count, SUM(amount) AS total
        FROM sales WHERE user_id=? GROUP BY month ORDER BY month DESC LIMIT 12
    ''', (uid,)).fetchall()
    total_revenue = db.execute(
        'SELECT COALESCE(SUM(amount),0) FROM sales WHERE user_id=?', (uid,)
    ).fetchone()[0]
    return render_template('sales.html', user=current_user(), sales=sl, monthly=monthly,
                           q=q, selected_month=month, total_revenue=total_revenue,
                           unread_count=_unread(uid))

@app.route('/sales/add', methods=['GET', 'POST'])
@login_required
def sale_add():
    db  = get_db()
    uid = session['user_id']
    cls = db.execute('SELECT id,name FROM clients WHERE user_id=? ORDER BY name', (uid,)).fetchall()
    if request.method == 'POST':
        client_name = request.form.get('client_name', '').strip()
        client_id   = request.form.get('client_id') or None
        amount      = request.form.get('amount', '0').strip()
        sale_date   = request.form.get('sale_date', '').strip()
        description = request.form.get('description', '').strip()
        if not client_name or not sale_date:
            flash('Client name and date are required.', 'danger')
            return render_template('sale_form.html', user=current_user(), action='Add',
                                   sale=request.form, clients=cls, unread_count=_unread(uid))
        try:   amount = float(amount)
        except: amount = 0.0
        db.execute(
            'INSERT INTO sales (user_id,client_id,client_name,amount,sale_date,description) '
            'VALUES (?,?,?,?,?,?)',
            (uid, client_id, client_name, amount, sale_date, description)
        )
        db.commit()
        if amount >= 10000:
            push_notification(uid, f'Revenue milestone: {user_cur(uid)}{amount:,.0f} sale recorded!', 'success')
        flash('Sale recorded.', 'success')
        return redirect(url_for('sales'))
    return render_template('sale_form.html', user=current_user(), action='Add',
                           sale={'sale_date': date.today().isoformat()}, clients=cls,
                           unread_count=_unread(uid))

@app.route('/sales/edit/<int:sid>', methods=['GET', 'POST'])
@login_required
def sale_edit(sid):
    db  = get_db()
    uid = session['user_id']
    sl  = db.execute('SELECT * FROM sales WHERE id=? AND user_id=?', (sid, uid)).fetchone()
    if not sl:
        flash('Sale not found.', 'danger')
        return redirect(url_for('sales'))
    cls = db.execute('SELECT id,name FROM clients WHERE user_id=? ORDER BY name', (uid,)).fetchall()
    if request.method == 'POST':
        client_name = request.form.get('client_name', '').strip()
        client_id   = request.form.get('client_id') or None
        amount      = request.form.get('amount', '0').strip()
        sale_date   = request.form.get('sale_date', '').strip()
        description = request.form.get('description', '').strip()
        try:   amount = float(amount)
        except: amount = 0.0
        db.execute(
            'UPDATE sales SET client_id=?,client_name=?,amount=?,sale_date=?,description=? '
            'WHERE id=? AND user_id=?',
            (client_id, client_name, amount, sale_date, description, sid, uid)
        )
        db.commit()
        flash('Sale updated.', 'success')
        return redirect(url_for('sales'))
    return render_template('sale_form.html', user=current_user(), action='Edit', sale=sl,
                           clients=cls, unread_count=_unread(uid))

@app.route('/sales/delete/<int:sid>', methods=['POST'])
@login_required
def sale_delete(sid):
    db  = get_db()
    uid = session['user_id']
    if db.execute('SELECT id FROM sales WHERE id=? AND user_id=?', (sid, uid)).fetchone():
        db.execute('DELETE FROM sales WHERE id=? AND user_id=?', (sid, uid))
        db.commit()
        flash('Sale deleted.', 'success')
    return redirect(url_for('sales'))

# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------

@app.route('/analytics')
@login_required
def analytics():
    uid = session['user_id']
    return render_template('analytics.html', user=current_user(), unread_count=_unread(uid))

# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------

@app.route('/notifications')
@login_required
def notifications():
    db     = get_db()
    uid    = session['user_id']
    notifs = db.execute(
        'SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 50', (uid,)
    ).fetchall()
    db.execute('UPDATE notifications SET is_read=1 WHERE user_id=?', (uid,))
    db.commit()
    return render_template('notifications.html', user=current_user(),
                           notifications=notifs, unread_count=0)

@app.route('/notifications/clear', methods=['POST'])
@login_required
def notifications_clear():
    uid = session['user_id']
    get_db().execute('DELETE FROM notifications WHERE user_id=?', (uid,))
    get_db().commit()
    flash('All notifications cleared.', 'success')
    return redirect(url_for('notifications'))

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

@app.route('/settings', methods=['GET', 'POST'])
@login_required
def settings():
    uid  = session['user_id']
    sett = get_settings(uid)
    if request.method == 'POST':
        company  = request.form.get('company_name', 'My Company').strip()
        currency = request.form.get('currency', 'USD')
        db = get_db()
        db.execute('UPDATE settings SET company_name=?,currency=? WHERE user_id=?',
                   (company, currency, uid))
        db.commit()
        flash('Settings saved.', 'success')
        return redirect(url_for('settings'))
    return render_template('settings.html', user=current_user(), sett=sett,
                           unread_count=_unread(uid))

# ---------------------------------------------------------------------------
# Reports Center
# ---------------------------------------------------------------------------

def get_report_data(uid, date_from, date_to, emp_id=None, dept=None):
    db      = get_db()
    today_d = date.today()

    # --- Sales ---
    sp = [uid, date_from, date_to]
    sales_rows = db.execute(
        "SELECT * FROM sales WHERE user_id=? AND sale_date>=? AND sale_date<=? ORDER BY sale_date DESC", sp
    ).fetchall()
    monthly_revenue = db.execute('''
        SELECT strftime('%Y-%m', sale_date) AS month,
               COUNT(*) AS count,
               COALESCE(SUM(amount),0) AS total
        FROM sales WHERE user_id=? AND sale_date>=? AND sale_date<=?
        GROUP BY month ORDER BY month
    ''', sp).fetchall()
    top_clients_by_rev = db.execute('''
        SELECT client_name, COUNT(*) AS cnt, COALESCE(SUM(amount),0) AS total
        FROM sales WHERE user_id=? AND sale_date>=? AND sale_date<=?
        GROUP BY client_name ORDER BY total DESC LIMIT 8
    ''', sp).fetchall()
    total_revenue = sum(float(r['total']) for r in monthly_revenue)

    # --- Employees ---
    eq = 'SELECT * FROM employees WHERE user_id=?'; ep = [uid]
    if dept:   eq += ' AND department=?'; ep.append(dept)
    if emp_id: eq += ' AND id=?';         ep.append(emp_id)
    emp_rows = db.execute(eq + ' ORDER BY name', ep).fetchall()

    productivity = compute_productivity_scores(uid)
    if emp_id:
        try: productivity = [p for p in productivity if p['id'] == int(emp_id)]
        except: pass
    if dept:
        productivity = [p for p in productivity if p['department'] == dept]

    # --- Clients ---
    this_month = today_d.strftime('%Y-%m')
    clients_all = db.execute('SELECT * FROM clients WHERE user_id=? ORDER BY name', (uid,)).fetchall()
    new_this_month  = [c for c in clients_all if c['created_at'] and c['created_at'][:7] == this_month]
    follow_ups_due  = [c for c in clients_all
                       if c['follow_up_date'] and c['follow_up_date'] <= today_d.isoformat()]
    active_clients  = db.execute('''
        SELECT c.id, c.name, c.email, c.priority, c.follow_up_date,
               COUNT(s.id) AS sale_count, COALESCE(SUM(s.amount),0) AS total_spent
        FROM clients c LEFT JOIN sales s ON s.client_name=c.name AND s.user_id=c.user_id
        WHERE c.user_id=? GROUP BY c.id ORDER BY total_spent DESC LIMIT 10
    ''', (uid,)).fetchall()

    # --- Tasks ---
    task_stats = get_task_stats(uid)
    tasks_all  = db.execute('''
        SELECT t.*, e.name AS emp_name
        FROM tasks t LEFT JOIN employees e ON t.employee_id=e.id
        WHERE t.user_id=? ORDER BY t.created_at DESC
    ''', (uid,)).fetchall()
    task_by_emp = db.execute('''
        SELECT e.name,
               COUNT(t.id) AS total,
               SUM(CASE WHEN t.status='completed' THEN 1 ELSE 0 END) AS done,
               SUM(CASE WHEN t.status!='completed' AND t.due_date IS NOT NULL
                         AND t.due_date < ? THEN 1 ELSE 0 END) AS overdue
        FROM tasks t JOIN employees e ON t.employee_id=e.id
        WHERE t.user_id=? GROUP BY e.id ORDER BY total DESC
    ''', (today_d.isoformat(), uid)).fetchall()

    # --- Health score breakdown ---
    health_score   = compute_health_score(uid)
    last_month_str = (today_d.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
    rev_this_month = db.execute(
        "SELECT COALESCE(SUM(amount),0) FROM sales WHERE user_id=? AND strftime('%Y-%m',sale_date)=?",
        (uid, this_month)
    ).fetchone()[0] or 0
    rev_last_month = db.execute(
        "SELECT COALESCE(SUM(amount),0) FROM sales WHERE user_id=? AND strftime('%Y-%m',sale_date)=?",
        (uid, last_month_str)
    ).fetchone()[0] or 0
    with_tasks = [p for p in compute_productivity_scores(uid) if p['assigned'] > 0]
    avg_productivity = round(sum(p['productivity'] for p in with_tasks) / len(with_tasks)) if with_tasks else 0

    return dict(
        sales_rows=sales_rows, monthly_revenue=monthly_revenue,
        top_clients_by_rev=top_clients_by_rev, total_revenue=total_revenue,
        sale_count=len(sales_rows),
        emp_rows=emp_rows, emp_count=len(emp_rows), productivity=productivity,
        clients_all=clients_all, client_count=len(clients_all),
        new_this_month=new_this_month, follow_ups_due=follow_ups_due,
        active_clients=active_clients,
        task_stats=task_stats, tasks_all=tasks_all, task_by_emp=task_by_emp,
        health_score=health_score, rev_this_month=rev_this_month,
        rev_last_month=rev_last_month, avg_productivity=avg_productivity,
    )


@app.route('/reports')
@login_required
def reports():
    uid     = session['user_id']
    db      = get_db()
    today_d = date.today()

    date_from = request.args.get('date_from', '') or (today_d - timedelta(days=365)).isoformat()
    date_to   = request.args.get('date_to',   '') or today_d.isoformat()
    emp_id    = request.args.get('emp_id',    '').strip()
    dept      = request.args.get('dept',      '').strip()
    rtype     = request.args.get('type',      'summary')
    if rtype not in ('summary', 'sales', 'employee', 'client', 'task'):
        rtype = 'summary'

    data          = get_report_data(uid, date_from, date_to, emp_id or None, dept or None)
    all_employees = db.execute('SELECT id, name FROM employees WHERE user_id=? ORDER BY name', (uid,)).fetchall()
    all_depts     = [r[0] for r in db.execute(
        'SELECT DISTINCT department FROM employees WHERE user_id=? ORDER BY department', (uid,)
    ).fetchall()]

    return render_template('reports.html',
        user=current_user(), unread_count=_unread(uid),
        rtype=rtype, date_from=date_from, date_to=date_to,
        emp_id=emp_id, dept=dept, today=today_d.isoformat(),
        all_employees=all_employees, all_depts=all_depts,
        **data
    )


@app.route('/reports/export')
@login_required
def reports_export():
    uid       = session['user_id']
    rtype     = request.args.get('type', 'summary')
    date_from = request.args.get('date_from', '') or (date.today() - timedelta(days=365)).isoformat()
    date_to   = request.args.get('date_to',   '') or date.today().isoformat()

    data   = get_report_data(uid, date_from, date_to)
    output = io.StringIO()
    w      = csv.writer(output)

    if rtype == 'sales':
        w.writerow(['Date', 'Client', 'Amount ($)', 'Description'])
        for r in data['sales_rows']:
            w.writerow([r['sale_date'], r['client_name'], r['amount'], r['description'] or ''])
        fname = 'sales_report'
    elif rtype == 'employee':
        w.writerow(['Name', 'Department', 'Position', 'Assigned', 'Completed', 'Overdue', 'Productivity (%)'])
        for p in data['productivity']:
            w.writerow([p['name'], p['department'], p['position'],
                        p['assigned'], p['completed'], p['overdue'], p['productivity']])
        fname = 'employee_productivity_report'
    elif rtype == 'client':
        w.writerow(['Client', 'Email', 'Priority', 'Sales Count', 'Total Revenue ($)', 'Follow-up Date'])
        for c in data['active_clients']:
            w.writerow([c['name'], c['email'] or '', c['priority'] or 'normal',
                        c['sale_count'], c['total_spent'], c['follow_up_date'] or ''])
        fname = 'client_report'
    elif rtype == 'task':
        w.writerow(['Title', 'Status', 'Priority', 'Assigned To', 'Due Date', 'Created'])
        for t in data['tasks_all']:
            w.writerow([t['title'], t['status'], t['priority'] or 'medium',
                        t['emp_name'] or 'Unassigned', t['due_date'] or '', t['created_at'][:10]])
        fname = 'task_report'
    else:
        w.writerow(['Metric', 'Value'])
        w.writerow(['Report Period',            f'{date_from} to {date_to}'])
        w.writerow(['Business Health Score',    data['health_score']])
        w.writerow(['Total Revenue',            f"{user_cur()}{data['total_revenue']:,.2f}"])
        w.writerow(['Revenue This Month',       f"{user_cur()}{data['rev_this_month']:,.2f}"])
        w.writerow(['Revenue Last Month',       f"{user_cur()}{data['rev_last_month']:,.2f}"])
        w.writerow(['Total Employees',          data['emp_count']])
        w.writerow(['Total Clients',            data['client_count']])
        w.writerow(['Total Sales',              data['sale_count']])
        w.writerow(['Avg Team Productivity',    f"{data['avg_productivity']}%"])
        w.writerow(['Pending Tasks',            data['task_stats']['pending']])
        w.writerow(['Completed Tasks',          data['task_stats']['completed']])
        w.writerow(['Overdue Tasks',            data['task_stats']['overdue']])
        fname = 'business_summary_report'

    output.seek(0)
    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': f'attachment; filename={fname}_{date_from}_to_{date_to}.csv'}
    )


@app.route('/report')
@login_required
def report():
    return redirect(url_for('reports'))

# ---------------------------------------------------------------------------
# Feedback & Beta Testing
# ---------------------------------------------------------------------------

@app.route('/feedback', methods=['GET', 'POST'])
@login_required
def feedback():
    uid = session['user_id']
    db  = get_db()

    if request.method == 'POST':
        title       = request.form.get('title', '').strip()
        description = request.form.get('description', '').strip()
        category    = request.form.get('category', 'General').strip()
        priority    = request.form.get('priority', 'medium').strip()
        if title and description:
            db.execute('''
                INSERT INTO feedback (user_id, title, description, category, priority)
                VALUES (?,?,?,?,?)
            ''', (uid, title, description, category, priority))
            db.commit()
            flash('Feedback submitted. Thank you for helping us improve!', 'success')
        else:
            flash('Title and description are required.', 'warning')
        return redirect(url_for('feedback'))

    fbtab = request.args.get('tab', 'dashboard')
    cat_filter = request.args.get('category', '')
    status_filter = request.args.get('status', '')
    fqs = 'SELECT * FROM feedback WHERE user_id=?'
    fp = [uid]
    if cat_filter: fqs += ' AND category=?'; fp.append(cat_filter)
    if status_filter: fqs += ' AND status=?'; fp.append(status_filter)
    fqs += ' ORDER BY created_at DESC'
    feedback_list = db.execute(fqs, fp).fetchall()

    cats = ['Bug', 'Feature Request', 'UI/UX', 'Performance', 'General']

    total = db.execute('SELECT COUNT(*) FROM feedback WHERE user_id=?', (uid,)).fetchone()[0]
    open_count = db.execute("SELECT COUNT(*) FROM feedback WHERE user_id=? AND status='open'", (uid,)).fetchone()[0]
    resolved = db.execute("SELECT COUNT(*) FROM feedback WHERE user_id=? AND status='resolved'", (uid,)).fetchone()[0]

    top_features = db.execute("""
        SELECT category, COUNT(*) AS cnt FROM feedback
        WHERE user_id=? AND category='Feature Request' AND status='open'
        GROUP BY title ORDER BY cnt DESC LIMIT 5
    """, (uid,)).fetchall()

    survey = db.execute('SELECT * FROM satisfaction_surveys WHERE user_id=? ORDER BY created_at DESC LIMIT 1', (uid,)).fetchone()
    all_surveys = db.execute('SELECT * FROM satisfaction_surveys WHERE user_id=? ORDER BY created_at DESC', (uid,)).fetchall()
    avg_ease = db.execute('SELECT AVG(ease_rating) FROM satisfaction_surveys WHERE user_id=?', (uid,)).fetchone()[0]
    avg_recommend = db.execute('SELECT AVG(recommend_rating) FROM satisfaction_surveys WHERE user_id=?', (uid,)).fetchone()[0]
    nps = round(avg_recommend) if avg_recommend else 0

    roadmap = db.execute('SELECT * FROM roadmap_items WHERE user_id=? ORDER BY votes DESC, created_at DESC', (uid,)).fetchall()

    return render_template('feedback.html',
        user=current_user(), unread_count=_unread(uid),
        feedback_list=feedback_list, cats=cats, fbtab=fbtab,
        cat_filter=cat_filter, status_filter=status_filter,
        total=total, open_count=open_count, resolved=resolved,
        top_features=top_features,
        survey=survey, all_surveys=all_surveys,
        avg_ease=round(avg_ease, 1) if avg_ease else 0,
        avg_recommend=round(avg_recommend, 1) if avg_recommend else 0,
        nps=nps,
        roadmap=roadmap
    )

@app.route('/feedback/<int:fid>/reply', methods=['POST'])
@login_required
def feedback_reply(fid):
    uid = session['user_id']
    db = get_db()
    fb = db.execute('SELECT * FROM feedback WHERE id=? AND user_id=?', (fid, uid)).fetchone()
    if not fb:
        flash('Feedback not found.', 'warning')
        return redirect(url_for('feedback'))
    reply = request.form.get('admin_reply', '').strip()
    if reply:
        db.execute('UPDATE feedback SET admin_reply=? WHERE id=?', (reply, fid))
        db.commit()
        flash('Reply saved.', 'success')
    return redirect(url_for('feedback'))

@app.route('/feedback/<int:fid>/resolve', methods=['POST'])
@login_required
def feedback_resolve(fid):
    uid = session['user_id']
    db = get_db()
    fb = db.execute('SELECT * FROM feedback WHERE id=? AND user_id=?', (fid, uid)).fetchone()
    if not fb:
        flash('Feedback not found.', 'warning')
        return redirect(url_for('feedback'))
    status = request.form.get('status', 'resolved')
    resolved_at = datetime.now().isoformat()[:19] if status == 'resolved' else None
    db.execute('UPDATE feedback SET status=?, resolved_at=? WHERE id=?', (status, resolved_at, fid))
    db.commit()
    flash('Status updated.', 'success')
    return redirect(url_for('feedback'))

@app.route('/feedback/<int:fid>/delete', methods=['POST'])
@login_required
def feedback_delete(fid):
    uid = session['user_id']
    db = get_db()
    db.execute('DELETE FROM feedback WHERE id=? AND user_id=?', (fid, uid))
    db.commit()
    flash('Feedback deleted.', 'success')
    return redirect(url_for('feedback'))

@app.route('/satisfaction', methods=['POST'])
@login_required
def satisfaction():
    uid = session['user_id']
    db = get_db()
    ease = request.form.get('ease_rating', type=int)
    rec = request.form.get('recommend_rating', type=int)
    missing = request.form.get('missing_feature', '').strip()
    if ease and rec:
        db.execute('''
            INSERT INTO satisfaction_surveys (user_id, ease_rating, recommend_rating, missing_feature)
            VALUES (?,?,?,?)
        ''', (uid, ease, rec, missing))
        db.commit()
        flash('Thank you for your feedback! Your input helps us improve.', 'success')
    else:
        flash('Please provide all ratings.', 'warning')
    return redirect(url_for('feedback'))

@app.route('/roadmap', methods=['GET', 'POST'])
@login_required
def roadmap():
    uid = session['user_id']
    db = get_db()
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        description = request.form.get('description', '').strip()
        status = request.form.get('status', 'planned').strip()
        if title:
            db.execute('''
                INSERT INTO roadmap_items (user_id, title, description, status)
                VALUES (?,?,?,?)
            ''', (uid, title, description, status))
            db.commit()
            flash('Roadmap item added.', 'success')
        return redirect(url_for('roadmap'))

    items = db.execute('SELECT * FROM roadmap_items WHERE user_id=? ORDER BY votes DESC, created_at DESC', (uid,)).fetchall()
    return render_template('feedback.html',
        user=current_user(), unread_count=_unread(uid),
        fbtab='roadmap', roadmap=items,
        total=0, open_count=0, resolved=0,
        cats=[], feedback_list=[], top_features=[], survey=None,
        all_surveys=[], avg_ease=0, avg_recommend=0, nps=0,
        cat_filter='', status_filter=''
    )

# ---------------------------------------------------------------------------
# Invoices & Billing
# ---------------------------------------------------------------------------

def _next_invoice_number(uid):
    db = get_db()
    year = date.today().strftime('%Y')
    count = db.execute(
        "SELECT COUNT(*) FROM invoices WHERE user_id=? AND invoice_number LIKE ?",
        (uid, f'INV-{year}-%')
    ).fetchone()[0]
    return f'INV-{year}-{count+1:04d}'


@app.route('/invoices')
@login_required
def invoices():
    uid = session['user_id']
    db  = get_db()
    today_iso = date.today().isoformat()
    # Auto-mark overdue
    db.execute(
        "UPDATE invoices SET status='overdue' WHERE user_id=? AND status='sent' AND due_date < ?",
        (uid, today_iso)
    )
    db.commit()

    status_f  = request.args.get('status', '')
    search_f  = request.args.get('q', '').strip()
    inv_tab   = request.args.get('tab', 'dashboard')

    q  = 'SELECT * FROM invoices WHERE user_id=?'
    qp = [uid]
    if status_f: q += ' AND status=?'; qp.append(status_f)
    if search_f: q += ' AND (client_name LIKE ? OR invoice_number LIKE ?)'; qp += [f'%{search_f}%', f'%{search_f}%']
    q += ' ORDER BY created_at DESC'
    inv_list = db.execute(q, qp).fetchall()

    total_inv   = db.execute('SELECT COUNT(*) FROM invoices WHERE user_id=?', (uid,)).fetchone()[0]
    paid_inv    = db.execute("SELECT COUNT(*) FROM invoices WHERE user_id=? AND status='paid'", (uid,)).fetchone()[0]
    pending_inv = db.execute("SELECT COUNT(*) FROM invoices WHERE user_id=? AND status IN ('draft','sent')", (uid,)).fetchone()[0]
    overdue_inv = db.execute("SELECT COUNT(*) FROM invoices WHERE user_id=? AND status='overdue'", (uid,)).fetchone()[0]
    total_rev   = db.execute("SELECT COALESCE(SUM(total),0) FROM invoices WHERE user_id=? AND status='paid'", (uid,)).fetchone()[0] or 0
    outstanding = db.execute("SELECT COALESCE(SUM(total),0) FROM invoices WHERE user_id=? AND status IN ('sent','overdue')", (uid,)).fetchone()[0] or 0

    # Monthly billing trend (last 6 months)
    monthly_billing = db.execute('''
        SELECT strftime('%b %Y', invoice_date) AS label,
               SUM(total) AS total,
               strftime('%Y-%m', invoice_date) AS ym
        FROM invoices WHERE user_id=? AND invoice_date >= date('now','-6 months')
        GROUP BY ym ORDER BY ym
    ''', (uid,)).fetchall()

    # Top clients by invoiced amount
    top_clients_inv = db.execute('''
        SELECT client_name, SUM(total) AS total, COUNT(*) AS count
        FROM invoices WHERE user_id=?
        GROUP BY client_name ORDER BY total DESC LIMIT 6
    ''', (uid,)).fetchall()

    # Recent payments
    recent_payments = db.execute('''
        SELECT p.*, i.invoice_number, i.client_name
        FROM payments p JOIN invoices i ON p.invoice_id=i.id
        WHERE p.user_id=? ORDER BY p.created_at DESC LIMIT 8
    ''', (uid,)).fetchall()

    clients = db.execute('SELECT id, name, email FROM clients WHERE user_id=? ORDER BY name', (uid,)).fetchall()

    return render_template('invoices.html',
        user=current_user(), unread_count=_unread(uid),
        inv_list=inv_list, inv_tab=inv_tab,
        status_f=status_f, search_f=search_f,
        total_inv=total_inv, paid_inv=paid_inv,
        pending_inv=pending_inv, overdue_inv=overdue_inv,
        total_rev=total_rev, outstanding=outstanding,
        monthly_billing=monthly_billing,
        top_clients_inv=top_clients_inv,
        recent_payments=recent_payments,
        clients=clients,
        today=today_iso,
    )


@app.route('/invoices/new')
@login_required
def invoice_new():
    uid = session['user_id']
    db  = get_db()
    clients = db.execute('SELECT id, name, email FROM clients WHERE user_id=? ORDER BY name', (uid,)).fetchall()
    invoice_number = _next_invoice_number(uid)
    today_iso  = date.today().isoformat()
    due_iso    = (date.today() + timedelta(days=30)).isoformat()
    sett = get_settings(uid)
    return render_template('invoice_form.html',
        user=current_user(), unread_count=_unread(uid),
        clients=clients, invoice_number=invoice_number,
        today=today_iso, due_date_default=due_iso,
        sett=sett, edit=False, inv=None, items=[],
    )


@app.route('/invoices/create', methods=['POST'])
@login_required
def invoice_create():
    uid   = session['user_id']
    db    = get_db()
    cid   = request.form.get('client_id') or None
    cname = request.form.get('client_name', '').strip()
    cemail= request.form.get('client_email', '').strip()
    invnum= request.form.get('invoice_number', '').strip() or _next_invoice_number(uid)
    inv_date = request.form.get('invoice_date', date.today().isoformat())
    due_date = request.form.get('due_date', '')
    currency = request.form.get('currency', 'USD')
    notes    = request.form.get('notes', '').strip()
    status_v = request.form.get('status', 'draft')

    if not cname or not due_date:
        flash('Client name and due date are required.', 'warning')
        return redirect(url_for('invoice_new'))

    names      = request.form.getlist('item_name[]')
    qtys       = request.form.getlist('item_qty[]')
    prices     = request.form.getlist('item_price[]')
    taxes      = request.form.getlist('item_tax[]')

    subtotal = 0.0
    tax_total = 0.0
    items_data = []
    for i, name in enumerate(names):
        name = name.strip()
        if not name: continue
        qty   = float(qtys[i])   if i < len(qtys)   else 1
        price = float(prices[i]) if i < len(prices) else 0
        tax   = float(taxes[i])  if i < len(taxes)  else 0
        line  = qty * price
        line_tax = line * tax / 100
        items_data.append((name, qty, price, tax, line + line_tax))
        subtotal  += line
        tax_total += line_tax

    total = subtotal + tax_total

    cur = db.execute('''
        INSERT INTO invoices
          (user_id, invoice_number, client_id, client_name, client_email,
           invoice_date, due_date, currency, notes, status, subtotal, tax_total, total)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
    ''', (uid, invnum, cid, cname, cemail, inv_date, due_date,
          currency, notes, status_v, subtotal, tax_total, total))
    db.commit()
    inv_id = cur.lastrowid

    for (nm, qty, price, tax, line_total) in items_data:
        db.execute('''
            INSERT INTO invoice_items (invoice_id, name, quantity, unit_price, tax_percent, total)
            VALUES (?,?,?,?,?,?)
        ''', (inv_id, nm, qty, price, tax, line_total))
    db.commit()

    push_notification(uid, f'Invoice {invnum} created for {cname} — {user_cur(uid)}{total:,.2f}', 'info')
    flash(f'Invoice {invnum} created successfully.', 'success')
    return redirect(url_for('invoice_view', inv_id=inv_id))


@app.route('/invoices/<int:inv_id>')
@login_required
def invoice_view(inv_id):
    uid = session['user_id']
    db  = get_db()
    inv = db.execute('SELECT * FROM invoices WHERE id=? AND user_id=?', (inv_id, uid)).fetchone()
    if not inv:
        flash('Invoice not found.', 'warning')
        return redirect(url_for('invoices'))
    items    = db.execute('SELECT * FROM invoice_items WHERE invoice_id=?', (inv_id,)).fetchall()
    payments = db.execute('SELECT * FROM payments WHERE invoice_id=? ORDER BY payment_date DESC', (inv_id,)).fetchall()
    sett     = get_settings(uid)
    return render_template('invoice_view.html',
        user=current_user(), unread_count=_unread(uid),
        inv=inv, items=items, payments=payments, sett=sett,
        today=date.today().isoformat(),
    )


@app.route('/invoices/<int:inv_id>/print')
@login_required
def invoice_print(inv_id):
    uid = session['user_id']
    db  = get_db()
    inv = db.execute('SELECT * FROM invoices WHERE id=? AND user_id=?', (inv_id, uid)).fetchone()
    if not inv:
        flash('Invoice not found.', 'warning')
        return redirect(url_for('invoices'))
    items    = db.execute('SELECT * FROM invoice_items WHERE invoice_id=?', (inv_id,)).fetchall()
    payments = db.execute('SELECT * FROM payments WHERE invoice_id=? ORDER BY payment_date DESC', (inv_id,)).fetchall()
    sett     = get_settings(uid)
    return render_template('invoice_print.html',
        inv=inv, items=items, payments=payments, sett=sett,
    )


@app.route('/invoices/<int:inv_id>/send', methods=['POST'])
@login_required
def invoice_send(inv_id):
    uid = session['user_id']
    db  = get_db()
    inv = db.execute('SELECT * FROM invoices WHERE id=? AND user_id=?', (inv_id, uid)).fetchone()
    if inv:
        db.execute("UPDATE invoices SET status='sent' WHERE id=?", (inv_id,))
        db.commit()
        push_notification(uid, f'Invoice {inv["invoice_number"]} marked as Sent.', 'info')
        flash('Invoice marked as Sent.', 'success')
    return redirect(url_for('invoice_view', inv_id=inv_id))


@app.route('/invoices/<int:inv_id>/paid', methods=['POST'])
@login_required
def invoice_mark_paid(inv_id):
    uid = session['user_id']
    db  = get_db()
    inv = db.execute('SELECT * FROM invoices WHERE id=? AND user_id=?', (inv_id, uid)).fetchone()
    if not inv:
        flash('Invoice not found.', 'warning')
        return redirect(url_for('invoices'))
    pay_date = request.form.get('payment_date', date.today().isoformat())
    method   = request.form.get('method', 'Bank Transfer')
    notes    = request.form.get('notes', '').strip()
    db.execute("UPDATE invoices SET status='paid', paid_at=? WHERE id=?", (pay_date, inv_id))
    db.execute('''
        INSERT INTO payments (invoice_id, user_id, amount, payment_date, method, notes)
        VALUES (?,?,?,?,?,?)
    ''', (inv_id, uid, inv['total'], pay_date, method, notes))
    db.commit()
    push_notification(uid, f'Invoice {inv["invoice_number"]} marked as Paid — {user_cur(uid)}{inv["total"]:,.2f}', 'success')
    flash(f'Invoice {inv["invoice_number"]} marked as Paid.', 'success')
    return redirect(url_for('invoice_view', inv_id=inv_id))


@app.route('/invoices/<int:inv_id>/edit')
@login_required
def invoice_edit(inv_id):
    uid = session['user_id']
    db  = get_db()
    inv = db.execute('SELECT * FROM invoices WHERE id=? AND user_id=?', (inv_id, uid)).fetchone()
    if not inv:
        flash('Invoice not found.', 'warning')
        return redirect(url_for('invoices'))
    items   = db.execute('SELECT * FROM invoice_items WHERE invoice_id=?', (inv_id,)).fetchall()
    clients = db.execute('SELECT id, name, email FROM clients WHERE user_id=? ORDER BY name', (uid,)).fetchall()
    sett    = get_settings(uid)
    return render_template('invoice_form.html',
        user=current_user(), unread_count=_unread(uid),
        clients=clients, invoice_number=inv['invoice_number'],
        today=date.today().isoformat(),
        due_date_default=inv['due_date'],
        sett=sett, edit=True, inv=inv, items=items,
    )


@app.route('/invoices/<int:inv_id>/update', methods=['POST'])
@login_required
def invoice_update(inv_id):
    uid = session['user_id']
    db  = get_db()
    inv = db.execute('SELECT * FROM invoices WHERE id=? AND user_id=?', (inv_id, uid)).fetchone()
    if not inv:
        flash('Invoice not found.', 'warning')
        return redirect(url_for('invoices'))

    cid      = request.form.get('client_id') or None
    cname    = request.form.get('client_name', '').strip()
    cemail   = request.form.get('client_email', '').strip()
    inv_date = request.form.get('invoice_date', date.today().isoformat())
    due_date = request.form.get('due_date', '')
    currency = request.form.get('currency', 'USD')
    notes    = request.form.get('notes', '').strip()
    status_v = request.form.get('status', inv['status'])

    names  = request.form.getlist('item_name[]')
    qtys   = request.form.getlist('item_qty[]')
    prices = request.form.getlist('item_price[]')
    taxes  = request.form.getlist('item_tax[]')

    subtotal = 0.0; tax_total = 0.0; items_data = []
    for i, name in enumerate(names):
        name = name.strip()
        if not name: continue
        qty   = float(qtys[i])   if i < len(qtys)   else 1
        price = float(prices[i]) if i < len(prices) else 0
        tax   = float(taxes[i])  if i < len(taxes)  else 0
        line  = qty * price; line_tax = line * tax / 100
        items_data.append((name, qty, price, tax, line + line_tax))
        subtotal += line; tax_total += line_tax
    total = subtotal + tax_total

    db.execute('''
        UPDATE invoices SET client_id=?, client_name=?, client_email=?,
          invoice_date=?, due_date=?, currency=?, notes=?, status=?,
          subtotal=?, tax_total=?, total=?
        WHERE id=?
    ''', (cid, cname, cemail, inv_date, due_date, currency, notes, status_v,
          subtotal, tax_total, total, inv_id))
    db.execute('DELETE FROM invoice_items WHERE invoice_id=?', (inv_id,))
    for (nm, qty, price, tax, line_total) in items_data:
        db.execute('''
            INSERT INTO invoice_items (invoice_id, name, quantity, unit_price, tax_percent, total)
            VALUES (?,?,?,?,?,?)
        ''', (inv_id, nm, qty, price, tax, line_total))
    db.commit()
    flash('Invoice updated.', 'success')
    return redirect(url_for('invoice_view', inv_id=inv_id))


@app.route('/invoices/<int:inv_id>/delete', methods=['POST'])
@login_required
def invoice_delete(inv_id):
    uid = session['user_id']
    db  = get_db()
    inv = db.execute('SELECT * FROM invoices WHERE id=? AND user_id=?', (inv_id, uid)).fetchone()
    if inv:
        db.execute('DELETE FROM payments     WHERE invoice_id=?', (inv_id,))
        db.execute('DELETE FROM invoice_items WHERE invoice_id=?', (inv_id,))
        db.execute('DELETE FROM invoices      WHERE id=?', (inv_id,))
        db.commit()
        flash('Invoice deleted.', 'success')
    return redirect(url_for('invoices'))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

init_db()


@app.route('/healthz')
def healthz():
    return {'status': 'ok'}


if __name__ == '__main__':
    app.run(
        host=os.environ.get('HOST', '127.0.0.1'),
        port=int(os.environ.get('PORT', 8000)),
        debug=os.environ.get('FLASK_DEBUG', '').lower() in ('1', 'true', 'yes'),
    )
