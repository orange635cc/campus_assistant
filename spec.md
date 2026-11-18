# 校园活动筹划助手 · 需求规格（spec.md）

- 项目代号：campus-event-lab（工作区根目录即项目根目录，不创建二级同名目录）
- 文档状态：P0.1 约定基线，后续阶段不得擅自修改本文件
- 技术栈：Python 3.12.16 标准库 + 原生 HTML/CSS/JavaScript
- 当前阶段：仅完成约定、目录与文档，**不含任何应用源码**

---

## 一、项目目标与范围

### 1.1 目标

构建一个本地运行的校园活动筹划助手：使用者填写活动信息，系统在服务端依次调用三个模型角色（analysis → planning → review），并结合程序化工具（场地筛选、物资预算、时间片、规则检查）给出可执行的筹划草案，经人工确认后进入任务板跟踪执行。

### 1.2 范围内

- 单页前端（原生三文件）表单、生成、结论展示、确认、下载、任务板。
- Python `http.server` 同时提供页面与 `/api` 接口。
- 三角色固定顺序工作流，每角色独立系统提示词与独立请求，共用一个模型接口。
- 严格的程序化校验、预算计算与规则检查；模型不得覆盖程序检查结论。
- mock 模式（默认，不依赖真实模型）与 live 模式（真实模型调用）。
- 已确认草案落盘到 `data/board.json`，刷新/重启后保持。

### 1.3 范围外

- 用户账号、鉴权、多用户隔离、并发调度、数据库。
- 联网检索真实场地/价格/政策；任何外部资源、CDN、图片、在线字体、图标库。
- 前端框架、构建工具、npm 依赖。
- 模型内部思维过程（CoT）的请求或展示。

---

## 二、固定约束（不可协商）

1. **技术栈**：课堂统一 Python **3.12.16**，仅使用标准库；前端为原生 HTML/CSS/JavaScript。禁止 React、Vue、Flask、FastAPI、npm、CDN、外部图片、在线字体、图标库、构建工具。uv 仅为课前环境工具，不是应用依赖。**不得生成面向其他 Python 版本的代码**。
2. **本地服务**：使用 Python `http.server`，监听 `127.0.0.1:8000`；同一 Python 服务提供页面与 `/api` 接口；**禁止浏览器直接请求模型服务**。
3. **三个模型角色**：应用内部恰好 `analysis`、`planning`、`review` 三个角色；固定顺序工作流；各角色拥有独立系统提示词与独立请求；三者共用一个模型接口。
4. **密钥边界**：API Key 只由使用者手工填入 `config.json`。编程助手**不得打开或输出**使用者真实 `config.json` 及环境变量中的密钥；但生成的后端必须能在运行时读取完整 `config.json` 并在服务端调用模型。不得把 Key 写入前端、日志、README 或示例；**不得**为避免公开 Key 而从服务端内部配置中删除 `api_key`、`endpoint` 等字段。
5. **固定教学数据**：所有场地、价格、规则使用后续提供的固定教学数据；禁止联网寻找资源，禁止虚构真实学校政策。
6. **改动纪律**：每轮只修改指定范围；不得通过删除测试、放宽业务规则、伪造 live 标记或用预设结果替代真实模型调用来通过验收。
7. **先读规格**：每轮开始先阅读 `spec.md`；发现矛盾应指出具体冲突，不擅自改接口、字段或目录。
8. **轮次收尾**：每轮结束列出改动文件、启动或检查命令、人工检查点后停止；**不自行执行真实模型请求**。
9. **虚拟环境**：运行与检查必须显式使用项目虚拟环境：Windows PowerShell 用 `.\.venv\Scripts\python.exe`，macOS 用 `./.venv/bin/python`；不使用裸 `python` / `python3` / 系统 `pip`。
10. **环境文件保护**：不遍历或修改 `.venv`，不重装依赖；保留 `.python-version` 内容为 `3.12.16`。

---

## 三、术语与角色

| 术语 | 含义 |
| --- | --- |
| Request | 前端提交的活动请求对象（契约 B） |
| Tools | 服务端确定性工具结果（契约 D） |
| Analysis | 第一个模型角色，输出活动类型与缺失信息（契约 C） |
| Plan | 第二个模型角色，输出场地、议程、任务与说明（契约 E） |
| Review | 第三个模型角色，输出审核结论（契约 G） |
| Checks | 服务端程序化检查结果（契约 F），优先级高于模型审核 |
| Result | `/api/plan` 的完整响应（契约 H） |
| 草案 | 服务端暂存、可被确认的 Result |
| 任务板 | 已确认活动及其任务状态集合（契约 J） |
| mock | 不调用真实模型、但流程与结构完整的模式 |
| live | 真实调用模型接口的模式 |

---

## 四、数据契约（A~K，必须逐字遵守）

### A. 前端文件与 DOM / 单位契约

- 前端文件固定为：`static/index.html`、`static/styles.css`、`static/app.js`，不得改名或拆分。
- 表单 DOM id 固定：`sample`、`name`、`purpose`、`participants`、`duration`、`budget`、`organizers`。
- 按钮 DOM id 固定：`generate`、`confirm`、`download`。
- 运行提示 DOM id 固定：`status`、`mode`。
- 结果区域 DOM id 固定：`result`（方案容器）、`verdict`（结论标记）、`board`（任务板）。
- **单位**：前端展示预算使用「元」，请求发送预算使用整数「分」，不得混用；换算为 `cents = round(yuan * 100)`，展示为 `yuan = cents / 100`。

### B. 活动请求 Request

所有字段必须存在：

```json
{
  "name": "班级学习经验分享会",
  "purpose": "让同学交流学习方法，分享有效的时间管理经验，每个小组展示一个可实践的方法。",
  "participants": 30,
  "duration_minutes": 120,
  "budget_cents": 50000,
  "organizers": ["李明", "王芳", "张伟", "陈晨", "刘洋", "赵宁"]
}
```

校验规则：

| 字段 | 规则 |
| --- | --- |
| `name` | 字符串，去空白后长度 1~40 字 |
| `purpose` | 字符串，长度 0~500 字；允许为空，以便测试「补充信息」路径 |
| `participants` | 整数，1~1000 |
| `duration_minutes` | 整数，60~240（分钟） |
| `budget_cents` | 整数，0~1000000（分） |
| `organizers` | 数组，1~10 位；姓名不重复；每位 1~12 字 |

补充规则：**布尔值不得被当作整数**（`True/False` 属于非法 `participants` 等整数字段）；未知字段不参与业务逻辑；所有字段缺失、类型错误或越界均返回非 2xx 与 `{"error": "..."}`。

### C. Analysis 角色输出

只能包含：

```json
{
  "activity_type": "学习交流",
  "summary": "不超过100字的摘要",
  "missing_info": []
}
```

- `activity_type` 枚举：`学习交流`、`社团活动`、`文体活动`、`其他`。
- `summary` 不超过 100 字。
- `missing_info` 最多 3 个简短字符串；无缺失时为空数组。

### D. Tools 工具结果

必须包含：

| 字段 | 含义 |
| --- | --- |
| `venues` | 固定资源中的**全部场地**对象 |
| `recommended_venue_id` | 容量足够且费用最低的场地 ID；没有满足条件场地时为 `null` |
| `material_bill` | 必需物资明细数组，每行含 `id`、`name`、`unit`、`unit_price_cents`、`quantity`、`subtotal_cents` |
| `minimum_cost_cents` | 必需物资小计 + 推荐场地费用；无推荐场地时仅为物资小计 |
| `time_slots` | 固定五个时间片 |
| `rules` | 固定规则字符串数组 |

### E. Plan 角色输出

只能包含：

```json
{
  "venue_id": "V01",
  "agenda": [{"title": "签到开场", "minutes": 10}],
  "tasks": [{"title": "场地确认", "owner": "李明", "deliverable": "场地与设备确认清单"}],
  "notes": ["说明"]
}
```

上述 `agenda`、`tasks` 为**单元素格式示例**；实际要求：

- `agenda` 必须 **5 项**，`minutes` 依次使用 `Tools.time_slots`。
- `tasks` 必须 **4 项**，`title` 依次为：`场地确认`、`物资准备`、`通知报名`、`现场执行`。
- `owner` 按 `Request.organizers` **依次循环分配**。
- `venue_id` 使用 `Tools.recommended_venue_id`；无推荐场地时为 `null`。
- `notes` 为 1~3 项简短说明。

### F. Checks 检查结果

必须包含：

| 字段 | 含义 |
| --- | --- |
| `venue` | 所选场地的完整对象；无场地时为 `null` |
| `material_bill` | Tools 返回的物资明细 |
| `total_cost_cents` | 本草案计算金额 |
| `remaining_cents` | `budget_cents - total_cost_cents`，可为负 |
| `agenda_minutes` | 流程总分钟数 |
| `issues` | 约束错误字符串数组 |
| `required_missing_info` | 目标为空时含 `请补充活动目标`；否则为空数组 |

### G. Review 角色输出

只能包含：

```json
{"verdict": "通过", "notes": ["审核说明"]}
```

- `verdict` 枚举：`通过`、`需修改`、`需补充`。
- `notes` 为 1~4 项简短说明。

### H. `POST /api/plan` 成功响应 Result

至少包含：`result_id`、`mode`、`model`、`request`、`analysis`、`plan`、`checks`、`review`、`missing_info`、`verdict`、`can_confirm`、`trace`、`notice`。

- `mode` 只能为 `mock` 或 `live`。
- `trace` 依次三个元素：`{"agent":"analysis","elapsed_ms":0,"output": <对应角色对象>}`，随后 `planning`、`review`；**只记录结构化结果**，不请求或展示模型内部思维过程。
- `missing_info` = `Analysis.missing_info` 与 `Checks.required_missing_info` **去重合并**。
- 最终判定优先级：`Checks.issues` 非空 → `需修改`；否则 `missing_info` 非空 → `需补充`；否则采用 `Review.verdict`。
- 只有最终 `verdict` 为 `通过` 时，`can_confirm` 才为 `true`。
- **模型不能覆盖程序检查**。

### I. HTTP 契约

| 方法与路径 | 行为 |
| --- | --- |
| `GET /` | 返回 `static/index.html` |
| `GET /static/styles.css` | 只返回 `static/styles.css` |
| `GET /static/app.js` | 只返回 `static/app.js` |
| `GET /api/health` | 返回 `{"mode":"mock","model":""}`，不含 Key；仅表示配置状态，不代表接口调用成功 |
| `GET /api/cases` | 返回案例数组，每元素含 `id`、`label`、`request`、`expected` |
| `POST /api/plan` | 接收 Request，返回 Result |
| `GET /api/board` | 返回已确认活动记录数组 |
| `POST /api/confirm` | 接收 `{"result_id":"..."}`；只能保存服务器保留的**可确认**草案；重复确认拒绝 |
| `POST /api/task` | 接收 `{"task_id":"...","status":"进行中"}`；修改已有任务状态 |

错误统一为非 2xx 状态码与 `{"error":"不含密钥的中文提示"}`。除上述路径外一律 404。

### J. 任务板记录

```json
{
  "id": "唯一ID",
  "result_id": "来源草案ID",
  "name": "活动名称",
  "mode": "live",
  "tasks": [
    {"id": "唯一任务ID", "title": "场地确认", "owner": "李明", "deliverable": "清单", "status": "待开始"}
  ]
}
```

- `tasks` 必须包含确认草案中的**四项任务**。
- 状态仅允许：`待开始`、`进行中`、`已完成`。
- 持久化到 `data/board.json`；刷新或重启后保持。

### K. 配置分层契约

- `load_config()` 是**服务端内部函数**，返回**完整配置**，至少保留 `mode`、`endpoint`、`model`、`api_key`、`timeout_seconds`、`max_tokens`、`temperature`；不得裁剪为只有 `mode`/`model`。
- `/api/plan` 必须把 `load_config()` 的**完整配置**传给 `agents.process_event`，之后 `ModelClient` 从中取得 `endpoint` 与 `api_key`；中途不得只传浏览器状态摘要。
- `/api/health` 必须在响应处**单独构造** `{"mode": config["mode"], "model": config["model"]}`；不能直接返回完整 `load_config()`，也不能为简化 health 而让 `load_config` 本身丢字段。
- `mock` 不要求有效模型接口或 Key。
- `live` 实际缺少 `endpoint`/`model`/`api_key` 时，错误信息**仅指出缺少的字段名**，不显示字段值。
- 配置 JSON 错误、无法读取或 `mode` 不合法时**明确报错**，不得静默转 mock。
- 内置案例与自定义表单共用同一请求与配置流程；案例仅为表单填充，**不得成为生成权限白名单**，不得绕过真实调用返回预置成功结果。

---

## 五、阶段边界

| 阶段 | 范围 | 允许产出 | 明确禁止 |
| --- | --- | --- | --- |
| **P0.1（本轮）** | 约定与目录 | `spec.md`、`design.md`、`tasks.md`、`README.md`、`.gitignore`、`config.example.json`；`prompts/`、`static/`、`evidence/` 空目录 | 任何应用源码；`config.json`、`app.py`、`tools.py`、`agents.py`、`storage.py`、`resources.json`、`cases.json`、`check.py` |
| P1 | 资源与离线工具 | `resources.json`、`cases.json`、`tools.py`、`check.py` | 模型调用、HTTP 服务、前端实现 |
| P2 | 角色与模型接口 | `agents.py`、`prompts/` 下三个系统提示词 | HTTP 路由、前端、持久化 |
| P3 | HTTP 与前端 | `app.py`、`static/` 三文件 | 确认落盘、任务状态修改 |
| P4 | 确认与任务板 | `storage.py`、`/api/confirm`、`/api/task`、任务板 UI | 变更既有契约字段 |
| P5 | 验收 | `evidence/` 证据、离线检查报告 | 用预设结果替代真实调用、伪造 live |

阶段推进规则：每阶段开始先读 `spec.md`；上一阶段验收未通过不得进入下一阶段；本阶段不得提前实现后续阶段功能。

---

## 六、验收总则

1. 所有契约字段、枚举值、单位、DOM id 与本文档一致。
2. 三角色顺序固定，`trace` 顺序为 `analysis → planning → review`。
3. 程序检查优先于模型审核；`can_confirm` 严格由最终 `verdict` 推导。
4. 密钥不出服务端：前端响应、错误信息、日志、README、示例中均不出现 Key。
5. `data/board.json` 重启后保持，重复确认被拒绝，任务状态仅三值。
6. 全部检查可在 `mock` 模式下离线完成，不依赖真实模型请求。