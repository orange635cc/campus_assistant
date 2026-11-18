from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

import tools

BASE_DIR = Path(__file__).resolve().parent
PROMPTS_DIR = BASE_DIR / "prompts"

ANALYSIS_TYPES = ("学习交流", "社团活动", "文体活动", "其他")
REVIEW_VERDICTS = ("通过", "需修改", "需补充")
TASK_TITLES = ["场地确认", "物资准备", "通知报名", "现场执行"]


class AgentError(Exception):
    pass


def _load_prompt(name):
    path = PROMPTS_DIR / f"{name}.txt"
    try:
        return path.read_text(encoding="utf-8-sig").strip()
    except OSError as exc:
        raise AgentError(f"无法读取提示词文件：{name}.txt。") from exc


def _is_int(value):
    return type(value) is int


def _validate_analysis(data):
    if not isinstance(data, dict):
        raise AgentError("analysis 输出必须是 JSON 对象。")
    if set(data) != {"activity_type", "summary", "missing_info"}:
        raise AgentError("analysis 输出字段不合法。")
    if data["activity_type"] not in ANALYSIS_TYPES:
        raise AgentError("analysis.activity_type 不在允许枚举内。")
    if not isinstance(data["summary"], str) or len(data["summary"]) > 100:
        raise AgentError("analysis.summary 必须是不超过 100 字的字符串。")
    missing = data["missing_info"]
    if not isinstance(missing, list) or len(missing) > 3:
        raise AgentError("analysis.missing_info 必须是最多 3 项的数组。")
    if any(not isinstance(item, str) for item in missing):
        raise AgentError("analysis.missing_info 每项必须是字符串。")
    return data


def _validate_plan(data):
    if not isinstance(data, dict):
        raise AgentError("planning 输出必须是 JSON 对象。")
    if set(data) != {"venue_id", "agenda", "tasks", "notes"}:
        raise AgentError("planning 输出字段不合法。")
    if data["venue_id"] is not None and not isinstance(data["venue_id"], str):
        raise AgentError("planning.venue_id 必须是字符串或 null。")
    agenda = data["agenda"]
    if not isinstance(agenda, list) or len(agenda) != 5:
        raise AgentError("planning.agenda 必须是 5 项数组。")
    for item in agenda:
        if not isinstance(item, dict) or set(item) != {"title", "minutes"}:
            raise AgentError("planning.agenda 每项字段不合法。")
        if not isinstance(item["title"], str) or not _is_int(item["minutes"]):
            raise AgentError("planning.agenda 每项类型不合法。")
    tasks = data["tasks"]
    if not isinstance(tasks, list) or len(tasks) != 4:
        raise AgentError("planning.tasks 必须是 4 项数组。")
    for item in tasks:
        if not isinstance(item, dict) or set(item) != {"title", "owner", "deliverable"}:
            raise AgentError("planning.tasks 每项字段不合法。")
        if any(not isinstance(item[key], str) for key in ("title", "owner", "deliverable")):
            raise AgentError("planning.tasks 每项类型不合法。")
    notes = data["notes"]
    if not isinstance(notes, list) or not 1 <= len(notes) <= 3:
        raise AgentError("planning.notes 必须为 1 到 3 项数组。")
    if any(not isinstance(item, str) or len(item) > 150 for item in notes):
        raise AgentError("planning.notes 每项必须是不超过 150 字的字符串。")
    return data


def _validate_review(data):
    if not isinstance(data, dict):
        raise AgentError("review 输出必须是 JSON 对象。")
    if set(data) != {"verdict", "notes"}:
        raise AgentError("review 输出字段不合法。")
    if data["verdict"] not in REVIEW_VERDICTS:
        raise AgentError("review.verdict 不在允许枚举内。")
    notes = data["notes"]
    if not isinstance(notes, list) or not 1 <= len(notes) <= 4:
        raise AgentError("review.notes 必须为 1 到 4 项数组。")
    if any(not isinstance(item, str) or len(item) > 150 for item in notes):
        raise AgentError("review.notes 每项必须是不超过 150 字的字符串。")
    return data


def _strip_code_fence(text):
    stripped = text.strip()
    if stripped.startswith("```") and stripped.endswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2:
            return "\n".join(lines[1:-1]).strip()
    return text


def _parse_json_content(content):
    if not isinstance(content, str) or not content.strip():
        raise AgentError("模型返回内容为空。")
    text = _strip_code_fence(content)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AgentError("模型输出不是有效的 JSON。") from exc
    if not isinstance(data, dict):
        raise AgentError("模型输出必须是 JSON 对象。")
    return data


class ModelClient:
    def __init__(self, config):
        if not isinstance(config, dict):
            raise AgentError("配置必须是对象。")
        self.endpoint = config.get("endpoint")
        self.model = config.get("model")
        self.api_key = config.get("api_key")
        self.timeout_seconds = config.get("timeout_seconds")
        self.max_tokens = config.get("max_tokens")
        self.temperature = config.get("temperature")
        missing = [
            key for key in ("endpoint", "model", "api_key")
            if not self.__dict__.get(key)
        ]
        if missing:
            raise AgentError("live 模式缺少配置字段：" + "、".join(missing) + "。")

    def call(self, system_prompt, user_payload):
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
            "stream": False,
            "max_tokens": self.max_tokens,
        }
        if self.temperature is not None:
            body["temperature"] = self.temperature
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + str(self.api_key),
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise AgentError("模型接口鉴权失败，请检查配置或权限。") from exc
            if exc.code == 404:
                raise AgentError("模型接口路径或模型名不存在。") from exc
            if exc.code == 429:
                raise AgentError("模型调用额度不足或触发限流。") from exc
            raise AgentError(f"模型接口返回错误（HTTP {exc.code}）。") from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
            raise AgentError("无法连接模型接口或请求超时。") from exc

        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AgentError("模型接口响应不是有效的 JSON。") from exc
        if not isinstance(payload, dict):
            raise AgentError("模型接口响应格式不正确。")
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AgentError("模型接口响应缺少 choices。")
        choice = choices[0]
        if not isinstance(choice, dict):
            raise AgentError("模型接口响应格式不正确。")
        if choice.get("finish_reason") == "length":
            raise AgentError("模型输出被截断（finish_reason=length）。")
        message = choice.get("message")
        if not isinstance(message, dict):
            raise AgentError("模型接口响应缺少 message。")
        return _parse_json_content(message.get("content"))


def _mock_analysis(request):
    text = request["name"] + request["purpose"]
    if "社团" in text:
        activity_type = "社团活动"
    elif "学习" in text or "分享" in text:
        activity_type = "学习交流"
    elif any(word in text for word in ("体育", "文艺", "文体")):
        activity_type = "文体活动"
    else:
        activity_type = "其他"
    if request["purpose"].strip():
        summary = request["name"] + "：" + request["purpose"].strip()
    else:
        summary = request["name"]
    if len(summary) > 100:
        summary = summary[:100]
    missing_info = [] if request["purpose"].strip() else ["请补充活动目标"]
    return {
        "activity_type": activity_type,
        "summary": summary,
        "missing_info": missing_info,
    }


def _mock_plan(request, tools_result):
    agenda_titles = ["签到开场", "主题分享", "分组讨论", "总结反馈", "结束离场"]
    deliverables = [
        "场地与设备确认清单",
        "物资采购与清点清单",
        "报名通知记录",
        "现场执行分工表",
    ]
    notes = []
    if tools_result["minimum_cost_cents"] > request["budget_cents"]:
        notes.append("最低费用超过预算，请调整预算或缩减方案。")
    if tools_result["recommended_venue_id"] is None:
        notes.append("没有满足人数要求的场地，请调整人数或场地安排。")
    if not request["purpose"].strip():
        notes.append("活动目标待补充。")
    if not notes:
        notes.append("规则演示草案，费用与时间由程序校验。")
    return {
        "venue_id": tools_result["recommended_venue_id"],
        "agenda": [
            {"title": title, "minutes": minutes}
            for title, minutes in zip(agenda_titles, tools_result["time_slots"])
        ],
        "tasks": [
            {
                "title": title,
                "owner": request["organizers"][index % len(request["organizers"])],
                "deliverable": deliverables[index],
            }
            for index, title in enumerate(TASK_TITLES)
        ],
        "notes": notes[:3],
    }


def _mock_review(checks, missing_info):
    if checks["issues"]:
        return {"verdict": "需修改", "notes": checks["issues"][:4]}
    if missing_info:
        return {"verdict": "需补充", "notes": missing_info[:4]}
    return {"verdict": "通过", "notes": ["程序检查未发现约束问题，可提交确认。"]}


def _merge_missing(*groups):
    merged = []
    for group in groups:
        for item in group or []:
            if item and item not in merged:
                merged.append(item)
    return merged


def _final_verdict(checks, missing_info, review):
    if checks["issues"]:
        return "需修改"
    if missing_info:
        return "需补充"
    return review["verdict"]


def _invoke(client, caller, role, payload):
    system_prompt = _load_prompt(role)
    if caller is not None:
        return caller(system_prompt, payload)
    return client.call(system_prompt, payload)


def process_event(request, config, caller=None):
    validated = tools.validate_request(request)
    if not isinstance(config, dict):
        raise AgentError("配置必须是对象。")

    mode = config.get("mode")
    if mode == "mock":
        model = "规则演示"
        client = None
    elif mode == "live":
        model = config.get("model")
        client = ModelClient(config)
    else:
        raise AgentError("mode 只能是 mock 或 live。")

    trace = []

    started = time.perf_counter()
    if mode == "mock":
        analysis = _mock_analysis(validated)
    else:
        analysis = _invoke(client, caller, "analysis", {"request": validated})
    analysis = _validate_analysis(analysis)
    trace.append({
        "agent": "analysis",
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "output": analysis,
    })

    tools_result = tools.resource_tool(validated)

    started = time.perf_counter()
    if mode == "mock":
        plan = _mock_plan(validated, tools_result)
    else:
        plan = _invoke(client, caller, "planning", {
            "request": validated,
            "analysis": analysis,
            "tools": tools_result,
        })
    plan = _validate_plan(plan)
    trace.append({
        "agent": "planning",
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "output": plan,
    })

    checks = tools.evaluate_plan(validated, plan, tools_result)
    missing_info = _merge_missing(
        analysis["missing_info"],
        checks["required_missing_info"],
    )

    started = time.perf_counter()
    if mode == "mock":
        review = _mock_review(checks, missing_info)
    else:
        review = _invoke(client, caller, "review", {
            "request": validated,
            "analysis": analysis,
            "plan": plan,
            "checks": checks,
        })
    review = _validate_review(review)
    trace.append({
        "agent": "review",
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "output": review,
    })

    missing_info = _merge_missing(
        analysis["missing_info"],
        checks["required_missing_info"],
    )
    verdict = _final_verdict(checks, missing_info, review)
    notice = (
        "mock 模式：规则演示，未调用真实模型。"
        if mode == "mock"
        else "live 模式：已调用真实模型。"
    )

    return {
        "mode": mode,
        "model": model,
        "request": validated,
        "analysis": analysis,
        "plan": plan,
        "checks": checks,
        "review": review,
        "missing_info": missing_info,
        "verdict": verdict,
        "can_confirm": verdict == "通过",
        "trace": trace,
        "notice": notice,
    }