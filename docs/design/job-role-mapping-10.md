# 岗位、成员与权限映射

## 模型与职责

| 对象 | 定义 | 所属系统 |
|---|---|---|
| 岗位 Job | 共同职责与任职要求，使用稳定岗位 ID | No.N+1 |
| 岗位模板 | 创建数字员工的默认配置与版本 | No.N+1 |
| 成员 / 数字员工 | 独立身份及其档案；一个岗位可对应多名员工 | No.N+1 |
| 任职关系 | 成员在部门的主职、兼任及可选 job_id | No.N+1 |
| 用户组 | 本地维护或来自标准 SCIM 的成员集合 | No.N+1 / 企业目录 |
| 权限角色 | 可执行的应用操作及显式部门范围 | No.N+1 |
| 登录身份 | 账号认证、凭据、会话与稳定 subject | 统一 IdP |
| 执行主体 | 工具、工作准入、执行和产物授权 | DiOS，内部复用 E2AG |

岗位名称、任职说明和模板不会自动授予权限。业务 HIL 流程继续由客户应用定义。No.N+1 通过公开 API/SDK 使用 DiOS 的执行能力。

## 应用授权

“组织管理 → 用户组与权限”提供用户组、登录身份和变更记录。配置统一使用右侧抽屉。

固定三类角色：组织管理员管理整个组织；部门管理员管理显式部门范围；只读成员查看显式部门范围。每条授权保存角色与范围的组合。例如同一成员在销售为管理员、在研发为只读成员，研发不会因销售的管理角色获得写权限。上下级部门不自动继承授权。

部门授权以成员仍有该部门有效任职为条件，移除任职后相应权限在下一次请求重新计算。组织管理员角色使用组织范围。组停用、移出组、成员停用或删除、撤销角色都会影响后续请求；已经提交给 DiOS 的 Run 按既有执行授权和取消契约处理。

角色映射只由组织管理员维护。已登记登录身份显式关联成员，OIDC 使用现有 issuer/subject 配置；不按姓名或邮箱猜测匹配，不创建 IdP 账号。首次关联后进入成员授权模式，无有效组授权即无应用访问权。取消关联继续保持无权，不恢复此前部署角色。未采用成员映射的预置管理员沿用明确的部署配置，用于安装初始化和恢复。当前操作者不能修改自己的身份关联，需另一位组织管理员处理。

本地组维护成员、启停及权限；SCIM 组复用 #9 已确认同步的数据，来源名称和成员只读，应用角色配置独立维护。来源缺失及删除遵循目录同步契约；来源明确移出成员后收回该组权限。

每个 API 请求重新计算应用权限。列表、员工操作、工作只读状态与成员编辑采用一致范围。全局成员修改检查所有任职和负责人引用，调动同时检查源和目标部门。执行身份池仍由部署显式配置，组授权不生成 DiOS 执行权限或 E2AG 策略。

## 接口

所有路径前缀 `/api/v1`，兼容入口沿用既有约定。

| 方法与路径 | 内容 |
|---|---|
| GET /authorization | 固定角色、用户组、已登记身份的有效权限与最近 50 条变更 |
| POST /authorization/groups | 创建本地组，expected_version=0 |
| PUT /authorization/groups/{id} | 修改本地组名称、成员和启停状态 |
| PUT /authorization/groups/{id}/grants | 替换该组的角色与范围列表，空列表撤销全部 |
| PUT /authorization/operators/{id}/member | 关联或解除现有登录身份与成员 |
| PUT /members/{id}/jobs | 更新指定部门任职的岗位 ID，未提交的任职保持原值 |

写入使用 expected_version，冲突返回 409；越权返回 403。所有配置变更保留操作者、资源和详细内容。成员岗位配置以成员版本为并发控制，不修改 SCIM 来源字段；移除任职时删除对应岗位关联，保留审计记录。

`GET /state` 增加 `access.write_department_ids`、权限来源、部门与员工的 `can_manage`、成员的 `can_assign_jobs`。任职投影增加可空的 `job_id`。已有 ID、登录会话、员工工作历史保持兼容。数据库增量增加岗位关联及授权配置表。

[请求 Schema](../../contracts/non1/v1/authorization-api.schema.json) · [变更点验证](../qualification/job-role-mapping-10.md)

## 标准依据

[NIST RBAC](https://csrc.nist.gov/projects/role-based-access-control) 提供用户、角色与权限关系；[SCIM RFC 7643](https://www.rfc-editor.org/rfc/rfc7643.html) 定义稳定 Users/Groups 资源。部门范围和有效任职条件是 No.N+1 的应用规则，SCIM 组本身不代表执行授权。逐请求校验和默认拒绝遵循 [OWASP Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)。
