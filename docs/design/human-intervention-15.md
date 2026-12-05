# 人工介入接口与执行衔接

客户应用承载业务 HIL 表单、上下文与人工处理入口。No.N+1 持久保存工作和人工介入关联，DiOS/E2AG 决定受控动作能否执行。

## 分层

| 层级 | 职责 |
|---|---|
| 客户应用 | 业务确认、补充资料、接收人或队列、通知、超时和转交规则 |
| No.N+1 | 请求、等待、回复、接管、归还、应用访问范围及工作/轮次/成果关联 |
| DiOS/E2AG | 运行取消、终态确认、下一轮准入、独立工具审批与执行点权限校验 |

员工无必填真人负责人。业务成果确认沿工作完成条件 `/confirm`；工具审批沿 DiOS `/approval`。前者不会授予工具执行权限。No.N+1 只提供通用等待状态，客户应用负责业务待办与表单。原工作详情中的业务确认与返工表单收束为状态提示，相关 API 保留。

## 接管与回复

API 前缀为 `/api/v1`。沿用当前认证方式：OIDC 会话（同时满足来源和 CSRF 检查）或受限操作员 Bearer 凭据。写入沿现有 admin/部门授权；专用业务角色的映射归 #10。调用者身份来自认证，不接受正文指定操作者。

| 接口 | 输入与结果 |
|---|---|
| `GET /work-items/{id}/interventions` | 本地工作、轮次、事件、接管与审批观测，不触发执行 |
| `POST /work-items/{id}/takeover` | `expected_version,key,reason`；持久请求并取消旧 Run，返回 `takeover_pending` 或 `human_owned` |
| `POST /work-items/{id}/takeover/reconcile` | `expected_version`；核实旧 Run 是否终止，查询超时保留等待状态 |
| `POST /work-items/{id}/handback` | `expected_version,key,goal,note`；记录人工回复，保留旧轮次并准备下一轮 `bound` |
| `POST /work-items/{id}/dispatch` | 沿用 #14，显式派发准备好的下一轮 |

接管语义是终止旧执行并接续新的轮次；任意 Harness 的会话内断点恢复取决于其能力，不在此接口承诺。取消请求被接收不等于进程退出，只有 DiOS 确认终态才能归还。回复不自动派发，不把人工处理标为工作完成。

稳定请求 key 和原 expected_version 组成重试输入；修改回复须使用新请求。接管回执丢失后可重放原请求或对账。归还重放返回持久回执及当前工作，避免重复轮次。下一轮仍检查员工启用状态、身份、配置及 DiOS 准入。客户应用负责保留原请求，遇到不确定响应先查询，不能重新创建工作。

## 工具审批

`POST /work-items/{id}/approvals/refresh` 接收 `expected_version`，可附 `round_number,invocation_id`；读取公开 SDK，保留动作 tool_id、参数摘要 arguments_digest、attempt/session、有效期和审批结果。No.N+1 历史只存参数摘要，不存原始参数或凭据；DiOS 公开详情提供获授权的参数与权限信息，客户应用结合自己的业务上下文展示。`partial=true` 表示单条或有界观测，不能当作全部待办。

`POST /work-items/{id}/approvals/{invocation_id}/decision` 接收工作版本、`round_number,invocation_version,attempt_id,session_id,arguments_digest,decision,reason`。decision 为 `approved` 或 `denied`。只允许当前运行轮次；先比较完整关联，再转交 DiOS 公开接口。过期、撤权、自审批和会话/参数变化由执行点拒绝。

每个获准操作员独立配置：

```json
{
  "id": "customer-reviewer",
  "role": "admin",
  "department_ids": ["department-id"],
  "account_ids": ["human-reviewer"],
  "runtime_approval": {
    "account": "human-reviewer",
    "token_file": "/srv/non1/secrets/reviewer-approval.token"
  }
}
```

将该片段合并到已有、已认证的 operator 配置；`accounts.human-reviewer` 引用 DiOS 的独立人工主体及其 Bearer 凭据，拥有目标 Run 的读取和 `tool.approve` 权限；`runtime_approval.token_file` 引用与其 subject 一致的独立审批凭据。两者由 DiOS 配置和校验，不使用员工身份代批，不回退到全局管理员凭据。文件权限 `0600`。缺少映射时返回 `RUNTIME_APPROVER_NOT_CONFIGURED`，不自动开通权限。

写入使用已存在的公开 HTTP API，查询沿公开 SDK，未导入 DiOS 内部实现。审批回执丢失时，同一请求先查询实际审批主体、决定、理由和版本，匹配才视作重放成功。批准被执行消耗后，`consumed` 仍可确认同一批准请求，返回当前状态，不重新批准或派发。已批准表示曾收到决定，执行时仍由 E2AG 重查撤权、期限和绑定；No.N+1 不调用工具 dispatch 绕过 Worker 通道。

## 客户接入样例

[customer_round_trip.py](../../examples/hil/customer_round_trip.py) 展示接管→等待终止→提交回复→归还，`--dispatch` 显式请求执行下一轮。使用独立验证组织，凭据从本地文件读取。样例适用于一次交互演示；生产客户应用应持久保存请求/回复 key 和原版本，通过接口处理重试与业务路由。

```sh
python examples/hil/customer_round_trip.py --url http://localhost:13593 \
  --token-file /srv/non1/secrets/customer.token --work-id WORK_ID \
  --key customer-case-001 --reason '需补充条件' --note '客户已回复' \
  --goal '按补充条件继续' --dispatch
```

## 设计依据与验证

[LangGraph interrupt](https://reference.langchain.com/python/langgraph/types/interrupt) 将人工输入作为持久中断后的恢复值；[Temporal Approval](https://github.com/temporalio/documentation/blob/main/docs/guides/reliable-document-approvals.mdx) 将外部人工决策与持久等待连接。本接口沿用“关联请求、持久等待、显式回复”的成熟交互方式，执行接续复用现有 DiOS 契约，不引入这些工作流引擎。

变更点测试覆盖部门越权/只读、取消回执丢失与重启、旧执行未终止禁止归还、回复幂等、独立审批身份、会话/参数绑定、审批响应丢失、执行点拒绝和过期观测。真实运行证据与应用契约测试分别记录。


## 工程联验

[真实接口联验](../evidence/human-approval-api-20261205.json) 使用独立人工验证主体，通过客户 HTTP → No.N+1 → DiOS 公共 API → Worker Unix 工具通道 → MCP HTTP，验证批准后仅执行一次、重复回复、拒绝不执行、撤权在执行点拒绝及参数/会话绑定。真实凭据由现有 FilePrincipals/FileApprovers 机制校验，审批回复由测试程序发出；不涉及客户业务人员的人工验收。

[联验脚本](https://github.com/HQIT/DiOS/blob/faf0c7f/integrations/non1/qualify_human_approval.py) 归 DiOS，No.N+1 测试继续只依赖公开 API/SDK。部署时按上文登记实际审批人的独立主体和权限，验证账号不写入客户配置。8 项受影响接口测试通过，接管/归还与前端证据沿用未变化部分。
