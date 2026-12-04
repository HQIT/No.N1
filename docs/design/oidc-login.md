# 统一身份登录

No.N1 使用 OIDC Authorization Code + PKCE S256，通过 Authlib 接入企业身份服务。独立安装的账号由统一的 hqit-IdP-OIDC 提供；企业已有身份服务时，配置兼容的 OIDC 提供方。No.N1 保存应用会话、角色和部门范围，账号、密码、登录界面归身份服务。

```mermaid
sequenceDiagram
    actor U as 用户
    participant B as 浏览器
    participant N as No.N1 BFF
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

身份提供方需要 Discovery、Authorization Code、S256、`client_secret_basic`、RS256/JWKS 和 UserInfo。回调地址按完整 URI 注册；请求与响应校验固定 issuer、client audience、state、nonce、签名及有效期。登录使用 `openid profile`，应用权限由 No.N1 配置决定。

No.N1 使用 Authlib 的 OIDC 客户端，不实现账号认证或令牌签发。服务端私有 SQLite 保存短期登录事务、上游访问令牌和应用会话；浏览器只持有随机会话标识，CSRF 值保留在页面内存。Cookie 为 HttpOnly、SameSite=Lax，HTTPS 下启用 Secure。登录事务在 5 分钟内一次性消费，并绑定发起登录的浏览器。

会话有效期取访问令牌到期、ID Token 到期和 `session_seconds` 上限三者最短值。到期后重新登录；本期不申请离线令牌或实现静默刷新。每次受保护请求校验 UserInfo；提供方拒绝已停用账号或已撤销会话后，No.N1 下一次请求即拒绝访问。提供方自身的撤销生效时点需在联调中确认。身份服务网络故障返回 503，保留尚未到期的会话，恢复连接后可以继续。

退出结束当前 No.N1 会话，即使身份服务不可用也可完成；其他应用及 IdP 的 SSO 会话保持各自状态。再次登录可能复用 IdP 的现有会话。全局退出不属于本期范围。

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
    "session_seconds": 3600
  },
  "operators": [
    {"id": "organization-admin", "role": "admin", "oidc_subject": "SUBJECT_FROM_IDP"},
    {"id": "department-reader", "role": "reader", "oidc_subject": "ANOTHER_SUBJECT", "department_ids": ["DEPARTMENT_ID"]}
  ]
}
```

该片段合并到原配置，保留原来的 `state_dir`、`accounts`、`admin` 和模板设置。凭据及配置文件使用服务用户所有、0600 权限；状态目录使用 0700。安装 Web 依赖：`pip install './applications/workforce-registry[web]'`。同源反向代理转发 `/api/v1/auth/*` 和现有 `/api/v1/*` 至 No.N1 API，不记录回调 query 或认证头。

本地联调的 public_url 为 `http://localhost:13592`，回调固定为 `http://localhost:13592/api/v1/auth/callback`，另设 `allow_loopback_http: true`。现有 WSL IdP 使用 `http://172.26.169.42:18286`，仅在本地部署配置中将此完整 Origin 加入 `development_http_origins`。该地址依赖本机 WSL 网络，正式交付使用稳定 HTTPS 地址。生产配置移除两项开发 HTTP 设置。

`oidc_subject` 必须来自当前 issuer 的稳定主体标识。未知主体没有权限，不按用户名或邮箱自动合并。更换 issuer 时显式核对主体映射。`id` 继续作为业务审计身份，原有部门、员工和工作历史保持关联。设置 operator 的 `enabled: false` 后，加载新配置即可拒绝该主体；会话不会覆盖最新角色或部门范围。

配置 OIDC 后，页面显示“账号登录”。未配置时保留原开发凭据入口。既有 `token_file` 可继续用于明确配置的开发/API 集成；OIDC operator 可以不提供 token_file。携带无效 Bearer 的请求不会回退使用浏览器 Cookie。

## API 与运维

| 接口 | 作用 |
|---|---|
| `GET /api/v1/auth/session` | 登录模式、认证状态、会话有效期和 CSRF 值；不返回身份令牌 |
| `GET /api/v1/auth/login?next=/organization` | 发起标准登录；返回地址限本站相对路径；可加 `prompt=login` 要求重新认证 |
| `GET /api/v1/auth/callback` | 单次处理授权码回调，成功返回原页面 |
| `POST /api/v1/auth/logout` | 结束应用会话；JSON 请求，校验 Origin 和 X-CSRF-Token |

服务端会话存于 `<state_dir>/auth/browser-sessions.sqlite`，同一服务重启可继续使用尚未过期的会话。文件包含短期访问令牌，按凭据级别保护。删除会话文件会要求用户重新登录，组织业务数据库不受影响。当前会话存储面向单实例；多副本共享会话需在对应部署任务中处理。

No.N1 的浏览器身份不会传给 DiOS 充当员工执行凭据。员工启停、任务派发继续使用已授权的 API/SDK 和独立执行身份，执行前的 E2AG 校验保持原有职责。

## 接入进度

现有开发实例已接通统一 hqit IdP 的 RS256/JWKS 服务和真实账号。管理员按固定 subject 映射到原 `local-admin`，保持原业务审计身份；未映射账号被拒绝后，页面提供“更换账号登录”，使用标准 `prompt=login` 重新认证。账号密码仍由统一 IdP 管理，No.N1 未导入账号数据库。

当前提供方令牌有效期为 5 分钟，No.N1 会话随之到期，重新登录可复用仍有效的 IdP SSO 会话。身份服务版本由原仓库维护和发布。新部署先核验 operator 与 IdP subject 对应关系，再启用 OIDC；回滚可移除 oidc 段并保留原 token_file，不修改组织数据或员工身份。[真实联调证据](../qualification/oidc-client-20261205.md) · [#8](https://github.com/HQIT/No.N1/issues/8)

## 依据

- [OIDC Core — Authorization Code Flow](https://openid.net/specs/openid-connect-core-1_0.html#CodeFlowAuth)
- [OIDC Discovery](https://openid.net/specs/openid-connect-discovery-1_0.html)
- [PKCE — RFC 7636](https://www.rfc-editor.org/rfc/rfc7636)
- [Authlib Starlette Client](https://docs.authlib.org/en/stable/oauth2/client/web/starlette.html)
- [统一 hqit-IdP-OIDC](https://github.com/SUGE2016/panelion/tree/main/hqit-IdP-OIDC)
