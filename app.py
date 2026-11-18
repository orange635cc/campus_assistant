from __future__ import annotations

import json
import threading
import uuid
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import agents
import storage

BASE_DIR = Path(__file__).resolve().parent
CONFIG_DIR = BASE_DIR
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"

HOST = "127.0.0.1"
PORT = 8000
MAX_BODY_BYTES = 64 * 1024
DRAFT_LIMIT = 20

DRAFTS = OrderedDict()
CONFIRMED_DRAFTS = set()
DRAFTS_LOCK = threading.Lock()
GENERATE_LOCK = threading.Lock()
CONFIRM_LOCK = threading.Lock()


class DraftNotFoundError(Exception):
    pass


class DraftConflictError(Exception):
    pass


def load_config():
    config_dir = Path(CONFIG_DIR)
    config_path = config_dir / "config.json"
    if not config_path.exists():
        config_path = config_dir / "config.example.json"
    if not config_path.exists():
        raise ValueError("配置文件不存在。")

    try:
        with config_path.open("r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except OSError as exc:
        raise ValueError("配置文件无法读取。") from exc
    except json.JSONDecodeError as exc:
        raise ValueError("配置文件不是有效的 JSON。") from exc

    if not isinstance(data, dict):
        raise ValueError("配置文件顶层必须是对象。")
    if data.get("mode") not in ("mock", "live"):
        raise ValueError("mode 只能是 mock 或 live。")
    return data


def health_payload():
    full_config = load_config()
    return {"mode": full_config["mode"], "model": full_config["model"]}


def store_draft(result):
    result_id = uuid.uuid4().hex
    record = dict(result)
    record["result_id"] = result_id
    with DRAFTS_LOCK:
        DRAFTS[result_id] = record
        while len(DRAFTS) > DRAFT_LIMIT:
            old_id, _ = DRAFTS.popitem(last=False)
            CONFIRMED_DRAFTS.discard(old_id)
    return record


def confirm_result(result_id):
    if not isinstance(result_id, str) or not result_id:
        raise ValueError("result_id 必须是有效字符串。")

    with CONFIRM_LOCK:
        with DRAFTS_LOCK:
            draft = DRAFTS.get(result_id)
            if draft is None:
                raise DraftNotFoundError("草案不存在或已过期，请重新生成方案。")
            if result_id in CONFIRMED_DRAFTS:
                raise DraftConflictError("该草案已确认，不能重复保存。")
            if not draft.get("can_confirm"):
                raise DraftConflictError("该草案不可确认，请根据提示修改后重新生成。")

        record = storage.confirm_draft(draft, DATA_DIR)

        with DRAFTS_LOCK:
            CONFIRMED_DRAFTS.add(result_id)
    return record


class Handler(BaseHTTPRequestHandler):
    server_version = "CampusEventLab/1.0"
    sys_version = ""

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            self._send_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
        elif path == "/static/styles.css":
            self._send_file(STATIC_DIR / "styles.css", "text/css; charset=utf-8")
        elif path == "/static/app.js":
            self._send_file(STATIC_DIR / "app.js", "application/javascript; charset=utf-8")
        elif path == "/api/health":
            self._send_health()
        elif path == "/api/cases":
            self._send_json_file(BASE_DIR / "cases.json")
        elif path == "/api/board":
            self._send_board()
        else:
            self._send_error(404, "未找到请求的路径。")

    def do_POST(self):
        path = urlsplit(self.path).path
        if not self._origin_allowed():
            self._send_error(403, "不允许跨源请求。")
            return

        content_type = self.headers.get("Content-Type", "")
        if content_type and "application/json" not in content_type.lower():
            self._send_error(415, "POST 请求必须使用 application/json。")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY_BYTES:
            self._send_error(413, "请求体过大。")
            return

        if path == "/api/plan":
            self._handle_plan(length)
            return
        if path == "/api/confirm":
            self._handle_confirm(length)
            return
        if path == "/api/task":
            self._handle_task(length)
            return
        self._send_error(404, "未找到请求的路径。")

    def _read_payload(self, length):
        if length <= 0:
            self._send_error(400, "请求体不能为空。")
            return False, None
        try:
            raw = self.rfile.read(length)
        except OSError:
            self._send_error(400, "请求体读取失败。")
            return False, None
        try:
            return True, json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_error(400, "请求体不是有效的 JSON。")
            return False, None

    def _handle_plan(self, length):
        if not GENERATE_LOCK.acquire(blocking=False):
            self._send_error(409, "正在生成方案，请勿重复提交。")
            return
        try:
            ok, payload = self._read_payload(length)
            if not ok:
                return

            try:
                config = load_config()
            except ValueError as exc:
                self._send_error(500, str(exc))
                return

            try:
                result = agents.process_event(payload, config)
            except ValueError as exc:
                self._send_error(400, str(exc))
                return
            except agents.AgentError as exc:
                self._send_error(502, str(exc))
                return

            record = store_draft(result)
            self._send_json(200, record)
        finally:
            GENERATE_LOCK.release()

    def _handle_confirm(self, length):
        ok, payload = self._read_payload(length)
        if not ok:
            return
        if not isinstance(payload, dict):
            self._send_error(400, "请求必须是 JSON 对象。")
            return

        result_id = payload.get("result_id")
        if not isinstance(result_id, str) or not result_id:
            self._send_error(400, "缺少有效的 result_id。")
            return

        try:
            record = confirm_result(result_id)
        except ValueError as exc:
            self._send_error(400, str(exc))
            return
        except DraftNotFoundError as exc:
            self._send_error(404, str(exc))
            return
        except DraftConflictError as exc:
            self._send_error(409, str(exc))
            return
        except storage.StorageError as exc:
            self._send_error(500, str(exc))
            return
        self._send_json(200, record)

    def _handle_task(self, length):
        ok, payload = self._read_payload(length)
        if not ok:
            return
        if not isinstance(payload, dict):
            self._send_error(400, "请求必须是 JSON 对象。")
            return

        task_id = payload.get("task_id")
        status = payload.get("status")
        try:
            task = storage.update_task(task_id, status, DATA_DIR)
        except ValueError as exc:
            self._send_error(400, str(exc))
            return
        except storage.NotFoundError as exc:
            self._send_error(404, str(exc))
            return
        except storage.StorageError as exc:
            self._send_error(500, str(exc))
            return
        self._send_json(200, task)

    def _origin_allowed(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        allowed = {
            f"http://127.0.0.1:{PORT}",
            f"http://localhost:{PORT}",
            f"http://[::1]:{PORT}",
        }
        return origin in allowed

    def _send_file(self, path, content_type):
        try:
            body = Path(path).read_bytes()
        except OSError:
            self._send_error(404, "未找到请求的路径。")
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json_file(self, path):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            self._send_error(500, "数据文件读取失败。")
            return
        self._send_json(200, data)

    def _send_health(self):
        try:
            payload = health_payload()
        except ValueError as exc:
            self._send_error(500, str(exc))
            return
        except KeyError:
            self._send_error(500, "配置缺少必要字段。")
            return
        self._send_json(200, payload)

    def _send_board(self):
        try:
            data = storage.list_board(DATA_DIR)
        except storage.StorageError as exc:
            self._send_error(500, str(exc))
            return
        self._send_json(200, data)

    def _send_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_error(self, status, message):
        self._send_json(status, {"error": message})

    def log_message(self, format, *args):
        return


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"服务已启动：http://{HOST}:{PORT}")
    print(f"页面地址：http://{HOST}:{PORT}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()