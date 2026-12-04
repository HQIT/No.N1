# 管理交互与记录生命周期

部门创建/编辑、成员添加/编辑/调动及数字员工创建共用右侧抽屉。抽屉宽度不超过 520px，窄屏全宽；正文独立滚动，标题和操作区固定。原列表与筛选保持原位。

原生 HTML dialog 提供模态背景与焦点约束；关闭按钮、Escape、取消均经过未保存变更确认，提交中禁止重复提交与关闭，关闭后焦点返回入口。接口错误在当前抽屉中显示。详情查询与任务执行保持各自原有入口。

## 删除与恢复

部门、成员的删除为可恢复删除，与停用分别记录。删除写入 deleted_at、设为停用、增加版本并审计；普通列表与可选项排除已删除记录，管理员在获准范围内查看回收站。当前不自动清空，也不提供永久删除。

| 对象 | 删除前置条件 | 恢复结果 |
| --- | --- | --- |
| 部门 | 没有未删除的下级部门或成员；没有数字员工关联 | 原 ID 保持，处于停用状态，负责人需重新指定；上级须启用 |
| 成员 | 没有未删除部门的负责人引用；没有数字员工负责人关联 | 原 ID 与所属部门保持，处于停用状态；所属部门须启用 |

数字员工的历史归属继续保留，即使员工已停用也会阻止删除被引用的负责人或部门。现有数字员工停用沿 SDK/E2AG 撤权；目录删除不会静默删除执行身份、历史工作或产物。恢复不自动授予执行能力。

## API

- DELETE /api/v1/departments/{id}、DELETE /api/v1/members/{id}：JSON 请求体包含 expected_version。
- POST /api/v1/departments/{id}/restore、POST /api/v1/members/{id}/restore：JSON 请求体包含 expected_version。
- GET /api/v1/state：普通 departments/members 排除已删除项；新增 deleted_departments/deleted_members 提供回收站。

部门操作需要组织管理员；成员操作验证原部门与所有负责人引用范围。只读账号禁止变更且不返回回收站；外部门 ID 与未知成员 ID 对受限账号一致拒绝。旧版本返回冲突，不覆盖新状态。

存储迁移只为现有两张表增加可空 deleted_at 字段，原 ID、审计、员工关联和工作记录保持。两个 API 前缀沿用既有兼容性。DiOS API/SDK 契约不变。

## 依据

- [WAI-ARIA 模态对话框模式](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/)：焦点约束、键盘退出及焦点返回。
- [Microsoft Entra 删除与恢复](https://learn.microsoft.com/en-us/entra/fundamentals/users-restore)：可恢复删除的行业实现参考。No.N1 当前不照搬其自动清理周期。

任务与验收条件在 [#7](https://github.com/HQIT/No.N1/issues/7) 管理。
