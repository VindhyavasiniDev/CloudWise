import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
TEMP_DB = tempfile.TemporaryDirectory(prefix="cloudwise-tests-")
os.environ["DATABASE_URL"] = ""
os.environ["SQLITE_PATH"] = str(Path(TEMP_DB.name) / "scenarios.sqlite")
sys.path.insert(0, str(PROJECT))

import app as cloudwise


def payload(**changes):
    value = {
        "app_name": "Test workload",
        "users": 2,
        "template": "custom",
        "traffic_curve": [0] * 24,
        "storage_gb": 10,
        "data_out_gb": 3,
        "os_control": False,
        "data_must_stay_on_campus": False,
    }
    value.update(changes)
    return value


class CloudWiseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cloudwise.app.config.update(TESTING=True)
        cls.client = cloudwise.app.test_client()

    def test_health_contains_configured_fields_and_real_or_unknown_commit(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["problem"], 2)
        self.assertIn("roll_no", data)
        self.assertEqual(data["database_backend"], "sqlite")
        self.assertEqual(data["database"], "available")
        self.assertNotEqual(data["commit"], "local-dev")
        self.assertTrue(data["commit"])
        if not os.getenv("COMMIT_ID") and not os.getenv("RENDER_GIT_COMMIT"):
            self.assertRegex(data["commit"], r"^[0-9a-f]{40}$")

    def test_estimate_cost_breakdown_and_rate_formulas(self):
        response = self.client.post("/api/estimate", json=payload())
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        costs = data["monthly_costs"]
        self.assertEqual(costs["On-demand IaaS"]["compute"], 2880)
        self.assertEqual(costs["Reserved IaaS"]["compute"], 1728)
        self.assertEqual(costs["PaaS"]["compute"], 4320)
        self.assertEqual(costs["SaaS"]["compute"], 300)
        self.assertEqual(costs["On-premise"]["compute"], 9666.67)
        self.assertEqual(costs["On-demand IaaS"]["storage"], 20)
        self.assertEqual(costs["On-demand IaaS"]["transfer"], 15)
        self.assertEqual(costs["On-demand IaaS"]["total"], 2915)
        self.assertEqual(len(data["scaling"]["hours"]), 24)

    def test_lowest_iaas_hourly_compute_is_selected(self):
        workload = payload(traffic_curve=[300] * 24)
        result = cloudwise.estimate(cloudwise.parse_workload(workload))
        self.assertIn("5 small VM(s)", result["monthly_costs"]["On-demand IaaS"]["detail"])

    def test_custom_curve_scale_up_delay_and_breach(self):
        curve = [0] * 5 + [300, 300] + [0] * 17
        result = cloudwise.scaling(cloudwise.parse_workload(payload(traffic_curve=curve)))
        self.assertEqual(len(result["hours"]), 24)
        self.assertEqual(result["hours"][5]["scaled_instances"], 1)
        self.assertEqual(result["hours"][6]["scaled_instances"], 3)
        self.assertIn(5, result["sla_breach_hours"])
        self.assertNotIn(6, result["sla_breach_hours"])
        self.assertGreaterEqual(result["overprovisioning_waste_percent"], 0)
        self.assertGreaterEqual(result["savings_percent"], 0)

    def test_recommendation_observes_os_and_campus_rules(self):
        result = cloudwise.estimate(cloudwise.parse_workload(payload(
            users=1, os_control=True, data_must_stay_on_campus=True
        )))
        self.assertEqual(result["recommendation"]["service_model"], "IaaS")
        self.assertEqual(result["recommendation"]["deployment_model"], "Private")

    def test_invalid_inputs_return_useful_400_json(self):
        cases = [
            (payload(users=0), "Users"),
            (payload(users=1.5), "whole number"),
            (payload(storage_gb=-1), "Storage"),
            (payload(traffic_curve=[0] * 23), "exactly 24"),
            (payload(traffic_curve=[0] * 23 + [float("nan")]), "finite"),
            (payload(template="unknown"), "template"),
            (payload(os_control="maybe"), "true or false"),
        ]
        for bad_payload, message in cases:
            with self.subTest(message=message):
                response = self.client.post("/api/estimate", json=bad_payload)
                self.assertEqual(response.status_code, 400)
                self.assertIn(message.lower(), response.get_json()["error"].lower())

    def test_request_body_must_be_json(self):
        response = self.client.post("/api/estimate", data="not json", content_type="text/plain")
        self.assertEqual(response.status_code, 400)
        self.assertIn("JSON", response.get_json()["error"])

    def test_scenario_save_list_retrieve_share_and_compare(self):
        first = self.client.post("/api/scenarios", json=payload(app_name="First"))
        second = self.client.post("/api/scenarios", json=payload(app_name="Second", users=4))
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        first_data, second_data = first.get_json(), second.get_json()
        self.assertNotEqual(first_data["id"], second_data["id"])
        self.assertEqual(len(first_data["id"]), 36)

        listed = self.client.get("/api/scenarios?limit=10")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.get_json()["scenarios"]), 2)

        fetched = self.client.get(first_data["api_url"])
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.get_json()["workload"]["app_name"], "First")
        self.assertTrue(cloudwise.init_db())
        after_database_reopen = self.client.get(first_data["api_url"])
        self.assertEqual(after_database_reopen.status_code, 200)
        self.assertEqual(after_database_reopen.get_json()["id"], first_data["id"])
        share = self.client.get(first_data["share_url"])
        self.assertEqual(share.status_code, 200)
        self.assertIn(b"Saved scenario", share.data)

        compared = self.client.get(
            "/api/compare", query_string=[("ids", first_data["id"]), ("ids", second_data["id"])]
        )
        self.assertEqual(compared.status_code, 200)
        self.assertEqual(len(compared.get_json()["scenarios"]), 2)
        post_compare = self.client.post("/api/compare", json={"ids": [first_data["id"], second_data["id"]]})
        self.assertEqual(post_compare.status_code, 200)

    def test_scenario_not_found_and_compare_validation(self):
        missing = self.client.get("/api/scenarios/not-a-real-id")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(self.client.get("/scenario/missing").status_code, 404)
        invalid = self.client.get("/api/compare")
        self.assertEqual(invalid.status_code, 400)
        invalid_list = self.client.get("/api/scenarios?limit=1000")
        self.assertEqual(invalid_list.status_code, 400)

    def test_ui_and_rules_routes_load(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/how-we-decide").status_code, 200)
        self.assertEqual(self.client.get("/unknown-page").status_code, 404)


if __name__ == "__main__":
    unittest.main()
