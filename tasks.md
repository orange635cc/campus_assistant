# 校园活动筹划助手 · 编码任务规划（tasks.md）

- 依据：`spec.md`（业务需求与 A~K 字段契约不变）与 `design.md`
- 本文件只规划以下六个阶段，**顺序不可变**：P1 → P2 → P3 → P4 → P5 → P6
- 执行规则：
  1. 每轮开始先读 `spec.md` 与 `design.md`。
  2. 每轮**只执行用户指定的一个阶段**，不提前实现后续阶段。
  3. 阶段完成后必须按“完成条件”验收；**只有验收通过才允许仅勾选该阶段**。
  4. **“生成了文件”不等于“已经验收”**；未通过验收的阶段保持未勾选。
  5. 不得删除测试、放宽业务规则、伪造 live 标记或用预设结果替代真实模型调用。
- 命令约束：运行与检查必须显式使用项目虚拟环境解释器。
  - Windows PowerShell：`.\.venv\Scripts\python.exe`
  - macOS：`./.venv/bin/python`
  - 不使用裸 `python` / `python3` / 系统 `pip`；不遍历或修改 `.venv`。

> 说明：`spec.md` 第五节记录的是需求基线的阶段边界；本文件按用户本轮指定的 P1~P6 执行口径编排，**不修改 `spec.md` 的业务需求、字段与接口**。

---

## 阶段状态

- [x] P1 固定教学资源与五例数据
- [x] P2 页面、CSS 和前端交互（从空状态开始）
- [x] P3 HTTP 后端、程序工具和离线检查
- [x] P4 三个角色提示词、模型适配和流程（先 mock 后 live）
- [x] P5 前后端联调、人工确认、任务持久化
- [ ] P6 固定案例验收、局部修复、提交说明

---

## P1 固定教学资源与五例数据

### 目标

建立固定教学数据与五个内置案例，为后续工具、前端和验收提供唯一数据来源。

### 允许修改的文件

- `resources.json`（新建）
- `cases.json`（新建）

### 完成条件

1. `resources.json` 包含：
   - 场地数组：每项含 `id`、`name`、`capacity`、`fee_cents`（整数分）；
   - 必需物资数组：每项含 `id`、`name`、`unit`、`unit_price_cents`、`quantity`；
   - 固定五个时间片（分钟数）；
   - 固定规则字符串数组。
2. `cases.json` 恰好包含 **5 个**案例，每项含 `id`、`label`、`request`、`expected`；`request` 字段完全符合 `spec.md` 契约 B，且所有字段存在。
3. 所有金额为整数分，不使用浮点；场地与物资 ID 唯一。
4. 五个案例仅用于表单填充，不包含“预置生成结果”或权限白名单含义。
5. 使用虚拟环境解释器读取两个 JSON 可成功解析（仅检查 JSON 合法性，不执行业务代码）。

### 阶段禁令

- 不创建 `tools.py`、`check.py`、`app.py`、`agents.py`、`storage.py`、`static/*`。
- 不发起模型请求，不实现 HTTP 服务。
- 不虚构真实学校政策，不联网获取资源。

---

## P2 页面、CSS 和前端交互（从空状态开始）

### 目标

从空状态搭建原生页面、样式与前端交互骨架；此时不依赖后端也能看到完整空状态表单。

### 允许修改的文件

- `static/index.html`（新建）
- `static/styles.css`（新建）
- `static/app.js`（新建）

### 完成条件

1. 页面包含固定 DOM id：`sample`、`name`、`purpose`、`participants`、`duration`、`budget`、`organizers`、`generate`、`confirm`、`download`、`status`、`mode`、`result`、`verdict`、`board`。
2. 初始状态为空：无预填方案、无假任务、无预置成功结果；`result`、`verdict`、`board` 显示明确空状态。
3. 预算输入与展示使用“元”，提交前换算为整数“分”；换算逻辑可被人工检查。
4. 表单具备前端提示性校验（长度、范围、人数、人员去重提示），但最终以服务端为准。
5. 页面无 CDN、外部图片、在线字体、图标库、框架或构建工具；样式全部来自 `styles.css`。
6. `confirm` 在未生成或不可确认时不可用；`download` 在未生成时不可用。
7. 静态检查确认三个文件存在且只引用本地资源。

### 阶段禁令

- 不创建 `app.py`、`tools.py`、`agents.py`、`storage.py`、`check.py`。
- 不实现 `/api` 调用逻辑以外的后端；不伪造接口成功结果。
- 不修改 `spec.md` 的 DOM id 与字段契约。

---

## P3 HTTP 后端、程序工具和离线检查

### 目标

实现本机 HTTP 服务骨架、确定性工具层与离线检查，使校验、资源筛选、预算和约束检查可完全离线验证。

### 允许修改的文件

- `app.py`（新建）
- `tools.py`（新建）
- `check.py`（新建）
- `static/app.js`（仅接入同源 `/api` 的调用，不新增页面功能）

### 完成条件

1. `app.py` 使用 `http.server` 仅监听 `127.0.0.1:8000`；静态白名单只允许 `/`、`/static/styles.css`、`/static/app.js`，其他路径 404。
2. `GET /api/health` 在响应处单独构造 `{"mode": ..., "model": ...}`，绝不含 `api_key`/`endpoint`。
3. `GET /api/cases` 返回 `cases.json` 的五个案例。
4. `tools.py` 完成契约 B 校验（含布尔值不算整数）与契约 D（全场地、推荐场地、物资账单、最低费用、五个时间片、规则）。
5. `tools.py` 完成契约 F（金额重算、剩余预算可为负、流程分钟、`issues`、`required_missing_info`）。
6. `POST /api/plan` 的请求校验与工具/检查链路可离线验证；三角色编排属于 P4，P3 不得伪造模型成功结果。
7. `check.py` 在 mock 离线条件下覆盖 B/D/F 与 HTTP 静态白名单、health 两字段，退出码为 0。
8. 错误统一为非 2xx + `{"error":"不含密钥的中文提示"}`。

### 阶段禁令

- 不创建 `agents.py`、`storage.py`、`prompts/*`。
- 不发起真实模型请求，不伪造 live 标记，不实现确认与任务板。
- 不放宽任何校验规则。

---

## P4 三个角色提示词、模型适配和流程（先 mock 后 live）

### 目标

实现 `analysis → planning → review` 三角色、完整配置加载、统一模型客户端与固定顺序编排；先完成 mock，再接入 live。

### 允许修改的文件

- `prompts/analysis.md`（新建）
- `prompts/planning.md`（新建）
- `prompts/review.md`（新建）
- `agents.py`（新建）
- `app.py`（仅接入 `process_event` 与完整配置传递）
- `tools.py`（仅新增/完善角色输出结构归一化）
- `check.py`（新增配置分层、三角色与 trace 检查组）

### 完成条件

1. 三份提示词独立存在，分别对应 `analysis`、`planning`、`review`，输出契约符合 C/E/G，且不含任何密钥或真实学校政策。
2. `load_config()` 返回完整配置，至少含 `mode`、`endpoint`、`model`、`api_key`、`timeout_seconds`、`max_tokens`、`temperature`，不裁剪。
3. `/api/plan` 将 `load_config()` 的完整配置传给 `process_event`，`ModelClient` 从中取得 `endpoint` 与 `api_key`；不得只传 `mode`/`model`。
4. mock 分支先通过：`process_event` 返回契约 H 全部字段，`trace` 恰为 3 项且顺序为 `analysis → planning → review`。
5. live 分支必须发起真实模型请求；缺少 `endpoint`/`model`/`api_key` 时错误只指出缺失字段名；调用失败返回非 2xx，**绝不回退成 mock**。
6. 模型关键字段被程序覆盖：`venue_id` 来自 `Tools.recommended_venue_id`，`agenda.minutes` 来自 `Tools.time_slots`，`tasks` 为 4 项且标题固定，`owner` 按 `organizers` 循环分配。
7. 最终 verdict 按优先级推导：`Checks.issues` 非空→需修改；否则 `missing_info` 非空→需补充；否则采用 `Review.verdict`；仅通过时 `can_confirm=true`。
8. `check.py` 增加配置分层与 trace 检查并在 mock 下通过。

### 阶段禁令

- 不实现 `/api/confirm`、`/api/board`、`/api/task` 与 `storage.py`。
- 不伪造 live 标记，不用预设结果替代真实模型调用。
- 不在前端、日志、错误、提示词中写入 Key。

---

## P5 前后端联调、人工确认、任务持久化

### 目标

打通生成、确认、任务板全链路；实现草案确认与 `data/board.json` 持久化。

### 允许修改的文件

- `storage.py`（新建）
- `app.py`（新增 `/api/confirm`、`/api/board`、`/api/task`）
- `static/index.html`（仅任务板与确认相关结构）
- `static/styles.css`（仅对应样式）
- `static/app.js`（确认、任务板、刷新恢复、重复确认提示）
- `check.py`（新增任务板与持久化检查组）

### 完成条件

1. `POST /api/plan` 在 mock 下端到端可用；前端能渲染方案、`verdict`、`can_confirm`。
2. 只有 `can_confirm=true` 的草案可被确认；未确认草案仅保留在服务端内存。
3. 确认成功后写入 `data/board.json`，记录含 `id`、`result_id`、`name`、`mode`、`tasks`；`tasks` 必须为确认草案的四项任务，初始状态均为「待开始」。
4. 重复确认同一 `result_id` 返回非 2xx；不存在或不可确认的草案返回非 2xx。
5. `POST /api/task` 只接受 `待开始`、`进行中`、`已完成`，其他值返回非 2xx；更新后立即落盘。
6. 刷新页面或重启服务后，`GET /api/board` 数据保持。
7. `data/` 由运行时创建，不预写假任务；`.gitignore` 已排除。
8. `check.py` 覆盖确认、重复确认、四项任务、状态枚举与重启保持。

### 阶段禁令

- 不修改 `spec.md` 的 A~K 契约、字段名或接口路径。
- 不用预置结果替代真实确认流程；不伪造 live。
- 不把 `config.json` 或 Key 暴露给网页。

---

## P6 固定案例验收、局部修复、提交说明

### 目标

用五个固定案例完成验收，修复局部问题，形成可追溯的验收与提交说明。

### 允许修改的文件

- `check.py`（补全 A~K 全量检查）
- `evidence/`（新增验收证据与人工检查记录）
- `README.md`（补充验收结果与提交说明）
- 已存在源码文件仅允许**局部修复**：`app.py`、`tools.py`、`agents.py`、`storage.py`、`static/index.html`、`static/styles.css`、`static/app.js`、`prompts/*.md`、`resources.json`、`cases.json`

### 完成条件

1. 五个固定案例逐一执行同一请求与配置流程，结果可复现；案例不得绕过真实调用或返回预置成功结果。
2. `check.py` 覆盖 A~K 全量检查，mock 离线运行全部通过，退出码为 0。
3. 安全自查通过：前端响应、错误信息、日志、README、示例、证据中均无 `api_key`；`/api/health` 仅两字段。
4. 人工检查覆盖：空状态、生成、结论优先级、确认、重复确认、任务状态更新、刷新与重启保持。
5. `evidence/` 保存可追溯的验收记录；不伪造证据。
6. `README.md` 写明分阶段状态、启动命令、验收结论与提交说明；不声称未验证的功能已完成。
7. 仅做局部修复，不新增未在 `spec.md` 约定的接口、字段或功能。

### 阶段禁令

- 不删除测试、不放宽业务规则、不伪造 live 标记、不用预设结果替代真实模型调用。
- 不修改 `spec.md` 业务需求与字段。
- 不执行真实模型请求（live 验证由使用者手工完成）。

---

## 阶段推进规则

| 阶段 | 前置 | 进入下一阶段的必要条件 |
| --- | --- | --- |
| P1 | 无 | P1 全部完成条件通过 |
| P2 | P1 验收通过 | P2 全部完成条件通过 |
| P3 | P2 验收通过 | P3 全部完成条件通过 |
| P4 | P3 验收通过 | mock 全通过，live 真实调用路径可验证 |
| P5 | P4 验收通过 | 生成、确认、任务板端到端通过 |
| P6 | P5 验收通过 | 五案例验收与全量检查通过 |

- 后续每轮只执行用户指定的**一个**阶段。
- 该阶段验收通过后，才允许把对应的 `- [ ]` 改为 `- [x]`，且只改该阶段。
- 未通过验收的阶段保持未勾选，并在回复中说明未通过项。

## 通用检查命令

```text
Windows PowerShell:
  .\.venv\Scripts\python.exe check.py

macOS:
  ./.venv/bin/python check.py
```

> 不执行真实模型请求；live 模式仅由使用者手工验证。