"""Encrypt SQLite snapshots before remote storage. Requires openssl and a strong STATE_KEY."""
import os
import sqlite3
import subprocess
import tempfile
from pathlib import Path

def crypt(source, target, decrypt=False):
    if len(os.environ.get("STATE_KEY","")) < 32:
        raise RuntimeError("STATE_KEY must contain at least 32 characters")
    args=["openssl","enc","-aes-256-cbc","-pbkdf2","-iter","200000","-salt","-pass","env:STATE_KEY"]
    if decrypt: args.append("-d")
    subprocess.run(args+["-in",str(source),"-out",str(target)],check=True)

def snapshot(db, target):
    import hmac, hashlib
    with tempfile.TemporaryDirectory() as d:
        raw=Path(d)/"snapshot.sqlite"
        with sqlite3.connect(raw) as out:
            db.backup(out)
        encrypted=Path(d)/"encrypted"
        crypt(raw,encrypted)
        data=encrypted.read_bytes()
        key=hashlib.sha256(b"state-auth-v1"+os.environ["STATE_KEY"].encode()).digest()
        blob=hmac.digest(key,data,"sha256")+data
        tmp=Path(str(target)+".tmp")
        tmp.write_bytes(blob)
        os.replace(tmp,target)

def restore(source,target):
    import hmac, hashlib
    blob=Path(source).read_bytes()
    key=hashlib.sha256(b"state-auth-v1"+os.environ["STATE_KEY"].encode()).digest()
    if not hmac.compare_digest(blob[:32],hmac.digest(key,blob[32:],"sha256")):
        raise ValueError("Snapshot authentication failed")
    if Path(target).exists(): raise FileExistsError(target)
    with tempfile.TemporaryDirectory() as d:
        encrypted=Path(d)/"encrypted"
        encrypted.write_bytes(blob[32:])
        tmp=Path(str(target)+".tmp")
        try:
            crypt(encrypted,tmp,True)
            with sqlite3.connect(tmp) as db:
                if db.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
                    raise ValueError("Corrupt snapshot")
            os.replace(tmp,target)
        finally:
            tmp.unlink(missing_ok=True)
