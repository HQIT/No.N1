# 工作运营视图（#16）

`GET /api/v1/work-operations` 为主管提供只读工作运营汇总。数据来自 No.N+1 已保存的工作、轮次、事件和接管记录，请求不访问 DiOS，不改变数据库结构。

权限与 `GET /work-items` 相同：沿用 `admin/reader` 角色及部门读取范围，汇总和明细只包含调用者可见的工作。筛选参数同为 `q/status/employee/department_id`，`offset/limit` 仅作用于明细，汇总覆盖全部筛选结果。按 `status` 筛选会同时改变各比率的分母。

主管勾选“需关注”（`attention=true`）后，可定位执行失败、接管待确认、等待人工处理、派发待对账、状态未知、逾期未完成，以及汇总待复核或需返工的工作。筛选先于汇总、分页和导出，仅包含已有 Run 的记录。

多岗位汇总单本身不承担执行，不计入有或无 Run 的工作数。`q` 同时匹配子项和可见汇总单的标题或编号。状态、岗位、部门和员工均按子项筛选。点击汇总标题可查看各岗位的回答和出处。人工决定由客户应用提交。

查询与 CSV 导出支持可选参数 `job_id`，筛选有该岗位参与执行的工作。岗位取自每轮 Run 绑定的员工配置版本，换岗、停用或新建草稿不改变历史归属。任一轮匹配即可，汇总中每项工作只计一次，明细保留所有轮次。不同岗位的结果可能重叠。无 Run 或所有轮次岗位未知的工作不匹配具体岗位。

## 运营页面

`/governance` 展示汇总指标与分页明细，支持按标题或编号、状态、员工、参与岗位、部门筛选。明细列出各轮岗位、员工配置版本与 `run_id`，并可打开对应的工作详情。费用列按轮次区分供应商账单、人工对账、待对账、会话自报和未知。汇总卡展示有结算记录的轮次。

“导出 CSV”以当前筛选请求 `GET /api/v1/work-operations/export`，沿用页面登录凭据，不带分页参数。响应类型须为 `text/csv`。

## 指标口径

统计对象是任一轮次留有 `run_id` 的工作（`traced_work`），每项工作计一次；没有 Run 记录的可见工作计入 `untraced_work`，不参与比率。

| 字段 | 口径 |
| --- | --- |
| `pending_groups` | 命中子项对应的可见待复核汇总单数，按汇总单去重 |
| `overdue` | 已超过业务截止时间且仍未完成的执行项数 |
| `items[].group` | 可见汇总单的编号、标题与状态，无关联或无权读取时为 `null` |
| `items[].due_at/deadline_status` | 按带时区的截止时间与查询时间或完成事件对比，区分未到期、逾期、按期完成、逾期完成和未知（`pending/overdue/on_time/late/unknown`）。业务逾期不直接归因于外部服务 |
| `cost_coverage.reported/runs` | 有会话金额报告的轮次数与全部执行轮次数。缺少金额的轮次不计入分子，金额为零的有效报告计入 |
| `completion.rate` | 当前状态为 `completed` 的工作数 / `traced_work` |
| `elapsed.average_seconds` | 已完成工作从首次派发回执到业务完成的平均秒数，包含返工、等待和人工处理时间 |
| `elapsed.measured/unknown` | 已完成工作中，起止事件齐全 / 缺失或时间倒置的数量 |
| `takeover.rate` | 在有 Run 的轮次中确认过人工接管的工作数 / `traced_work`；交回员工后仍计入 |
| `takeover.pending` | 接管待确认的工作数，不计入接管率 |
| `items[].revision_requests` | 该工作各轮已记录的人工退回次数，即 `human_decision` 事件中 `decision=reject` 的数量；自动完成和失败重试不计入 |
| `rework.works` | `revision_requests` 大于 0 的 `traced_work` 数量 |
| `items[].runs[].employee_revision`、`items[].runs[].job_id` | 派发时绑定的员工配置版本及其中的岗位 ID，缺失时为 `null`。页面按 ID 显示岗位目录当前名称 |
| `items[].runs[].reported_cost` | 该 Run 最近一次观测中最新的会话累计费用快照，由 Agent 报告、尚未对账；含 `amount/unit/attempt_id/sequence/recorded_at`，缺失或格式无效时为 `null` |
| `items[].runs[].settlements` | 可选金额记录，按执行尝试保留 `attempt_id`、币种 `unit`、十进制字符串 `amount` 和来源 `basis`。待对账时金额和来源为空 |
| `reconciled_runs` | 至少有一笔已结算金额的执行轮次，包含明确结算的零金额。同轮命中多个账户只计一轮 |
| `cost` | 固定为 `status=unknown, value=null`；会话快照不跨 Run 相加 |

### 结算与会话自报

取自 DiOS 公开 Run 详情的 `consumption_budget.items`。金额单位 `micro:XXX` 按百万分之一换算。管理员依据供应商账单登记为 `provider_statement`，人工对账为 `operator_reconciliation`。旧接口缺少 `settlement_basis` 时保留已结算金额，来源显示未知。应用不保留账户名称、结算凭证引用或摘要。多账户可能重复覆盖同一次执行，不汇总金额。预算预留、Token 和会话自报均不计入已结算金额。截断或格式无效的账本不计入结算覆盖。

已完成的单项工作可用“更新费用记录”调用原 `POST /work-items/{id}/refresh`，沿用管理权限、部门范围、员工身份和版本检查。仅更新当前轮的计量快照，保留既有成果和复核决定。历史轮次沿用各自最后一次观测。

费用快照在刷新工作状态时取自同一次 Run 响应的 `model_usage`，随 `observed` 事件保存，与成果证据分开。仅费用变化时追加事件，工作版本不变。最新快照按 `recorded_at`、`sequence` 确定；最新会话报告标记为无效或缺少有效金额时，该轮费用为未知，不沿用前一次尝试的金额，也不计入有费用报告的轮次。

比率取值 0 至 1，分母为零时返回 `null`。完成时间取 No.N+1 记录完成的时刻；执行状态由显式刷新更新，刷新延迟会计入用时。

`items` 逐项返回工作标识、状态、员工、部门、各轮 `run_id`、用时、接管标记、费用和人工退回次数，可据此复核汇总。

## CSV 导出

`GET /api/v1/work-operations/export` 使用相同的认证、部门范围和 `q/status/employee/department_id/job_id/attention` 筛选，一次返回全部匹配明细，不分页。每行对应 `items` 中的一项工作，口径与汇总一致。没有 Run 记录的工作不导出。

- 文件为带 BOM 的 UTF-8 CSV，列名与 `items` 字段相同，响应为 `Cache-Control: no-store`。
- 空值写为 `unknown`，包括未完成工作的用时和未汇总的总费用；布尔值写为 `true/false`。
- `runs` 列为 JSON 数组，保留各轮 `round_number`、`run_id`、`employee_revision`、`job_id`、`reported_cost` 与可选的 `settlements`。
- 文本以 `=`、`+`、`-`、`@`（含全角形式及前置空白）或制表符、换行符开头时，前面加单引号，防止电子表格执行公式。

## 每轮耗时

刷新工作时复用公开 Run 详情的时间戳，查询和 CSV 的 `runs[].timing` 使用同一份观测。平台排队为 Run 创建至首次领取的秒数（`queue_seconds`）。模型等待为本轮各次尝试已闭合的 `waiting_model` 区间之和（`model_wait_seconds`）。两项使用控制面接收时间，数据缺失、阶段未结束或时钟异常时对应项未知。尝试列表截断、时间依据不符或旧记录未采集时省略 `timing`。

模型等待可含传输、工具与审批等待。业务总用时还包含人工处理和返工，不能用差额推算平台处理时间。供应商 SLA 和费用核销需独立的服务记录与账单。

## 后续工作

- 取得可去重的实际计费记录及计价依据后，再区分实测与估算。
- 时间范围筛选与趋势；数据量增大后评估索引和聚合查询。
