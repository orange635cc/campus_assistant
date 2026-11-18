from __future__ import annotations

import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
RESOURCES_PATH = BASE_DIR / "resources.json"

REQUIRED_FIELDS = (
    "name",
    "purpose",
    "participants",
    "duration_minutes",
    "budget_cents",
    "organizers",
)


def _require_int(value, label, minimum, maximum):
    if type(value) is not int:
        raise ValueError(f"{label}必须是整数。")
    if value < minimum or value > maximum:
        raise ValueError(f"{label}必须在 {minimum} 到 {maximum} 之间。")
    return value


def validate_request(data):
    if not isinstance(data, dict):
        raise ValueError("请求必须是 JSON 对象。")
    for field in REQUIRED_FIELDS:
        if field not in data:
            raise ValueError(f"缺少字段：{field}。")

    name = data["name"]
    if not isinstance(name, str):
        raise ValueError("活动名称必须是字符串。")
    name = name.strip()
    if len(name) < 1 or len(name) > 40:
        raise ValueError("活动名称需为 1 到 40 个字。")

    purpose = data["purpose"]
    if not isinstance(purpose, str):
        raise ValueError("活动目标必须是字符串。")
    if len(purpose) > 500:
        raise ValueError("活动目标不能超过 500 个字。")

    participants = _require_int(data["participants"], "参与人数", 1, 1000)
    duration = _require_int(data["duration_minutes"], "活动时长", 60, 240)
    budget = _require_int(data["budget_cents"], "预算", 0, 1000000)

    raw_organizers = data["organizers"]
    if not isinstance(raw_organizers, list):
        raise ValueError("筹备人员必须是数组。")
    if len(raw_organizers) < 1 or len(raw_organizers) > 10:
        raise ValueError("筹备人员需为 1 到 10 位。")

    organizers = []
    seen = set()
    for item in raw_organizers:
        if not isinstance(item, str):
            raise ValueError("筹备人员姓名必须是字符串。")
        person = item.strip()
        if len(person) < 1 or len(person) > 12:
            raise ValueError("每位筹备人员姓名需为 1 到 12 个字。")
        if person in seen:
            raise ValueError("筹备人员姓名不能重复。")
        seen.add(person)
        organizers.append(person)

    return {
        "name": name,
        "purpose": purpose,
        "participants": participants,
        "duration_minutes": duration,
        "budget_cents": budget,
        "organizers": organizers,
    }


def _load_resources():
    try:
        with RESOURCES_PATH.open("r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except OSError as exc:
        raise ValueError("无法读取 resources.json。") from exc
    except json.JSONDecodeError as exc:
        raise ValueError("resources.json 不是有效的 JSON。") from exc
    if not isinstance(data, dict):
        raise ValueError("resources.json 顶层必须是对象。")
    return data


def resource_tool(request):
    resources = _load_resources()
    venues = resources.get("venues")
    materials = resources.get("materials")
    rules = resources.get("rules")
    if not isinstance(venues, list) or not isinstance(materials, list) or not isinstance(rules, list):
        raise ValueError("resources.json 缺少场地、物资或规则列表。")

    venue_copy = [dict(item) for item in venues]
    eligible = [
        item for item in venue_copy
        if item.get("capacity", 0) >= request["participants"]
    ]
    recommended = None
    if eligible:
        recommended = sorted(eligible, key=lambda item: (item["fee_cents"], item["id"]))[0]["id"]

    material_map = {item.get("id"): item for item in materials}
    if "M01" not in material_map or "M02" not in material_map:
        raise ValueError("resources.json 缺少必需物资 M01 或 M02。")

    quantities = {"M01": request["participants"], "M02": 1}
    material_bill = []
    for material_id in ("M01", "M02"):
        material = material_map[material_id]
        quantity = quantities[material_id]
        material_bill.append({
            "id": material["id"],
            "name": material["name"],
            "unit": material["unit"],
            "unit_price_cents": material["unit_price_cents"],
            "quantity": quantity,
            "subtotal_cents": material["unit_price_cents"] * quantity,
        })

    material_total = sum(item["subtotal_cents"] for item in material_bill)
    venue_fee = 0
    if recommended is not None:
        venue_fee = next(item["fee_cents"] for item in venue_copy if item["id"] == recommended)

    middle = request["duration_minutes"] - 20
    part = middle // 3
    time_slots = [10, part, part, middle - 2 * part, 10]

    return {
        "venues": venue_copy,
        "recommended_venue_id": recommended,
        "material_bill": material_bill,
        "minimum_cost_cents": material_total + venue_fee,
        "time_slots": time_slots,
        "rules": list(rules),
    }


def evaluate_plan(request, plan, tools_result):
    if not isinstance(plan, dict):
        plan = {}

    venues = tools_result.get("venues") or []
    venue_map = {
        item.get("id"): item
        for item in venues
        if isinstance(item, dict)
    }
    plan_venue_id = plan.get("venue_id")
    selected = venue_map.get(plan_venue_id) if isinstance(plan_venue_id, str) else None
    issues = []

    if plan_venue_id is not None and not isinstance(plan_venue_id, str):
        issues.append("所选场地编号格式错误。")
    if plan_venue_id is not None and isinstance(plan_venue_id, str) and selected is None:
        issues.append("所选场地不存在或未知。")
    if selected is not None and selected.get("capacity", 0) < request["participants"]:
        issues.append("所选场地容量不足。")
    if plan_venue_id != tools_result.get("recommended_venue_id"):
        issues.append("方案未使用统一推荐的场地。")
    if selected is None:
        issues.append("没有可用的场地，方案无法确认。")

    material_bill = [dict(item) for item in (tools_result.get("material_bill") or [])]
    material_total = sum(int(item.get("subtotal_cents", 0)) for item in material_bill)
    venue_fee = int(selected.get("fee_cents", 0)) if selected is not None else 0
    total_cost = material_total + venue_fee
    remaining = request["budget_cents"] - total_cost
    if remaining < 0:
        issues.append("总费用超出预算。")

    agenda = plan.get("agenda")
    agenda_minutes = 0
    if not isinstance(agenda, list):
        issues.append("活动流程缺失或格式错误。")
        agenda = []
    else:
        if len(agenda) != 5:
            issues.append("活动流程必须为五项。")
        minutes = []
        for item in agenda:
            if not isinstance(item, dict) or type(item.get("minutes")) is not int:
                issues.append("活动流程时长必须为整数分钟。")
                minutes.append(None)
            else:
                minutes.append(item["minutes"])
        agenda_minutes = sum(value for value in minutes if isinstance(value, int))
        if minutes != tools_result.get("time_slots"):
            issues.append("活动流程未使用统一时间片。")
        if agenda_minutes != request["duration_minutes"]:
            issues.append("流程总时间与活动时长不一致。")

    tasks = plan.get("tasks")
    expected_titles = ["场地确认", "物资准备", "通知报名", "现场执行"]
    if not isinstance(tasks, list):
        issues.append("筹备任务缺失或格式错误。")
        tasks = []
    else:
        titles = [item.get("title") if isinstance(item, dict) else None for item in tasks]
        if titles != expected_titles:
            issues.append("筹备任务必须为四项且顺序固定。")
        for index, _ in enumerate(expected_titles):
            if index >= len(tasks):
                break
            task = tasks[index]
            expected_owner = request["organizers"][index % len(request["organizers"])]
            if not isinstance(task, dict) or task.get("owner") != expected_owner:
                issues.append("任务负责人未按筹备名单依次循环分配。")
                break

    required_missing = [] if (request.get("purpose") or "").strip() else ["请补充活动目标"]

    return {
        "venue": dict(selected) if selected is not None else None,
        "material_bill": material_bill,
        "total_cost_cents": total_cost,
        "remaining_cents": remaining,
        "agenda_minutes": agenda_minutes,
        "issues": issues,
        "required_missing_info": required_missing,
    }