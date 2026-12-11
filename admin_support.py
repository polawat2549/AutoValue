import json
from datetime import datetime, timezone


def record(c, actor, action, entity, entity_id, before=None, after=None):
    def safe(value):
        return json.dumps(dict(value) if hasattr(value, 'keys') else value, ensure_ascii=False, default=str)
    c.execute('INSERT INTO audit_log(actor_id,actor_email,action,entity,entity_id,before_json,after_json,created_at) VALUES(?,?,?,?,?,?,?,?)',
              (actor['id'],actor['email'],action,entity,str(entity_id),safe(before),safe(after),datetime.now(timezone.utc).isoformat()))


def migrate(db, database):
    additions = {
        'users': [('is_active', 'INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))')],
        'cars': [('is_visible', 'INTEGER NOT NULL DEFAULT 1 CHECK(is_visible IN (0,1))'), ('review_note', "TEXT NOT NULL DEFAULT ''"), ('hidden_reason', "TEXT NOT NULL DEFAULT ''")],
        'comparables': [('is_active', 'INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1))')],
    }
    with db() as c:
        missing = [(table,name,kind) for table,fields in additions.items() for name,kind in fields if name not in {r[1] for r in c.execute(f'PRAGMA table_info({table})')}]
    if missing:
        from database_backup import backup
        backup(database, label='before_admin_suite')
    with db() as c:
        for table,name,kind in missing:
            c.execute(f'ALTER TABLE {table} ADD COLUMN {name} {kind}')
        c.executescript('''
            CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY, actor_id INTEGER NOT NULL, actor_email TEXT NOT NULL, action TEXT NOT NULL, entity TEXT NOT NULL, entity_id TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(id DESC);
            CREATE TABLE IF NOT EXISTS admin_imports(token TEXT PRIMARY KEY, actor_id INTEGER NOT NULL, rows_json TEXT NOT NULL, expires_at TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0);
        ''')
