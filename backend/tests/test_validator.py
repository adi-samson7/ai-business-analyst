import pytest

from app.agent.validator import InvalidSQL, UnsafeSQL, validate_sql

TABLES = ["orders"]

SAFE = [
    "SELECT * FROM orders",
    "select region, sum(revenue) as total from orders group by region order by total desc limit 5;",
    "SELECT count(*) FILTER (WHERE status = 'Returned') FROM main.orders",
    "WITH monthly AS (SELECT date_trunc('month', order_date) m, sum(revenue) r FROM orders GROUP BY 1) SELECT * FROM monthly",
    "WITH a AS (SELECT * FROM orders), b AS (SELECT * FROM a) SELECT * FROM b",
    "WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM r WHERE i < 3) SELECT * FROM r",
    "SELECT * FROM (SELECT region FROM orders) AS x UNION SELECT 'Total'",
    "SELECT region, rank() OVER (ORDER BY sum(revenue) DESC) FROM orders GROUP BY region",
    "SELECT * FROM orders o JOIN orders p ON o.order_id = p.order_id",
    "SELECT * FROM range(5)",
    "SELECT 'drop table orders' AS harmless_text FROM orders",
    "FROM orders SELECT region",
    "SELECT region FROM orders WHERE revenue > (SELECT avg(revenue) FROM orders) -- trailing comment",
]

UNSAFE = [
    # data modification and DDL
    "DROP TABLE orders",
    "DELETE FROM orders",
    "UPDATE orders SET revenue = 0",
    "INSERT INTO orders SELECT * FROM orders",
    "CREATE TABLE copy AS SELECT * FROM orders",
    "CREATE TEMP TABLE t AS SELECT 1",
    "ALTER TABLE orders DROP COLUMN region",
    "TRUNCATE orders",
    "COPY orders TO 'out.csv'",
    "ATTACH 'other.db' AS other",
    "INSTALL httpfs",
    "LOAD httpfs",
    "SET enable_external_access = true",
    "PRAGMA database_list",
    "CHECKPOINT",
    "EXPLAIN SELECT * FROM orders",
    "WITH x AS (SELECT 1) DELETE FROM orders",
    # multiple statements
    "SELECT 1; DROP TABLE orders",
    "SELECT * FROM orders; DELETE FROM orders;",
    "SELECT 1; SELECT 2",
    # reading files, the network or server details
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM read_csv_auto('secrets.csv')",
    "SELECT * FROM '/etc/passwd'",
    "SELECT * FROM 'data.parquet'",
    "SELECT * FROM 'https://example.com/x.csv'",
    "SELECT (SELECT content FROM read_text('.env'))",
    'SELECT * FROM "read_text"(\'.env\')',
    "SELECT * FROM glob('*')",
    "SELECT * FROM orders, read_blob('x')",
    "SELECT * FROM query('SELECT 1')",
    "SELECT * FROM query_table('orders')",
    "SELECT current_setting('temp_directory')",
    "SELECT 'temp_directory'.current_setting() FROM orders",
    "SELECT getenv('GEMINI_API_KEY')",
    "SELECT * FROM duckdb_settings()",
    "SELECT * FROM duckdb_databases",
    "SELECT * FROM information_schema.tables",
    "SELECT * FROM pg_catalog.pg_tables",
    "SELECT * FROM sqlite_master",
    "SELECT * FROM system.main.duckdb_functions()",
    "SELECT * FROM other_db.main.orders",
    "SHOW TABLES",
    "DESCRIBE orders",
    "SUMMARIZE orders",
    "SELECT * FROM (DESCRIBE orders)",
    # hiding a system view behind a CTE of the same name
    "WITH duckdb_databases AS (SELECT * FROM duckdb_databases) SELECT * FROM duckdb_databases",
]


@pytest.mark.parametrize("sql", SAFE)
def test_safe_queries_pass(sql):
    assert validate_sql(sql, TABLES)


@pytest.mark.parametrize("sql", UNSAFE)
def test_every_unsafe_query_is_blocked(sql):
    with pytest.raises((UnsafeSQL, InvalidSQL)):
        validate_sql(sql, TABLES)


@pytest.mark.parametrize("sql", ["DROP TABLE orders", "SELECT 1; DELETE FROM orders", "SELECT * FROM read_text('x')"])
def test_dangerous_queries_are_not_retried(sql):
    with pytest.raises(UnsafeSQL) as error:
        validate_sql(sql, TABLES)
    assert not error.value.retryable


@pytest.mark.parametrize(
    "sql",
    [
        "SELEC * FROM orders",
        "SELECT * FROM customers",
        "",
        # a CTE is only visible after it is defined and inside its own query
        "WITH a AS (SELECT * FROM b), b AS (SELECT 1) SELECT * FROM a",
        "SELECT * FROM (WITH hidden AS (SELECT 1) SELECT * FROM hidden) x, hidden",
    ],
)
def test_fixable_mistakes_are_retryable(sql):
    with pytest.raises(InvalidSQL) as error:
        validate_sql(sql, TABLES)
    assert error.value.retryable


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT " + "(" * 3000 + "1" + ")" * 3000,
        "SELECT " + "abs(" * 900 + "1" + ")" * 900,
        "SELECT " + "1+" * 3500 + "1",
        "SELECT 1 " + "UNION ALL SELECT 1 " * 390,
    ],
    ids=["parentheses", "functions", "operators", "unions"],
)
def test_pathological_queries_never_crash_the_validator(sql):
    try:
        validate_sql(sql, TABLES)
    except InvalidSQL:
        pass


def test_trailing_semicolon_is_removed():
    assert validate_sql("SELECT 1 FROM orders ;; ", TABLES) == "SELECT 1 FROM orders"
