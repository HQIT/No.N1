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

优先复用企业现有 IdP 的 OIDC 与标准 SCIM 目录。完整组织层次通过显式部门映射表达；需要供应商组织接口时再按其官方契约增加适配器。飞书 Contact v3 可作为厂商适配参考，本次 #9 只交付标准 SCIM 客户端。

## 数据治理与界面

每条外部记录保存来源系统和 externalId；本地稳定 ID 独立于名称。源系统维护字段只读，本地扩展字段单独保存。导入先显示新增、移动、停用与冲突，再由授权管理员确认；失败或不完整分页不能解释成全量删除。

变更按检查点增量处理，定期完整对账；版本冲突、重复事件和断点恢复有持久记录。离职、移组与停用同步到治理接口并验证后续受控动作被拒绝。组织树是浏览和管理上下文，权限继续由服务端校验。

界面采用部门导航与人员列表：按部门浏览、包含下级、姓名与状态筛选；在当前部门创建子部门或人员；移动部门禁止选择自身和后代。部门直属人数与包含下级的筛选口径分别表达。

## 当前能力与开放项

现有 directory-bridge 已支持已知 SCIM 资源同步、条件读取、持久重试和 DiOS 授权映射，42 项验证通过。No.N1 已支持本地组织与人员管理，以及显式部门范围的管理员/只读权限矩阵；接口和工作统计采用同一范围。本次 #9 已补齐标准 SCIM 目录读取、部门映射、成员导入、预览确认、来源字段锁定与冲突处理。真实企业目录/SSO 联验保留在 #11。

## 依据

- [RFC 7643 SCIM Schema](https://www.rfc-editor.org/rfc/rfc7643.html)：User、Group 与 Enterprise User 扩展。
- [RFC 7644 SCIM Protocol](https://www.rfc-editor.org/rfc/rfc7644.html)：HTTP、查询、PATCH 与版本处理。
- [OpenID Connect Core](https://openid.net/specs/openid-connect-core-1_0.html)：认证与身份声明。
- [RFC 4511 LDAP](https://www.rfc-editor.org/rfc/rfc4511.html)：目录访问协议。
- [Microsoft Entra SCIM 支持](https://learn.microsoft.com/en-us/entra/identity/app-provisioning/scim-support-in-entra-id)：企业身份供应的实现参考。
- [飞书部门 API](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/contact-v3/department)：厂商部门资源。

## SCIM 目录预览与确认同步（#9）

组织管理员在“组织与成员 → 目录互联”选择已配置来源，生成预览，核对来源变化、部门与任职结果及冲突，然后确认应用。同步历史可重新打开；相同计划再次确认返回已有结果。部门管理员和只读账号无目录管理权限。

```mermaid
flowchart LR
 S[企业标准 SCIM 目录] --> B[directory-bridge\n只读分页与完整性检查]
 B --> P[No.N+1 同步预览\n来源变化 · 组织结果 · 冲突]
 P -->|管理员确认 · 再校验| O[单企业部门与成员\n来源标识 · 任职 · 状态]
 I[统一 IdP] -->|OIDC| L[No.N+1 登录与应用权限]
 O -->|显式绑定的成员状态| L
 B -.既有受管主体授权映射.-> D[DiOS API / E2AG\n执行授权与撤权]
```

### 协议与字段契约

本切片作为 SCIM 2.0 **只读客户端**，使用 RFC 7643 / RFC 7644 的 `/ServiceProviderConfig`、`/Users`、`/Groups`，以 `application/scim+json` 读取。配置端点使用 HTTPS；HTTP 仅允许本机回环测试。默认 Bearer 凭据（配置 `basic_username` 时为 HTTP Basic 密码）由部署管理员以私有文件提供，文件属主必须为运行用户、权限 0600，连接不跟随重定向。无需 PATCH、Bulk、过滤、排序和 ETag 支持；探测结果随预览返回。这些可选能力不参与本次同步正确性判断。

| 标准字段 | No.N+1 映射 |
|---|---|
| 来源配置 ID + SCIM `id` | 稳定本地 ID；名称变化不创建新人。支持沿用桥接包的长度受限标识字符集 |
| `externalId` | 保存来源关联标识；不以其替代服务端 `id`，不按姓名或邮箱自动合并 |
| User `displayName` / `userName` | 优先显示名，无显示名时使用用户名；最长 120 字符 |
| User `active` | 本切片必需为布尔值，应用后同步成员启停状态 |
| Group `displayName`、`members[].value` | 保存组及完整人员成员关系；用户引用必须可解析 |
| 配置 `department_groups` | 明确哪些组代表部门及其父级；未映射组只保留来源资料，不推断业务角色 |
| 多个部门组成员关系 | 一个真人成员的多部门任职；保留仍适用的主部门，否则按配置顺序选择首个部门 |
| `meta.version` / `meta.lastModified` | 可选来源版本证据；版本字符串按不透明值保存，早于已应用时间的更新拒绝 |

SCIM Group 不代表通用部门模型。父子关系由本地部署映射明确给出，禁止循环引用。本次不展开嵌套组；遇到嵌套组、未知成员、重复 ID、重复组成员或必要字段缺失即报错。读取凭据必须能完整读取受管范围与组成员，源端需提供稳定、完整的 Users/Groups 视图。组省略可选 `members` 时按空组处理，遵循标准空属性语义。

源维护姓名、部门层级、成员归属及启停状态；对应记录禁止本地编辑、删除和恢复，页面注明来源。未受管的本地记录可继续维护。现有本地同级同名部门会形成冲突，部署管理员需调整映射或先处理本地部门；系统不自动吞并已有记录。

### 配置

安装使用仓库根目录的 `pip install -r requirements.txt`，同时安装 `dios-directory-bridge>=0.3,<0.4` 和管理包。向管理服务配置加入以下可选项；所有来源仍属于本安装的同一家企业。

```json
{
  "directory_sources": {
    "company-directory": {
      "name": "企业人员目录",
      "base_url": "https://directory.example.com/scim/v2",
      "token_file": "/etc/non1/secrets/scim-read.token",
      "timeout_seconds": 5,
      "department_groups": [
        {"group_id": "sales"},
        {"group_id": "field-sales", "parent_group_id": "sales"}
      ]
    }
  }
}
```

`default_department_id` 可指定现有启用部门，为未加入映射组的人员提供显式归属；没有归属的人员会形成冲突。来源配置 ID 使用稳定名称；已应用来源更换端点会被拒绝，需先安排来源交接。同一企业内来源标识不表示租户。

可给已配置的 No.N+1 operator 增加 `"directory_binding": {"source": "company-directory", "resource_id": "source-user-id"}`。OIDC 仍按 issuer + subject 识别账号；SCIM ID 与 OIDC subject 的对应关系由管理员明确绑定，不能假设二者相同。绑定人员缺失、停用或已删除时，No.N+1 每次业务 API 请求都拒绝访问。恢复不会扩大该 operator 原有权限。未绑定的本地安装管理员仍可处理同步异常。

统一 IdP 继续负责密码、登录、令牌和会话撤销；本应用的成员停用不写回 IdP，也不意味着远程 IdP 令牌已撤销。数字员工的执行身份与人员目录分开；已有 directory-bridge 的受管 DiOS 主体映射继续通过公开管理接口发布、由 E2AG 拦截。这里不从组名自动生成执行权限，不修改 DiOS。真实目录、OIDC 账号、DiOS 主体的一致性联合验收仍归 #11。

### API、确认与恢复

| 接口 | 行为 |
|---|---|
| `GET /api/v1/directory/sources` | 来源名称及最近 20 条预览/应用记录，不返回端点凭据 |
| `POST /api/v1/directory/{source}/preview`，请求 `{}` | 完整读取、校验和持久化预览；组织资料不变 |
| `GET /api/v1/directory/plans/{id}` | 查看来源变化、组织前后值、冲突与状态 |
| `POST /api/v1/directory/plans/{id}/apply`，请求 `{}` | 重新读取来源，校验配置、本地版本及计划有效期后原子应用 |

预览有效期 300 秒，来源或本地改变、配置改变、已有更新预览或过期均要求重新预览。同步计划、来源记录、本地成员变更和审计使用应用私有 SQLite；全部应用成功后才更新已同步记录。写入失败回滚整批，原计划可重试；请求回执丢失或服务重启后，以计划 ID 查询并重试，已应用计划不重复写入。每条变更保留来源、稳定 ID、来源版本和审计关联。

分页从 `startIndex=1` 开始，逐页检查总量、位置、数量与重复项。每类最多 4096 条、16 MiB，每次响应最多 2 MiB，整次读取最多 60 秒。读取两遍并比较内容以检测变动；SCIM 分页本身不提供事务快照，两遍一致也不承诺源端线性一致性。因此已同步记录从列表消失会作为冲突处理，**不按缺失推断删除或停用**；人员停用使用明确的 `active:false`。源端查不全、权限缩减或空结果不会删除已有资料。

SCIM 429 返回 503、`SCIM_RATE_LIMITED` 和 `Retry-After`，网络故障返回 503 `SCIM_UNAVAILABLE`；拒绝认证、分页异常和版本冲突返回 409 及具体错误码。故障时保留已应用资料，管理员可重试。预览内的领域冲突阻止整批应用，负责人或遗留执行绑定仍遵循既有组织约束。首次交付为人工确认同步，不安装后台定时器。

## 目录与单点登录联合验收

基础同步用例见 [#9 变更点证据](../qualification/scim-directory-9.md)。[#11](https://github.com/HQIT/No.N1/issues/11) 可用 [RFC 7643 §8](https://www.rfc-editor.org/rfc/rfc7643.html#section-8) 的人员与群组示例，在隔离的统一 IdP 和空组织中复验。服务生成资源 ID 和临时凭据。目录读取端仅授予只读权限，写入端与 OIDC 客户端独立。

1. 将 Tour Guides 和 Employees 显式映射到两个部门。将两个 OIDC 操作者按签发者和主体绑定到同步成员，授予 Tour Guides 本部门管理权、Employees 本部门只读权。
2. 由有权操作者发起数字员工试运行。按操作者审计、员工、Run 与 E2AG 执行主体追溯，记录成果摘要。
3. 移出管理组，在预览和应用之间中断目录服务。确认组织未变，恢复后重放同一计划，验证原会话失去原部门的调度和读取权限。
4. 分别验证撤销组授权、停用 IdP 账号。拒绝后不新增执行记录，另一名有权操作者仍能读取相同成果。检查日志和审计中是否包含测试凭据。

此场景验证应用授权与执行主体的关联。已有 Run 的中止、跨主体委派和客户特定目录兼容性分别按对应契约验收。
