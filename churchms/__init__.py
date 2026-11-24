# Lets Django talk to MySQL even if only PyMySQL is installed (easier on Windows).
try:
    import MySQLdb  # noqa: F401  (mysqlclient is installed, nothing to do)
except ImportError:
    try:
        import pymysql
        pymysql.version_info = (2, 2, 1, 'final', 0)
        pymysql.install_as_MySQLdb()
    except ImportError:
        pass  # SQLite mode: no MySQL driver needed
