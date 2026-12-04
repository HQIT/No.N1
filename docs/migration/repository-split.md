# 仓库边界与契约

No.N1 负责组织、人员、数字员工、工作项和业务复核；DiOS 提供业务无关的运行、身份资源、E2AG、产物与恢复能力。两者独立仓库、构建和发布。

## 历史与任务

No.N1 从 DiOS `b3c5dc9a581204e69648b6b481e13cf3cf0ca221` 提取选定路径的 208 次历史提交。Git 路径过滤改变提交 SHA，作者、时间和提交说明保留；原仓库保留完整历史。[提交映射](commit-map.txt) · [路径范围](selected-paths.txt)

| 原 DiOS Issue | No.N1 Issue | 归属 |
|---|---|---|
| #19 | #1 | 平台组织包 |
| #36 | #2 | 组织与目录 |
| #37 | #3 | 数字员工 |
| #40 | #4 | WorkItem，保持已关闭 |
| #43 | #5 | 运营 |

Issue 使用 GitHub transfer，保留评论和项目关联；历史链接重定向。能力层混合任务留在 DiOS，通过跨仓库链接关联。DiOS 中 reference-workflows、static-review 等仅为公共能力契约的参考与验收夹具。

## 运行契约

生产 Python 包依赖 `dios-sdk`，版本与 Git 修订固定在 `requirements.txt` 和 `contracts/dios.lock.json`。业务代码通过 SDK/API 使用 Run、Artifact 和授权；不读取 DiOS 私有数据库。员工启停通过主体管理 API/SDK；目录桥接的权限映射发布仍沿用其显式配置的公共管理 CLI。

E2AG 继续由 DiOS 在准入、执行、工具调用、结果接受与恢复处实施；No.N1 的人员变更和员工停用调用治理接口，保留撤权结果。审批、页面隐藏和员工状态不会替代执行授权。

`contracts/v1/domain.schema.json` 是锁定版本的公共契约副本，摘要保存在锁文件中。契约升级必须更新锁定修订、运行跨库契约测试，再发布应用。兼容失败保留旧应用和旧契约；数据库与状态目录独立于源码工作区管理。此次拆库保留本地状态目录，不重置员工、任务和成果。

## 集成验证

生产安装不需要 DiOS 源码；集成测试显式要求 `DIOS_SOURCE`，CI 检出锁定修订到 `.deps/dios`，加载独立测试依赖。本地开发夹具 `scripts/run_non1_development.py` 同样要求 `DIOS_SOURCE`，仅用于合成输入的真实容器执行验证。

```sh
export DIOS_SOURCE=/path/to/DiOS
export PYTHONPATH="$DIOS_SOURCE/backend"
.venv/bin/pip install -r "$DIOS_SOURCE/backend/requirements.txt"
.venv/bin/python scripts/qualify_workforce_registry.py --output workspace/workforce
.venv/bin/python scripts/qualify_directory_bridge.py --output workspace/directory
```
