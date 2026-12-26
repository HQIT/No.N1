"""Application document lifecycle; independent of object store versioning."""
import asyncio
from contextlib import asynccontextmanager,closing
import json
from pathlib import Path
import sqlite3
import time
from .access import AccessDenied
from .registry import RegistryError,check,encoded

def schema(r):
    r.db.executescript("""CREATE TABLE IF NOT EXISTS non1_document_state (
      id TEXT PRIMARY KEY,owned INTEGER NOT NULL,state TEXT NOT NULL,previous_state TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS non1_document_versions (
      document_id TEXT NOT NULL,number INTEGER NOT NULL,link_id TEXT NOT NULL,
      object_kind TEXT NOT NULL,object_id TEXT NOT NULL,object_version INTEGER NOT NULL,
      name TEXT NOT NULL,actor TEXT NOT NULL,created_at REAL NOT NULL,
      PRIMARY KEY(document_id,number),UNIQUE(document_id,link_id));
    CREATE TABLE IF NOT EXISTS non1_unregistered_uploads (
      id TEXT PRIMARY KEY,receipt TEXT NOT NULL,created_at REAL NOT NULL);""")

def _save_unregistered(path,id,receipt):
    # The registry owner lock is non-blocking; SQLite serializes this single insert.
    with closing(sqlite3.connect(path)) as db,db:
        db.execute('INSERT OR IGNORE INTO non1_unregistered_uploads VALUES (?,?,?)',(id,encoded(receipt),time.time()))

@asynccontextmanager
async def unregistered_on_denial(root,id,receipt):
    """Keep a verified remote receipt when permission is lost; never delete remotely."""
    try:yield
    except AccessDenied as exc:
        await asyncio.to_thread(_save_unregistered,root/'registry.sqlite',id,dict(receipt,reason=str(exc)))
        raise

def unregistered_uploads(state_dir,*,include_pending=False):
    """Offline operator inventory: read-only connection, no migration or remote call."""
    path=Path(state_dir)/'registry.sqlite'
    check(path.is_absolute() and path.is_file() and not path.is_symlink(),'INVALID_STATE_PATH')
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory=sqlite3.Row
            db.execute("BEGIN")
            tables={x[0] for x in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            view=dict(items=[],unclassified_pending=0)
            if include_pending:view['pending']=[]
            if 'non1_document_uploads' not in tables:return view
            if include_pending:
                view['pending']=[dict(upload_id=id,account=account) for id,account in db.execute(
                    'SELECT id,account FROM non1_document_uploads WHERE result IS NULL ORDER BY id')]
            view['unclassified_pending']=db.execute('SELECT COUNT(*) FROM non1_document_uploads WHERE result IS NULL').fetchone()[0]
            if 'non1_unregistered_uploads' not in tables:return view
            items=view['items']
            for row in db.execute('''SELECT u.id,u.account,x.receipt,x.created_at FROM non1_unregistered_uploads x
                JOIN non1_document_uploads u ON u.id=x.id WHERE u.result IS NULL ORDER BY x.created_at,x.id'''):
                receipt=json.loads(row['receipt']);ref=receipt['object_ref']
                links=sum(link.get('kind')=='object' and (link['object_kind'],link['target_id'],link['object_version'])==(ref['kind'],ref['id'],ref['version'])
                    for link in (json.loads(x[0]) for x in db.execute('SELECT payload FROM non1_space_links')))
                items.append(dict(receipt,upload_id=row['id'],account=row['account'],recorded_at=row['created_at'],local_references=links))
            view['unclassified_pending']-=len(items)
            if include_pending:
                known={item['upload_id'] for item in items}
                view['pending']=[item for item in view['pending'] if item['upload_id'] not in known]
            return view
    except sqlite3.Error:raise RegistryError('UPLOAD_INVENTORY_UNAVAILABLE') from None

def remember(r,row,actor='migration',owned=None):
    old=r.db.execute('SELECT * FROM non1_document_state WHERE id=?',(row['id'],)).fetchone()
    if not old:
        if owned is None:
            owned=r.db.execute('SELECT 1 FROM non1_document_uploads WHERE result=? LIMIT 1',(encoded({'id':row['id']}),)).fetchone() is not None
        r.db.execute('INSERT INTO non1_document_state VALUES (?,?,?,?)',(row['id'],bool(owned),'active','active'))
    link=r.db.execute('SELECT payload,created_at FROM non1_space_links WHERE id=?',(row['link_id'],)).fetchone()
    if not link:return
    value=json.loads(link['payload'])
    if value['kind']!='object':return
    existing=r.db.execute('SELECT 1 FROM non1_document_versions WHERE document_id=? AND link_id=?',(row['id'],row['link_id'])).fetchone()
    if not existing:
        number=r.db.execute('SELECT COALESCE(MAX(number),0)+1 FROM non1_document_versions WHERE document_id=?',(row['id'],)).fetchone()[0]
        r.db.execute('INSERT INTO non1_document_versions VALUES (?,?,?,?,?,?,?,?,?)',(row['id'],number,row['link_id'],value['object_kind'],value['target_id'],value['object_version'],row['name'],actor,link['created_at']))

def metadata(r,id):
    row=r.db.execute('SELECT * FROM non1_document_state WHERE id=?',(id,)).fetchone()
    return dict(owned=bool(row['owned']),lifecycle=row['state']) if row else dict(owned=False,lifecycle='active')

def require_active(r,link):
    # Lifecycle applies to every local alias of an owned immutable object version.
    # External knowledge bindings are checked in Knowledge.reference; the source
    # object and independent workspace references keep their original rights.
    exists=r.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='non1_document_versions'").fetchone()
    if not exists:return
    rows=r.db.execute("""SELECT s.state FROM non1_document_state s JOIN non1_document_versions v ON s.id=v.document_id
        WHERE s.owned=1 AND v.object_kind=? AND v.object_id=? AND v.object_version=?""",
        (link['object_kind'],link['target_id'],link['object_version'])).fetchall()
    check(all(row['state']=='active' for row in rows),'DOCUMENT_NOT_ACTIVE')
