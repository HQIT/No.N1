# 工作运营视图（#16 首个增量）

`GET /api/v1/work-operations` 为主管提供只读工作运营汇总。数据来自 No.N+1 已保存的工作、轮次、事件和接管记录，请求不访问 DiOS，不改变数据库结构。

权限与 `GET /work-items` 相同：沿用 `admin/reader` 角色及部门读取范围，汇总和明细只包含调用者可见的工作。筛选参数同为 `q/status/employee/department_id`，`offset/limit` 仅作用于明细，汇总覆盖全部筛选结果。按 `status` 筛选会同时改变各比率的分母。

## 运营页面

`/governance` 展示汇总指标与分页明细，支持按标题或编号、状态、员工、部门筛选。明细列出各轮 `run_id`，并可打开对应的工作详情。费用显示为未知。

“导出 CSV”以当前筛选请求 `GET /api/v1/work-operations/export`，沿用页面登录凭据，不带分页参数。响应类型须为 `text/csv`。

## 指标口径

统计对象是任一轮次留有 `run_id` 的工作（`traced_work`），每项工作计一次；没有 Run 记录的可见工作计入 `untraced_work`，不参与比率。

| 字段 | 口径 |
| --- | --- |
| `completion.rate` | 当前状态为 `completed` 的工作数 / `traced_work` |
| `elapsed.average_seconds` | 已完成工作从首次派发回执到业务完成的平均秒数，包含返工、等待和人工处理时间 |
| `elapsed.measured/unknown` | 已完成工作中，起止事件齐全 / 缺失或时间倒置的数量 |
| `takeover.rate` | 在有 Run 的轮次中确认过人工接管的工作数 / `traced_work`；交回员工后仍计入 |
| `takeover.pending` | 接管待确认的工作数，不计入接管率 |
| `cost` | 固定为 `status=unknown, value=null`；现有工作记录没有费用事实 |

比率取值 0 至 1，分母为零时返回 `null`。完成时间取 No.N+1 记录完成的时刻；执行状态由显式刷新更新，刷新延迟会计入用时。

`items` 逐项返回工作标识、状态、员工、部门、各轮 `run_id`、用时、接管标记和费用，可据此复核汇总。

## 后续工作

- DiOS 公开 SDK 提供费用事实后接入费用指标。
- 时间范围筛选与趋势；数据量增大后评估索引和聚合查询。
