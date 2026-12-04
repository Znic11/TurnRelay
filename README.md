# TurnRelay

按视频中的领域层、应用层、适配层重建的多用户 Agent 后端。部署、监控、知识库、邮件、评估和凭据配置见 [Node2 运维手册](ops/README.md)。视频时间轴和一次请求的执行顺序见 [架构说明](ARCHITECTURE.md)。

## 给 AI 和新维护者的阅读入口

先阅读本文件与 [架构说明](ARCHITECTURE.md)，再按以下顺序阅读代码：

1. `agent/main.py`：配置与依赖组装、服务入口。
2. `agent/domain/`：会话、消息、工具与角色的领域模型。
3. `agent/app/ports.py` 和 `agent/app/service.py`：外部依赖接口及一次对话的完整执行流程。
4. `agent/adapters/`：模型供应商、存储、HTTP/CLI 与工具实现。
5. `tests/`：与模块对应的行为测试；`ops/`：现有 Linux/Node2 部署配置。

运行环境以 Linux 和 Python 3.12 为基准，依赖安装与验证命令见下文。Node2 路径及服务名是现有部署示例，迁移时需要调整。仓库只包含代码、测试、配置模板和文档；真实凭据、会话数据与本地工作目录不随仓库上传。离线测试与真实模型烟雾测试分开执行，后者需要凭据且可能产生费用。

将私有仓库交给其他 AI 时，需在该 AI 的 GitHub 集成中授权此仓库，或将仓库克隆到该 AI 能读取的本地目录。

## 新增工具

工具可以参考 `agent/adapters/tools/calculate.py`。在同目录新建模块，定义一个继承 `Arguments` 的参数类和一个继承 `ToolHandler` 的执行类。在 `agent/main.py` 导入执行类，将实例加入 `handlers`。注册表从参数类生成模型看到的 JSON Schema，并用同一个类校验实际输入。需要人工确认的工具设置 `approval = True`。

同名测试放在 `tests/adapters/tools/`。下面第一条只测计算工具，第二条把测试专用的 Echo 工具注册到 Web 服务，走完工具发现、用户请求、模型审核、执行和最终回复。两条命令都在项目根目录执行。

```bash
.venv/bin/python -m unittest tests.adapters.tools.test_calculate -v
.venv/bin/python -m unittest tests.adapters.api.test_new_tool -v
```

## 选择适配器

| 配置 | 作用 |
|---|---|
| `TURNRELAY_MODEL_PROVIDER=openai` | 默认使用 OpenAI 兼容协议。沿用 `OPENAI_BASE_URL`、`OPENAI_API_KEY` 和 `DEFAULT_LLM_MODEL`。 |
| `TURNRELAY_MODEL_PROVIDER=anthropic` | 使用原生 Messages API。设置 `ANTHROPIC_API_KEY` 和有权使用的 `DEFAULT_LLM_MODEL`。自定义 `ANTHROPIC_BASE_URL` 时包含版本路径，默认以 `/v1` 结尾。审核模型需要支持结构化输出。 |
| `TURNRELAY_MODEL_PROVIDER=google` | 使用 Gemini generateContent API。设置 `GEMINI_API_KEY` 和 `DEFAULT_LLM_MODEL`。可选 `GOOGLE_BASE_URL`，默认以 `/v1beta` 结尾。工具续轮会回传 Gemini 签名。 |
| `TURNRELAY_SESSION_STORE=sqlite` 或 `jsonl` | 默认 SQLite，直接读取原库。JSONL 模式将每条会话写在 `TURNRELAY_DATA_DIR/sessions-jsonl/<id>.jsonl`。切换后端切换了会话集合，切回即可读取原来的会话。两种配置均在 SQLite 中保留用户记忆和限流计数。JSONL 适合本机调试和较短会话，读取历史需要扫描会话文件。 |
| `TURNRELAY_BASH_ROOT=/绝对路径` | 将一个现有目录作为授权用户共享的工具工作目录。配置后可选择 `bash` 工具，审核及人工批准后可以执行 `pwd` 或 `ls`。默认关闭。 |
| `TURNRELAY_SESSION_STORE=postgres` | Node2 采用此配置。设置 `TURNRELAY_DATABASE_URL`。会话、运行记录、审批、摘要和限流写入专用数据库，会话级 advisory lock 串行化同一会话的运行。 |

选择新供应商后，在新会话中测试。助手与审核者可在同一供应商下分别配置模型及备用模型。空推理强度沿用供应商默认值，可用的非空值依具体模型而定。

## 在 Node2 启动

Node2 的交付目录为 `/home/zhaodong/AAA_agent/TurnRelay`。日常查看状态用 `systemctl --user status turnrelay`，修改配置后用 `systemctl --user restart turnrelay`。以下是前台调试启动方式，需要 8110 端口可用。

```bash
cd /home/zhaodong/AAA_agent/TurnRelay
.venv/bin/python -m agent.main --model-env ../FastGraph-Agent-Engine-main/.env.development
```

服务默认监听 `127.0.0.1:8110`。指定 `--model-env` 时，其中的 OpenAI 兼容地址、模型名和 API key 成组生效。独立部署可将 `.env.example` 复制为权限 600 的 `.env`，填入模型配置后运行 `.venv/bin/python -m agent.main`。其余配置以进程环境优先。

首次按上面的 Node2 命令启动时，服务生成一个随机本地客户端令牌，保存在 `data/local.token`。多用户部署用 `TURNRELAY_ACCESS_TOKENS` 设置 JSON 映射，每个主体分配唯一的至少 32 字符的随机令牌。跨主机访问由现有 HTTPS 反向代理转发到回环端口，公开入口应设置请求体上限、并发与超时。

在另一终端运行以下示例。将 SESSION 换成第一条命令返回的 session_id。

```bash
export TURNRELAY_ACCESS_TOKEN="$(cat data/local.token)"
.venv/bin/python -m agent.adapters.cli tools
.venv/bin/python -m agent.adapters.cli new
.venv/bin/python -m agent.adapters.cli chat SESSION '请调用计算工具算出 17 乘以 23。' --id multiply-1 --tool calculate
.venv/bin/python -m agent.adapters.cli history SESSION
```

长期记忆示例。第一个请求返回 `waiting` 后，核对回复中 `approval.arguments` 的实际内容，再用其中的 `id` 替换 CALL_ID。

```bash
.venv/bin/python -m agent.adapters.cli chat SESSION '请记住我喝绿茶。' --id tea-1 --tool remember
.venv/bin/python -m agent.adapters.cli approve SESSION tea-1 CALL_ID
.venv/bin/python -m agent.adapters.cli chat SESSION '请查询我保存的绿茶偏好。' --id tea-2 --tool recall
```

## HTTP 接口

服务启动后可在 `/docs` 查看请求模型。业务接口携带 `Authorization: Bearer <token>`。每个主体的业务请求限额为每分钟 120 次，共享于同机工作进程。

| 方法与路径 | 行为 |
|---|---|
| GET /tools | 返回当前已注册的工具、参数与人工审批要求。请求 messages 时通过 tools 选择本轮启用的子集。 |
| POST /sessions、GET /sessions?after=ID | 建立会话、分页列举自己的会话，每页最多 100 条 |
| POST /sessions/{sid}/messages | 请求体包含 request_id、text、tools。相同请求可安全重提，服务返回 done、waiting、limit 或 cancelled |
| GET /sessions/{sid}/events?after=SEQ | 从游标获得最多 100 条事件，可在对话进行时轮询，断线后可以续读 |
| POST /sessions/{sid}/runs/{key}/decision | 提交 call_id 与布尔值 allow，原地恢复已持久化的审批 |
| POST /sessions/{sid}/runs/{key}/cancel | 结束等待或因模型故障中断的轮次，释放会话以接受新请求；正在执行的请求持锁时返回 409 |
| GET /health/live、GET /health/ready | 进程存活、数据库可读状态。模型连通性由独立烟雾测试验证 |
| POST /sessions/{sid}/messages/stream | 通过 SSE 返回进度、人工审批中断及最终状态。 |
| PUT /knowledge/documents | 启用 RAG 后按当前用户和来源分段入库；查询使用 knowledge_search 工具。 |
| GET /metrics | Prometheus 拉取请求延迟、模型耗时、Token 和备用模型切换计数。 |

409 表示会话正忙，或重复请求与已记录内容冲突。502 表示供应商拒绝请求或模型输出不符合约定，503 表示暂时无法连接供应商。修复配置后重发相同请求即可继续。每次助手最多生成 6 轮，每轮最多提出 6 个工具调用；审核、轮次与请求 ID 均可从事件记录核查。模型日志记录角色、模型、耗时和状态码。

## 安装与验证

全新 Linux 主机可执行以下命令。仅离线回归使用替身；最后一条单独调用真实模型服务，完成一轮“助手提出调用 → 独立审核 → 计算 → 助手作答”，通常产生三次模型请求。

```bash
uv venv --python python3.12 .venv
uv pip install --python .venv/bin/python -r requirements.lock
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m tests.live_smoke --model-env /path/to/model.env
```

## 运行边界

SQLite 和 JSONL 适合单机。Node2 使用 PostgreSQL 保存业务数据，备份需覆盖专用数据库、部署凭据和本地令牌。历史包含用户原文、工具参数和审批记录。对外开放前仍需按实际模型配额进行并发压测、完成备份恢复演练，并在入口配置 HTTPS 与访问限制。见 [运维手册](ops/README.md)。
