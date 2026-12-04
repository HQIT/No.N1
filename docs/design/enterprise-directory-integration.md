# 标准互联与企业目录集成

No.N1 以公开标准、协议和规范实现互联与集成；OA/HR 是可接入系统的示例。认证与会话由 [#8](https://github.com/HQIT/No.N1/issues/8) 管理，目录同步切片由 [#9](https://github.com/HQIT/No.N1/issues/9) 管理。业务服务沿既有版本化 API/SDK 和事件契约连接；供应商差异由可替换适配器隔离。

No.N1 使用企业现有组织与身份来源，保存稳定标识、部门关系、负责人及员工状态。HR 负责任职事实，身份提供方负责认证与账号生命周期；No.N1 管理数字员工、工作委派和业务复核，DiOS 实施执行权限。

## 标准选择

| 接口 | 适用范围 | 接入要求 |
|---|---|---|
| SCIM 2.0 | User / Group 生命周期、查询、PATCH、版本控制 | 先检测 ServiceProviderConfig；按服务端支持实现过滤、分页、ETag |
| OpenID Connect | 登录、身份声明和会话 | 使用成熟身份网关；稳定 issuer + subject 关联本地身份 |
| LDAP v3 | 已有 AD / OpenLDAP 目录查询 | 只读账号、TLS；OU 与业务部门的映射需显式约定 |
| 厂商组织 API | 完整部门树、负责人、任职和事件 | 使用官方稳定 ID、分页、配额和事件去重规则 |

SCIM Enterprise User 扩展提供 organization、division、department、manager 等字段，但没有通用的完整部门树资源。企业部门和任职应通过明确扩展或厂商 API 映射。OIDC 登录不承担人员离职同步。

优先复用企业现有 IdP 的 OIDC + SCIM；完整组织层次采用 OA/HR 官方组织接口。飞书 Contact v3 提供部门与人员资源，可作为厂商适配参考。目标产品与版本确定后再选首个适配器。

## 数据治理与界面

每条外部记录保存来源系统和 externalId；本地稳定 ID 独立于名称。源系统维护字段只读，本地扩展字段单独保存。导入先显示新增、移动、停用与冲突，再由授权管理员确认；失败或不完整分页不能解释成全量删除。

变更按检查点增量处理，定期完整对账；版本冲突、重复事件和断点恢复有持久记录。离职、移组与停用同步到治理接口并验证后续受控动作被拒绝。组织树是浏览和管理上下文，权限继续由服务端校验。

界面采用部门导航与人员列表：按部门浏览、包含下级、姓名与状态筛选；在当前部门创建子部门或人员；移动部门禁止选择自身和后代。部门直属人数与包含下级的筛选口径分别表达。

## 当前能力与开放项

现有 directory-bridge 已支持已知 SCIM 资源同步、条件读取、持久重试和 DiOS 授权映射，42 项验证通过。No.N1 已支持本地组织与人员管理，以及显式部门范围的管理员/只读权限矩阵；接口和工作统计采用同一范围。完整 OA/HR 部门及成员导入、外部字段锁定、企业 SSO 联验仍需目标产品与授权测试环境，留在 No.N1 #2，未宣称已完成互联。

## 依据

- [RFC 7643 SCIM Schema](https://www.rfc-editor.org/rfc/rfc7643.html)：User、Group 与 Enterprise User 扩展。
- [RFC 7644 SCIM Protocol](https://www.rfc-editor.org/rfc/rfc7644.html)：HTTP、查询、PATCH 与版本处理。
- [OpenID Connect Core](https://openid.net/specs/openid-connect-core-1_0.html)：认证与身份声明。
- [RFC 4511 LDAP](https://www.rfc-editor.org/rfc/rfc4511.html)：目录访问协议。
- [Microsoft Entra SCIM 支持](https://learn.microsoft.com/en-us/entra/identity/app-provisioning/scim-support-in-entra-id)：企业身份供应的实现参考。
- [飞书部门 API](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/contact-v3/department)：厂商部门资源。
