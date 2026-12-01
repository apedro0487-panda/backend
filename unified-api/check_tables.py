import sqlite3
import os

db = sqlite3.connect("realworld.db")

print("DB 크기:", os.path.getsize("realworld.db"), "bytes")
print("\n생성된 테이블:")

tables = db.execute(
    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
).fetchall()

for table in tables:
    print("-", table[0])

db.close()