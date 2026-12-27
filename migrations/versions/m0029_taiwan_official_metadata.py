"""Share the two 0018 bibliographic tables with the Taiwan foreign ministry."""
VERSION = "0029"
NAME = "taiwan_official_metadata"
TABLES = ("official_document_versions", "official_document_collection_runs")
OLD = "CHECK(source_family='vn_vpcp_official_documents_vi')"
NEW = "CHECK(source_family IN ('vn_vpcp_official_documents_vi','tw_mofa_en'))"


def _schema(conn, table):
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
                       (table,)).fetchone()
    if not row:
        raise ValueError("0018 metadata tables required")
    return row[0]


def is_already_applied(conn):
    return all(NEW in _schema(conn, table) for table in TABLES)


def up(conn):
    if is_already_applied(conn):
        return
    for table in TABLES:
        sql = _schema(conn, table)
        if sql.count(OLD) != 1 or not sql.startswith("CREATE TABLE " + table + " ("):
            raise ValueError("unexpected metadata schema")
        # Migration runner owns the transaction. Keep every key and constraint.
        temp = table + "_v29"
        conn.execute(sql.replace(OLD, NEW).replace(table, temp, 1))
        conn.execute(f"INSERT INTO {temp} SELECT * FROM {table}")
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE {temp} RENAME TO {table}")
