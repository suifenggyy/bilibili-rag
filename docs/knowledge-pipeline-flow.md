# 收藏内容进入 Obsidian 知识库的流程

整理日期：2026-12-17。本文以当前源码为准，范围从来源 Markdown 写入 Inbox 开始，到知识笔记、主题页和处理状态落盘为止。不包含网页 Chat、向量索引或各平台的抓取与转写实现。

**结论：** 当前主链是「解析来源 → 蒸馏知识 → 主题归位 → 写知识笔记 → 重建主题页 → 保存状态」。知识笔记可以写出，但批处理可能漏掉历史条目，主题页重建也可能看不到刚写入的笔记。应先修这两处，再优化 Prompt 或自动扩展主题树。

## 1. 完整流程图

```mermaid
flowchart TD
    A["收藏内容导出为 Markdown；通常写入 inbox/来源/日期/"]
    B["历史 collection Markdown 导入 Inbox"]
    A --> C{"处理入口"}
    B --> C
    C -->|"网页运行待处理 / CLI 批处理"| D["递归扫描 Markdown；排除 done 和 failed；按映射路径和日期分界过滤"]
    C -->|"--file"| E["直接处理指定文件"]
    C -->|"--watch"| W["仅监听 Inbox 根目录新建的 Markdown"]
    D --> F["解析 frontmatter 和正文"]
    E --> F
    W --> F
    F --> G{"字段齐全、无抓取失败占位且内容信号足够？"}
    G -->|"否"| X["本次计为失败；不生成新知识笔记"]
    G -->|"是"| H["读取主题图和来源映射；调用 LLM 蒸馏知识"]
    H --> I["LLM 建议主路径、次路径和变更提案；按需做语义去重"]
    I --> J["主题图裁决：复用节点、自动执行低影响提案或生成待审记录"]
    J --> K["选择主路径，写入或迁移知识笔记；在内存更新来源映射"]
    K --> L["用磁盘上的旧映射重建落点主题页并写入文件"]
    L --> M["加锁保存来源映射和主题图"]
    M --> N["写入处理日志；尽力更新来源进度；原始 Markdown 留在 Inbox"]
    H -. "LLM 或校验失败" .-> X
    I -. "LLM 或校验失败" .-> X
    K -. "写入或后续步骤异常" .-> Y["本次计为失败；已发生的写入不保证回滚"]
```

图中把正文质量门槛合并展示；源码是在解析后先检查抓取失败占位，再加载元数据，最后在蒸馏器调用模型前判断 `weak_signal`。待审提案由主题图返回，但当前主链没有把它们保存到待审文件。

## 2. 从来源到落盘

| 阶段 | 当前实现 |
|---|---|
| 入口与待处理选择 | 本机网页通过 [`/api/knowledge-pipeline/run`](../app/routers/knowledge_pipeline.py) 启动一次后台批处理并查询结果；不接收浏览器传入的路径。CLI 的 [`run_knowledge_pipeline.py`](../scripts/run_knowledge_pipeline.py#L31) 默认调用 `process_inbox()`；`--file` 和 `--watch` 直接进入单文件处理，不经过批量过滤。CLI 和网页共用待处理选择：从 `source-topic-map.json` 取已记录路径和其中最新的路径日期，用后者跳过更早日期的文件。[历史导入](../app/services/knowledge_pipeline/legacy_import.py#L89)只负责把旧文件写入 Inbox。 |
| 解析和质量门槛 | [`parser.py`](../app/services/knowledge_pipeline/parser.py#L45) 要求非空的 `title`、`date`、`source`，并读取可选的 `summary`、`key_points` 和正文。正文含「正文提取失败」等固定标记即退出；正文不足 80 个字符且摘要、要点都为空时，蒸馏器返回 `weak_signal`。这两类结果在 CLI 的批量统计中均计为失败。 |
| 蒸馏与归位 | [`KnowledgeDistiller`](../app/services/knowledge_pipeline/knowledge_distiller.py#L25) 生成结构化知识；[`TopicPathResolver`](../app/services/knowledge_pipeline/topic_path_resolver.py#L58) 校验路径、过滤重复次路径、按需匹配已有节点；[`TopicGraph`](../app/services/knowledge_pipeline/topic_graph.py#L319) 决定执行或延后变更。只有 `create_leaf` / `add_alias` 有资格自动执行：置信度至少 `0.85`、影响现有节点不超过 5 个、替换 canonical 路径不超过 1 条，还要满足路径冲突检查。 |
| 写知识笔记 | [`KnowledgeNoteStore`](../app/services/knowledge_pipeline/knowledge_note_store.py#L35) 写入 `knowledge/<主主题路径>/<日期>-<标题>.md`。若已有映射且原主节点仍有效，优先保留原主路径；次主题和祖先记录在映射中，不为同一笔记多写副本。笔记保留指向来源 Markdown 的链接。 |
| 重建主题页 | [`TopicRebuilder`](../app/services/knowledge_pipeline/topic_rebuilder.py#L24) 按 `primary_topic_node_id` 从磁盘映射取关联笔记，再读笔记内容生成概览、子主题及笔记链接。编排器只重建本次落点节点，当前写入路径是 `knowledge/_topics/<主题叶子名>.md`。 |
| 保存状态和日志 | [`orchestrator.py`](../app/services/knowledge_pipeline/orchestrator.py#L396) 最后保存 `_meta/source-topic-map.json` 和 `_meta/topic-graph.json`，再写 `_meta/logs/YYYY-MM-DD.log`，成功后尽力追加来源目录的 `_pipeline_progress.log`。进度日志不参与跳过判断，Inbox 文件不会被移走。 |

## 3. 关键 Prompt

以下是仓库默认模板的输入、输出与规则摘要。完整原文见 [`prompt_defaults.py`](../app/services/knowledge_pipeline/prompt_defaults.py#L1)，实际发送内容见 [`llm_processor.py`](../app/services/knowledge_pipeline/llm_processor.py#L81)。部署可通过 [`KNOWLEDGE_*_PROMPT`](../app/config.py#L415) 覆盖默认模板；模型角色与 Prompt 配置是两回事。

| 阶段 / LLM 角色 | 实际输入 | 默认 Prompt 的输出与关键指令 |
|---|---|---|
| [知识蒸馏](../app/services/knowledge_pipeline/prompt_defaults.py#L20) `knowledge_distill` | 标题、摘要、要点、正文。 | YAML：`summary`、`concepts`、`methods`、`decision_rules`、`examples`、`risks`、`quotes`。目标是生成可复用的知识笔记，而非复述原文；摘要 2–4 句；摘录最多 3 条，包含 `text` 和 `reason`；无内容的列表返回 `[]`。 |
| [主题落位](../app/services/knowledge_pipeline/prompt_defaults.py#L1) `knowledge_topic_path` | 来源标题和 URL、蒸馏后的摘要/概念/方法/规则/案例/风险、完整主题图及别名；**不传原文**。 | YAML：`primary_path`、最多 3 条 `secondary_paths`、`mutation_proposals`。提案可请求 `create_leaf`、`add_alias`、`rename`、`merge`、`split`、`move`、`replace`；新建节点填待创建名称，添加别名绑定已有节点 ID。 |
| [主题去重](../app/services/knowledge_pipeline/prompt_defaults.py#L69) `knowledge_topic_dedup`，按需调用 | 待比较的主题名对及各自父路径。 | YAML：`results`，逐对返回 `is_similar`、`confidence`、`reason`，顺序与输入一致。阈值为 `0.8`；提示词认可同义、缩写，以及同层级下的部分包含关系。 |
| [主题总结](../app/services/knowledge_pipeline/prompt_defaults.py#L48) `knowledge_topic_summary`，有可读关联笔记时调用 | 主题名、关联知识笔记全文；**不传已有总结**。 | 输出 Markdown，以 `## 概览` 开头，依次包含 `核心框架`、`关键结论`、`上下位关系`，可加 `适用边界`。写主题本身的稳定知识，不写单篇笔记的归类理由。模型异常时，蒸馏器降级为拼接最多 3 篇关联笔记。 |

**已定义、未接入主链：** [主题总结重写决策](../app/services/knowledge_pipeline/prompt_defaults.py#L39)（`rewrite_summary`、`changed_facets`）、[详情增量](../app/services/knowledge_pipeline/prompt_defaults.py#L60)（`detail_items`）、[知识库修复](../app/services/knowledge_pipeline/prompt_defaults.py#L98)（`repair_actions`、`manual_review_items`）。旧 `KnowledgeClassifier` 也不参与这条主链。

## 4. 当前缺口与优先级

| 优先级 | 问题与影响 | 建议 |
|---|---|---|
| **P0** | **历史文件可能永久漏入库。** 只要映射里有较新日期，批处理就会跳过所有更早日期的文件，不分来源或处理结果。标准导出路径是 `inbox/来源/日期/`，但 [`watcher.py`](../app/services/knowledge_pipeline/watcher.py#L55) 仅监听根目录 `on_created`，也不会补扫启动前的文件。 | 日期只参与排序；以逐条目状态判断待处理。监听递归目录和完成写入后的事件，启动时补扫。 |
| **P0** | **主题页落后一笔，同名页可能互相覆盖。** [`orchestrator.py`](../app/services/knowledge_pipeline/orchestrator.py#L361) 先更新内存映射，但重建器重新读取旧磁盘映射；新主题首篇可能显示「暂无相关知识笔记」。用叶子名生成文件名也会让不同分支的同名主题争用同一页。 | 显式把本次映射交给重建器；按主题 ID 或完整路径命名；按映射变更刷新受影响的主、次主题和祖先。 |
| **P1** | **处理状态不是可靠的版本记录。** 批处理只凭路径判断是否已处理，虽然保存正文指纹，却不比较；同路径补上更好的正文不会自动重算。锁只覆盖最终写 JSON，不覆盖基于旧快照的读改写；并发运行或中途崩溃可能留下脱节的笔记、映射和主题页。 | 用平台内容 ID 或规范化来源 URL 标识条目，按输入版本重算；提交时校验快照版本；主题页作为可重建产物，而非完成标记。 |
| **P1** | **待审提案未落盘，主路径裁决还可能串用。** [`finalize_resolution()`](../app/services/knowledge_pipeline/topic_graph.py#L475) 返回待审记录，但编排器未保存；最后判断主路径时读的是循环末次的 `decision`，批内其他提案可能影响它。 | 将主提案的裁决单独存储；持久化待审记录，并明确审批后需要重建的笔记和主题页。 |
| **P1** | **历史导入与解析契约不一致。** [`legacy_import.py`](../app/services/knowledge_pipeline/legacy_import.py#L123) 给无 frontmatter 的旧文件补写 `source=""`，而解析器要求 `source` 非空；因此导入成功不代表文件能进入蒸馏。 | 导入时恢复可验证的来源 URL；找不到时标记待补来源，不将其计为可入库。 |
| **P2** | **Prompt 约束未落实到代码，质量与开销难掌控。** 路径校验未强制次路径最多 3 条；摘录未核对原文；笔记缺少条目级证据定位。蒸馏用全文、落位用全图、主题总结用笔记全文，随数据增长放大开销。日志中的 `quality_score=0.9` 是固定值，不是测得的分数。 | 明确输入预算和输出 schema；用候选子图和带来源引用的聚合要点代替全量输入；将来源质量、降级状态和实际校验结果分开记录。 |

建议修复顺序：**保证条目不漏 → 保证主题页与笔记一致 → 保证重跑和并发安全 → 再优化 Prompt 与主题治理。**
