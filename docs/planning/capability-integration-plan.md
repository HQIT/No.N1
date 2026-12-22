# 工作空间、知识与授权接入

[#28 兼容性评估](../design/access-service-compatibility-28.md) 已形成结论及隔离样例。原安排为 [#28](https://github.com/HQIT/No.N1/issues/28) 授权复用评估 → [#26](https://github.com/HQIT/No.N1/issues/26) 工作空间 → [#27](https://github.com/HQIT/No.N1/issues/27) 知识接入。每项交付、依赖、验收在 GitHub Issues 维护。

## 菜单与功能

| 入口 | 安排 |
| --- | --- |
| 审批与复核 | 撤下占位菜单，旧 /approvals 及演示片段跳转 /work；人工介入状态与历史留在工作详情，业务入口由客户应用提供 |
| 工作空间 | #26：资料来源/版本、访问范围、员工工作与成果关联 |
| 知识库 | #27：受控知识来源和成果引用；长期记忆产品功能待明确需求 |
| Studio | 暂保留未开放占位；No.N+1 岗位模板和员工配置已提供现有配置入口，独立用途尚未确认 |
| 运行与治理 | #16 保持 P3；首个增量为只读[工作运营视图 API](../design/work-operations-16.md)，菜单暂不开放 |

## 现有服务与职责

| 服务 | 已有实现依据 | No.N+1 的接入方式 |
| --- | --- | --- |
| 统一 hqit-IdP-OIDC | Panelion 独立模块；#8 已接入登录与续期 | 继续 OIDC 身份与会话契约 |
| di-user-manager/access-service | `services/access-service/src/di_access/interfaces/http.py` 与 `authorization/policy.py`，角色、用户/群组授权、type/id 范围、权限判定和撤销 | #28 先核对 #10 部门/兼任与服务语义，选定唯一授权来源；尚未接入该服务 |
| Panelion App 授权 | App 级权限、Page 归属和撤权检查，参照 Panelion #4/#12/#13 | 复用资源归属与逐请求检查的实践，保留 No.N+1 业务定义 |
| DiOS 对象与 Knowledge Provider | [DiOS #38](https://github.com/HQIT/DiOS/issues/38)、[#39](https://github.com/HQIT/DiOS/issues/39) 已记录能力工程证据 | 核实发布接口后通过公开 API/SDK 接入；空间、资料分类与客户业务不进入内核 |
| hqit-license-issuer | 既有签发工具支持产品、有效期、stations、features 和签名 | 属于产品许可候选；未确定商业策略前不新增强制许可检查 |

access-service 当前使用 PostgreSQL，群组解析依赖可选 SCIM 目录，其通配范围、全主体撤销和服务客户端审计需要与 No.N+1 的部门任职和逐项变更契约比较。它是现有实现候选，已有 No.N+1 隔离契约比较证据，尚无部署联验证据。No.N+1 继续拥有业务对象归属并执行资源检查；DiOS/E2AG 对实际执行独立授权。

身份协议依据 [OIDC Core](https://openid.net/specs/openid-connect-core-1_0.html)；访问控制沿 [OWASP Authorization](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html) 的默认拒绝和逐请求服务端检查。工作空间数据结构、角色与部门规则属于产品契约。

## 需求与方案依据

- [Codex：MAPS 开源启动与主产品开发](codex://threads/01a230a9-18ad-7320-94bd-ffc26adb29f2)：统一身份、应用授权及工厂范围边界。
- [Codex：柔性看板开源版开发与 BHSS 交付](codex://threads/01a21aed-600f-78d0-8234-d6e9c6bcd004)：App 级授权、页面归属及执行结果访问。
- Cursor/Grok Build 历史对话 `Explore MAPS login/IdP`（b8137999-2283-4c8d-9ac3-146feb63c8c6）：本地/外部身份与应用权限源分离。历史报告指向 maps-user-manager；当前归属以 [di-user-manager](https://github.com/SUGE2016/di-user-manager) 的 README 与身份可替换文档为准。

首批统一围绕资料登记、访问控制、工作关联和来源可追溯成果。客户业务流程、行业字段、RAG/图谱/存储引擎的实现由既有外部服务或客户应用承担。

工作空间首批复用 #10 当前权限，external 服务不会成为默认安装依赖；外部适配完成组来源、精确更新与审计缺口后再显式切换，见 #26 的接入步骤。

## 空间与知识边界

#26 组织空间内资料引用、员工、工作和成果，#27 接入可复用知识来源与受控检索；两者共享来源标识和版本，空间抽屉保持操作连续。记忆的提取、共享、遗忘及引擎暂不纳入。权限同时检查应用范围与来源服务。详见 [工作空间契约](../design/workspaces-26.md)。
