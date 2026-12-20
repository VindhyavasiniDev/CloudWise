import sys
import types
import unittest
from contextlib import contextmanager
from unittest.mock import patch

import app as cloudwise


class JsonbValue:
    def __init__(self, obj):
        self.obj = obj


class FakeConnection:
    def __init__(self, store, queries):
        self.store = store
        self.queries = queries
        self.rows = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def close(self):
        self.closed = True

    def execute(self, sql, params=None):
        params = params or ()
        self.queries.append((sql, params))
        self.rows = []
        if sql.startswith("INSERT INTO scenarios"):
            sid, name, workload, result = params
            self.store[sid] = {
                "id": sid,
                "name": name,
                "workload": workload.obj,
                "result": result.obj,
                "created_at": "2026-12-20T00:00:00+00:00",
            }
        elif "WHERE id = %s" in sql:
            row = self.store.get(params[0])
            self.rows = [row] if row else []
        elif "ORDER BY created_at DESC" in sql:
            limit, offset = params
            self.rows = list(self.store.values())[::-1][offset:offset + limit]
        elif sql.startswith("SELECT 1 FROM scenarios"):
            self.rows = [(1,)]
        return self

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class PostgresIntegrationTests(unittest.TestCase):
    TEST_URL = "postgresql://ep-example.region.aws.neon.tech/cloudwise"

    def setUp(self):
        self.store = {}
        self.queries = []
        self.connect_calls = []
        self.connection_error = None

        def connect(url, **kwargs):
            self.connect_calls.append((url, kwargs))
            if self.connection_error:
                raise self.connection_error
            return FakeConnection(self.store, self.queries)

        psycopg = types.ModuleType("psycopg")
        psycopg.connect = connect
        rows = types.ModuleType("psycopg.rows")
        rows.dict_row = object()
        psycopg_types = types.ModuleType("psycopg.types")
        psycopg_types.__path__ = []
        json_module = types.ModuleType("psycopg.types.json")
        json_module.Jsonb = JsonbValue
        self.modules = {
            "psycopg": psycopg,
            "psycopg.rows": rows,
            "psycopg.types": psycopg_types,
            "psycopg.types.json": json_module,
        }
        self.client = cloudwise.app.test_client()

    @contextmanager
    def postgres_configured(self):
        with patch.object(cloudwise, "DATABASE_URL", self.TEST_URL):
            with patch.dict(sys.modules, self.modules):
                yield

    def workload(self, name="Neon test"):
        return {
            "app_name": name,
            "users": 20,
            "template": "college_erp",
            "storage_gb": 2,
            "data_out_gb": 1,
        }

    def test_postgres_schema_initializes_with_jsonb(self):
        with self.postgres_configured():
            self.assertTrue(cloudwise.init_db())
        create_sql = next(sql for sql, _ in self.queries if sql.startswith("CREATE TABLE"))
        self.assertIn("CREATE TABLE IF NOT EXISTS scenarios", create_sql)
        self.assertIn("workload JSONB NOT NULL", create_sql)
        self.assertIn("result JSONB NOT NULL", create_sql)
        self.assertIn("created_at TIMESTAMPTZ", create_sql)

    def test_neon_url_uses_ssl_and_psycopg3_dict_rows(self):
        with self.postgres_configured():
            connection = cloudwise.get_db()
        self.assertFalse(connection.closed)
        url, options = self.connect_calls[-1]
        self.assertIn("sslmode=require", url)
        self.assertEqual(options["connect_timeout"], 5)
        self.assertIsNotNone(options["row_factory"])

    def test_postgres_save_list_retrieve_and_compare_use_parameterized_sql(self):
        with self.postgres_configured():
            saved = self.client.post("/api/scenarios", json=self.workload())
            self.assertEqual(saved.status_code, 201)
            sid = saved.get_json()["id"]

            listing = self.client.get("/api/scenarios")
            self.assertEqual(listing.status_code, 200)
            self.assertEqual(listing.get_json()["scenarios"][0]["id"], sid)

            retrieved = self.client.get(f"/api/scenarios/{sid}")
            self.assertEqual(retrieved.status_code, 200)
            self.assertEqual(retrieved.get_json()["workload"]["app_name"], "Neon test")

            compared = self.client.get(f"/api/compare?ids={sid}&ids={sid}")
            self.assertEqual(compared.status_code, 200)
            self.assertEqual(len(compared.get_json()["scenarios"]), 2)

        statements = [sql for sql, _ in self.queries]
        self.assertTrue(any("INSERT INTO scenarios" in sql and "%s" in sql for sql in statements))
        self.assertTrue(any("WHERE id = %s" in sql for sql in statements))
        self.assertTrue(any("LIMIT %s OFFSET %s" in sql for sql in statements))
        self.assertFalse(any("?" in sql for sql in statements))

    def test_database_failure_health_is_degraded_without_leaking_url(self):
        self.connection_error = OSError("connection refused")
        with self.postgres_configured():
            response = self.client.get("/health")
            self.assertEqual(response.status_code, 503)
            data = response.get_json()
            self.assertEqual(data["status"], "degraded")
            self.assertEqual(data["database"], "unavailable")
            self.assertNotIn("ep-example", response.get_data(as_text=True))

    def test_database_failure_returns_generic_scenario_error(self):
        self.connection_error = OSError("connection refused")
        with self.postgres_configured():
            response = self.client.get("/api/scenarios")
        self.assertEqual(response.status_code, 503)
        self.assertIn("temporarily unavailable", response.get_json()["error"])
        self.assertNotIn("ep-example", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
