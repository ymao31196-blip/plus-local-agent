# CoS Plan / Goal / Loop 功能复现路线（PLA）

日期：2026-11-29。参考仓库：`D:\AI_Tools\chat-on-steroids-reference`，CoS 2.1.55，commit `256e81b`（2026-11-24，release/2.1.55 合并）；MIT License，Copyright (c) 2026 Chat On Steroids contributors。对照对象：PLA Browser Companion v0.4.15。本文是只读源码审计与后续开发验收基线，不代表新版功能已经实现或真实 ChatGPT 已验收。参考仓库未修改。若实际移植 MIT 代码，须在移植代码及分发中保留版权和许可通知；优先复用设计、独立实现与跨平台测试思想。

## 1. 复现目标

复现 CoS 三个模式的产品机制，而不是复制其桌面界面、把 Goal 等同于固定提示词、或把浏览器轮询当作完整任务引擎。PLA 继续使用原生 ChatGPT 输入、原生回复和独立 Temporary Chat；使用现有 Native Messaging/Runtime，保持项目既有权限、配对、工具治理。无额外模型 API key；不复制私有 React/Fiber、ChatGPT 私有网络接口或 Cookie 访问，也不把本地工具活动统计误作云端实际模型状态。不读取其他聊天、账户或未授权内容。

术语区分：

- 稳定任务目标：用户原始请求、明确保存的目标、经过确认的后续人工修正。不等于最近一条消息。
- 模式控制：Chat/Plan/Goal/Loop 是否启用、授权范围和版本。
- 原生轮次：由真实新用户消息送达和明确助手输出终态建立；流式片段、工具审批、空闲按钮各自是不同证据。
- 自动续发义务：某个已经确认的终态仍需要一个决定；它不是辅助模型请求、不是已生成文本、不是发送许可。
- 辅助请求：一次有期限、可撤销、独立 Temporary Chat 的 planner/driver 调用，只做计划或建议，不执行。
- 出站条目：尚未发送、已领取、已点击、已收到真实回执、失败/取消各不相同；发送成功不能只凭 click。
- 执行计划：代理自己上报的步骤卡（update_plan），与用户预先生成的待执行检查点队列完全不同；卡片完成不是任务完成证据。

## 2. 实际 CoS 源码入口及契约

以下行号以参考仓库当前提交为准，非安装包行号。

| 机制 | 参考源文件 / 入口 | 实际行为 |
| --- | --- | --- |
| 产品与边界 | AGENTS.md 2255–2312, 4737–4951 | 生成流程 vs 上报计划；持久化目标/模式/待续发义务；精确源轮、自身工具/worker 等待、硬性边界与恢复 |
| 三套驱动提示 | src/shared/goal.ts 17–61 | 公共 prompter 角色、普通 Goal、显式目标 Goal、Loop；完整原任务/修正优先，剩余工作合并为有价值的一轮，不用更新时间报告代替实际工作 |
| 辅助请求 | src/main/goal.ts 1899–1957 requestGoalDecision | 系统规则、输出协议、可选原始请求、逐行 JSON 参考对话、尾部指示；明确要求 fenced JSON，禁止工具；实际渲染后进行预算 |
| 额度学习 | src/main/goal-helper-size.ts 17–49 | 仅确实送达、随后未响应且超时才缩小长度；60% 缩小、16000 下限、7 天失效；取消不学习 |
| 正常终态驱动 | src/main/goal.ts 1701 startGoalDraft, 2161 run, 2260–2334 settle | 精确源义务和尝试、完成/失败/可发送区分、当前策略和 send check 再核验；保存目标不会被完成决定删除 |
| Loop 拒绝 stop | src/main/goal.ts 2146–2159 | 错误 stop 有界重问（三次总尝试）；仍拒绝是失败，不是成功或空续发 |
| Goal 防空转 | src/main/goal.ts 2800–2840 goalRepeatsItself | 最后三个轮次可见最终答复经大小写/标点/空白标准化一致时，continue 暂停并说明；Loop 不适用该规则 |
| 会话级持久化 | src/main/goal.ts 480–557, 823–1000, 1108–1316 | reply obligations、有界 tombstone、目标和模式分别持久化；并发写入需要防止旧发布覆盖新控制；明确 Off 退休旧义务 |
| 参考对话 | src/main/goal.ts 2910–2929, 2997–3100 | 独立读人类消息及近期事件；去重稳定消息 ID，保留中间修正、可见 interim/progress、最终结果、已知自动来源；仅附准确归属同一 turnId 的 MCP 调用次数，不传工具参数/结果 |
| 完成工具边界 | src/main/session/finish.ts 75–125, 144–188; src/shared/finish.ts | 用户排队优先，自己 worker 等待，按内容指纹拒绝重复判断；工具 finish 与原生 final 不是同一边界。具体模型/模式和设置决定是否可用 |
| Goal/Loop 决策请求 | src/main/bridge.ts 5243 /goal/draft, 5413 /goal/ack, 5464 /goal/objective, 5496 /goal/open | 控制、生成、消费许可分离 |
| 专用辅助页任务 | src/main/session/input.ts 3183 requestBrowserDecision, 3250 completeBrowserDecision; src/main/bridge.ts 3785–3836 | 同一临时 helper 输入口、owner claim、ack、进度、最终 answer；仅正确 owner 与生命周期可结束 |
| 原生前端 | extension/content.js 11475 requestGoalDraft, 11573 maybeSendGoalReply, 13548 temporaryPlannerPage, 13557 publishDesktopDecision, 13569 completeDesktopDecision, 13619 publishDesktopDecisionPartial; extension/chatgpt-dom.js 2638 insertPrompt, 2648 insertIntoEditor | DOM 原生写入和回执；partial 只供显示，不发主聊天；前台不是任务所有权 |
| 规划助手 | src/main/goal.ts 2402–2424 draftTaskPlan | 原始请求不超过 16000 字符；输出 2–12 个实质阶段且整体 JSON 不超过 12000；第一阶段覆盖完整实现，后来各阶段是验证/改进检查点。非法输出不得入队 |
| 规划交互 | src/renderer/chat.ts 3554–3671 | 源 draftKey 与调用对象绑定；换页不重定向；编辑旧任务作废旧结果；空闲聊天保留可编辑预览、忙碌现有 session 可将检查点提交队列；成功只退休原未修改草稿 |
| 计划出站 | src/main/session/input.ts 950–970 prepare, 1360–1371 materializeStages | 第一条包含原始请求与整个流程，后续检查点身份不重复创建；阶段在确切发送归属后 materialize，继承当前 model |
| 上报计划 | src/main/mcp/plan-tool.ts, src/main/session/request-plans.ts, src/shared/agent-plan.ts | 单独存储完整上报计划文档，未绑定请求可等归属证据后附入；不是执行队列 |
| 展示与实际上下文 | src/shared/user-prompt.ts 32–54; extension/chatgpt-dom.js 146–152; src/shared/content-reference.ts 74 | 对可验证的上下文包裹标记进行展示/正文还原，不证明可以改写模型的隐藏思考或私有上下文 |

### Plan：真正的预规划流程

用户任务草稿 → 专用 temporary-planner → 严格验证最终 stages → 可审阅/修改/删除检查点 → 冻结完整目标和阶段 → 第一条把完整目标及完整流程交给执行者 → 原生真实 receipt → 将后续检查点转交给 outbox → 在明确终态/可用 finish 边界按序发送、核验送达。

源码第一条包含整个要求，而不是只要求调研或设计。不能为了分阶段把需求隐瞒到后续轮次；后续应提高质量、测真实效果、修失败、做最终核对。忙碌已有 session 走队列不是立刻强插 native composer。取消、编辑、导航或换标签不能把旧计划投至新目标。队列优先于 Goal 生成的自动指令。

### Goal：保存目标和源轮义务

普通模式从用户请求恢复整体结果；显式目标模式另外保留目标原文。Helper 比较实际结果、完整目标、人工修正及有限证据；给执行模型一条成体系的剩余指令，不亲自执行。Goal 完成只对整体明确达成，阶段报告不等于完成。Helper 决定可被新用户轮、设置变化、审批、后台任务、原生重新生成撤销。CoS 可选完成复核；重复答复保护在 continue 前；Goal 完成记录可与保留的目标分开。

### Loop：同一个目标的持续质量提升

始终找原任务内有意义的一轮改进与验证，初始需求完成也不是 Loop 的完成终点。禁止无关新功能、反复复述、把单个小修复当一整轮。CoS 在明确 stop 后有限重试，不能拿错误当作完成。特别重要：CoS 自动 Loop 需要源轮真实、精确归属的 MCP 调用证据（首次明确用户激活有例外）；其他轮、浏览器 native 工具及未知归属均不能替代。PLA 无法证明时应明确等待或由用户选择，不假造证据。

## 3. PLA v0.4.15 对照

| 能力 | 当前事实 | 差距 |
| --- | --- | --- |
| 原生 UI / 首条 Goal | content.js 503–540; window_workflow.js 48–85 原样 native send；本地任务计时，独立 tab/doc/route/run | 保留。已有明确 route 的激活；新聊天 bootstrap / 合法原生 route 绑定可单独迭代 |
| 原生 helper | temporary_judge.js, dom_adapter.js, workflow_hub.js 199 起 | 已有精确 ticket、document、mode proof、一次发送、receipt、合法根→临时 /c 路由及严格回传。继续复用 |
| 任务目标 | window_workflow.js 56; judge_protocol.js 19–65 | objective 仍是启动文本；独立长期目标尚无；历史 snapshot 只采公开已渲染、24 条/10000 字；不保证拥有整个原始 brief |
| 上下文 | judge_protocol.js 30–65 | 有确切 human/automatic in-run rounds 和历史不确定来源；没有完整逐轮 canonical event、稳定修订、interim chronology 或工具次数精确归属 |
| Plan | window_workflow.js 25, 185–191; content.js 447–455 | 一次后缀加原生发送，只跟踪一次回复且不归档 Plan 回复；未创建 planner、预览、stage outbox 或 checkpoint |
| Loop | window_workflow.js 90–94, 194; judge_protocol.js 35/46 | 尚无独立广度/质量 policy、有限 stop 重问、精确 MCP 源轮要求；人工新指令接管目前仅 Goal |
| 续发义务 / 投递 | workflow_hub.js 129–195, window_workflow.js 221–240 | session journal + context digest、一次性 advance 已防止双发；但 advance 在 native receipt 之前已消费；失败不能恢复原待办；停止/重载不持久恢复 |
| 本地工具 | src/runtime/conversation_activity.py 237–274 与 CHAGENT.md 19–21 | 匿名会话级活动与 call correlation，未证明属于具体原生 turn；无权声称等同 CoS exact turnId，也不能用活跃窗口数代替工作完成证明 |
| 限制 | window_workflow.js 3; workflow_hub.js 5; judge_protocol.js 18, 73 | 8 轮、60 分钟总任务和主轮、5 分钟 helper、24k prompt、1200 字续发。CoS 并非所有 helper 固定时间，预算更大且自学习；先保持用户已定上限，有证据地逐步改进 |

当前 PLA 使用 chrome.storage.session 存放工作流 journal，主上下文主要由原 content document 持有。它在 worker 暂停恢复时有所有权保障，却不是跨浏览器重启的完整任务/出站持久化。Runtime 的 EventStore 已经存在，但匿名工具活动不等于任务 transcript 或轮次。不要直接将对话正文写进通用事件日志。

## 4. 目标架构与数据模型（建议）

三种 driver 共用一个 task engine，而不是另加三套轮询器。

```text
Native ChatGPT main document
  └─ public DOM adapter / native receipts / user intent / generation end
       └─ task coordinator（单一所有权）
          ├─ objective + mode control + generation revision
          ├─ canonical task ledger（已确认 turns / human / auto / bounded reference）
          ├─ continuation obligation（sourceTurn + contextRevision + controlRevision）
          ├─ driver: plan | goal | loop
          │    └─ common isolated helper transport（一次 ticket、source、doc、真实 receipt）
          ├─ outbox（冻结文本 / claim / clicked / receipt / uncertain）
          └─ UI projection（预览、队列、状态、时间、停止）
  └─ existing PLA Runtime / Native Messaging → exact scoped activity evidence when available
```

关键记录：

- TaskControl：taskId、route/session binding、mode、controlRevision、enabled、authorizedScope、objective reference、limits。目标和 enable switch 独立。
- SourceTurn：原生用户与助手稳定 identity/receipt、origin、authoredText/ref、final evidence、活动版本、状态。未知来源标注 unknown，不推断 human。
- DecisionObligation：taskId + sourceTurn + revision、pending/drafting/ready/held/handled/retired；attempt 可替换但 obligation 不重复开立。
- HelperAttempt：kind planner/goal/loop、ticket、source revision、helperTab/doc、deadline、phase、result。仅已核验 final 可提出结果。
- OutboxEntry：taskId、id、origin、source/plan checkpoint、冻结 transport bytes、排队与领取、clicked/accepted/uncertain、native receipt。保存动作许可先于实际动作；只有送达回执才能消费已送达义务。发送不可确认禁止自动重放；旧已处理 tombstone 拒绝后到事件。
- Plan：original objective、editable stages、planRevision、prepared preview、committed checkpoint IDs。上报 plan card 单独。
- 所有异步回调必须重验 source + control + document + context revision。新人工指令/显式停止撤销旧决定；前台切换不撤销。辅助页永不成为自身驱动工作页。

优先使用浏览器会话存储承载最小结构与有界任务内容；正文仅限已经授权的任务、明确保留周期及清除行为。浏览器跨重启的本地持久化需要专门的隐私/恢复设计和确定性测试；在此之前不要承诺自动复活未知发送，也不未经授权长期保存对话。若引入 Runtime 镜像，唯一权威账本必须明确，其他层只能投影，不允许两个相互竞争的状态机。

## 5. 分阶段施工及通过条件

R1 — 统一任务/义务/出站状态及正式 receipt。
- 保持现有公开 DOM、临时 helper、60 分钟与 8 轮、UI 行为不回退。引入 single writer ledger、revision fencing、确切发送凭证与 handled tombstone；等待忙/草稿/用户新轮时保留义务，无不确定重放。
- 先用 Chrome session 级恢复验证 worker 丢失响应/重启、重复 claim、异步人类修正、错 doc/tab/backfill 和租约释放。
- 注入持久化失败、send click 后丢响应、receipt 前换标签、source revision 变化；旧结果不可发送。

R2 — CoS 式完整 Plan。
- 把当前单轮 suffix 路径替换为使用相同 Temporary Chat 的 planner kind；严格 stages schema、2–12 个阶段/总长预算，源草稿版本更新立即取消旧请求、进度与最终结果分离。
- 原任务和全阶段预览可审阅、编辑、删除/确认。提交冻结完整任务，首条带全流程；后续 checkpoint 通过 R1 outbox，非原生输入区隐藏自动脚本。已确认回执才 materialize；用户草稿优先。若阶段数超过已有总轮次上限，明确要求调整/分批或由用户批准改上限，不默默丢阶段。
- 把空闲/忙碌现有对话、人工转向、Plan 生成过程中切 tab、取消/失败保留草稿、部分送达、执行/验证和重复事件全部覆盖。现有 finish 工具等价能力不足时先以 PLA 现有已证实 final 为边界；不能伪造 session_finish。

R3 — Goal 完整目标与参考记录。
- 任务激活语句与原始目标分离；保留真实 human 修正优先，历史来源不明仍不提升为授权。较完整的有限 canonical turn journal；首个可确认原始请求、当前目标、近期人类修正、真实最新结果均优先。暂不从隐藏状态补齐历史，不传工具正文。
- 按 CoS 共用 prompter + Goal branch 组织规则、独立原请求/目标、标注逐条参考资料、最后决策指令；要求 fenced JSON、继续保留随机 ticket 与 complete/blocked 防护。保护会话归属，完整性不足不可误报完成。
- 最后三个重复最终答复仍给 continue 时停在明确防空转理由；保留目标/状态给后续人工接续。可选完成复核后续单独设计；不把 model stop 一概当真。
- P35/P36 回归：短句启动、历史整体目标、P35 完成且 P36 明确剩余 → continue；明确仅 P35 → complete 可成立；未知/缺失原目标 → 核验或 blocked。人工新 human 纠正必须使在途旧结果失效；无关任务不得自动纳入。

R4 — Loop 独立 policy 及完整边界。
- 同一目标的实质性质量迭代；有界拒绝 stop 重问，重问不重复真实发送；错误明确失败/待人工，不误完成；人工新指令更新任务授权内范围，绝不丢草稿。
- 对齐 exact source turn MCP proof：只有能证实归属的活动才能计数；先设计 Runtime + native bridge 精确绑定协议和测试（当前会话配对不等于 turn proof）。未知证据显示等待/安全暂停，不因全局在线误开放续发；不使普通 Goal 依赖配对。
- 继续使用原有用户明确的 8 次/60 分钟限额；Loop 的 CoS 无限语义不同，达到上限保留清晰状态。若后续改为更久运行、开放队列、历史授权扩展至 Loop，明确调整实际用户契约，不偷偷放大授权。

R5 — 辅助任务稳定性与设置 / 可观察性。
- 根据实际 helper 努力级别、用户任务总时限配置独立期限；先保持当前明确 5 分钟默认，无无边界等待。明确确认送达且真正超时后才学习 prompt 大小。保护首个目标及最新真实结果，标注丢失/裁剪；输入和实际序列化总量都受预算。
- UI 复用原生 composer 的 PLA 入口：显示真实状态、Task timer、已冻结目标、预览/可编辑队列、正在判断、待发送正文、送达回执、原因与手动处置。用户普通点击/键入/切换 tab 不停止 Goal，人工新发送重新确认 source；显式停止/原生 Stop 仍有效。未验收能力不显示为成功。
- 可选 finish 边界、跨浏览器重启 recovery、Compact & Resume、审核器独立里程碑。没有精确关联的既存 Runtime 能力不能声称已经具备。
- 不需要移植 CoS 的 API provider、Electron 壳、独立代理管理、远程 tunnel、调度或完整聊天迁移作为三模式核心功能的先决条件。

## 6. 参考测试与验收

从 CoS 测试中提取行为合同，以 PLA 独立模拟浏览器及现有 Runtime 测试方法实现，不照搬依赖 Electron 的 mock。参考 test/goal-control-race.test.ts（控制写入并发/失败）、test/goal-reply-races.test.ts（回复义务并发/撤销）、test/goal-backends.test.ts（helper 模式选择、上下文预算、真实送达未答学习、三次重复、计划生成及 partial）、test/goal.test.ts（同轮工具次数/模式条件）、test/goal-resume-handoff.test.ts（身份移动）、test/input-delivery-integration.test.ts、test/session-input.test.ts、test/finish-input-integration.test.ts（outbox 与 finish）、test/chatgpt-dom-input.test.ts（原生输入）。

必须保留现有 browser_extension/tests/test_window_workflow.cjs、dom_receipt_e2e.cjs、window_workflow_e2e.cjs、entry_placement_e2e.cjs 回归。每个阶段新增失败旧版本对照及确定性正/反例，覆盖两个独立标签、用户草稿/停止、真 receipt 和模拟模型严格区分。只构建 ExtensionOnly，核对源码/产物 hash；涉及 Runtime 变更先离线隔离测试，不默认安装或关闭生产进程。没有真正执行过的测试不可写成通过。已知实际 ChatGPT 页面观察限制，绝不借替代接口绕过；真实用户现场只能声明已收到的反馈和实际验收结果。

## 7. 本次交付

完成源码版本/许可核验、关键源入口追踪、对照当前 PLA 与路线；没有修改执行代码、生产扩展、Native Host 或 Runtime，没有运行新回归、没有构建新版。下一实施包建议 R1+针对性验收，再以同一 helper/outbox 实现完整 Plan，而不是继续仅修 Goal 提示词；R3/R4 以同一执行引擎串起。后续以本文件的验收合同更新进度与真实结果。

## 8. v0.5.0 实施进度（2026-11-29）

本轮真正从研究路线进入实施。源码及产物已重构（ExtensionOnly，未安装或重启 Native Host/Runtime）。实现与前述设计不是逐字复制；保持原生 ChatGPT DOM 和 PLA 自有界面。

| 阶段 | 已落地 | 限制与待扩展 |
|---|---|---|
| R1 | Worker 序列化 journal；存储失败回滚、出站冻结、一次许可、精确新用户回执、已处理ID、重复回执不重放；Plan/Loop首发和所有自动续发共享事务。 | 仍是浏览器会话RAM，源文档销毁不恢复；无跨浏览器重启持久义务及真正的 CoS 输入服务器。 |
| R2 | 同一 helper 管道的 planner 类型，严格票据 stages、2–8阶段、预览编辑删除/取消、完整任务及流程首发、后续验证检查点顺序提交。 | 目前仅已建立、空闲且安全可编辑的会话；不支持CoS忙会话/新会话排队、finish工具正式检查点语义；全部检查点原生回复不代表独立验收。 |
| R3 | savedObjective独立于激活指令，用户可选设置，后台SHA-256绑定；有限历史、真实human/automatic、规则/模式分支及fenced JSON；三次重复最终答复仍返回continue则暂停，原Goal接受真实人工修正。 | 目标仅当前文档记忆；历史仍为有限已渲染内容，模型不是确定性验收器，无法保证真实模型不会误判complete。 |
| R4 | Loop实质性质量迭代，最多三次同源fresh-ticket重问禁止的complete；自动轮次新增精确只读nonce MCP报告，核对现有匹配会话、Runtime实例、报告前不存在、空闲，缺证据暂停；真实人工新指令可替换在途旧义务。 | 这是明示新增的只读报告调用，并非任意实际MCP工具的逐轮记录；完整CoS recorder计数、hold/finish事件关联仍需Runtime与桥接协议。真实生产Host的支持和模型实际报告待验收。 |
| R5 | 运行状态和计划预览、Goal目标按钮、重复/Loop证据暂停诊断；扩展单独构建、全文件hash；见VERIFICATION。 | 保持8/60/5预算，暂不增加CoS自学习提示长度、跨浏览器重启恢复、Compact & Resume、独立审核器等。 |

后续优先：以实际 Runtime 测试设计 exact source-turn 记录协议（不是按时间或最近调用猜归属），然后实现真正忙会话排队/finish语义和有界辅助长度学习，最后评估经过用户授权的持久恢复。以上未实现部分不得描述为已经全面复现。

## 9. v0.5.3 辅助任务投递生命周期重构（2026-11-29）

依据此前已经核对的 CoS `src/main/session/input.ts`（独立输入任务）、`extension/content.js` 14199–14335（临时模式、模型和编辑器准备、原生投递）、`extension/chatgpt-dom.js` 2638–2705（原生编辑）及 `extension/background.js` 4690–4737（领取、回执、结果）。本轮不重新访问未获当前文件根授权的参考克隆；不引入 CoS 私有页面状态/网络协议，也不复制另一套编辑器。

- R5 已落实统一 `helper_page.js` 页面适配，`temporary_judge.js` 专注输入任务协议，`workflow_hub.js` 管理准备文档和一次性领取/送达/判断。准备只交付 native 模型策略，不交付正文；领取需要后台实时浏览器 tab 和准确 documentId 的就绪确认。真正刷新或换文档不能继承旧准备。
- 原生默认模型策略：公开可见忙/展开状态与模型控件、编辑器、临时模式稳定性观察。领取后、写入前允许有界重新准备；写入后使用既有 `D.submit` 的草稿归属和等待门槛，不重新写或重复消费许可。三种模式共享各准备和投递状态；不自动切换模型或账户。
- 已有 CoS 可配置辅助模型/思考级别、基于确认送达后的提示预算自学习、持久恢复、忙会话队列及真实任意 MCP 调用逐轮记录等仍是差异项。公开 DOM 就绪并非登录账户身份证明，真实站点兼容需要用户现场验收。详细运行证据见 VERIFICATION。

## 10. v0.5.4 共用身份、工具会话匹配及辅助额度（2026-11-29）

本轮依据已审计的上述 CoS 架构深化 R4/R5；参考克隆未在当前获准根目录内，未重新读取、未直接引入源码或修改 CoS。继续复用 PLA 原生 Runtime 和既有 Host，而不是移植 CoS 专属 MCP 服务器。已落实：

| 原有能力或 CoS 机制 | PLA 本轮实现 | 边界 |
|---|---|---|
| 绑定会话后才展示/驱动 | 普通活动、Apps回执、主动匹配及三模式统一正常会话摘要、实际URL、documentId和二次核验；后台可等待；拒绝旧frame、重复归属和临时聊天 | 已有Apps真实签发回执或确定会话身份，不依靠任意工具时间戳猜测；主动独立发送前仍需前台确认 |
| 同轮MCP与执行状态 | 复用现有Native Host模式投影只读检查同步待完成工具，加上已匹配会话后台队列；未知保留未知 | 同步状态是会话范围，Loop仍必须收到单独精确nonce报告；尚非 CoS 的任意request_id到turnId记录器 |
| src/main/goal-helper-size.ts:17–49 | 按实际确认送达但完全未答的超时学习额度：60%、16000字符下限、7天过期；默认24000；仅存数字与有效期 | 无回执、部分模型回答、取消、源身份丢失不能学习；原目标和最新轮不能截断来硬塞进预算 |
| extension/content.js:13548–13630 | 共享辅助输出阶段：真实送达、流式、稳定与最终核验；同一票据只接受严格最终产物 | 流式状态及长度学习仅使用有限公开证据，不能证明服务端完成或账户状态 |

仍待迁移或评估：真实任意 MCP request→turn 归属（须设计现有 Runtime/桥公开可核验的关联协议，不能用私有网页字段或猜测替代）；忙会话/新会话任务队列、正式 finish 工具检查点、可配置辅助模型和思考级别、经明确授权的跨浏览器重启持久恢复。现有原生 Plan、Goal、Loop、一次出站和恢复防重放继续使用，并不等于所有 CoS 特性已全面复现。手工 Temporary Chat 不参与持久匹配是本轮隐私边界。完整验证见 VERIFICATION。

## 11. v0.5.5 忙会话 Plan 原生队列（2026-11-29）

本轮参考克隆已经获准访问并重新核对原文件，未修改或复制 CoS 源码。已迁移 `src/renderer/chat.ts:3554–3671` 的忙会话规划/编辑/确认/排队流程，以及 `src/main/session/input.ts:950–987` 的完整原始任务首发、单次输入认领思想；`src/main/session/finish.ts:82–149` 的用户输入优先、旧源不再有效时撤销决定用于约束交付。已有 PLA 背景 outbox 继续承担最终计划冻结、一次点击许可、原生回执与检查点消费；队列等待期间使用同一工作流的RAM租约，草稿留在原生编辑器，不允许多项并发或离开文档后的无声恢复。与CoS忙会话自动提交相比，PLA仍明确要求用户确认，这既保留现有产品交互，也避免误发。

再次核对工具归属：`src/main/mcp/inbound.ts:5–16,81–91` 从原始HTTP头提取并去除逐跳后缀的请求ID，精确连接网页私有消息模型中的 metadata.request_id；`src/main/mcp/kernel.ts:469–482,763–775` 在真正MCP调用入口携带并解析该身份。该方法需要双侧可验证身份，不能仅增加HTTP头采集或以相同时间/最近活动推断。PLA `src/runtime/browser_pairing.py:49–68` 的现有Apps回执只签发会话号及指纹（并非每个工具的turn证明）；未扩大其语义，也没有直接读网页私有React属性/内部网络。完整任意调用逐轮归属需要 Runtime 与公开桥接证据的单独协议。另核对 `src/main/goal.ts:2261–2283`，CoS的 finishHoldOnStop 可保留未核验的完成义务，不等于自动独立二次验收。

剩余：多项持久队列、正式finish工具及其准确session/turn和写入契约、新会话授权移交、辅助模型配置、跨浏览器重启恢复，以及上述精确工具归属。现有生产Runtime/Native Host不变。详细测试见VERIFICATION。

## 12. v0.5.6 工具组件调用回执 → 原生轮次归属（2026-11-29）

基于 §11 已核对的 CoS 双侧 request_id 连接路线（inbound.ts、kernel.ts），迁移精确关联原则而不使用网页私有消息模型。PLA 自有 Runtime 已有每次 MCP 调用独立随机 call_id；让正常工具结果的既有隐藏UI回执同时关联该调用，Native Host 在当前实例内核对同一会话的唯一开始/结束与回执的序列及时间。扩展只接受原有会话绑定事务成功后这一可选证据；只有实际UI组件原生消息锚点可核验才计入可见最新用户轮。调用重复去重、跨轮冲突不计，历史和其他会话隔离；普通会话匹配继续兼容旧Host。

这是可验证的第一层增量，而非 CoS 全量请求追踪器。没有公开证据的 iframe、脱离原生消息的UI组件、无回执调用和内部批量子调用只能保留会话级观察；HTTP request_id 单边采集不能补足网页身份，因此本轮不采集。新 Runtime 与 Native Host 只修改源码和隔离测试，现有生产进程/二进制不变。后续继续独立设计 Finish/明确完成义务、持久多项输入队列及恢复机制；工具证据不得替代真实验收或授权。

## 13. v0.5.8 Finish 第一阶段：独立完成义务与候选验收复核

对照 `src/main/session/finish.ts:38–215`（模型申报、当前会话和活动轮次核验、人工优先、按原上下文撤销）及 `src/shared/finish.ts:6–12`（结束前申报指令），独立实现浏览器会话级完成义务与原生回复后的候选完成复核。CoS finishHoldOnStop 可留待用户核验，PLA 同样分离发送授权与未核验待办；不把消息成功投递、模型自己说已完成或者检查点走完当作实际任务验收。

| 能力 | 迁移状态 |
| --- | --- |
| 独立义务记录、人工停止保留 | 已实现有界 session RAM 账本，与租约同一事务提交；原文档显式查看待办，不恢复发送授权 |
| Goal 完成候选/复核/不足续发 | 已实现原终态来源固定、独立新票据复核、同源且用户草稿为空时提交完成；continue走原一次性outbox，blocked保留未核验义务 |
| Plan 和 Loop | Plan记录确认的阶段与观察的原生回复次数，不冒充验收；Loop不能完成、停止留义务；普通Chat不自动启用 |
| Finish工具申报、精确Runtime请求/轮次关联 | v0.6.0已实现正式能力入口、真实调用与原生轮次的正向证据关联（见§14），现有mode_report不能冒充Finish工具 |
| 验收证据强度与恢复 | 双模型审核不等于实际机器验收；尚需逐项可核实证据、跨浏览器重启授权恢复和持久多任务队列 |

共享已授权的临时会话、一次性发送及原文档身份合同；不复制CoS代码，不新增权限，不启用内部网页状态。继续以隔离测试和明确部署边界推进。

## 14. v0.6.0 Finish 第二阶段：正式申报与已核验调用关联

继续依据 §13 的 CoS Finish notice 语义。现有公开 broker 注册独立 `runtime.browser_finish`，不是新的执行或完成授权工具。实际 `capability_invoke` 中间件的可信会话号、随机call_id和正常返回序列约束事件；Native Host只读核验唯一申报，使用既有Apps回执，不把普通回复文本当作申报。浏览器接受原生轮次准确归属的正向子集；双辅助判断读取同一冻结证据，只有符合现有完成规则才提交；已知本轮未解决申报阻止模型虚假complete。新人工指令优先，旧轮记录保留但不混为当前轮；Plan检查点、Loop持续义务、Chat非自动调度语义不变。

| 迁移项 | v0.6.0状态 |
| --- | --- |
| 正式Finish入口及实际调用 | 源码实现，真实MCP注册/调用和事件测试 |
| Host→原生轮次→义务账本 | 有界正向回执核验，隔离测试；不含工具参数或完整成果 |
| 防虚假完成 | 已知未解决申报硬性禁止complete，独立复核及人工优先仍有效 |
| 逐项实际验收凭证 | 尚未实现通用任务标准与执行产物的机器核验；不得将模型上报的计数或回执当作成功证明 |
| 请求级覆盖 | 仅既有Apps组件准确锚定调用的子集；无完整request_id/内部子调用映射 |
| 持久队列、重启恢复、辅助模型和思考设置 | 后续阶段，当前session RAM账本不恢复浏览器重启后的发送授权 |

仅构建扩展；新版Runtime/Native Host源码尚未部署。旧版兼容、真实ChatGPT组件回执和生产配套升级仍须独立验收。

## 15. v0.6.1 辅助判断页原生投递生命周期重构

依据CoS `src/main/session/input.ts:3183–3286` 的独立decision outbox、唯一领取者、相同结果ACK和取消；`extension/background.js:1857–1865,2504–2545,4380–4391,4690–4739` 的双启动标记、文档owner、原生ID识别、实时tab核验及提交/清理；`extension/content.js:969–986,13548–13631,14402–14453,15086–15100` 的真实发送后单次绑定、原生用户回执、最终结果归属及安全关闭。PLA使用共享身份合同替换两套完整URL迁移状态机：专用文档绑定不受普通query/hash改写、过时导航事件影响；原生ID兼容CoS的有界hex/连字符格式，首个ID绑定后不转移；标志暂失只等待或使用同文档明确原生临时控件与真实回执补证，明确模式退出/另一ID/替换文档仍禁止。原有事务先提交后清理、独立完成复核和所有原生outbox许可保持。此迁移是行为合同，不引入私有Fiber、内部记录器或账户接口；真实站点适配仍需核验。

## 16. v0.6.2 辅助任务生命周期期限与诊断

延续§15的唯一owner/临时任务与原生回执合同，worker在异步证据核验后重新检查任务所有权及辅助deadline，防止事务起始合法但最终许可过期；Goal完成复核与同轮Loop重判共用原预算。已提交的同一结果ACK仍可确认，不恢复原生Send；辅助介入、输入、结果归属不因期限修补放宽。主窗口显示原工作流最近一次有界生命周期采样，区分领取、送达、生成、提交、模式与地址等待等，不暴露任务原文或身份标识。该阶段优先稳定三模式共用临时会话，未实现完整request_id跟踪、持久多任务队列、跨浏览器重启恢复及辅助模型/思考配置。真实登录页及模型兼容仍待现场证据，隔离结果详见VERIFICATION。
