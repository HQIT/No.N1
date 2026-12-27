# 统一身份登录

No.N+1 使用 OIDC Authorization Code + PKCE S256，通过 Authlib 接入企业身份服务。独立安装的账号由统一的 hqit-IdP-OIDC 提供；企业已有身份服务时，配置兼容的 OIDC 提供方。No.N+1 保存应用会话、角色和部门范围，账号、密码、登录界面归身份服务。

```mermaid
sequenceDiagram
    actor U as 用户
    participant B as 浏览器
    participant N as No.N+1 BFF
    participant I as 统一 IdP
    participant D as DiOS / E2AG
    U->>B: 账号登录
    B->>N: 发起登录
    N->>I: 授权码流程 + S256
    I->>U: 本地账号登录或企业 SSO
    I->>N: 授权码回调
    N->>I: 服务端换取并校验令牌
    N->>N: issuer + sub 映射应用权限
    N->>B: HttpOnly 应用会话 Cookie
    B->>N: 已授权的管理请求 + CSRF
    N->>I: UserInfo 校验当前身份
    N->>D: 原有 API / SDK 执行请求
    D->>D: E2AG 授权与执行治理
```

## 协议契约

身份提供方需要 Discovery、Authorization Code、S256、`client_secret_basic`、RS256/JWKS 和 UserInfo。回调地址按完整 URI 注册；请求与响应校验固定 issuer、client audience、state、nonce、签名及有效期。登录使用 `openid profile`，应用权限由 No.N+1 配置决定。

No.N+1 使用 Authlib 的 OIDC 客户端，不实现账号认证或令牌签发。服务端私有 SQLite 保存短期登录事务、上游访问/刷新令牌和应用会话；浏览器只持有随机会话标识，CSRF 值保留在页面内存。Cookie 为 HttpOnly、SameSite=Lax，HTTPS 下启用 Secure。登录事务在 5 分钟内一次性消费，并绑定发起登录的浏览器。

应用会话独立配置空闲与绝对期限；访问令牌通过统一 IdP 自动续期。

退出结束当前 No.N+1 会话，即使身份服务不可用也可完成；其他应用及 IdP 的 SSO 会话保持各自状态。再次登录可能复用 IdP 的现有会话。全局退出不属于本期范围。

## 自动续期与会话期限

默认空闲 30 分钟退出，单次登录最长 8 小时；`idle_seconds` 与 `session_seconds` 可分别配置，统一 IdP 的账号、授权和 SSO 期限同时生效。ID Token 在登录回调时验证，过期时间不直接决定应用会话期限。未签发刷新令牌的提供方保持短期会话。

访问令牌剩余不超过 30 秒时，No.N+1 通过 Authlib `AsyncOAuth2Client.refresh_token` 调用标准 Token Endpoint。刷新令牌只保存在 0700 目录内的 0600 服务端文件中，浏览器只保存 HttpOnly 会话 Cookie。Cookie 最长有效期固定；刷新不会延长绝对期限。

同一会话的刷新和退出使用本地 OS 文件锁串行化，其他请求读取已更新的令牌；锁文件数量固定，覆盖同机进程，跨主机共享会话不在此存储契约内。提供方返回轮换令牌时先持久化，再查询 UserInfo；未返回新刷新令牌时遵循 Authlib 行为保留原值。刷新返回的可选 ID Token 和 UserInfo 都须保持原主体绑定。

前端每 30 秒观察会话，轮询不更新空闲期限。可见页面的真实点击或键盘操作调用受 CSRF 保护的 activity 接口，每分钟最多一次；其他标签页共享同一服务端期限。会话是否有效由服务端决定，浏览器旧计时器不会自行覆盖另一标签页的新期限。

`invalid_grant`、主体不一致、账号停用或本地会话到期会清除登录状态。暂时断网和上游服务错误返回可重试的 503，保留会话，恢复后继续刷新；失效令牌不能用于继续访问。权限仍按当前 operator 映射检查。

退出先销毁本地会话，再调用 discovery 中的 `revocation_endpoint`；并发刷新不能恢复已退出会话。提供方不可达时本地退出仍完成，远端撤销无法保证即时完成，刷新令牌继续受统一 IdP 的原期限约束。No.N+1 退出不结束其他应用的 SSO 会话。

## 部署配置

在统一 IdP 注册机密客户端 `non1`。HTTPS 部署回调示例：`https://non1.example.com/api/v1/auth/callback`。开发环境可显式启用回环 HTTP；WSL 内网地址还须逐项登记 `development_http_origins`，精确匹配协议、IP 和端口，仅接受 RFC 1918 / IPv6 ULA 内网 IP。其他 HTTP Origin 均拒绝。`public_url` 是固定的应用 Origin，不从请求的 Host 或转发头推导。

在管理服务配置中增加：

```json
{
  "oidc": {
    "issuer": "https://identity.example.com",
    "public_url": "https://non1.example.com",
    "client_id": "non1",
    "client_secret_file": "/srv/non1/secrets/oidc-client.secret",
    "session_seconds": 28800,
    "idle_seconds": 1800
  },
  "operators": [
    {"id": "organization-admin", "role": "admin", "oidc_subject": "SUBJECT_FROM_IDP"},
    {"id": "department-reader", "role": "reader", "oidc_subject": "ANOTHER_SUBJECT", "department_ids": ["DEPARTMENT_ID"]}
  ]
}
```

该片段合并到原配置，保留原来的 `state_dir`、`accounts`、`admin` 和模板设置。凭据及配置文件使用服务用户所有、0600 权限；状态目录使用 0700。安装 Web 依赖：`pip install './applications/workforce-registry[web]'`。同源反向代理转发 `/api/v1/auth/*` 和现有 `/api/v1/*` 至 No.N+1 API，不记录回调 query 或认证头。

本地联调的 public_url 为 `http://localhost:13592`，回调固定为 `http://localhost:13592/api/v1/auth/callback`，另设 `allow_loopback_http: true`。现有 WSL IdP 使用 `http://172.26.169.42:18286`，仅在本地部署配置中将此完整 Origin 加入 `development_http_origins`。该地址依赖本机 WSL 网络，正式交付使用稳定 HTTPS 地址。生产配置移除两项开发 HTTP 设置。

`oidc_subject` 必须来自当前 issuer 的稳定主体标识。未知主体没有权限，不按用户名或邮箱自动合并。更换 issuer 时显式核对主体映射。`id` 继续作为业务审计身份，原有部门、员工和工作历史保持关联。设置 operator 的 `enabled: false` 后，加载新配置即可拒绝该主体；会话不会覆盖最新角色或部门范围。

配置 OIDC 后，页面显示“账号登录”。未配置时保留原开发凭据入口。既有 `token_file` 可继续用于明确配置的开发/API 集成；OIDC operator 可以不提供 token_file。携带无效 Bearer 的请求不会回退使用浏览器 Cookie。

## API 与运维

| 接口 | 作用 |
|---|---|
| `GET /api/v1/auth/session` | 登录模式、认证状态、会话有效期和 CSRF 值；不返回身份令牌 |
| `GET /api/v1/auth/login?next=/organization` | 发起标准登录；返回地址限本站相对路径；可加 `prompt=login` 要求重新认证 |
| `GET /api/v1/auth/callback` | 单次处理授权码回调，成功返回原页面 |
| `POST /api/v1/auth/activity` | 实际用户交互续接空闲期限；JSON 请求，校验 Origin 和 X-CSRF-Token |
| `POST /api/v1/auth/logout` | 结束应用会话并请求 RFC 7009 刷新令牌撤销；JSON 请求，校验 Origin 和 X-CSRF-Token |

每次登录按 `state` 隔离，回调只消费本次浏览器记录。Authlib 的 PKCE 和 nonce 有效期为 5 分钟。工作台另存一次性返回信息，最长保留 `session_seconds`，Cookie 仅发送到 `/api/v1/auth`。该信息不能用于兑换令牌。

收到 `login_required` 或授权码返回时原请求已过期，工作台校验浏览器绑定、state 和返回的 issuer 后，向原 IdP 重新发起一次授权，生成新的 state、nonce 和 PKCE，沿用本站目标和原重新认证要求。原凭据不会重发。连续失败停止自动跳转。返回信息已过期的 `login_required` 回到工作台首页。退出清除浏览器内各标签页待处理的登录请求。各标签页仍共享本站登录会话。

服务端会话存于 `<state_dir>/auth/browser-sessions.sqlite`，同一服务重启可继续使用尚未过期的会话。文件包含访问令牌与刷新令牌，按凭据级别保护。删除会话文件会要求用户重新登录，组织业务数据库不受影响。当前会话存储面向单实例；多副本共享会话需在对应部署任务中处理。

No.N+1 的浏览器身份不会传给 DiOS 充当员工执行凭据。员工启停、任务派发继续使用已授权的 API/SDK 和独立执行身份，执行前的 E2AG 校验保持原有职责。

## 接入进度

现有开发实例已接通统一 hqit IdP 的 RS256/JWKS 服务和真实账号。管理员按固定 subject 映射到原 `local-admin`，保持原业务审计身份；未映射账号被拒绝后，页面提供“更换账号登录”，使用标准 `prompt=login` 重新认证。账号密码仍由统一 IdP 管理，No.N+1 未导入账号数据库。

提供方访问令牌有效期为 5 分钟；服务端通过 Authlib 自动刷新，应用会话按空闲与绝对期限管理。身份服务版本由原仓库维护和发布。新部署先核验 operator 与 IdP subject 对应关系，再启用 OIDC；回滚可移除 oidc 段并保留原 token_file，不修改组织数据或员工身份。[真实登录证据](../qualification/oidc-client-20261205.md) · [自动续期验证](../qualification/oidc-renewal-20261205.md) · [#8](https://github.com/HQIT/No.N1/issues/8)

## 依据

- [OIDC Core — Authorization Code Flow](https://openid.net/specs/openid-connect-core-1_0.html#CodeFlowAuth)
- [OIDC Discovery](https://openid.net/specs/openid-connect-discovery-1_0.html)
- [PKCE — RFC 7636](https://www.rfc-editor.org/rfc/rfc7636)
- [Authlib Starlette Client](https://docs.authlib.org/en/stable/oauth2/client/web/starlette.html)
- [统一 hqit-IdP-OIDC](https://github.com/SUGE2016/panelion/tree/main/hqit-IdP-OIDC)

- [OIDC Core — Refresh Tokens](https://openid.net/specs/openid-connect-core-1_0.html#RefreshTokens)
- [OAuth Security BCP — RFC 9700](https://www.rfc-editor.org/rfc/rfc9700.html#section-4.14)
- [Token Revocation — RFC 7009](https://www.rfc-editor.org/rfc/rfc7009.html)
