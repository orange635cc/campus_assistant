import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import agents
import app
import storage
import tools

ORGANIZERS = ["李明", "王芳", "张伟", "陈晨", "刘洋", "赵宁"]
TASK_TITLES = ["场地确认", "物资准备", "通知报名", "现场执行"]

SYNTHETIC_CONFIG = {
    "mode": "mock",
    "endpoint": "http://synthetic.invalid/v1",
    "model": "synthetic-model",
    "api_key": "synthetic-key-not-real",
    "timeout_seconds": 42,
    "max_tokens": 1234,
    "temperature": 0.5,
}


def make_request(**overrides):
    request = {
        "name": "班级学习经验分享会",
        "purpose": "让同学交流学习方法，分享有效的时间管理经验，每个小组展示一个可实践的方法。",
        "participants": 30,
        "duration_minutes": 120,
        "budget_cents": 50000,
        "organizers": list(ORGANIZERS),
    }
    request.update(overrides)
    return request


def make_plan(request, tools_result):
    return {
        "venue_id": tools_result["recommended_venue_id"],
        "agenda": [
            {"title": f"环节{index + 1}", "minutes": minutes}
            for index, minutes in enumerate(tools_result["time_slots"])
        ],
        "tasks": [
            {
                "title": title,
                "owner": request["organizers"][index % len(request["organizers"])],
                "deliverable": f"{title}清单",
            }
            for index, title in enumerate(TASK_TITLES)
        ],
        "notes": ["测试草案"],
    }


class TestTools(unittest.TestCase):
    def test_default_30_people(self):
        request = tools.validate_request(make_request())
        result = tools.resource_tool(request)
        self.assertEqual(result["recommended_venue_id"], "V01")
        self.assertEqual(result["minimum_cost_cents"], 8000)
        self.assertEqual(result["time_slots"], [10, 33, 33, 34, 10])
        self.assertEqual(sum(result["time_slots"]), 120)
        bill = {item["id"]: item for item in result["material_bill"]}
        self.assertEqual(bill["M01"]["quantity"], 30)
        self.assertEqual(bill["M02"]["quantity"], 1)
        self.assertEqual(bill["M01"]["subtotal_cents"], 6000)
        self.assertEqual(bill["M02"]["subtotal_cents"], 2000)

    def test_60_people(self):
        request = tools.validate_request(make_request(participants=60))
        result = tools.resource_tool(request)
        self.assertEqual(result["recommended_venue_id"], "V02")
        self.assertEqual(result["minimum_cost_cents"], 24000)

    def test_200_people_without_venue(self):
        request = tools.validate_request(make_request(participants=200, budget_cents=200000))
        result = tools.resource_tool(request)
        self.assertIsNone(result["recommended_venue_id"])
        self.assertEqual(result["minimum_cost_cents"], 42000)
        checks = tools.evaluate_plan(request, make_plan(request, result), result)
        self.assertIsNone(checks["venue"])
        self.assertEqual(checks["total_cost_cents"], 42000)
        self.assertTrue(checks["issues"])

    def test_short_budget_keeps_materials(self):
        request = tools.validate_request(make_request(budget_cents=5000))
        result = tools.resource_tool(request)
        checks = tools.evaluate_plan(request, make_plan(request, result), result)
        self.assertEqual(checks["total_cost_cents"], 8000)
        self.assertEqual(checks["remaining_cents"], -3000)
        bill = {item["id"]: item for item in checks["material_bill"]}
        self.assertEqual(bill["M01"]["quantity"], 30)
        self.assertEqual(bill["M02"]["quantity"], 1)
        self.assertTrue(any("预算" in issue for issue in checks["issues"]))

    def test_empty_purpose_marks_required_info(self):
        request = tools.validate_request(make_request(purpose=""))
        result = tools.resource_tool(request)
        checks = tools.evaluate_plan(request, make_plan(request, result), result)
        self.assertEqual(checks["required_missing_info"], ["请补充活动目标"])

    def test_61_minutes_time_slots(self):
        request = tools.validate_request(make_request(duration_minutes=61))
        result = tools.resource_tool(request)
        self.assertEqual(result["time_slots"], [10, 13, 13, 15, 10])
        self.assertEqual(sum(result["time_slots"]), 61)

    def test_forged_plan_is_detected(self):
        request = tools.validate_request(make_request())
        result = tools.resource_tool(request)
        plan = make_plan(request, result)
        plan["venue_id"] = "V02"
        plan["agenda"][0]["minutes"] = 99
        plan["tasks"][0]["owner"] = "错误负责人"
        plan["tasks"][1]["title"] = "错误任务"
        checks = tools.evaluate_plan(request, plan, result)
        self.assertGreaterEqual(len(checks["issues"]), 3)
        self.assertEqual(checks["venue"]["id"], "V02")
        self.assertEqual(checks["total_cost_cents"], 18000)

    def test_unknown_venue_is_detected(self):
        request = tools.validate_request(make_request())
        result = tools.resource_tool(request)
        plan = make_plan(request, result)
        plan["venue_id"] = "V99"
        checks = tools.evaluate_plan(request, plan, result)
        self.assertIsNone(checks["venue"])
        self.assertTrue(checks["issues"])

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            tools.validate_request(make_request(participants=0))
        with self.assertRaises(ValueError):
            tools.validate_request(make_request(participants=True))
        with self.assertRaises(ValueError):
            tools.validate_request(make_request(organizers=["李明", "李明"]))
        with self.assertRaises(ValueError):
            tools.validate_request(make_request(name="   "))

    def test_names_are_stripped(self):
        request = tools.validate_request(make_request(
            name="  班级活动  ",
            organizers=[" 李明 ", " 王芳 "],
        ))
        self.assertEqual(request["name"], "班级活动")
        self.assertEqual(request["organizers"], ["李明", "王芳"])


class TestConfig(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_config_dir = app.CONFIG_DIR
        app.CONFIG_DIR = Path(self._tmp.name)

    def tearDown(self):
        app.CONFIG_DIR = self._old_config_dir
        self._tmp.cleanup()

    def _write(self, name, data):
        path = Path(self._tmp.name) / name
        if isinstance(data, str):
            path.write_text(data, encoding="utf-8")
        else:
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def test_load_config_keeps_full_fields(self):
        self._write("config.json", SYNTHETIC_CONFIG)
        config = app.load_config()
        for key, value in SYNTHETIC_CONFIG.items():
            self.assertEqual(config[key], value)
        self.assertNotEqual(set(config), {"mode", "model"})

    def test_health_public_payload(self):
        self._write("config.json", SYNTHETIC_CONFIG)
        payload = app.health_payload()
        self.assertEqual(set(payload), {"mode", "model"})
        serialized = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn(SYNTHETIC_CONFIG["endpoint"], serialized)
        self.assertNotIn(SYNTHETIC_CONFIG["api_key"], serialized)

    def test_config_example_fallback(self):
        self._write("config.example.json", SYNTHETIC_CONFIG)
        config = app.load_config()
        self.assertEqual(config["model"], SYNTHETIC_CONFIG["model"])

    def test_invalid_json_raises(self):
        self._write("config.json", "{not json")
        with self.assertRaises(ValueError):
            app.load_config()

    def test_invalid_mode_raises(self):
        broken = dict(SYNTHETIC_CONFIG)
        broken["mode"] = "production"
        self._write("config.json", broken)
        with self.assertRaises(ValueError):
            app.load_config()

    def test_health_error_on_invalid_config(self):
        self._write("config.json", "{not json")
        with self.assertRaises(ValueError):
            app.health_payload()


def analysis_output():
    return {"activity_type": "学习交流", "summary": "交流学习方法", "missing_info": []}


def review_output():
    return {"verdict": "通过", "notes": ["审核通过。"]}


LIVE_SYNTHETIC_CONFIG = dict(SYNTHETIC_CONFIG, mode="live")


class TestProcessEventFlow(unittest.TestCase):
    def _config(self):
        return dict(LIVE_SYNTHETIC_CONFIG)

    def test_three_calls_and_handoff(self):
        request = tools.validate_request(make_request())
        tools_result = tools.resource_tool(request)
        calls = []

        def fake_caller(system_prompt, payload):
            calls.append(payload)
            if len(calls) == 1:
                return analysis_output()
            if len(calls) == 2:
                return make_plan(payload["request"], payload["tools"])
            return review_output()

        result = agents.process_event(make_request(), self._config(), caller=fake_caller)

        self.assertEqual(len(calls), 3)
        self.assertEqual(set(calls[0]), {"request"})
        self.assertEqual(calls[0]["request"], request)
        self.assertEqual(set(calls[1]), {"request", "analysis", "tools"})
        self.assertEqual(calls[1]["analysis"], analysis_output())
        self.assertEqual(calls[1]["tools"], tools_result)
        self.assertEqual(set(calls[2]), {"request", "analysis", "plan", "checks"})
        self.assertEqual(calls[2]["plan"], make_plan(request, tools_result))
        self.assertEqual([item["agent"] for item in result["trace"]], ["analysis", "planning", "review"])
        self.assertEqual(result["trace"][0]["output"], analysis_output())
        self.assertEqual(result["trace"][2]["output"], review_output())
        self.assertEqual(result["mode"], "live")
        self.assertEqual(result["verdict"], "通过")
        self.assertTrue(result["can_confirm"])

    def test_review_cannot_override_budget_issue(self):
        request = make_request(budget_cents=5000)
        calls = []

        def fake_caller(system_prompt, payload):
            calls.append(payload)
            if len(calls) == 1:
                return analysis_output()
            if len(calls) == 2:
                return make_plan(payload["request"], payload["tools"])
            return {"verdict": "通过", "notes": ["模型认为可以通过。"]}

        result = agents.process_event(request, self._config(), caller=fake_caller)
        self.assertTrue(any("预算" in issue for issue in result["checks"]["issues"]))
        self.assertEqual(result["verdict"], "需修改")
        self.assertFalse(result["can_confirm"])

    def test_models_ignoring_empty_purpose_still_need_info(self):
        request = make_request(purpose="")
        calls = []

        def fake_caller(system_prompt, payload):
            calls.append(payload)
            if len(calls) == 1:
                return {"activity_type": "学习交流", "summary": "未说明目标", "missing_info": []}
            if len(calls) == 2:
                return make_plan(payload["request"], payload["tools"])
            return review_output()

        result = agents.process_event(request, self._config(), caller=fake_caller)
        self.assertEqual(result["missing_info"], ["请补充活动目标"])
        self.assertEqual(result["verdict"], "需补充")
        self.assertFalse(result["can_confirm"])

    def test_live_failure_does_not_become_mock(self):
        def failing_caller(system_prompt, payload):
            raise agents.AgentError("模型调用失败（模拟）。")

        with self.assertRaises(agents.AgentError):
            agents.process_event(make_request(), self._config(), caller=failing_caller)

    def test_invalid_structure_is_rejected(self):
        def bad_caller(system_prompt, payload):
            return {"activity_type": "学习交流"}

        with self.assertRaises(agents.AgentError):
            agents.process_event(make_request(), self._config(), caller=bad_caller)


class TestDraftStore(unittest.TestCase):
    def test_drafts_are_capped_at_twenty(self):
        with app.DRAFTS_LOCK:
            app.DRAFTS.clear()
        try:
            records = [app.store_draft({"index": index}) for index in range(25)]
            with app.DRAFTS_LOCK:
                self.assertEqual(len(app.DRAFTS), 20)
                self.assertNotIn(records[0]["result_id"], app.DRAFTS)
                self.assertIn(records[-1]["result_id"], app.DRAFTS)
        finally:
            with app.DRAFTS_LOCK:
                app.DRAFTS.clear()


class TestPlanHttpFlow(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_config_dir = app.CONFIG_DIR
        self._old_data_dir = app.DATA_DIR
        app.CONFIG_DIR = Path(self._tmp.name)
        app.DATA_DIR = Path(self._tmp.name) / "data"
        with app.DRAFTS_LOCK:
            app.DRAFTS.clear()
            app.CONFIRMED_DRAFTS.clear()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self._port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self):
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)
        app.CONFIG_DIR = self._old_config_dir
        app.DATA_DIR = self._old_data_dir
        with app.DRAFTS_LOCK:
            app.DRAFTS.clear()
            app.CONFIRMED_DRAFTS.clear()
        self._tmp.cleanup()

    def _write_config(self, name, data):
        path = Path(self._tmp.name) / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def _get(self, path):
        url = f"http://127.0.0.1:{self._port}{path}"
        with urllib.request.urlopen(url, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def _post(self, path, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{self._port}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_plan_endpoint_uses_loaded_full_config(self):
        self._write_config("config.json", dict(SYNTHETIC_CONFIG, mode="live"))
        calls = []

        def fake_call(client, system_prompt, user_payload):
            calls.append((client, system_prompt, user_payload))
            if len(calls) == 1:
                return {"activity_type": "社团活动", "summary": "读书交流", "missing_info": []}
            if len(calls) == 2:
                return make_plan(user_payload["request"], user_payload["tools"])
            return review_output()

        request = {
            "name": "社团读书交流会",
            "purpose": "交流读书心得",
            "participants": 45,
            "duration_minutes": 90,
            "budget_cents": 30000,
            "organizers": ["同学甲", "同学乙"],
        }
        with mock.patch.object(agents.ModelClient, "call", fake_call):
            status, result = self._post("/api/plan", request)

        self.assertEqual(status, 200)
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][0].endpoint, SYNTHETIC_CONFIG["endpoint"])
        self.assertEqual(calls[0][0].model, SYNTHETIC_CONFIG["model"])
        self.assertEqual(calls[0][0].api_key, SYNTHETIC_CONFIG["api_key"])
        self.assertEqual(calls[0][0].timeout_seconds, SYNTHETIC_CONFIG["timeout_seconds"])
        self.assertEqual(calls[0][0].max_tokens, SYNTHETIC_CONFIG["max_tokens"])
        self.assertEqual(calls[0][0].temperature, SYNTHETIC_CONFIG["temperature"])
        self.assertIn("result_id", result)
        self.assertEqual(result["mode"], "live")
        self.assertEqual(result["plan"]["venue_id"], "V02")
        self.assertEqual(result["checks"]["total_cost_cents"], 21000)
        self.assertEqual(result["checks"]["remaining_cents"], 9000)
        self.assertEqual(result["checks"]["agenda_minutes"], 90)
        self.assertEqual(result["verdict"], "通过")
        self.assertTrue(result["can_confirm"])
        self.assertEqual([item["agent"] for item in result["trace"]], ["analysis", "planning", "review"])
        serialized = json.dumps(result, ensure_ascii=False)
        self.assertNotIn(SYNTHETIC_CONFIG["api_key"], serialized)
        self.assertNotIn(SYNTHETIC_CONFIG["endpoint"], serialized)

    def test_plan_endpoint_mock_mode(self):
        self._write_config("config.json", dict(SYNTHETIC_CONFIG, mode="mock"))
        status, result = self._post("/api/plan", make_request())
        self.assertEqual(status, 200)
        self.assertEqual(result["mode"], "mock")
        self.assertEqual(result["model"], "规则演示")
        self.assertEqual([item["agent"] for item in result["trace"]], ["analysis", "planning", "review"])
        self.assertTrue(result["can_confirm"])

    def test_health_and_missing_field_errors_do_not_leak(self):
        self._write_config("config.json", dict(SYNTHETIC_CONFIG, mode="live"))
        status, health = self._get("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(set(health), {"mode", "model"})
        self.assertNotIn(SYNTHETIC_CONFIG["api_key"], json.dumps(health, ensure_ascii=False))

        broken = dict(SYNTHETIC_CONFIG, mode="live")
        broken.pop("api_key")
        self._write_config("config.json", broken)
        status, payload = self._post("/api/plan", make_request())
        self.assertGreaterEqual(status, 400)
        self.assertIn("api_key", payload["error"])
        self.assertNotIn(SYNTHETIC_CONFIG["endpoint"], payload["error"])
        self.assertNotIn(SYNTHETIC_CONFIG["api_key"], json.dumps(payload, ensure_ascii=False))

    def test_invalid_request_returns_400(self):
        self._write_config("config.json", dict(SYNTHETIC_CONFIG, mode="mock"))
        status, payload = self._post("/api/plan", {"name": ""})
        self.assertEqual(status, 400)
        self.assertIn("error", payload)

    def test_busy_generation_returns_conflict(self):
        self._write_config("config.json", dict(SYNTHETIC_CONFIG, mode="mock"))
        self.assertTrue(app.GENERATE_LOCK.acquire(blocking=False))
        try:
            status, payload = self._post("/api/plan", make_request())
        finally:
            app.GENERATE_LOCK.release()
        self.assertEqual(status, 409)
        self.assertIn("error", payload)


    def test_confirm_and_task_endpoints(self):
        self._write_config("config.json", dict(SYNTHETIC_CONFIG, mode="mock"))
        status, result = self._post("/api/plan", make_request())
        self.assertEqual(status, 200)
        self.assertTrue(result["can_confirm"])

        status, record = self._post("/api/confirm", {"result_id": result["result_id"]})
        self.assertEqual(status, 200)
        self.assertIn("id", record)
        self.assertEqual(record["result_id"], result["result_id"])
        self.assertEqual(record["name"], result["request"]["name"])
        self.assertEqual(record["mode"], "mock")
        self.assertEqual([task["title"] for task in record["tasks"]], TASK_TITLES)
        self.assertTrue(all(task["status"] == "待开始" for task in record["tasks"]))
        self.assertEqual(len({task["id"] for task in record["tasks"]}), 4)

        status, payload = self._post("/api/confirm", {"result_id": result["result_id"]})
        self.assertEqual(status, 409)
        self.assertIn("error", payload)

        task_id = record["tasks"][0]["id"]
        status, updated = self._post("/api/task", {"task_id": task_id, "status": "已完成"})
        self.assertEqual(status, 200)
        self.assertEqual(updated["status"], "已完成")

        status, board = self._get("/api/board")
        self.assertEqual(status, 200)
        self.assertEqual(len(board), 1)
        self.assertEqual(board[0]["tasks"][0]["status"], "已完成")

        status, payload = self._post("/api/task", {"task_id": task_id, "status": "已取消"})
        self.assertEqual(status, 400)
        self.assertIn("error", payload)

    def test_confirm_rejects_uploaded_plan(self):
        self._write_config("config.json", dict(SYNTHETIC_CONFIG, mode="mock"))
        forged = {"plan": {"tasks": []}, "can_confirm": True, "mode": "mock"}
        status, payload = self._post("/api/confirm", forged)
        self.assertEqual(status, 400)
        self.assertIn("result_id", payload["error"])

    def test_board_missing_file_returns_empty(self):
        status, board = self._get("/api/board")
        self.assertEqual(status, 200)
        self.assertEqual(board, [])


class TestStorage(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_data_dir = app.DATA_DIR
        app.DATA_DIR = Path(self._tmp.name) / "data"
        with app.DRAFTS_LOCK:
            app.DRAFTS.clear()
            app.CONFIRMED_DRAFTS.clear()

    def tearDown(self):
        app.DATA_DIR = self._old_data_dir
        with app.DRAFTS_LOCK:
            app.DRAFTS.clear()
            app.CONFIRMED_DRAFTS.clear()
        self._tmp.cleanup()

    def _draft(self, **overrides):
        draft = {
            "mode": "mock",
            "request": {"name": "存储测试活动"},
            "plan": {
                "tasks": [
                    {"title": title, "owner": "李明", "deliverable": title + "清单"}
                    for title in TASK_TITLES
                ]
            },
            "can_confirm": True,
        }
        draft.update(overrides)
        return draft

    def test_missing_board_returns_empty(self):
        self.assertEqual(storage.list_board(app.DATA_DIR), [])
        self.assertFalse((Path(self._tmp.name) / "data").exists())

    def test_confirm_creates_four_tasks_and_data_dir(self):
        draft = app.store_draft(self._draft())
        record = app.confirm_result(draft["result_id"])
        self.assertEqual(record["result_id"], draft["result_id"])
        self.assertEqual(record["name"], "存储测试活动")
        self.assertEqual(record["mode"], "mock")
        self.assertEqual(len(record["tasks"]), 4)
        self.assertEqual([task["title"] for task in record["tasks"]], TASK_TITLES)
        self.assertTrue(all(task["status"] == "待开始" for task in record["tasks"]))
        self.assertEqual(len({task["id"] for task in record["tasks"]}), 4)
        self.assertTrue((Path(self._tmp.name) / "data" / "board.json").exists())
        self.assertEqual(len(storage.list_board(app.DATA_DIR)), 1)

    def test_repeat_confirm_is_rejected(self):
        draft = app.store_draft(self._draft())
        app.confirm_result(draft["result_id"])
        with self.assertRaises(app.DraftConflictError):
            app.confirm_result(draft["result_id"])
        self.assertEqual(len(storage.list_board(app.DATA_DIR)), 1)

    def test_unconfirmable_draft_is_rejected(self):
        draft = app.store_draft(self._draft(can_confirm=False))
        with self.assertRaises(app.DraftConflictError):
            app.confirm_result(draft["result_id"])
        self.assertEqual(storage.list_board(app.DATA_DIR), [])

    def test_expired_draft_is_rejected(self):
        draft = app.store_draft(self._draft())
        with app.DRAFTS_LOCK:
            app.DRAFTS.clear()
        with self.assertRaises(app.DraftNotFoundError):
            app.confirm_result(draft["result_id"])

    def test_task_status_persists_and_invalid_is_rejected(self):
        draft = app.store_draft(self._draft())
        record = app.confirm_result(draft["result_id"])
        task_id = record["tasks"][0]["id"]
        storage.update_task(task_id, "进行中", app.DATA_DIR)
        board = storage.list_board(app.DATA_DIR)
        self.assertEqual(board[0]["tasks"][0]["status"], "进行中")

        with app.DRAFTS_LOCK:
            app.DRAFTS.clear()
            app.CONFIRMED_DRAFTS.clear()
        board = storage.list_board(app.DATA_DIR)
        self.assertEqual(board[0]["tasks"][0]["status"], "进行中")

        with self.assertRaises(ValueError):
            storage.update_task(task_id, "已取消", app.DATA_DIR)
        with self.assertRaises(storage.NotFoundError):
            storage.update_task("unknown-task-id", "已完成", app.DATA_DIR)


class TestModelClientConfig(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_config_dir = app.CONFIG_DIR
        app.CONFIG_DIR = Path(self._tmp.name)

    def tearDown(self):
        app.CONFIG_DIR = self._old_config_dir
        self._tmp.cleanup()

    def _write(self, data):
        path = Path(self._tmp.name) / "config.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def test_model_client_receives_full_config(self):
        live = dict(SYNTHETIC_CONFIG, mode="live")
        self._write(live)
        config = app.load_config()
        client = agents.ModelClient(config)
        self.assertEqual(client.endpoint, live["endpoint"])
        self.assertEqual(client.model, live["model"])
        self.assertEqual(client.api_key, live["api_key"])
        self.assertEqual(client.timeout_seconds, live["timeout_seconds"])
        self.assertEqual(client.max_tokens, live["max_tokens"])
        self.assertEqual(client.temperature, live["temperature"])

    def test_missing_field_error_names_field_only(self):
        live = dict(SYNTHETIC_CONFIG, mode="live")
        live.pop("api_key")
        self._write(live)
        config = app.load_config()
        with self.assertRaises(agents.AgentError) as ctx:
            agents.ModelClient(config)
        message = str(ctx.exception)
        self.assertIn("api_key", message)
        self.assertNotIn(live["endpoint"], message)


if __name__ == "__main__":
    unittest.main(verbosity=2)