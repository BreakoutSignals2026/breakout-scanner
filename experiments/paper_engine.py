"""Local simulated execution only; never submits broker orders."""
import json
import sqlite3
import math
from datetime import datetime, timezone

class Paper:
    def __init__(self, path="experiments/paper.sqlite"):
        self.db = sqlite3.connect(path, timeout=30)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS trades(
          id INTEGER PRIMARY KEY, strategy TEXT, symbol TEXT, side TEXT,
          qty INTEGER, entry REAL, fee REAL, stop REAL, target REAL,
          opened TEXT, closed TEXT, exit REAL, pnl REAL)""")
        self.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_symbol ON trades(strategy,symbol) WHERE closed IS NULL")
        self.db.commit()

    def enter(self, strategy, symbol, side, qty, price, fee, stop, target):
        if not all(math.isfinite(x) for x in (qty,price,fee,stop,target)) or qty < 1 or price <= 0 or fee < 0:
            return False
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            count = self.db.execute("SELECT COUNT(*) FROM trades WHERE strategy=? AND closed IS NULL",(strategy,)).fetchone()[0]
            if count >= (1 if strategy=="overnight" else 3):
                return False
            if self.db.execute("SELECT 1 FROM trades WHERE strategy=? AND symbol=? AND (closed IS NULL OR strategy='prediction')",(strategy,symbol)).fetchone():
                return False
            self.db.execute("INSERT INTO trades(strategy,symbol,side,qty,entry,fee,stop,target,opened) VALUES(?,?,?,?,?,?,?,?,?)",
                (strategy,symbol,side,qty,price,fee,stop,target,datetime.now(timezone.utc).isoformat()))
            return True

    def positions(self, strategy):
        self.db.row_factory=sqlite3.Row
        return [dict(r) for r in self.db.execute("SELECT * FROM trades WHERE strategy=? AND closed IS NULL",(strategy,))]

    def close(self, trade_id, price, exit_fee=0):
        if not math.isfinite(price) or price < 0 or exit_fee < 0:
            raise ValueError("Invalid exit")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("UPDATE trades SET closed=?, exit=?, pnl=qty*(?-entry-fee-?) WHERE id=? AND closed IS NULL",
                (datetime.now(timezone.utc).isoformat(),price,price,exit_fee,trade_id))

    def summary(self):
        return [list(r) for r in self.db.execute("SELECT strategy,COUNT(*),COALESCE(SUM(pnl),0) FROM trades WHERE closed IS NOT NULL GROUP BY strategy")]
