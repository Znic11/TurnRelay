# Node2 部署与值守

TurnRelay 运行在 zhaodong 的用户级 systemd 下。PostgreSQL 16 来自已有 udocker 容器 `fastgraph-pg`，Prometheus 和 Grafana 使用 `/home/zhaodong/AAA_agent/observability` 中已有的本机程序、数据目录和 Grafana 文件供应器。此路径无需 Docker daemon。

| 组件 | 本机地址 / 文件 |
|---|---|
| Agent | `127.0.0.1:8110`；`/health/ready`、`/metrics`、`/docs` |
| PostgreSQL | `127.0.0.1:15432/turnrelay`，角色 `turnrelay_app`，schema `turnrelay`。连接串放在权限 600 的项目 `.env`。由 udocker 自己管理 PostgreSQL 数据目录。 |
| Prometheus | `127.0.0.1:39090`，Targets 中查找 `turnrelay`，PromQL 使用 `up{job="turnrelay"}`。原有的 fastapi job 可独立采集。 |
| Grafana | `127.0.0.1:33000`，原有 FastGraph 文件夹内的 TurnRelay · Agent runtime；UID `turnrelay-runtime`。使用现有 Grafana 账号。 |
| Langfuse | 可选。提供可用项目凭据后，OTLP 批处理发送请求跨度、会话标识、模型名、延迟和供应商返回的 Token 计数。评分回传只包含维度和数值。 |

## 运维命令

```bash
systemctl --user status turnrelay turnrelay-prometheus turnrelay-grafana
journalctl --user -u turnrelay -n 60
curl -fsSG http://127.0.0.1:39090/api/v1/query --data-urlencode 'query=up{job="turnrelay"}'
```

在本机转发端口后，可通过浏览器访问 Node2 回环地址上的服务。

```bash
ssh -N -L 8110:127.0.0.1:8110 -L 39090:127.0.0.1:39090 -L 33000:127.0.0.1:33000 rtx6000-node2
```

监控配置变更先用现有 `promtool check config` 校验，再执行 `systemctl --user reload turnrelay-prometheus`。Grafana 按原有 provisioning 周期重新读取 dashboard。单独的 Prometheus 部署可参考本目录的 `prometheus.yml`。Grafana 数据源的 UID 应为 `prometheus`。

用户单元随用户管理器运行。用 `loginctl show-user "$USER" -p Linger` 核对退出最后一个登录会话、机器重启时的行为；需要全天候开机运行时由管理员按节点策略开启 linger。数据库由既有 udocker 生命周期管理，Agent 单元的失败重试不能替代数据库服务的启动。

## 可选配置

编辑项目 `.env` 后执行 `systemctl --user restart turnrelay`。模型地址、API key 和模型名通过单元的 `--model-env` 成组读取。更换整个供应商时移除此参数并完整设置新供应商配置。

- **RAG**：设置 `RAG_BASE_URL`（含版本路径）、`RAG_API_KEY`、`RAG_EMBEDDING_MODEL` 和 `RAG_RERANK_MODEL`。供应商须支持 `/embeddings` 和 `/rerank`（如 BGE 交叉编码器）。需要启用 vector 扩展的 `TURNRELAY_DATABASE_URL`。通过认证的 `PUT /knowledge/documents` 接收 `{"source":"手册","text":"正文"}`。相同用户、相同 source 原子替换，检索时选择工具 `knowledge_search`。返回来源、从零计的分段号和原文，可用作引用。
- **SMTP**：设置 `SMTP_HOST`、`SMTP_PORT`（默认 465）、`SMTP_FROM`，需要认证时同时设置 `SMTP_USER` 和 `SMTP_PASSWORD`。选择 `send_email` 后，人审前不会发送。SMTP 按隐式 TLS 连接。若回执为 delivery unconfirmed，按 Message-ID 与邮件日志对账。无需重复批准原操作。
- **Langfuse**：在权限 600 的 `.env.langfuse` 设置 `LANGFUSE_BASE_URL`、`LANGFUSE_PUBLIC_KEY` 和 `LANGFUSE_SECRET_KEY`。密钥与区域端点应属于同一个项目。应用导出端点为 `/api/public/otel/v1/traces`。服务端不上传 prompt、工具参数、邮件正文及回答，详细评估理由仅保留在本地。
- **摘要与容灾**：`TURNRELAY_SUMMARY_MESSAGES` 默认 10。用 `TURNRELAY_ASSISTANT_FALLBACK_MODEL`、`TURNRELAY_REVIEW_FALLBACK_MODEL` 配置同一供应商内按优先级排列的逗号分隔模型 ID。没有配置备用模型时仍会对瞬时失败执行有界退避。
- **离线评估**：`python -m agent.main evaluate --model-env ../FastGraph-Agent-Engine-main/.env.development` 扫描已配置用户的已完成对话，新结果保存到数据库与 `data/eval-report.json`；默认裁判使用审核模型，也可指定 `TURNRELAY_JUDGE_MODEL`。该命令会将被评对话发给所配置的裁判模型，并可能产生费用。同一会话轮次、后端、裁判版本组合已有评分时复用。要按天运行，可安装本目录的 `turnrelay-eval.service` 和 `turnrelay-eval.timer` 并自行启用 timer。
- **流式请求**：把普通聊天的请求体 POST 到 `/sessions/{sid}/messages/stream`。OpenAI 兼容协议支持增量 `delta`；三种后端均提供 `review`、`interrupt`、`done` 或 `error` 事件。收到 interrupt 后沿用普通审批 API，核对 call_id 和参数。断线按同一 request_id 查询历史或重放。只有 done 表示最终答案已落库。

## 备份

将 PostgreSQL 专用数据库做逻辑备份（`pg_dump -Fc`），在另一个启用同版本 pgvector 的空库恢复并核对事件、摘要、笔记、知识块、评估结果。保护 `.env`、`.env.langfuse` 和 `data/local.token`。Grafana 原有配置及数据库遵循该监控实例的备份策略。避免直接复制正在运行的 PostgreSQL 数据目录。
