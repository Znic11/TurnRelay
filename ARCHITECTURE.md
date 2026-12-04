# 视频里的 Agent 后端

依据 `v1080.mp4`（11 分 12.7 秒）的画面、架构图和内嵌中文字幕整理。时间为近似定位。

| 时间 | 视频中的设计 | 在本项目中的对应位置 |
|---|---|---|
| 00:03–01:32 | 从一个调用模型的循环展开成八个步骤。新建或恢复会话，接收用户消息，组织上下文，调用模型，审核每个工具调用，执行或拒绝，带结果循环，逐条持久化。无工具调用时返回答案，另设轮次上限。 | `AgentService.chat`、`_drive`、`_resolve` |
| 01:35–02:47 | 以同心圆划分职责。领域层定义系统自己的语言，应用层安排执行顺序，适配层把内部概念翻译成存储格式、供应商参数和外部协议。 | `domain/`、`app/`、`adapters/` 由内到外排列，代码依赖指向内层。 |
| 02:50–04:08 | 一个 Session 按顺序保存消息。UserMessage 包含文本，AssistantMessage 可以包含多个 ToolCall；ToolResult 通过调用 ID 对应工具请求。 | `Session`、三种消息和 `ToolCall`。事件表另外保存审批与运行状态。 |
| 04:09–05:05 | 应用层用 SessionStore 描述列举、载入、保存会话的需求。视频以 JSONL 为例，数据库、本地文件和测试替身都可实现这个接口。 | SQLite 和 JSONL 实现同一个端口，共用一组存储契约测试。 |
| 05:10–06:44 | Tool 描述名字、说明、参数及执行契约。Context 打包指令、可用工具、消息和预期输出类型，便于组织记忆或摘要。 | `Tool`、`Toolbox`、`Context`；角色产生上下文，适配器负责会产生副作用的执行。 |
| 06:45–07:40 | ModelClient 接收 Context 与 ModelSettings，返回角色期望的输出。统一的推理强度和模型选择由适配器翻译。视频举了 OpenAI、Anthropic、Google 和测试客户端。 | 三个独立协议适配器，共用传输重试和备用模型策略。 |
| 07:42–08:38 | Assistant 的输出是文本及工具调用。ToolCallReviewer 读取会话与本次调用，返回由许可布尔值和理由组成的 Decision。拒绝理由同样进入 ToolResult，助手可以据此继续。 | 审核者只能给出结构化结果，写入长期记忆还需用户对具体调用确认。 |
| 08:40–10:08 | AgentService 持有存储、模型客户端、角色、两套模型参数与最大轮次。Web 和 CLI 都是入口适配器。在 main.py 组装实现，核心可以用替身按 TDD 思路验证。 | `main.py` 组装，FastAPI 直接调用应用服务；CLI 通过相同 HTTP 接口使用服务。 |
| 10:10–11:12 | 作者归纳为五步：先梳理流程，再定义领域语言、编排用例、实现应用层接口，最后在组装根连线。片尾给出分叉对话、用早期消息摘要压缩上下文两道扩展题。 | `app/history.py` 将较早的完整轮次滚动汇总，存储保留原始事件。对话分叉仍是可选扩展。 |

## 9:59 的文件树对照

```text
agent/
├── domain/
│   ├── session.py          Session、三种消息、ToolCall 及历史解码
│   ├── context.py          Context
│   ├── tool.py             工具对模型公开的描述
│   └── roles.py            Assistant、ToolCallReviewer、Decision
├── app/
│   ├── ports.py            ModelClient、ModelSettings、Effort、SessionStore、Toolbox
│   └── service.py          AgentService 与会话执行循环
├── adapters/
│   ├── cli.py              通过 HTTP 访问服务的命令行客户端
│   ├── config.py           环境变量与部署参数读取
│   ├── models/             openai_client.py、anthropic_client.py、google_client.py
│   ├── stores/             sqlite.py、jsonl.py、postgres.py 及摘要、检索和评估存储
│   ├── api/                web.py 定义 HTTP 接口，server.py 启动 Uvicorn
│   └── tools/              registry.py、calculate.py、remember.py、recall.py、bash.py
└── main.py                组装根
```

模块测试在 `tests/domain/`、`tests/app/` 和 `tests/adapters/` 的对应位置。图中省略了 Python 包标记 `__init__.py`。模型、存储、角色和工具在 `main.py` 接线；启动器接收组装好的应用工厂。供应商请求格式参考 [Anthropic 工具结果协议](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls)、[Anthropic 结构化输出](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) 和 [Gemini generateContent](https://ai.google.dev/api/generate-content)。

## 一次请求如何落地

```mermaid
sequenceDiagram
    participant U as API / CLI
    participant A as AgentService
    participant S as SessionStore
    participant M as Assistant / ModelClient
    participant R as ToolCallReviewer / ModelClient
    participant T as 工具适配器
    U->>A: 会话、请求 ID、用户文本、可用工具
    A->>S: 校验归属，锁定会话，保存用户消息
    loop 最多 6 次助手生成
      A->>M: 助手上下文
      M-->>A: AssistantMessage
      A->>S: 保存回复及全部调用
      opt 有工具调用，逐个处理
        A->>R: 当前调用、会话、工具描述
        R-->>A: Decision
        A->>S: 保存审核结论
        opt 写入长期记忆且审核通过
          A-->>U: waiting，返回具体参数及调用 ID
          U->>A: 对该调用批准或拒绝
        end
        opt 已获所需许可
          A->>T: 执行已校验参数
        end
        A->>S: 保存执行结果或拒绝原因
      end
    end
    A-->>U: 最终回复或轮次耗尽状态
```

## 从旧项目带来的功能与调整

六项机制保留视频中的依赖方向。领域层描述消息、角色、工具和评分，应用层编排会话、摘要、检索与评估，适配层连接模型、数据库和外部服务。部署资产位于 ops/。参照[原文](https://juejin.cn/post/7608760879781445641)和 Node2 上的 FastGraph 源码。

| 机制 | 维护或单独测试时的入口 |
|---|---|
| 模型重试与切换 | adapters/models/ 的共享传输逻辑处理瞬时错误，再按角色配置的顺序切换模型。 |
| 人工审批 | app/service.py 持久化等待状态；adapters/api/stream.py 返回 SSE 中断；adapters/tools/email.py 处理 SMTP 投递。 |
| 上下文压缩 | app/history.py 决定何时摘要，adapters/stores/summaries.py 保存摘要进度。 |
| 阻塞任务隔离 | 普通 HTTP 同步处理程序在线程池执行，流式入口通过工作线程推进会话。 |
| 混合检索 | app/knowledge.py 编排分块、融合与重排；adapters/stores/knowledge.py 按用户执行向量和全文查询。 |
| 离线五维评估 | domain/evaluation.py 定义评分，app/evaluate.py 调用裁判，adapters/evaluation_cli.py 提供批处理入口。 |

| 旧项目观察 | 新实现的选择 |
|---|---|
| `app/services/llm.py` 有重试和切换逻辑，但当前注册表只有一个模型。`graph.py` 的模型节点直接取出模型并调用。 | 两个角色的每次请求都经过同一个客户端端口。备用模型按配置实际调用，切换时沿用本次工具和上下文。 |
| `graph.py` 根据 feature flags 向模型展示工具，执行节点持有完整注册表。 | 在执行侧再次检查本轮工具清单及参数。未启用或参数错误的调用形成带原调用 ID 的拒绝结果。 |
| `chatbot.py` 的恢复路由校验已登录用户，随后直接使用请求体里的会话 ID。 | 聊天、恢复审批、取消和历史都校验会话归属。审批与请求 ID、工具调用 ID 绑定。 |
| 旧项目将长期记忆、邮件、检索、评估和监控集成到同一套部署中。 | 工具按配置注册；邮件与知识库各有独立适配器，评估通过独立命令运行。监控由运维配置接线。 |

## 故障语义

同一会话同时只推进一个请求。SQLite 事务将每条事件与运行状态一起提交，进程退出会释放 Linux 文件锁。重复提交相同请求 ID 和相同正文会重放结果或从最后一个已提交步骤继续。改正文复用 ID 返回 409。模型调用和本地事务之间可能发生崩溃，恢复时可能重新产生模型费用。写记忆使用稳定的操作键去重，允许在工具写入成功、结果事件尚未落盘的间隙恢复。新接入有外部副作用的工具，需要在下游实现幂等或对账后再启用重放。
