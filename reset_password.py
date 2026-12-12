#!/usr/bin/env python3
"""Set a new password for a user (e.g. a forgotten admin password).

Run on the bell computer, in the program's folder:
    venv/bin/python reset_password.py admin
It asks for the new password. If the user does not exist, it is created
as an administrator. The running program picks the change up at once.
"""
import getpass
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from auth import hash_password  # noqa: E402

DB = os.path.join(HERE, 'instance', 'schedules.db')


def main():
    if len(sys.argv) != 2:
        print("Használat / usage:  venv/bin/python reset_password.py <felhasználónév>")
        return 1
    username = sys.argv[1].strip()
    if not os.path.exists(DB):
        print("Nincs adatbázis – indítsd el egyszer a programot. / No database yet: start the program once.")
        return 1
    pw1 = getpass.getpass("Új jelszó / new password: ")
    pw2 = getpass.getpass("Még egyszer / again: ")
    if pw1 != pw2:
        print("A két jelszó nem egyezik. / The passwords do not match.")
        return 1
    if len(pw1) < 4:
        print("Túl rövid (legalább 4 karakter). / Too short (at least 4 characters).")
        return 1
    hashed = hash_password(pw1).hex()
    con = sqlite3.connect(DB)
    try:
        con.execute("CREATE TABLE IF NOT EXISTS user (id INTEGER PRIMARY KEY, username VARCHAR(50) UNIQUE NOT NULL, "
                    "password_hash VARCHAR(200) NOT NULL, role VARCHAR(10) NOT NULL, created_at DATETIME)")
        cur = con.execute("UPDATE user SET password_hash=? WHERE username=?", (hashed, username))
        if cur.rowcount:
            print(f"Kész: {username} jelszava megváltozott. / Password changed.")
        else:
            con.execute("INSERT INTO user (username, password_hash, role, created_at) "
                        "VALUES (?, ?, 'admin', datetime('now','localtime'))", (username, hashed))
            print(f"Kész: {username} létrehozva adminként. / Created as administrator.")
        con.commit()
    finally:
        con.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
