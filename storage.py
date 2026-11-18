from __future__ import annotations

import json
import os
import threading
import uuid
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = BASE_DIR / "data"

BOARD_LOCK = threading.RLock()
STATUSES = ("待开始", "进行中", "已完成")
TASK_TITLES = ["场地确认", "物资准备", "通知报名", "现场执行"]


class StorageError(Exception):
    pass


class NotFoundError(StorageError):
    pass


class ConflictError(StorageError):
    pass


def _resolve(data_dir):
    return Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR


def _read_board(data_dir):
    path = _resolve(data_dir) / "board.json"
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise StorageError("任务板数据读取失败。") from exc
    except json.JSONDecodeError as exc:
        raise StorageError("任务板数据不是有效的 JSON。") from exc
    if not isinstance(data, list):
        raise StorageError("任务板数据格式错误。")
    return data


def _write_board(data_dir, records):
    directory = _resolve(data_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise StorageError("无法创建数据目录。") from exc

    path = directory / "board.json"
    temp_path = directory / ("board.json.tmp-" + uuid.uuid4().hex)
    try:
        with temp_path.open("w", encoding="utf-8") as handle:
            json.dump(records, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except OSError as exc:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise StorageError("任务板数据写入失败。") from exc


def list_board(data_dir=None):
    with BOARD_LOCK:
        return _read_board(data_dir)


def confirm_draft(draft, data_dir=None):
    if not isinstance(draft, dict):
        raise StorageError("草案格式错误。")
    if not draft.get("can_confirm"):
        raise ConflictError("该草案不可确认，请根据提示修改后重新生成。")

    result_id = draft.get("result_id")
    if not isinstance(result_id, str) or not result_id:
        raise StorageError("草案缺少有效编号。")

    plan = draft.get("plan")
    tasks = plan.get("tasks") if isinstance(plan, dict) else None
    if not isinstance(tasks, list) or len(tasks) != 4:
        raise StorageError("草案任务必须为四项。")
    for task in tasks:
        if not isinstance(task, dict):
            raise StorageError("草案任务格式错误。")
    if [task.get("title") for task in tasks] != TASK_TITLES:
        raise StorageError("草案任务标题不符合固定顺序。")

    request = draft.get("request")
    name = request.get("name") if isinstance(request, dict) else None
    mode = draft.get("mode")
    if mode not in ("mock", "live"):
        raise StorageError("草案模式不合法。")

    with BOARD_LOCK:
        records = _read_board(data_dir)
        if any(record.get("result_id") == result_id for record in records):
            raise ConflictError("该草案已确认，不能重复保存。")

        record = {
            "id": uuid.uuid4().hex,
            "result_id": result_id,
            "name": name or "未命名活动",
            "mode": mode,
            "tasks": [
                {
                    "id": uuid.uuid4().hex,
                    "title": task["title"],
                    "owner": task.get("owner") or "",
                    "deliverable": task.get("deliverable") or "",
                    "status": "待开始",
                }
                for task in tasks
            ],
        }
        records.append(record)
        _write_board(data_dir, records)
        return record


def update_task(task_id, status, data_dir=None):
    if not isinstance(task_id, str) or not task_id:
        raise ValueError("task_id 必须是有效字符串。")
    if status not in STATUSES:
        raise ValueError("任务状态只能是待开始、进行中或已完成。")

    with BOARD_LOCK:
        records = _read_board(data_dir)
        for record in records:
            tasks = record.get("tasks")
            if not isinstance(tasks, list):
                continue
            for task in tasks:
                if task.get("id") == task_id:
                    task["status"] = status
                    _write_board(data_dir, records)
                    return task

    raise NotFoundError("未找到该任务。")