# 校园活动筹划助手 · 实现方案（design.md）

- 依据：`spec.md`（业务需求、A~K 字段契约以 `spec.md` 为唯一来源）
- 本文件只描述实现方案，**不修改任何业务需求与字段**，不包含应用源码
- 技术边界：Python 3.12.16 标准库 + 原生 HTML/CSS/JavaScript；单进程 `http.server`

---

## 一、总体调用关系

浏览器只与本机 Python 服务通信；三个模型角色在服务端内部共用一个模型接口。

```text
┌──────────────────────────── 浏览器（同源）────────────────────────────┐
│  static/index.html   页面结构与固定 DOM id                            │
│  static/styles.css   全部样式（无外部资源）                            │
│  static/app.js       表单取值、元→分、fetch、渲染、确认、任务板        │
└───────────────────────────────┬───────────────────────────────────────┘
                                │ 只请求同源 /api，不携带任何模型配置
                                ▼
┌──────────────────── 本机 Python HTTP 服务 app.py ─────────────────────┐
│  监听 127.0.0.1:8000（http.server）                                   │
│  静态白名单：/ → static/index.html                                    │
│              /static/styles.css、/static/app.js                       │
│  API：/api/health、/api/cases、/api/plan、/api/confirm、              │
│       /api/board、/api/task                                          │
│                                                                      │
│  config = agents.load_config()   ← 服务端完整配置（含 endpoint/api_key）│
│         │                                                            │
│         ▼                                                            │
│  agents.process_event(request, tools, config)                        │
│         │  固定顺序，三次独立请求                                     │
│         ├── analysis  ──┐                                            │
│         ├── planning  ──┼──► 共享 ModelClient（同一个模型接口）        │
│         └── review    ──┘                                            │
└───────────────────────────────┬───────────────────────────────────────┘
                                │ live 模式才发起 HTTPS（仅服务端）
                                ▼
                     唯一模型接口 endpoint
```

- 浏览器与模型接口之间**不存在任何直接通路**；模型地址、模型名、Key 只存在于服务端配置。
- `analysis`、`planning`、`review` 是三个独立角色：各自独立系统提示词、独立请求；三者复用同一个 `ModelClient` 与同一个模型接口。
- 三角色顺序固定，不允许调换或跳过。

---

## 二、模块职责

| 模块/文件 | 职责 | 明确不负责 |
| --- | --- | --- |
| `static/index.html` | 页面结构、固定 DOM id、空状态与结果/任务板容器 | 业务计算、网络请求、模型配置 |
| `static/styles.css` | 全部样式、响应式、系统字体栈 | 引用 CDN/外部图片/在线字体/图标库 |
| `static/app.js` | 表单读取与提示性校验、元→分换算、同源 `fetch`、结果渲染、确认、下载、任务板操作 | 直接请求模型、保存或读取配置、服务端规则判定 |
| `app.py` | `http.server` 路由、静态白名单、JSON 编解码、统一错误映射、配置加载调用、草案暂存表、接口参数传递 | 业务规则计算、模型提示词、直接改写任务数据文件 |
| `tools.py` | Request 校验、场地筛选、推荐场地、物资账单、最低费用、时间片、规则、Checks（金额/时长/人员/约束）、角色输出结构归一化 | 发起模型请求、读写 `data/board.json`、处理 HTTP |
| `agents.py` | `load_config()` 完整配置、`ModelClient`、三份系统提示词装载、mock 三角色、`process_event()` 固定顺序编排、`trace` 组装、错误脱敏 | 业务金额/容量判定、静态文件服务、持久化 |
| `storage.py` | 草案内存生命周期、确认落盘、`data/board.json` 原子读写、任务状态更新 | 模型调用、HTTP 路由、业务规则判定 |
| `check.py` | 离线契约检查（可在 mock 下运行，不发起真实模型请求） | 生产运行逻辑、替代人工验收 |
| `resources.json` | 固定教学资源：场地、物资、五个时间片、规则 | 动态修改、联网获取 |
| `cases.json` | 五个固定案例（`id`、`label`、`request`、`expected`） | 生成白名单、预置结果、绕过真实调用 |
| `prompts/*.md` | `analysis`、`planning`、`review` 三份独立系统提示词 | 存放密钥、虚构真实学校政策 |

依赖方向：`app.py → tools.py / agents.py / storage.py`；`agents.py → tools.py`；`storage.py` 只依赖标准库；前端只依赖同源 `/api`，不依赖任何 Python 模块。

---

## 三、mock 与 live 分开实现

两种模式共用相同的 Request 校验、Tools、Checks、Result 结构与前端流程，但模型调用路径必须分开：

| 维度 | mock | live |
| --- | --- | --- |
| 用途 | 规则演示与离线检查 | 真实模型生成 |
| 模型请求 | 不发起 | 三个角色各发起一次真实请求 |
| 配置要求 | 仅要求 `mode="mock"`；`endpoint`/`model`/`api_key` 可为空 | `endpoint`、`model`、`api_key` 必须实际有效 |
| 输出来源 | `agents.py` 内确定性本地实现，结构满足 C/E/G | 模型响应解析后经 `tools.py` 归一化与校验 |
| 失败行为 | 不涉及网络失败 | 明确返回非 2xx 与不含 Key 的中文错误 |
| 回退规则 | — | **绝不回退成 mock**，不得把 live 请求失败包装成成功 |
| `mode`/`notice` | 回显 `mock` 并提示未调用真实模型 | 只有真实调用成功才回显 `live`；禁止伪造 live 标记 |

`agents.process_event()` 按 `config["mode"]` 显式分支：`mock` 走本地角色函数，`live` 走 `ModelClient`。两条分支不共享“失败后降级”逻辑；`live` 缺少 `endpoint`/`model`/`api_key` 时，错误只列出缺失字段名，不显示字段值。

---

## 四、整数分与程序检查

### 4.1 金额单位

- 前端输入与展示使用「元」；请求与内部计算统一使用整数「分」。
- 换算：`budget_cents = round(yuan * 100)`；展示：`yuan = cents / 100`。
- `resources.json` 中场地费用与物资单价全部为整数分；金额计算只使用整数，避免浮点误差。

### 4.2 由程序计算与检查的项目

| 项目 | 计算/检查位置 | 规则 |
| --- | --- | --- |
| Request 合法性 | `tools.py` | 名称 1~40 字；目标 0~500 字；人数 1~1000；时长 60~240 分钟；预算 0~1000000 分；筹备人员 1~10 位、不重复、每人 1~12 字；布尔值不算整数 |
| 推荐场地 | `tools.py` | 容量足够且费用最低；无满足条件时为 `null` |
| 物资账单 | `tools.py` | 每行 `id/name/unit/unit_price_cents/quantity/subtotal_cents` |
| 最低费用 | `tools.py` | 必需物资小计 + 推荐场地费用；无场地时仅为物资小计 |
| 流程分钟 | `tools.py` | `agenda_minutes = Σ agenda.minutes`，并与 `Tools.time_slots` 对照 |
| 任务数量与标题 | `tools.py` / 归一化 | 固定 4 项：场地确认、物资准备、通知报名、现场执行 |
| 人员分配 | 归一化阶段 | `owner = organizers[i % len(organizers)]`，i 为任务序号 0~3 |
| 金额与剩余预算 | `tools.py` | `total_cost_cents` 重算；`remaining_cents = budget_cents - total_cost_cents`，可为负 |
| 缺失信息 | `tools.py` | 目标为空时 `required_missing_info` 含「请补充活动目标」 |
| 最终结论 | 程序统一推导 | `issues` 非空 → 需修改；否则 `missing_info` 非空 → 需补充；否则采用 `Review.verdict` |

### 4.3 模型与程序的边界

- 模型只负责文案、议程标题、任务说明与审核意见。
- `venue_id` 强制使用 `Tools.recommended_venue_id`；`agenda.minutes` 强制使用 `Tools.time_slots`；`tasks.title` 与 `owner` 由程序按固定顺序与循环规则写入。
- **模型输出不能覆盖程序检查**；`Checks.issues` 与 `missing_info` 的优先级高于 `Review.verdict`。
- 模型输出结构不符合 C/E/G 时明确报错，不猜测补全、不伪造成功。

---

## 五、草案确认与任务落地

```text
POST /api/plan
  └─ 生成 Result（result_id）
       ├─ verdict != 通过 → can_confirm=false → 仅可查看，不可确认
       └─ verdict == 通过 → can_confirm=true
                              │
                              ▼
                  草案仅保存在服务端内存（未确认）
                              │
              POST /api/confirm {"result_id"}
                              │
                 ┌────────────┴────────────┐
                 │ 可确认且未确认            │ 不存在/不可确认/重复确认
                 ▼                         ▼
       写入 data/board.json            非 2xx + 中文错误
       四项任务，状态均为「待开始」       （重复确认必须拒绝）
```

- 只有**审核通过并经用户确认**的草案才落地为任务记录。
- 未确认草案由服务器保留（进程内存），不写入 `data/`；服务重启后草案失效，需重新生成。
- 已确认记录保存到 `data/board.json`，刷新页面或重启服务后保持。
- 任务状态仅允许：`待开始`、`进行中`、`已完成`；`POST /api/task` 只修改已有任务。
- 页面刷新通过 `GET /api/board` 恢复任务板。

---

## 六、监听地址与安全边界

1. **监听地址**：默认只监听 `127.0.0.1:8000`，不绑定 `0.0.0.0` 或公网地址。
2. **静态资源白名单**：
   - `GET /` 只返回 `static/index.html`；
   - `GET /static/styles.css`、`GET /static/app.js` 只返回对应文件；
   - 其他静态路径一律 404，不允许目录遍历。
3. **配置文件隔离**：`config.json` 位于项目根目录，不在 `static/` 白名单内，网页无法访问；前端不包含任何模型地址、模型名或 Key。
4. **错误脱敏**：所有错误统一为「非 2xx + `{"error":"不含密钥的中文提示"}`」；错误信息只说明字段名与规则，不输出 `endpoint`、`api_key`、请求头或配置值。
5. **日志**：不打印完整配置，不打印 Key，不记录模型请求头。
6. **示例与文档**：`config.example.json`、`README.md`、`design.md`、`tasks.md` 中不出现真实 Key。

---

## 七、配置分层：三种结构必须区分

`load_config()` 的内部完整配置、`/api/plan` 的传递参数、`/api/health` 的公开响应是**三个不同结构**，不能混用。

```text
使用者手工填写
      │
      ▼
 config.json（项目根目录，git 忽略）
      │
      ▼
 agents.load_config()  ──►  完整配置 dict（服务端内部）
                             { mode, endpoint, model, api_key,
                               timeout_seconds, max_tokens, temperature }
                                     │
              ┌──────────────────────┴──────────────────────┐
              │                                             │
              ▼                                             ▼
 GET /api/plan                                  GET /api/health
 app.py 将完整配置原样传入                       在响应处单独构造公开对象
 agents.process_event(request, tools, config)   {"mode": config["mode"],
              │                                  "model": config["model"]}
              ▼                                             │
 agents.ModelClient(config)                                  ▼
   从完整配置取 endpoint / api_key / model /          浏览器只看到两个字段
   timeout_seconds / max_tokens / temperature
              │
              ▼（仅 live）
        模型接口
```

关键规则：

- `load_config()` 必须返回完整 7 字段，不得裁剪成只有 `mode`/`model`。
- `/api/plan` 必须把 `load_config()` 的完整配置传给 `agents.process_event`，再由 `ModelClient` 从中取 `endpoint` 与 `api_key`；不得只传浏览器状态摘要，也不得让 `ModelClient` 二次读盘绕过该参数。
- `/api/health` 必须在响应处单独构造 `{"mode": config["mode"], "model": config["model"]}`；不能直接返回完整配置，也不能为了让 health 简单而让 `load_config()` 丢字段。
- 配置 JSON 错误、文件无法读取、`mode` 非法时明确报错，**不静默转 mock**。

---

## 八、HTTP 与数据流摘要

### 8.1 主流程

```text
Request
  → app.py 解析 JSON
  → tools.validate_request
  → tools.build_tools
  → config = agents.load_config()（完整配置）
  → agents.process_event(request, tools, config)
        analysis → planning → review（固定顺序，三次独立请求，共享 ModelClient）
  → tools.build_checks（重算金额、剩余预算、分钟、issues、required_missing_info）
  → 合并 missing_info 并推导最终 verdict
  → app.py 暂存草案
  → Result
```

### 8.2 Result 固定字段

`result_id`、`mode`、`model`、`request`、`analysis`、`plan`、`checks`、`review`、`missing_info`、`verdict`、`can_confirm`、`trace`、`notice`。

`trace` 固定三个元素，顺序为 `analysis`、`planning`、`review`，每个元素只含 `agent`、`elapsed_ms`、`output`（结构化角色结果），不请求或展示模型内部思维过程。

### 8.3 HTTP 接口

| 方法与路径 | 作用 |
| --- | --- |
| `GET /` | 返回 `static/index.html` |
| `GET /static/styles.css`、`GET /static/app.js` | 只返回对应静态文件 |
| `GET /api/health` | 仅返回 `{"mode","model"}` 公开对象 |
| `GET /api/cases` | 返回五个固定案例 |
| `POST /api/plan` | 接收 Request，返回 Result |
| `GET /api/board` | 返回已确认活动记录 |
| `POST /api/confirm` | 确认服务器保留的可确认草案 |
| `POST /api/task` | 修改已有任务状态 |

### 8.4 固定案例的定位

`cases.json` 的五个案例只用于填充表单，与自定义表单共用同一套校验、配置、模型调用与确认流程；案例不是生成权限白名单，不返回预置成功结果。

---

## 九、阶段与非目标

- 执行阶段按 `tasks.md` 的 P1~P6 顺序推进；每轮只执行用户指定的一个阶段。
- 本文件不创建任何应用源码；`app.py`、`tools.py`、`agents.py`、`storage.py`、`resources.json`、`cases.json`、`check.py`、`static/*` 在对应阶段创建。
- 不执行真实模型请求；live 验证由使用者手工完成。
- 不使用外部图片、在线字体、图标库、CDN 或构建工具。
---

## 十、P3 实现函数签名（追加，不改变数据契约）

### tools.py

- `validate_request(data) -> dict`：校验并返回规范化 Request；去除名称与人名前后空格；整数拒绝 `bool`；失败抛出带中文说明的 `ValueError`。
- `resource_tool(request) -> dict`：读取同目录 `resources.json`，返回契约 D 的 Tools。
- `evaluate_plan(request, plan, tools) -> dict`：返回契约 F 的 Checks；金额只按真实场地与工具物资计算。

### app.py

- `load_config() -> dict`：读取完整服务端配置；仅 `config.json` 不存在时回退 `config.example.json`；保留 `endpoint`、`model`、`api_key`、`timeout_seconds`、`max_tokens`、`temperature`。
- `health_payload() -> dict`：调用 `load_config()` 后单独构造 `{"mode", "model"}` 公开对象。
- `Handler`：静态白名单、`GET /api/health`、`GET /api/cases`、`GET /api/board`；`POST /api/plan`、`/api/confirm`、`/api/task` 当前返回 501。
- `main() -> None`：`ThreadingHTTPServer` 监听 `127.0.0.1:8000` 并打印访问地址。

### 后续阶段签名（仅约定，不实现）

- `agents.process_event(request, full_config) -> dict`：接收完整配置，返回契约 H 的 Result。
- `storage.confirm_result(result_id) -> dict`、`storage.list_board() -> list`、`storage.update_task(task_id, status) -> dict`。