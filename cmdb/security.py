import hashlib
import hmac
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

class Denied(Exception):
    def __init__(self,status,message):self.status=status;super().__init__(message)

@contextmanager
def control(root):
    db=sqlite3.connect(root/'control.sqlite',timeout=12)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    try:
        with db:yield db
    finally:db.close()

def initialize(root):
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    with control(root) as db:db.executescript(Path(__file__).with_name('control.sql').read_text())

def audit(db,actor,action,detail=''):
    db.execute('INSERT INTO audit(actor,action,detail) VALUES(?,?,?)',(actor,action,str(detail)[:1500]))

def password(value,salt):
    return hashlib.scrypt(value.encode(),salt=salt,n=2**15,r=8,p=1,maxmem=64*1024**2)

def credentials(db,role,name,value,actor):
    if role not in ('agent','admin') or not name.strip() or len(name)>80 or any(ord(c)<32 for c in name):
        raise ValueError('Invalid account name or role.')
    if not 14<=len(value)<=256:raise ValueError('Choose a password of 14 to 256 characters.')
    salt=secrets.token_bytes(24)
    hashed=password(value,salt)
    existing=db.execute('SELECT id FROM account WHERE role=? ORDER BY id LIMIT 1',(role,)).fetchone()
    if existing:
        db.execute('UPDATE account SET username=?,salt=?,hash=? WHERE id=?',(name.strip(),salt,hashed,existing[0]))
        db.execute('DELETE FROM session WHERE account=?',(existing[0],))
    else:db.execute('INSERT INTO account(username,role,salt,hash) VALUES(?,?,?,?)',(name.strip(),role,salt,hashed))
    audit(db,actor,'Configure account',role)

def login(root,name,value,peer,ttl,audience):
    now=int(time.time())
    if not isinstance(name,str) or not isinstance(value,str) or len(name)>80 or len(value)>256:
        raise Denied(400,'Invalid login input.')
    keys=['peer:'+peer,'user:'+hashlib.sha256(name.casefold().encode()).hexdigest()]
    with control(root) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM attempts WHERE started<?',(now-600,))
        for key,threshold in zip(keys,(60,10)):
            hit=db.execute('SELECT n FROM attempts WHERE bucket=?',(key,)).fetchone()
            if hit and hit[0]>=threshold:raise Denied(429,'Too many attempts. Retry in ten minutes.')
        for key in keys:db.execute('INSERT INTO attempts VALUES(?,?,1) ON CONFLICT(bucket) DO UPDATE SET n=n+1',(key,now))
        row=db.execute('SELECT * FROM account WHERE username=?',(name,)).fetchone()
    valid=hmac.compare_digest(password(value,row['salt'] if row else bytes(24)),row['hash'] if row else bytes(64))
    if not valid:raise Denied(401,'Invalid username or password.')
    token=audience+'.'+secrets.token_urlsafe(40)
    with control(root) as db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM account WHERE id=? AND hash=?',(row['id'],row['hash'])).fetchone():raise Denied(401,'Sign in again.')
        db.execute('DELETE FROM attempts WHERE bucket=?',(keys[1],))
        db.execute('UPDATE attempts SET n=max(n-1,0) WHERE bucket=?',(keys[0],))
        db.execute('DELETE FROM session WHERE expires<=?',(now,))
        db.execute('INSERT INTO session VALUES(?,?,?,?)',(token_hash(token),row['id'],secrets.token_urlsafe(32),now+ttl))
        if row['role']=='admin':audit(db,name,'Sign in')
    return token

def token_hash(t):return hashlib.sha256(t.encode()).hexdigest()

def user(db,t):
    r=db.execute('SELECT a.username,a.role,s.csrf,s.expires FROM session s JOIN account a ON a.id=s.account WHERE s.token=? AND s.expires>?',(token_hash(t),time.time())).fetchone()
    if not r:raise Denied(401,'Sign in to access the NOC workspace.')
    return dict(r)
