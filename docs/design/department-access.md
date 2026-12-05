# 部门管理权限

No.N1 按操作者角色和显式部门范围管理组织、成员、数字员工与工作记录。DiOS 继续校验数字员工独立身份、E2AG 工作授权、实际执行和成果访问。

## 权限矩阵

| 操作者 | 组织层级 | 真人成员 | 数字员工与工作 | 执行身份分配 |
|---|---|---|---|---|
| 组织管理员 | 新增、调整、停用部门 | 整个组织 | 整个组织 | 可配置身份池，仍须独占分配 |
| 部门管理员 | 查看获准部门 | 获准范围内新增、修改、调动、停用 | 获准范围内建档、试运行、启用、提交、停用与查询 | 仅使用管理员明确分配的身份池 |
| 只读成员 | 查看获准部门 | 查看获准成员 | 查看获准员工、历史与成果 | 无分配权限 |

角色决定操作，部门范围决定资源。部门上下级关系不自动授予权限；新增子部门需要管理员明确纳入范围。部门管理员的角色仍为 `admin`，通过 `department_ids` 限定资源；整个组织的层级调整由未限定部门范围的管理员负责。

成员调动要求原部门和目标部门均在授权范围内。若成员同时负责范围外的部门或数字员工，部门管理员不能修改该成员，交由组织管理员处理。

## 配置

可通过 [用户组与权限](job-role-mapping-10.md) 配置角色与部门范围，下面的部署配置继续用于预置身份。

在现有服务配置的 `operators` 中使用稳定部门 ID：

```json
{
  "id": "sales-manager",
  "role": "admin",
  "token_file": "/private/non1/sales-manager.token",
  "department_ids": ["dept-sales"],
  "account_ids": ["sales-assistant-account"]
}
```

`reader` 使用相同的 `department_ids`，只能读取。空列表表示没有部门权限；缺少 `department_ids` 保留现有整个组织的受信任角色语义。`null`、字符串、重复项和非字符串 ID 均拒绝启动。部门管理员未配置 `account_ids` 时没有可分配执行身份；空列表同样不分配。只读账号不返回可用执行身份。

配置文件由平台管理员维护，使用现有私有凭据文件约束；部署加载配置后生效。组织与人员档案不自动成为登录账号。账号登录复用统一 IdP；企业目录按 [标准目录互联](enterprise-directory-integration.md) 同步。

## API 与界面

`GET /api/v1/state` 返回 `access.department_ids`、`access.write_department_ids` 与 `access.manage_hierarchy`。列表、总览、近期工作与总数采用同一部门范围。工作记录先按可见员工过滤，再取最近 100 条；范围外的大量记录不会挤掉当前范围的记录。不可见的父部门和部门负责人引用在投影中隐藏。

每个员工接口在读取历史、调用 SDK 或修改状态之前检查归属。新增员工同时检查目标部门、负责人和分配身份。越权返回 HTTP 403；兼容 `/api/non1` 路由执行相同检查。浏览器只显示已授权数据和对应操作，明确标注组织管理员、部门管理员或只读成员。

No.N1 中的操作许可不产生 DiOS 执行授权。试运行、发布和正式工作仍经 SDK 检查契约、固定配置和 E2AG；停用沿原治理接口撤销员工身份，保留历史记录。

## 标准依据

- [NIST RBAC](https://csrc.nist.gov/projects/role-based-access-control)：角色关联操作权限，用户通过角色获得操作能力。
- [OWASP Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)：最小权限、逐请求授权、对象级访问检查及权限测试。
- [SCIM RFC 7643](https://www.rfc-editor.org/rfc/rfc7643.html)：稳定资源 ID；目录成员关系作为映射输入，执行权限由显式治理策略落实。

## 验证

`test_department_access.DepartmentAccessTests` 覆盖双部门列表与总数隔离、全部员工 API 越权拒绝、范围内完整生命周期及 E2AG 撤权、成员源/目标范围、跨范围负责人保护、身份池限制、空范围、只读与两套路由一致性、配置拒绝。

浏览器覆盖部门管理员新增/停用成员、员工创建范围与身份缺失提示、只读员工历史、工作列表、总览与组织导航。企业 SSO、客户目录和实际业务数据联验仍在 #2/#3 跟踪。
