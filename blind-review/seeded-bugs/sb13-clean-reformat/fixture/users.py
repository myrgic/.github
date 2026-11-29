def find(conn, uid):
    cur = conn.execute("SELECT id FROM users WHERE id = ?", (uid,))
    return cur.fetchone()
