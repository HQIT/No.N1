# 工作与成果 API

No.N+1 提供工作记录、员工分派、完成条件和历史查询。迪特西等上层应用保存客户字段、业务表单及流程，通过本 API 创建和查询工作。DiOS 通过已固定版本的公开 SDK 接收执行请求，并负责 Worker、尝试、会话、成果和 E2AG 授权。

## 一项工作

工作保存标题、目标、所属部门、工作类型、登记输入引用、可选期限及完成条件。期限是业务记录，不触发自动终止。完成条件有两种：`result` 在执行成功且 result 产物及全部产物长度/指纹校验通过后完成；`manual` 在上述校验后等待获准管理员确认。员工不需要固定真人负责人，人工路由由企业应用负责。

工作 ID 在各轮执行间保持不变；每轮保存员工配置版本、目标、Run、产物及确认结果。查询历史不调用模型，也不重新派发。上层应用保存返回的工作 ID 即可关联自身业务对象。

```mermaid
sequenceDiagram
 participant A as 客户应用 / 工作页面
 participant N as No.N+1
 participant D as DiOS SDK/API
 A->>N: 创建工作与完成条件
 A->>N: 分派已启用员工
 A->>N: 开始执行（版本前置条件）
 N->>D: 按工作 ID + 轮次幂等提交
 D-->>N: Run ID
 A->>N: 更新执行状态
 N->>D: 查询 Run 与校验产物
 N-->>A: 已完成 / 待人工确认 / 执行失败
 A->>N: 退回后创建新轮次
 Note over N: 保留旧轮次与成果
```

## HTTP 接口

统一前缀 `/api/v1`，沿用现有 OIDC 会话/CSRF 或部署管理凭据。读取允许获准只读成员；写入要求获准管理员。工作所属部门与员工所在部门分别检查，不授予额外 DiOS 权限。

| 方法与路径 | 含义 |
| --- | --- |
| `POST /work-items` | 按调用者与 `key` 幂等创建；相同 key、不同内容拒绝 |
| `GET /work-items` | 按 `q/status/employee/department_id` 筛选；`offset/limit` 分页，limit 最大 100；total 与列表采用相同条件和权限 |
| `GET /work-items/{id}` | 工作、历轮快照、事件及可见父子/补偿关联 |
| `POST /work-items/{id}/assign` | `employee` 与 `expected_version`；派发前可重新分派 |
| `POST /work-items/{id}/dispatch` | `expected_version`；丢失回执后按原工作和轮次恢复提交 |
| `POST /work-items/{id}/refresh` | `expected_version`；显式获取执行状态及成果；不派发 |
| `POST /work-items/{id}/confirm` | `expected_version/decision/note`；decision 为 accept 或 reject，仅 manual 完成条件 |
| `POST /work-items/{id}/rework` | `expected_version/key/goal`；退回后生成下一轮，等待显式派发 |
| `POST /work-items/{id}/retry` | 同上；重新确认原 Run 已失败/取消才生成下一轮，保留失败快照 |
| `GET /work-items/{id}/rounds/{number}/answer` | 按轮次检查员工访问权，从对应 Run 的唯一 result 读取并校验大小及摘要，仅返回 `summary` 正文。无可展示正文时返回 null，保留原文件下载 |
| `GET /work-items/{id}/rounds/{number}/artifacts/{artifact_id}` | 根据该轮已校验的引用，经员工 SDK 权限重新读取并校验后下载 |

创建请求示例：

```json
{
  "key": "client-request-001",
  "title": "资料分析",
  "goal": "核对来源并给出结论",
  "department_id": "department-id",
  "work_type": "review",
  "sample": "registered-input-id",
  "completion": "manual",
  "due_at": "2026-12-06T17:00:00+08:00"
}
```

请求结构见 [`work-api.schema.json`](../../contracts/non1/v1/work-api.schema.json)。`sample` 是执行服务已登记的输入编号；当前不包含任意文件上传。工作创建后单独分派、执行，客户应用可按自身流程安排这些步骤。

详情返回 `work_item/rounds/events/relations`。工作包含原 `state`、`raw_state`、映射后的 `status`、`version`、`specification`、`employee`、`employee_revision`、`run_id`、`round_number`、`round_goal`、`evidence`、`decision` 和 `metadata`。metadata 提供所属部门、创建者、完成条件、期限、创建时间、最近成功观测时间、最近尝试时间及错误码。时间戳为 Unix 秒，期限为带时区 ISO 8601。

## 状态和历史

| 存储原值 | 页面/API status |
| --- | --- |
| created | draft：待分派 |
| bound | assigned：已分派 |
| dispatching | dispatching：提交待对账 |
| running | in_progress：执行中 |
| awaiting_confirmation | awaiting_review：待确认 |
| needs_revision | changes_requested：需返工 |
| confirmed | completed：已完成 |
| execution_failed | execution_failed：执行失败 |
| 未识别状态 | unknown，同时保留原值 |

观测超时、权限拒绝或产物校验失败保留最近工作状态及版本，不形成成功结论。metadata.observation_error 表达观测异常，observed_at 表达最近成功观测。取消 Run 只代表执行终止，不自动推断工作被业务关闭。

原 CLI 工作保留 ID、固定复核身份、原状态与历史，在页面只读；仍可使用原 CLI。新 API 工作采用应用层权限与完成条件，原 CLI 不能绕过该策略直接确认。直接执行和试运行记录在“工作与成果 → 执行记录”（`/executions`）保留独立口径，不与工作数量相加。父子和补偿关系只展示调用者可见的工作；创建这些关联以及审批/接管交互沿既定任务推进。

## 页面操作

进入“工作与成果 → 工作列表”（`/work`），新建工作并分派已启用员工，点击“开始执行”。“更新执行状态”查询并校验成果；手动完成条件在客户应用提供接受或退回入口，通过 API 提交业务确认和下一轮目标。失败执行可经终态核实后创建重试轮次。右侧抽屉的“工作与成果”页签逐轮呈现目标、Run、结论和下载入口，“事件记录”页签呈现历史事件，列表按标题、状态、员工及部门查询。

工作列表及详情从 No.N+1 本地历史读取。执行状态目前通过显式操作更新；后台订阅和自动轮询不在本项范围。客户工作流引擎与审批路由保持外部部署。

人工介入沿[接口与执行衔接](human-intervention-15.md)：`takeover_pending` 显示接管待确认，`human_owned` 显示等待人工处理。工具审批与业务成果确认分别使用对应契约。
