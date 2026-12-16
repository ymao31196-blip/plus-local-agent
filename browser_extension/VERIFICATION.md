# PLA Browser Companion MVP验收记录

## v0.6.2 — 共用辅助任务期限与有界状态诊断（2026-11-29）

- 在v0.6.1实际地址生命周期合同不变的基础上审查事务：旧代码仅在事务启动清理超时，异步document/source/result核验可跨辅助期限。旧源码反例session 44586 exit 1：helper_claim在期限过后错误返回true。修复以worker持有的原期限在新辅助许可及结果接受前复查；同一已经提交的结果ACK可重复确认，不产生新许可；Loop同轮重判与Goal复核共用起始五分钟。页面最终观察的地址失效原因也以有界枚举上报。未将诊断升级为新的身份或完成证据。
- 新增单测分别覆盖prepare、intro、claim、check、send、receipt、result七个跨期限的异步核验场景；实际拒绝且无advance。辅助trace仅投影10个有界生命周期字段，区分显式模式关闭、冲突标记、会话ID变化、临时等待等原因；不含原始ID、URL、票据、正文。Loop第二次判断仅剩原预算50秒、预算耗尽拒绝推进。新增两个专项session 66796 exit 0（2/2）；全部最终源码语法检查及JS session 72008 exit 0（98/98）。
- ExtensionOnly构建session 34780 exit 0；实际加载目录manifest 0.6.2，全部17/17文件SHA256与source匹配。未升级Native Host、Runtime、Desktop，未访问或重新加载用户真实ChatGPT。交接前的三个旧源码测试session因新聊天身份未归属而未读取其结果，不作为当前验证证据；最终源码及实际构建产物独立验证。
- 最终dist隔离Chromium session 82956 exit 0：分别执行`--plan-only`和`--loop-only`，两者均使用`--helper-owner-routes --helper-control-mode --helper-hash-bootstrap --helper-mode=modern --shell-dom --rich-composer --helper-draft-transition --helper-trace`。Plan在预览期间保留原草稿且零主发送，编辑的第二阶段、首次完整原生投递、检查点回执和结束完整通过；Loop拒绝非法complete、新票据第二次判断、唯一一次主续发及下轮缺少精确MCP证明时安全暂停完整通过。两个模式的原主窗口实际闭合shadow DOM悬停验证正确的辅助种类、尝试数、已送达、已准备/绑定、剩余秒数与无票据/地址泄露。两个fixture依次执行，不在实际登录浏览器运行。
- 最终dist隔离Chromium session 5821 exit 0：`--helper-owner-routes --helper-control-mode --helper-hash-bootstrap --helper-mode=modern --shell-dom --rich-composer --helper-draft-transition --helper-trace --background-only --rendering --result-delivery-retry --idle-edge`。Goal原生首发不改写、真实后台标签、流式/工具忙禁止判断、无回复操作栏20秒终态、富文本输入重挂载、原生回执、缺临时标志补证及原窗口trace均通过。641字符fenced JSON注入首次journal失败后同一结果请求2次、只新增1条真实主续发；第二轮完整上下文、独立复核相同冻结资料、返回Chat及完成badge、渲染租约/丢弃设置恢复和另一会话导航撤权全部通过。以上三模式均为拦截网络的独立合成页面与模拟模型；未获得真实已登录站点兼容证据。

## v0.6.1 — CoS 原生临时会话所有权合同（2026-11-29）

- 现场反馈为“临时会话地址离开已授权生命周期”，原生主回复已经归档。只据该断点不能确定真实站点具体URL变化。对照CoS源码（见迁移对照§15），旧前后台两套URL迁移判断替换为共享的原始document/真实Send许可与回执/首个原生会话ID合同；导航事件和旧MessageSender仅为提示，实际tab和原文档核验为准。普通query/hash规范化、短暂标志缺失及同文档无路由等待均不重发；实际变更目标ID、原文档替换或明确关闭模式仍拒绝。
- 旧源码新增回归 session 97639 exit 1，CoS兼容的非UUID会话ID被旧代码判失败；修复后加入过时事件、同ID大小写规范化和标志暂失，以及明确模式关闭/替换document/未知模式不得返回结果。旧0.6.0产物的完整浏览器探针 session 19203 exit 1，未在限时内匹配预期失败状态，不能作为现场复现通过证据。
- 新源码模拟Chromium session 82632 exit 0：双启动标记仅保留hash、根路径→大写连续hex ID→无模式标志→临时根路径→相同小写ID恢复；后台完整两轮及独立复核成功。session 70347 exit 0：最后URL缺失模式参数但有可见原生临时控件与同一发送回执，641字符fenced JSON首次journal拒绝、同一结果请求2次、主窗口仅一次续发；独立复核、完成、后台不抢焦点和渲染保护释放均成功。测试为隔离的合成DOM/模型，不访问实际ChatGPT账户或网络。
- 最终JS全套 session 76779 exit 0，95/95；ExtensionOnly构建 session 28580 exit 0，实际加载目录manifest 0.6.1，17/17源码与产物SHA256一致。旧任务票据不跨扩展重载恢复；新版悬停诊断显示运行版本和身份等待状态。未升级Runtime/Native Host，未重新加载真实浏览器，仅构建产物。真实登录站点仍待验收。
- 最终实际加载产物隔离Chromium session 33318 exit 0（`--helper-owner-routes --helper-control-mode --helper-hash-bootstrap --helper-mode=modern --background-only --rendering --shell-dom --helper-draft-transition --rich-composer --result-delivery-retry --idle-edge`）：额外覆盖无回复操作栏、原生生成→语音空闲的20秒稳定终态，更新后真实标签不抢焦点，辅助地址变动和缺标志正向补证，641字符结果事务首次失败重试两次请求而仅一次主原生续发，全部两轮上下文、独立完成复核、完成badge和全部渲染租约释放通过。

## v0.6.0 — Finish 正式申报、Runtime/Host及原生轮次证据（2026-11-29）

- 参考 CoS `src/main/session/finish.ts:38–215` 与 `src/shared/finish.ts:6–12` 的结束前申报、原会话/轮次、人工优先原则，独立注册 `runtime.browser_finish` 到现有稳定broker。仅实际可信会话的 `capability_invoke` 中间件上下文能记录有界申报；Host只读核验Call ID、唯一合法申报位于唯一正常起止事件之间、当前实例及会话，缺失或错误申报不生成Finish正向证据。声明的数量不是检查结果的机器证明，也不授予发送或完成权限。
- 浏览器沿用Apps组件回执及原生用户/助手身份确认；只冻结原轮正向证据子集，辅助提示只得到去标识计数与状态。已知本轮未解决申报禁止complete，continue仍可按原合同执行、人工新消息优先。第二个独立判断使用同一冻结上下文，完成提交前再查迟到的不利申报并复核原期限。首发、8轮/60分钟和单轮5分钟不变。旧无回执环境兼容，不因缺证宣称成功。Plan只记录检查点，Loop保留原有精确门槛。
- Python源码隔离 session 19568 exit 0：16项测试及6个子测试通过（真实FastMCP中间件、EventStore/SQLite、Native Host源码；错上下文、错会话、旧实例、重复/非法申报均不形成Finish证明）。实际公开注册与broker调用的独立隔离 session 22560 exit 0：2/2，能力目录与实际 `capability_describe`、`capability_invoke` 均通过。
- 源码隔离Chromium session 43603 exit 0（`--source --finish-evidence --helper-mode=modern`）：模拟Native Host回执，经实际MV3、跨源Apps组件握手、原生消息归属、义务冻结、错误complete拦截，新人工指令再进入第二轮独立复核；两次核验同一上下文，恰好两次人工主消息、无额外自动发送，最后回Chat。
- 最终JS全套 session 57648 exit 0，93/93；包含合法/不利/重复/迟到Finish、同一冻结上下文、继续可用、无Call ID泄露，以及最终查看迟到证据期间越过5分钟期限不得完成。最终ExtensionOnly构建 session 32355 exit 0，manifest 0.6.0，17/17源码与加载产物SHA256一致。
- v0.6.0初始构建产物隔离Chromium组合 session 35170 exit 0：`session_binding_e2e.cjs` 验证本轮Finish及历史/跨轮/重复/移位/隐藏近邻用户/下一轮隔离；`--finish-evidence` 完整验证申报到义务；`--background-only --rendering --shell-dom --helper-mode=modern --helper-route-rewrite --helper-draft-transition --rich-composer --result-delivery-retry` 重跑v0.5.9后台续发与误投防护。641字符代码块遭一次journal拒绝，同一结果请求2次、主窗口只续发1次，真实原生消息匹配、独立完成复核、保护释放、后台不抢焦点及导航撤权通过。该组合开始后新增提交期限反例并重建，最终产物另做Finish专项验证。
- 最终构建产物隔离Chromium专项 session 82299 exit 0：`--finish-evidence --helper-mode=modern` 完整真实扩展消息流，模拟Host/网页/模型；未解决申报硬拦截、原生人工修正、冻结证据相同及无额外主消息通过。
- 本阶段只改配套Runtime、Native Host源码，未安装、重新冻结或重启生产进程，也未重新加载用户真实浏览器。旧Host不能提供新Finish申报；通用逐项机器验收、完整请求追踪、跨浏览器持久调度及真实登录现场验收仍需后续实现/交付。

## v0.5.9 — 合法辅助结果的提交确认与独立清理（2026-11-29）

- 用户报告v0.5.8仍出现辅助会话已生成合法continue JSON但主会话未续发。其reply长度641、完整JSON长度749，未超出已有协议限制。本次不改变提示词、自动发送权限、8轮/60分钟及每轮辅助判断5分钟上限。尚无新现场地址/断点证据，不断言本次发现是现场唯一根因。
- 对照CoS参考`extension/content.js:14412–14453`与`src/main/bridge.ts:3659–3663`的同文档身份、可重复确认及独立retire语义。先加入故障注入单元测试，旧源码session 39183 exit 1（0/3）：journal拒绝前已关闭辅助页、来源临时核验失败永久报错、辅助清理阻塞主队列均可复现。
- 修复：结果摘要绑定原辅助文档、原生稳定回复及票据；提交前定向复验，先journal确认再独立清理，不占用串行事务主队列。相同结果ACK可重复查询，错票据、替换文档、修改正文及已花费的发送许可不可重放。传输失败和暂时的主来源不可核验保留同一判断直至原期限；同文档旧地址竞态只允许重查当前地址，不接受旧地址的结果或变更已绑定的会话ID。只允许原有临时生命周期，不扩大授权；启用已有loading/complete事件处理，不将无法取得文档证明视为许可。新增结果提交等待和来源核验中状态。
- 最终JS单元session 8727 exit 0，91/91；包含上述三条旧版失败回归、同一结果ACK、有效摘要和原生文档复验、旧地址在途结果、准备许可拒绝重查且不重复点击、已有导航/人工修正/停止/真实回执/完成复核等回归。
- 源码隔离Chromium session 3255 exit 0（`--source --background-only --shell-dom --helper-mode=modern --helper-route-rewrite --rich-composer --idle-edge --result-delivery-retry`）：故意第一次候选结果journal拒绝，641字符中文代码块原辅助页仍可用、同一结果提交请求2次、主窗口只新增一条正文完全匹配的原生续发；第二轮上下文、独立Finish复核及Chat完成、无其他窗口误发/抢占均通过。此运行启动后又补充了旧地址在途竞态单元测试及最终导航处理，最终产物另验。
- ExtensionOnly构建session 29501 exit 0，实际加载目录`browser_extension/dist/extension`，manifest 0.5.9，17/17 SHA256与源码相符。未修改或重启生产Native Host、Runtime、Desktop、CoS、凭据及用户授权；未访问真实ChatGPT页面，全部浏览器验证均在隔离生成页面与模拟模型中进行。
- 最终产物隔离Chromium session 23688 exit 0（`--background-only --rendering --shell-dom --helper-mode=modern --helper-route-rewrite --helper-draft-transition --rich-composer --result-delivery-retry`）。真实扩展进程中故意一次journal失败，同一长中文代码块结果请求2次且主消息恰好1次、精确正文和原生receipt通过；临时地址规范化、输入重挂载、渲染保护跟随原始文档、完整第二轮、独立复核、Chat完成badge、后台不抢焦点、不误发、保护及discardability恢复、真实导航撤权全通过。未执行生产浏览器reload。

## v0.5.8 — Finish 第一阶段：独立完成义务与候选验收复核（2026-11-29）

- 本轮迁移基于用户授权CoS参考克隆：`src/main/session/finish.ts:38–215`、`src/shared/finish.ts:6–12`。Finish申报、固定当前来源、人工优先、原有出站流程、未核验hold是可迁移的设计；CoS自身的finish申报亦不是任务完成的实际证明。此轮实现浏览器侧义务及复核基础，不复制CoS源代码、不新增MCP工具入口、不读私有页面状态。
- 新完成义务账本与现有租约一次session RAM事务提交，独立保留任务目标、当前实际确认的人工指令、明确确认的Plan阶段、已观察原生回复轮数及上下文指纹。最多24条，闲置记录按最旧优先清理并控制合计文本约150万字符，活跃义务不因清理被驱逐；无额外助手正文、历史正文、本地/同步持久存储。人工停止释放全部发送授权，原文档“待办”显式查看，不恢复工作；其他tab、doc、route或已完成记录不可借此读取任务范围。跨浏览器重启恢复仍未实现。
- Goal首次complete只能进入候选复核状态；新的临时会话使用独立票据和相同原始上下文承诺、冻结长度预算及完全相同的有界资料选择，验收提示强调具体要求、未完成事项和实际证据。复核continue沿原一次性outbox续发，blocked或资料遗漏不得结束，复核complete还需原主文档、同一原生回复、无已知忙及用户草稿，并提交completion事务。两次辅助判断共用原5分钟时间预算、原8轮/60分钟、人工新输入优先；不修改Goal首发文本。两次模型判断仍不是机器独立验证工具/代码结果，Plan全部回复观察完亦不代表验收，Loop持续义务不能complete，Chat不自动开启。
- 源码JS与最终构建session 5195 exit 0，86/86 JS；覆盖一次complete不可结束、复核新票据/continue/blocked、上下文和所有权冲突、原总判断期限、人工修正、保存失败回滚、服务worker恢复时保留待办却不恢复授权、其他文档/标签拒绝读取、冻结提示预算和记录数量/文本大小。最终产物17/17 SHA256一致，manifest 0.5.8，ExtensionOnly。
- 源码隔离Chromium session 43032 exit 0，完整后台Goal两个主轮及第三个临时复核会话：原生草稿、送达和同文档新URL、实际一次续发、同源复核、Chat完成状态和实际debugger保护释放通过。该测试后补充待办UI及提示预算/留存文本边界，终版JS另作上述验证。
- 源码隔离Chromium session 31521 exit 0（--goal-human-steer --shell-dom --helper-mode=modern --rich-composer）：blocked之后真实人工新指令、本轮上下文、复核后完成、原生Stop解除Goal锁定、待办UI从原文档读取任务且无发送租约通过。产物隔离Chromium session 66196 exit 0（--background-only --rendering --shell-dom --helper-mode=modern --helper-route-rewrite --helper-draft-transition --rich-composer --idle-edge）：无回复操作栏的主/辅助页完整两轮和独立复核、未抢占后台标签、保护释放、导航撤权通过。Plan、Loop产物回归session 67039 exit 0：规划及完整首发/检查点、Loop拒绝complete后新票据重判、单次续发与缺少精确MCP回执暂停。
- 最终产物隔离Chromium session 80464 exit 0（--finish-reject --shell-dom --helper-mode=modern --helper-route-rewrite --rich-composer）：fixture故意使首次判断返回complete而独立复核返回continue，验证主窗口不退出Goal且真实原生续发恰好一次，随后显式停止释放发送授权。此项使用最终86项JS已通过的0.5.8构建。
- 生产Native Host、Runtime、Desktop、用户授权/配对未改，未访问实际ChatGPT页面；网页及模型结果全部为隔离受控fixture，真实登录/模型行为需实际验收。正式MCP Finish notice、可核查逐项实际验收证据与精确请求/轮次关联、多任务持久调度及跨浏览器重启授权恢复仍是下一迁移阶段。

## v0.5.7 — 已生成辅助结果的同文档地址规范化（2026-11-29）

- 真实用户反馈：Goal第1轮已经归档正文699字符，临时会话产生合法同票据continue JSON，主窗口报告“临时判断失败·可发送新指令”，悬停断点“临时模式或页面归属改变”。没有读取生产ChatGPT页面，不能确定真实现场具体地址或控制项变化。对照先前与本轮已读CoS参考扩展background.js 4731–4735：发送后原生临时会话URL移除任务marker；旧PLA只允许一次精确根到最终URL且对独立loading事件直接失败。
- 新合成页面回归以实际原生发送后无marker临时根路径→同文档临时聊天ID→同ID查询/hash规范化为输入。旧v0.5.6产物session 26765 exit 0（--old-route-probe），观察合法continue JSON已经生成、主窗口处于判断失败且只有原首条发送，复现此类故障。
- 统一页面与worker地址迁移函数，严格仅在已消费发送许可后，允许同一原文档在temporary-chat=true语义内进行前述单向迁移。真实URL候选、loading及原doc证明分离；无marker页不能领取输入，另一个documentId、另一临时聊天ID、普通会话、未发先导航均不能承接源任务。对允许的临时加载延迟结果确认，不重放实际发送；原doc不可证明则撤销。结果提交前仍需原生新用户回执和终态及票据JSON核验；真实用户干预仍有效。诊断细分地址变更、文档丢失、丢弃、模式关闭与发送状态。渲染保护在验证相同票据的新地址后原地更新，不扩大目标权限；失去文档或用户取消仍释放。
- 初次新版源码Chromium session 34545 发现回执已接受但渲染保护仍绑定旧URL的联动回归，exit 1。修复即时同文档rebind及渲染租约移交后，最终JS session 26212 exit 0，81/81；覆盖多次URL规范化、独立loading、原文档丢失、错误模式/ID、未发送前变化、错误文档提交以及原文档撤销、保护迁移/负例。
- 最终源码隔离Chromium session 27531 exit 0（--source --background-only --rendering --shell-dom --helper-mode=modern --helper-route-rewrite --helper-draft-transition --rich-composer）完整两轮Goal：用户原文不改、流式不提前判断、临时页真实原生投递、准确回执、地址规范化后保护仍在、合法continue自动续发、第二轮完整上下文、complete回Chat、后台不抢占及保护释放通过。最终产物ExtensionOnly session 68167，manifest 0.5.7，17/17 SHA256一致。未部署或重启生产Runtime/Host，未新增权限、未访问真实ChatGPT内容。
- 最终产物隔离Chromium session 48505 exit 0（--background-only --rendering --shell-dom --helper-mode=modern --helper-route-rewrite --helper-draft-transition --rich-composer --idle-edge）：主会话及辅助页均无回复操作栏，观察原生Stop→语音空闲20秒稳定、完整两轮实际原生投递与回执、continue可见续发、第二轮上下文、complete切回Chat、后台标签不抢占、渲染保护释放全部通过。对应用户截图的无回复操作栏路径；网页及模型为模拟，不是生产ChatGPT验收。
- 最终产物 Plan（session 68167）与 Loop（session 15120）均exit 0，使用同一地址规范化、富文本原生编辑器及新临时页：Plan规划、修改、完整首发和检查点完成；Loop真实首发、禁止complete的新票据重判、恰好一次续发、缺少真实MCP证明时暂停。

## v0.5.6 — 带原生组件回执的精确 MCP 调用归属（2026-11-29）

- 延续 §11 对 CoS `src/main/mcp/inbound.ts:5–16,81–91`、`src/main/mcp/kernel.ts:469–482,763–775` 的读取结果：真实请求入口与网页消息需双侧身份。PLA 当前不能核验任意站点 request_id，因此未追加单侧HTTP头采集、未读私有页面模型、未猜测时间归属。独立利用已存在的真实Apps回执和 Runtime call_id，范围限定为 `capability_invoke`、`diagnose_client` 的实际组件支持调用。
- Runtime只在正常返回路径为隐式UI回执附加随机call_id（工具可返回业务失败，因此不是成功证明）。Native Host只读核对当前实例、注册会话、唯一开始/正常终止、指纹、会话号、序列及时间；旧回执或精确调用证据缺失仍保留原会话级匹配能力。调用证据仅通过成功验证的widget回执事务传给原隔离脚本，无正文/参数/结果、无普通活动投影泄露。页面原生组件位置、唯一公开用户/助手ID及原始挂载归属均需一致，当前可见用户轮只显示正向已核验子集，去重、跨轮冲突撤销、隐藏近邻用户及重绘错位拒绝；导航/禁用/重绑清除文档RAM。本功能不决定工具空闲、授权、Goal完成或续发，不保证未渲染消息的完整性。
- Python源码测试 session 28659 exit 0，14/14（真实FastMCP调用、实际EventStore/SQLite、Native Host源码；旧回执、错误Runtime实例、跨会话/缺失/失败/重复结束事件均不授予调用证明；其余Host及模式测试通过）。JS单元 session 59664 exit 0，78/78；源码隔离浏览器配对测试同session通过。
- ExtensionOnly初建及布局 session 72023 exit 0，21项布局和原生输入保存/模式隔离等通过。最终build session 9138 exit 0，manifest 0.5.6，17/17 源码/产物SHA256一致；同session最终隔离Chromium配对及原生轮次关联通过（模拟Host/受控原生消息）。追加实际输入区无障碍树正向计数/新轮清除验证，最终产物 session 19543 exit 0，亦覆盖移动/隐藏/标识缺失、重复、历史及冲突。
- 旧已打包Native Host兼容性 session 9138 exit 0（`runtime_restart_e2e.cjs --widget-pairing`）：实际隔离Runtime源码、真实MCP、真正Native Messaging，以测试专属注册项及人工模拟ChatGPT页面验证20项全部true，包括成功/失败/运行任务、自动配对、会话隔离、实际旧Host连接、测试Runtime停止/重启恢复及无重放、Native端口释放/重开、测试扩展卸载后MCP独立可用。此回归不是新的Host二进制端到端核验；新增Host源码的准确证明已通过Python测试，新浏览器投影用模拟Host独立测试。
- 未改动CoS、未重新打包/安装生产Runtime/Native Host、未重启生产进程、无新权限或配置变更。新增精确证据须部署配套新Runtime与Native Host才会真实显示，旧版只继续会话级语义。实际ChatGPT的组件是否在公开可识别消息行内留待现场验收；无任意request_id全量逐轮追踪、无内部子工具计数保证。

## v0.5.5 — 忙会话 Plan 排队（2026-11-29）

- 用户重新授权参考克隆，已实际读取 CoS `src/renderer/chat.ts` 3554–3671、`src/main/session/input.ts` 950–987、`src/main/session/finish.ts` 82–149、`src/main/mcp/inbound.ts` 5–16/81–91 与 `src/main/goal.ts` 2261–2283。按其忙会话规划与用户优先的契约独立实现；未复制源码、未改变 CoS。CoS精确MCP归属依赖HTTP与私有页面消息request_id双侧对应；现有PLA回执只证明会话，未伪造逐轮归属。见 COS_PARITY_ROADMAP.md §11。
- 已建立的忙会话可使用唯一可写原生草稿生成计划、编辑、确认排队。旧轮只保留本地终态核验，不送给规划助手。等同一用户行、最新助手回复正文、原生Stop结束及工具稳定，8秒操作栏或20秒明确空闲Send候选；已知本地忙、恢复生成、证据变化重置。准备/许可/点击都复查边界；只发送一次完整原任务与计划，后续仍走真实回执和检查点。编辑新草稿、人工取消和真实导航撤销；单文档单计划队列、现有时限保持不变。
- JS最终全套 session 79617 exit 0，78/78。新增等待8/20秒、恢复生成、忙状态、原始上下文隔离、取消/改稿/换源、许可不重放及已领取许可后再次变化的三个测试。原有单元回归全部通过。
- 源码隔离Chromium session 52273 exit 0（--source --plan-queue --source-spa --rendering --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer），忙会话规划助手仅收新草稿、预览编辑、排队、再次生成、单次开场及检查点完成。后续加强最终许可和mutation重查后，产物复测见下项。
- ExtensionOnly session 35592 exit 0，manifest 0.5.5，17/17 文件 SHA256一致。最终产物 session 49949 exit 0：人工改稿撤销旧计划且保留新草稿；有回复操作栏的完整忙会话队列全部通过。隔离页面/模型，不代表真实ChatGPT已验收。未修改/重启生产Runtime、Native Host或用户配置，无新增权限。
- 最终产物 session 78076 exit 0：--plan-queue --idle-edge（旧轮无回复操作栏、有Stop→Send明确边界；助手无操作栏亦使用原有idle-edge合同），以及 --plan-only（正常空闲规划）。两者均执行完整任务首发及后续检查点，结束后租约正确释放；忙会话恢复生成重置等待。
- 最终产物 session 1576 exit 0：session_binding_e2e.cjs（模拟Host和Apps回执，准确后台绑定、SPA文档、旧frame/错route/冲突/临时聊天拒绝、待完成工具状态），随后两轮Goal（历史授权、原生首发、同文档临时路由、真实浏览器发送/回执、严格判断、后台续发不抢占、complete回Chat、保护释放）。均为隔离网页/模型。
- 最终产物 Loop session 74746 exit 0：--loop-only --source-spa --rendering --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer。原生首发回执、非法complete重新判断、一次续发、缺少实际MCP精确证据时暂停，均通过。模拟网页和模型；本轮未重跑生产相关Native Host测试，v0.5.4已有真实隔离Runtime集成报告。

## v0.5.4 — 三模式共用工具会话身份与辅助预算（2026-11-29）

- 依据此前 CoS 2.1.55 源码审计（COS_PARITY_ROADMAP.md §10），统一 normal route 摘要、实际标签与准确顶层 documentId 核验；普通工具监控、Apps回执配对、主动匹配与三模式共用。被动回执及已点击发送后的匹配观察不再因后台而失效；拒绝旧frame、身份冲突、非原文档、临时聊天的持久绑定。不复制CoS内部页面或网络协议；当前参考克隆不在批准根目录，未直接移植代码。复用既有Host只读投影同步待完成MCP状态，仍是会话范围而非任意实际工具逐轮计数。Loop的既有真实nonce报告门槛不变。
- 辅助长度预算默认24000，真实送达、原辅助文档仍可核验、完全未答且5分钟超时才学习实际长度60%（16000下限，7天失效），只持久化额度及有效期。明确取消、部分输出、送达不确定、错误文档不学习。保留原始目标和最新轮；旧完整轮及旧参考可有标记地省略。共享已送达、流式、稳定/最终JSON核验状态；部分输出不授权续发。8轮/60分钟、默认模型及既有历史授权不变。
- JS全套 session 6467，exit 0，75/75。包括新共享身份与SPA导航竞态、重复绑定、pending_tools安全投影、长度学习与有效期/遗漏、真实送达未答/取消/partial/错误文档反例、原有模式及出站事务。长度学习的超时采用受控时钟单元测试。
- 实际隔离Chromium新 session_binding_e2e.cjs 首次 session 95804 发现 fixture 的CDP执行上下文选择错误（根frame取错）；修正fixture根frame选择后 session 62264 exit 0。最终产物复测 session 16431 exit 0：后台Apps回执及不激活标签、错origin与旧frame拒绝、SPA原文档新route回查、重复归属冲突、临时聊天排除、会话级pending工具投影。工具宿主及模型为受控替身。
- ExtensionOnly 构建 session 48974 exit 0；D:\AI_Tools\plus-local-agent\browser_extension\dist\extension，manifest 0.5.4，17/17 文件 SHA256 与源码一致。无新增权限、无生产Runtime/Native Host安装或重启、无用户配置变化。
- 最终产物两轮Goal session 16431 exit 0（--source-spa --goal-prior-context --background-only --rendering --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer）。真实浏览器原生编辑/回执、同文档源及辅助路由、历史参考、第二轮有序上下文、可见原生续发、自动完成/切回Chat、未抢占其他标签、准确debugger租约释放均通过。模型答复及网页为隔离模拟，不构成真实ChatGPT已验收。
- 最终产物 Plan/Loop session 83510 exit 0（--source-spa --plan-only / --loop-only --rendering --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer）：Plan预览编辑、完整原始任务和阶段检查点、真实原生送达及完成；Loop原生启动、非法complete fresh-ticket重问、恰好一次续发、缺少实际工具证明明确暂停。均为隔离浏览器与模拟模型。
- 真实隔离Runtime、现有Native Host、真实MCP及实际Chromium（模拟ChatGPT宿主页面）`node browser_extension/tests/runtime_restart_e2e.cjs --widget-pairing` session 84893 exit 0，20项报告均为true。包含真实成功/失败工具、真实运行任务、Apps自动绑定、旧frame拒绝、不同MCP身份隔离、Runtime离线清空、测试进程重启不重放及配对保留、重启后新任务、Native端口释放/重开、测试扩展卸载后MCP独立可用。仅测试专属进程、数据目录及唯一Native Host注册名，未重启生产Runtime或改变生产配置。实际登录ChatGPT是否会交付真实Apps回执仍待现场确认；不证明任意工具逐轮归属。

## v0.5.3 — CoS 路线的辅助任务准备与原生投递生命周期（2026-11-29）

- 用户要求仿照 CoS 重构而非继续逐个补丁。依据已完成的 2.1.55 源码审计（详见 COS_PARITY_ROADMAP.md），独立 helper 页面适配与任务准备、领取、写入、许可、确认送达和最终产物的职责。参考克隆本轮不在当前获准文件根内，未改动或绕行访问。未复制私有页面状态、内部协议或 UI。
- 新 `helper_page.js` 统一临时模式、介绍、账户通知、公开模型控件和原生编辑器就绪检查。后台先准备准确文档，返回原生默认模型策略而非正文；领取前实时 tabs.get、源工作流核验及精准文档回查；一次领取后清空后台 prompt。领取后但尚未输入时允许最多15秒重新准备；写入后继续在统一 D.submit 内等待公开模型状态稳定，原生草稿和一次发送许可保持既有合同。Goal/Plan/Loop 共用准备和投递状态投影。原生默认模型不作自动切换；公开页面稳定不能证明账户身份，也未复现真实账户异常根因。
- 最终 JS 全套 session 72690、exit 0，69/69。新增准备协议测试覆盖未准备、错误文档、实时就绪证据否决、合法一次领取、清除后台正文等。隔离实际 Chromium 源码 session 89757、exit 0（--source --source-spa --model-initialization --rendering --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer）：在领取前、领取后写入前及写入后分别重新初始化模型控件，确认正文待领、草稿为空、实际草稿等待发送三种不同状态，无提前发送，稳定但禁用的原生默认模型合法，不点击模型控件，最终恰好一次辅助原生发送及一次主续发。初版 Plan 源码 session 53726、exit 0（预览编辑、完整原始任务首发、检查点回执、完成）。
- 隔离源码账户回归 session 38789、exit 0：before_claim、after_receipt 两种时点原生错误通知均明确暂停，禁止重发和续发，清理旧保护与授权且保留辅助页。实际账户错误根因及登录恢复未验收。
- ExtensionOnly 构建 session 77933、exit 0，D:\AI_Tools\plus-local-agent\browser_extension\dist\extension，manifest 0.5.3，16/16 源码/产物 SHA256 一致。无新增权限、无修改/重启 Runtime、Native Host、CoS、用户配置或凭据；原生登录页面未访问。隔离页面与模型均合成，不能视为生产 ChatGPT 通过。
- 最终产物 Goal session 63607、exit 0（--source-spa --goal-prior-context --background-only --rendering --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer）：同文档源路由、原生首发、流式/背景观察、编辑器重挂载、临时模式及介绍、草稿送达、临时路由迁移、历史参考与第二轮完整上下文、实际原生续发、complete 切回Chat、独立标签隔离、渲染保护释放与真实导航撤销全部通过。
- 最终产物 Plan/Loop session 48634、exit 0（--source-spa --plan-only / --loop-only --rendering --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer）：Plan 临时规划、预览编辑、保持原始目标、完整开场和阶段检查点真实送达并完成；Loop 原生启动回执、禁止complete后使用新票据重问、恰好一次原生续发、缺少真实MCP证明时明确暂停。均为隔离模拟ChatGPT及模型响应。

## v0.5.2 — 临时会话账户状态异常（2026-11-29）

- 用户报告临时窗口原生提示“你的账户已切换。请重新发送消息”。该提示无法证明用户真实更换账户或确定站点会话失效的根因；现有代码对可见错误的分类不明确。只读搜索CoS参考源码未发现该具体提示的专门恢复逻辑；未访问生产登录页面、Cookie、账户或内部请求。
- 专用helper检查明确原生中英文账户切换提示：语义alert/status/对话框及精确可见叶文本fallback，排除用户输入、引用正文、隐藏节点；识别后锁存异常。覆盖领取前、领取后、输入与许可等待、点击后、回执及结果提交前。后台清空尚未领取的提示并标记account_changed、拒绝旧票据及续发；源Goal/Plan/Loop终止旧授权，释放保护，保留helper，不重发、不自动刷新/登录或切换身份。用户确认账户/工作区正常后重新启用。未修改60分钟、轮数、目标/历史授权、正常判断规则。
- JS四套session 5412、exit 0，68/68；新增四种票据阶段异常终止、任意账户数据不进入诊断、跨tab错误拒绝、原生许可及旧结果禁止、Goal/Plan撤销合同。隔离Chromium session 38354、exit 0：before_claim、before_send（含富文本）；session 65041、exit 0：after_send、after_receipt（精确回执后出现错误但未确认最终判断）。分别核验0或1次预期原生点击，主会话仅首次用户消息；无自动重试/续发，旧租约与渲染保护释放，故障临时页保留。以上使用受控模拟通知及模型，并非实际账户状态复现。
- ExtensionOnly构建 session 62411、exit 0，manifest 0.5.2，15/15源码产物SHA256一致。最终产物隔离Plan回归 session 23861、exit 0（--source-spa --plan-only --helper-account-error=hidden --rendering --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer）：隐藏同句通知、用户指令引用此错误文本均未误触发，正常规划、编辑、原生投递、检查点完成。站点登录状态恢复仍需实际用户核对；无新增权限、Runtime、Host、CoS或账户设置改动。

## v0.5.1 — 同文档 SPA 主会话启动核验（2026-11-29）

- 用户现场截图：Goal 已暂停、窗口未就绪、最后阶段main、先前状态核验窗口、0秒、历史参考5条。旧版在启动请求处将多数拒绝合并为not_ready，无法从截图确定精确拒绝原因；不是临时会话投递失败。既有辅助页已处理Chrome在同文档history.pushState后MessageSender.url可能仍是旧地址，而主会话仍直接用该旧值计算路由。新增目标用例在0.5.0实际源代码失败（session 85286，exit 1，首次启动返回route）；另一用例证实旧版无法区分源标签待导航。未观察真实登录页面。
- 源标签地址来自Chrome tabs.get，校验当前路由及无待导航/丢弃，向明确原始documentId发送绑定实际URL、会话摘要、run、轮次的挑战，原文档必须核对location.href及当前运行，返回后重新检查标签。所有后续主请求仍要求原tab、doc、run及实际冻结地址；真正导航或刷新撤销。仅同一未推进启动可幂等确认，有限三次、1.8秒累计退避；不重新插入、点击或重复首条用户消息。悬停诊断新增有限窗口核验断点枚举；不含正文、URL、ID或底层错误文本。
- 最终JS四套 66/66，session 54123、exit 0：新增SPA成功、旧地址/其他来源/替换文档/待导航拒绝、同一启动幂等确认、丢失启动ACK不重新发送、失败原因白名单；原有会话保护、回执、三模式和60分钟测试均通过。
- 隔离Chromium源代码双轮Goal session 84078、exit 0（--source --source-spa --goal-prior-context --background-only --rendering --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer --idle-edge）：从另一会话URL在原文档内pushState至目标，未刷新；原生首条不改写，实际debugger及防丢弃保护，后台生成/稳定结束、两次专用临时会话输入/精确原生回执/路由迁移、JSON续发一次、两轮历史和来源、完成回Chat、恢复原丢弃属性、不切换或写入其他标签、真实主会话导航撤销下一租约均通过。修复了原计时回归以刷新规避同文档地址问题的测试步骤；session 83208、exit 0，原文档内切换后计时重新开始、Goal锁定和停止冻结。
- 同一SPA切换后的Plan源代码回归 session 15343、exit 0：临时会话规划、预览编辑、原任务完整提交、两个检查点及回执、完成释放。产物Loop回归 session 69385、exit 0：首次原生回执、禁止complete后新ticket重问、单次主续发、缺少真实MCP证明时暂停。均为合成隔离站点及模型响应，不声称真实登录模型或生产Host通过。
- ExtensionOnly构建 session 77677、exit 0，D:\AI_Tools\plus-local-agent\browser_extension\dist\extension，manifest 0.5.1，15/15源/产物SHA256一致。无新增权限、无改动Runtime、Host、CoS、用户配置或凭据。

## v0.5.0 — CoS 路线三模式驱动与原生投递事务（2026-11-29）

- 实际参考用户提供的CoS源码克隆（2.1.55、256e81b、MIT）：src/shared/goal.ts 的通用与专用判断策略，src/main/goal.ts 的helper/Plan/重复、Loop拒绝结束重问，src/main/session/input.ts 的任务输入队列及原生回执语义，src/renderer/chat.ts 的Plan预览。完整入口、差异、边界见 COS_PARITY_ROADMAP.md。未复制CoS私有页面模型或界面。
- R1：Worker序列化会话RAM journal，保存失败回滚；一次任务义务准备固定出站，发送许可先提交，原生新用户回执后消费并推进，最近8个回执ID防重放。Plan/Loop初始自动输入与之后续发共用事务；Goal首条仍完全原样由用户发送。明确发出后回执未确认不重复发送。真实人工新轮取代旧helper及未消费出站。
- R2：Plan独立临时规划助手、严格2–8阶段、全流程预览编辑删除/取消。确认后第一条提交全部原任务及流程，之后逐项验证检查点；所有合法原生回复后才结束队列，不声明独立验收。暂未实现忙会话排队、跨重启恢复及CoS finish检查点。
- R3：Goal独立可选目标与启动指令分离，源文档按聊天记忆、后台SHA-256承诺；已授权有限历史、真实输入来源及完整目标判断；要求单个fenced JSON（兼容严格纯JSON）；三次规范化相同最终答复且继续决定触发等待人工新指令，不把重复当任务完成。保留原生首发、人工修正优先、锁定Goal、时间及轮数。
- R4：Loop专门质量迭代策略，若严格有效票据的结果请求complete，在同一稳定源轮上开新helper重问，最多3次，源轮总计5分钟；不是主消息重放。自动轮次使用既有Native Host/Runtime的按会话和摘要查询，只读随机nonce报告校验，准备时报告不存在且匹配Runtime/空闲，完成后报告匹配且仍空闲方可下一轮；初次主动启动例外。此为精确报告调用，不冒充CoS任意工具逐轮记录器；真实生产Host、模型实际调用待验收。报告参数中的挑战从判断指令及助手文本中排除，Goal不需要配对。
- 最终JS全套 session 95885，62/62、exit 0。含新Plan确认、冻结/许可/回执、journal保存失败/恢复、三轮重复、独立目标篡改、同源重问三次、Loop报告精确会话/Runtime/空闲、错误证据拒绝。新增VM投影用例首次比较跨realm数组原型失败（19521），转换为普通JSON结构后通过；未更改产品以绕过故障。
- 隔离实际Chromium源代码测试：session 8447，exit 0（--goal-prior-context --background-only --rendering --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer --idle-edge），两轮Goal、先前P35/P36任务参考、原生首条不改写、现代临时模式/富文本/原生回执/同文档新路由、后台渲染及其他标签隔离、complete和释放；session 70332，exit 0（--plan-only --rendering --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer），规划、原稿不变、预览编辑、全任务首条、检查点真实送达及完成；session 76377，exit 0（--loop-only 同现代/富文本参数），首次真实发送、禁止complete后换ticket、一条主续发、缺失真实MCP证据时暂停。上述均为受控合成模型及页面，不是生产ChatGPT实际登录验收。
- ExtensionOnly session 32170，exit 0，D:\AI_Tools\plus-local-agent\browser_extension\dist\extension 版本0.5.0，15个全部源码/产物文件SHA256一致。产物DOM/原生输入/布局 session 3319，exit 0：32个DOM结果字段、12种输入与回执用例（8拒绝）、21/21布局。无新增权限，无修改CoS、Runtime、Native Host、用户配置或账户凭据。
- 最终产物隔离Chromium session 4553，exit 0（--goal-saved-objective --goal-human-steer --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer --idle-edge）：显式设置独立目标不发送，首条原生发送原样，保持Goal锁定、真实回执后临时用户行消失、正常blocked、人工新指令保留原目标及两条human来源、完成回Chat、原生Stop退出。最终产物旧结构全流程 session 74586，exit 0：两轮Goal、Plan预览取消保留原稿、Loop续发与停止、armed取消不自动发送、原生Enter及第二普通会话隔离。两者均隔离模拟站点/模型。
- 本次发布界限：未实现任意MCP调用的逐轮recorder（现有模式报告只可证明已匹配会话本轮挑战调用）、忙会话排队、正式finish检查点、跨浏览器重启持久恢复以及CoS超长提示自学习。后续继续见COS_PARITY_ROADMAP.md第8节；不可将隔离测试描述为实际登录模型判断准确率或生产Native Host兼容验收。

## v0.4.15 — Goal默认历史参考与整体目标判断（2026-11-29）

- 用户真实反馈：临时判断只得到“开始下一阶段”和P35的完整回复（报告413项回归通过，指出后续P36），返回complete。原有合同将本次开启后的首条直接当成原目标，缺少此前任务规划；阶段是否属于整体任务须结合真正的用户要求判断。用户明确授权默认读取当前会话相关历史。只读核对CoS 2.1.55 app.asar /out/main/index.js：2346–2375（当前目标及整体任务判据）、14686–14739（系统规则/原始请求/记录/尾部指示、预算）、15020–15038（已保存目标及对话来源）、15427–15447和15481–15575（首个人类请求、近期记录、自动来源及工具统计）。未访问实际登录页、未复制私有React/Fiber或内部网络接口。
- Goal启用确认默认包含历史许可；首条原生发送意图前快照同一已渲染主聊天的首条可见用户及近期消息，24条/10000字符/单条4000字符，明确省略/截断，过滤隐藏节点、控件、工具区、外部界面，只在源文档内存维护。未请求上传附件、未加载未渲染历史、未新增扩展权限。不读取其他会话；非Goal保持旧合同。历史角色是未认证的引用，不能据此增加权限，确认的当前human指令及其修正优先。后台验证形状/边界，启动时固定历史SHA-256承诺，判断时校验，领取辅助提示后不保留历史原文；任务结束清除。24000字符提示预算优先裁减历史参考并明确遗漏，再裁减本次旧轮；本次轮次遗漏仍硬拒绝complete。
- 提示明确分离启动指令、历史计划、已确认轮次、工具状态与决策要求。短指令可能承接完整多阶段计划，明确单阶段要求仍须尊重；有已授权剩余工作时继续，不因子任务结束而停止。历史不足且不能确认任务范围时不得仅凭局部完成断言整体完成。模型判断仍可能出错，不把合成回复当实际模型准确性验收。
- ExtensionOnly构建，6个变更扩展文件源/产物SHA256一致（session 37292，manifest 0.4.15）；55/55 JS测试和32个DOM结果字段通过（session 27702）。首次新增预算用例未实际超过24000字符，改用JSON转义字符验证预算裁减。首次组合E2E的模拟生成恢复使用旧文本覆盖了P35测试文本，已修正fixture；没有改写产品以绕开测试。
- 最终隔离实际Chromium扩展端到端组合（session 29596，exit 0，`--goal-prior-context --background-only --rendering --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer --idle-edge`）：源页已有P35/P36计划，启动“开始下一阶段”原样发送；P35完成后第一辅助页收到原计划及实际新回复，不含其他会话/流式残片；合成判断模型依据计划存在返回continue，扩展原生续发；第二判断保留同一历史参考和两轮有序正文/来源，合成complete后切Chat并释放浏览器渲染保护，不激活或写入其他标签。源会话导航撤销下一租约。随后21/21输入区布局回归通过。真实模型对语义目标的判断仍待用户使用验证；不改Runtime、Native Host、CoS、用户配置。

## v0.4.14 — 60分钟工作流上限与输入区任务计时（2026-11-29）

- 用户要求原10分钟等待时间延长为60分钟，并在输入区增加任务计时。实际窗口工作流此前另有前端30分钟总时限、后台30分钟最大租约年龄；三者同步设为60分钟。8轮、独立临时判断5分钟、3分钟失联回收及发送所有权合同不变；不改旧v0.3兼容引擎。
- 模式状态右侧新增紧凑计时器，复用WindowWorkflow起始时间与diagnostic最终耗时，原生首条Goal发送意图到精确确认之间不重置时间；人工接管继承原始时间。每秒按时间戳差刷新，停止/完成冻结，达到小时显示HH:MM:SS。普通Chat仅依据公开原生Stop与编辑区恢复观察单轮耗时，不读取消息正文或据此发消息/判定任务成功。导航清除计时，普通标签切换保留。工作流结束而原生仍在生成时不将其错认成另一项计时任务。
- ExtensionOnly构建及53/53 JS单测（session 79976）：原10分钟后不超时、45分钟主回复后仍可独立判断、59:59有效而60:00到期；后台定期心跳下同样存活至59:59并在60:00回收；共享计时格式、原生生成短暂变化、冻结、重置与抑制测试通过。初次合成浏览器计时测试从pushState不同会话直接启动Goal时触发现有严格sender.url归属拒绝（未更改归属合同）；保留导航清零断言并以新文档验证Goal。最终隔离Chromium计时测试及21项布局回归（session 6324，exit 0）通过：Chat生成/冻结、导航清零、Goal armed不计时/启动递增/停止冻结、模式锁定、原生输入布局及焦点、附件与遮挡保护。四个变动扩展文件源/产物SHA256核对一致，manifest 0.4.14。未修改CoS、Runtime、Native Host或用户配置，不宣称实际登录页面已验收。

## v0.4.13 — Goal锁定、人工接管及辅助blocked回传（2026-11-29）

- 用户真实反馈：普通点击输入框不应停止Goal，用户再次发送新指令要继续监控，不允许其他模式按钮覆盖已开启的Goal；真实临时会话已输出 `blocked` JSON，而主窗报告临时判断失败。输出说明已跨过临时模式、输入、发送和生成阶段；原票据、真实回执/结束及失败断点不能由截图单独证明，本轮没有访问实际登录浏览器。
- 旧content.js的pointerdown/input/beforeinput/paste等共享interrupt，点击输入框会撤销任务；现将编辑版本与停止授权分开。Goal开启/运行/待人工新指令锁定模式，原生停止生成及独立停止续发可退出。草稿/附件存在时不自动发送，人工新指令须原生精确回执。原run、起始时间、原目标和已归档历史保留，后台在源tab/doc/run核验和SHA-256前缀承诺检查后原子重置旧helper票据，其中人工轮次标记human；旧异步tick被替换的run对象立即隔离。人工未归档的先前回复不伪造为稳定结果，手动与自动轮次合计仍限制8轮、30分钟。blocked进入等待人工新指令，不是自动续发许可。
- 临时页只读点击不再撤销，真实编辑、改变会话的控件及未确认导航仍撤销。参考CoS content.js 13548–13630所记载的临时用户行消失现象，仅已经严格确认送达、空白专用helper、原文档、观察过Stop及唯一新助手的受限路径可保留送达证明；不接受其他当前用户或不同助手。主回复来源允许同一明确原生消息ID重挂载，仍核对原文、活动及终态。辅助格式/来源/结果提交/编辑/工具/原生状态错误分别诊断，严格ticket与单次许可不变。
- 隔离Chromium新流程（session 77649，exit 0，`--goal-human-steer --shell-dom --helper-mode=modern --helper-draft-transition --rich-composer --idle-edge`）：正常原生发送后点击输入框与三个其他模式不退出Goal；helper真实fixture原生送达已提交、用户点击只读助手正文、原生移除用户行，严格blocked结果进入“需要人工处理”；人工发送新指令使旧helper失效，同一租约到第二轮；新helper实际提示包含原目标、两个human来源及前轮已归档回复，complete回Chat；另启一轮验证原生Stop退出。站点和模型为合成fixture，不是实际登录验收。
- 最终ExtensionOnly构建（session 70052）49/49 JS测试、30个DOM结果字段、12个原生写入/回执场景全部通过；新增错误用户/助手及无既有回执反例，helper generating及已消费advance两种竞态下人工复位旧票据，背景承诺篡改/其他文档/未经核验均被拒绝。没有新增权限、修改CoS/Runtime/Native Host或用户数据。
- 同一产物再增加两个单测（session 48886，exit 0，51/51）：continue决策就绪但用户有草稿时不消费发送许可，清空后仍可正常续发；未归档首轮时的人工接管保留原目标与新指令，不虚构旧轮。原始未经接管的首轮仍须等于目标。
- 最终完整旧结构及后台现代富文本组合回归（session 70052，exit 0）：旧结构两轮Goal、Plan、Loop、原生Enter、锁定armed后显式停止、第二会话隔离通过；后台使用真实隔离Chromium扩展调试租约，现代临时介绍、草稿重挂载、路由去marker、富文本原生输入、无操作栏生成→语音终态，两轮自动续发和complete通过，未激活/发送至其他标签，防丢弃恢复及导航撤销通过。最后8关键文件源/产物SHA256均MATCH，产物manifest 0.4.13。

## v0.4.12 — 富文本输入、逻辑草稿与Markdown回执（2026-11-29）

- v0.4.11用户真实截图：Goal暂停，临时会话发送未确认，阶段judge，已观察原生生成→空闲，正文176字符，归档1轮，运行180秒；新增诊断指明“写入后草稿与原文不一致”。因此本轮不修改主回复识别或Send选择器，定位于已输入但发送前文本检查。没有访问实际登录页面，具体实际DOM差异仍未观测。
- 只读对照安装的CoS 2.1.55实际代码：chatgpt-dom.js 88–108（textContent 与段落/BR 读取分离）、867–923（草稿租约及受信用户编辑撤销、一次重新绑定）、2187（残留文本转义规整）、2648–2705（原生字面 HTML edit，拒绝不明草稿、确认selection，输入后对比）、content.js 843–867及910–927（sendText和自身bootstrap单层Markdown反转义）、14240–14344（写入、草稿保全、发送许可、送达）。源码注释记录了真实站点原生富文本段落转换和发送后硬换行/标点转义。CoS部分比较删除全部空白，也使用站点私有literalPaste mark/请求身份；PLA不复制这些机制。
- 旧dist 0.4.11（session 54785）使用Chromium原生输入后转换为逻辑相同的P段落，innerText出现额外换行，零许可、零点击，明确draft_mismatch。新版将富编辑器的字面文本节点与BR通过一次原生insertHTML写入，textarea/plaintext-only使用insertText，确认真实selection。按逻辑段落/BR还原文本，或在底层非换行字符准确时使用原渲染比较；不全局剔除空白。正文、JSON字符串内空格、无法确认的草稿转义仍拒绝。已发送的应用自有Markdown编辑器回执允许一次明确的标点或硬换行反转义，用户首次原生Goal消息的匹配不变。空目标输入区的主聊天自动续发共享此适配器，已有非空Plan/Loop追加合同保持不变。
- ExtensionOnly、46/46 JS测试及26字段DOM合同（session 5239）通过；最终owned_draft_e2e（session 30780）12场景通过：富段落innerText不等但逻辑内容匹配，重挂载和唯一许可/点击；JSON原始数据中的双空格、制表、换行、引号、反斜杠路径和HTML字面文本经独立解析完整保留，单层Markdown回执通过，仅人为授权消息使用旧核验，文本修改拒绝；8个发送前否决条件零点击。增加细分断点、回执正文不符与未出现用户行区分，诊断不带正文。
- 隔离Chromium（session 91439第一条命令）主辅富文本段落、HTML输入、转义回执、无回复操作栏、现代临时介绍、草稿重挂载、去marker路由、后台调试渲染保护合并回归：两轮Goal完成；第一轮helper实际fixture原生点击并确认用户行，结果仅主会话续发，第二轮有序上下文，完成回Chat、释放渲染保护，未激活/写入其他标签。实际页面和模型是隔离fixture。
- 同一最终产物旧结构完整回归（session 91439第二条命令，整批exit 0）：两轮Goal、Plan单轮、Loop续发/停止、取消armed、原生Enter以及普通Chat/第二会话隔离全部通过。
- ExtensionOnly产物v0.4.12八关键文件SHA256与源码一致（session 27747，exit 0）；没有新增权限、修改CoS、Native Host、Runtime或用户数据。真实登录页面的完整投递与结果链仍需要实际验收。

## v0.4.11 — 原生草稿重挂载与唯一发送恢复（2026-11-29）

- 用户真实v0.4.10反馈临时会话已有文本但没有发送；主窗口截图为Goal已暂停、临时会话发送未确认、1/8，阶段judge、原生生成到空闲已观察、先前等待临时输入区、正文177字符、归档1轮、运行225秒。说明已跨过模式确认和文本插入，尚未确认实际发送；具体登录页断点未获取，不读取实际聊天页。
- 源码发现旧版在原生输入后仍要求欢迎页正向证据、固定编辑器节点及授权前后同一个Send按钮。新增隔离Chromium回归：输入使欢迎页消失、编辑器重挂载、600ms后出现精确语义Send。旧dist 0.4.10（session 80816）真实复现turns=0、remounts=1、chars=822、stage=send-unconfirmed。
- 新版仅对已由公开正向证据确认并领取的辅助页，允许同一根URL、无可信用户操作、无明确临时模式关闭、无其他消息/工具/弹窗条件下由一次原生插入产生的欢迎页消失。重新解析唯一可写编辑器、确认全部草稿等于原始期望；仅插入一次，不向新编辑器重插。等待最多15秒；精确语义Send识别，许可返回后重新核验完整草稿与当前唯一按钮，最多点击一次。不以execCommand返回值/原节点存在作为成功证明。原生新用户消息回执仍是结果前提，不确定时不重发。暂停诊断保留允许列表中的具体投递断点，不传草稿或正文。
- ExtensionOnly构建及JS单测46/46（session 19846）、原生DOM回归26字段通过。独立owned_draft_e2e验证许可期间编辑器和按钮均重挂载仍只有1次插入/1次许可/1次点击，插入后草稿变化、模式撤销、多个发送按钮、拒绝许可、许可后草稿变化、附件六个反例全部零点击。旧版主回复结束合同、源会话归属、辅助结果协议和回传路由合同保留。
- 完整辅助页反例（session 27431首个命令）：欢迎页消失且显式原生临时模式关闭时草稿仍在，但零发送；原主窗口只保留1条用户任务，暂停悬停实际显示“临时投递断点：临时模式或页面归属改变”。初次断言读取非交互跨度AX描述失败（session 21014），改为隔离fixture的实际title属性后验证通过。
- 同一最终构建完整两轮后台Goal（session 27431第二个命令，--background-only --rendering --shell-dom --helper-mode=modern --helper-draft-transition，exit 0）：旧版复现的欢迎消失/编辑器重挂载/延迟语义发送按钮场景取得真实fixture新用户消息，原生同文档临时路由去marker后调试保护跟随准确路由，严格结果回传产生唯一可见续发，第二轮有序账本、完成回Chat、释放原防丢弃保护；无其他活动标签被激活或发送，真实导航撤销新租约。站点/模型为隔离fixture，不是实际登录验收。
- 源码与dist八关键文件SHA256完全一致，manifest=0.4.11（session 56499）。未增加权限、未操作真实会话、未重启或修改Native Host/Runtime。

## v0.4.10 — 临时会话模式、原生投递与同文档回传（2026-11-28）

- 用户真实v0.4.9截图已观察生成到空闲、正文216字符、归档1轮、阶段judge，实际打开临时会话，但仍为“确认临时会话模式”。因此保留v0.4.9主回复结束判断，本轮定位于辅助页模式证据；没有读取用户实际页面，具体登录页DOM尚未确认。
- 只读参考实际安装CoS 2.1.55：chatgpt-dom.js 4365–4399（临时模式/介绍）、2638–2705（原生输入）、content.js 14199–14335（输入送达）、13548–13630（结果）、11475–11542（源窗口续发）、background.js 4690–4737（领取、回执、结果及发送后的临时路由），app.asar内/out/main/index.js 14686–14739及15007–15055（原目标与对话引用组成独立判断文本）。PLA保留已授权的新轮次账本和严格JSON协议，不复制私有Fiber、Cookie、内部API，不扩大权限。
- 新公开模式合同：原始专用标签和ticket、明确激活控制/旧checked图标或可见空页标题加隐私说明；隐藏图标、菜单、任意dialog、单独URL参数不足以确认。精确临时介绍至多处理一次，要求可见标题、不保存到历史说明、唯一Continue及源授权。输入前再次确认无原生消息和可见dialog，由共享DOM适配器拒绝非空草稿、附件或不明确发送控件。等待Send最多15秒；插入后完整draft比对，后台独立一次性发送许可，之后再核验并原生点击，30秒内需核验新用户消息。诊断分离介绍、输入、draft、原生回执和判断阶段。
- 旧dist 0.4.9在新空页/介绍隔离用例（session 93294）未点击介绍，6秒后turns=0、introClicks=0、waiting-temporary。新版早期测试发现fixture缺UTF-8 charset，介绍已消失但曲引号隐私说明乱码；修正隔离HTML编码后成功原生投递。
- 进一步隔离浏览器诊断（sessions 19361、32627）确认Chrome实际history.pushState会产生url+status=loading事件，且原内容脚本后续MessageSender.url仍为根URL，同一documentId不变。修复：只在一次send许可消费后允许根到唯一规范临时会话路由成为候选；同一原始documentId、实际tab URL及定向文档当前URL核验均一致才绑定；真实加载、其他路由、不同文档、重复发送仍拒绝。渲染租约跟随后续精确URL；关闭证明重复核验原文档URL、非活动、未固定、无待导航及未丢弃。
- 最终JS单测44/44，ExtensionOnly构建成功；隔离Chromium现代临时页完整后台Goal（session 4149，--background-only --rendering --helper-mode=modern）退出0：首次介绍、原生输入、同文档去marker的路由、实际新用户消息确认、仅传授权上下文、严格JSON形成恰好一次可见续发，第二轮有序上下文、complete回Chat、专用辅助页关闭及渲染租约释放，其他活动tab没有被激活或写入。模型/站点均为隔离fixture，不是登录ChatGPT。真实登录辅助会话的公开模式形态、编辑器兼容及输出仍需实际验收。
- 隔离Chromium反例（session 93663，前四个命令均退出0）：隐藏checked控件、未选中的临时会话菜单项、无关账号设置dialog均保持waiting-temporary且无输入/介绍点击；实际原生点击后渲染的用户行与预期不一致，准确停在发送未确认，不续发或完成。源和dist八关键文件SHA256一致、manifest版本0.4.10（session 28641）。Native Host/Runtime、权限、用户配置及Git提交均不变。
- 同一最终产物旧结构完整回归（session 93663，第五个命令，退出0）：两轮Goal、原生回执、Plan单轮、Loop续发及明确停止、取消armed不自动发送、原生Enter完成和普通Chat/第二标签隔离。
- 新结构组合回归（session 19246，--background-only --rendering --shell-dom --idle-edge --helper-mode=modern，退出0）：主辅均无回复操作栏，主会话曾见Stop到原生语音空闲；流式残片、工具仍忙、生成恢复均不提前判断；新临时页首次介绍及实际发送，去marker同文档临时路由与原生回执通过，真实隔离浏览器debugger保护跟随已核验的新URL；两轮Goal完成、回Chat、恢复防丢弃、释放保护、不激活或写入其他真实fixture tab。未访问登录页，站点和模型均模拟。

## v0.4.9 — 无回复操作栏时的生成→空闲终态候选（2026-11-28）

- 用户真实截图（v0.4.8）：等待原生结束信号1/8，最后阶段main、未找到本轮原生结束操作、已观察正文328字符、归档0轮、运行422秒，输入区可见语音模式按钮。故障位于本轮结束证据而非消息读取、配对或辅助会话投递。用户授权仅检查测试页DOM元数据；连接浏览器找到测试页，但站点访问策略拒绝页面读取，未读取正文，也未使用其他方式绕过。
- 只读参考本机CoS 2.1.55的chatgpt-dom.js约1058–1179、content.js约2498–2554、3335–3402行：原生Stop、复用主操作区、空闲控件和生成恢复检查。CoS有私有Fiber终态用于更强证据；PLA不复制该机制。新增公开DOM保守候选路径，仍保留明确的本轮回复动作路径（8秒稳定）。
- 无操作栏的备用路径：本次授权原生发送实际见过停止生成，确认同一新用户消息及非空新助手正文，唯一原生语音模式空闲控件（不是听写），无正在生成、审批、工具忙或草稿附件；同一回复、正文、活动及证据类型持续稳定20秒才归档。生成恢复重置观察窗口；归档后判断期间如重新生成或工具忙则撤销，不消费过期续发。主会话与临时判断共用合同。诊断增加生成已观测/原生空闲语音/回复动作布尔值。该候选是页面证据推断，不代表服务端绝对结束信号，无法保证站点不可见思考期间的空闲语义或未知原生控件兼容。
- 旧0.4.8 dist在新增无操作栏受控DOM用例中idleEdge=false，退出1；新版同一场景idleEdge=true。空正文反例断言修正为任何非settled状态均合格（空节点可能不再被识别为本轮助手），最终26字段全部断言通过。新增无生成目击、错问题、空正文、审批、听写、忙、生成恢复等反例。
- JS单测43/43及ExtensionOnly构建PASS（session 41176）；新idle-edge单测验证20秒稳定、再次生成重置计时、判断中恢复生成撤销。DOM与隔离Chromium新结构完整后台回归（session 60915，--background-only --rendering --shell-dom --idle-edge）退出0。主会话和辅助判断的新回复均无复制/评价操作栏；活跃流式残片和Stop消失但仍忙不启动判断；空闲途中再次生成后不提前判断。主回复稳定后创建专用临时页，真实fixture原生发送确认，正确送达目标和新回复，排除旧历史及流式残片；辅助回复完成后恰好一次可见续发，第二次判断收到两轮有序上下文及来源标记；判定完成回Chat并保留完成状态。实际其他tab活动身份未改变、无其他聊天发送，调试租约与原防丢弃设置正确恢复，导航撤销。布局21/21通过。上述为隔离Chromium、模拟站点和模型以及可见性事件回放，不是实际登录ChatGPT。
- 同一最终构建普通操作栏完整工作流回归（session 26938）13项PASS、退出0：两轮Goal、临时会话原生回执、Plan单轮、Loop续发及明确停止、取消armed、原生Enter及普通Chat/第二聊天隔离。
- 最终dist manifest 0.4.9，manifest、content、dom_adapter、window_workflow、temporary_judge、workflow_hub、judge_protocol、background八文件SHA256一致（session 26186）。无新增权限，未修改用户数据、生产Runtime/Native Host或运行中的真实浏览器标签。
- PENDING：真实登录站点的原生生成→空闲识别及辅助判断链路，需要重载扩展后用新Goal任务验证；若终态仍未确认，悬停状态即可获取三个不含正文的证据布尔值，无需等到主回复超时。

## v0.4.8 — 第一轮结束后未进入临时会话（2026-11-28）

- 实际反馈：用户截图显示Goal已暂停、已达运行限制、1/8；v0.4.7的通用limit状态未保留最后阻塞原因，无法仅凭截图确认真实登录页具体缺失的DOM。未主动读取用户任何真实页面。源码确认主回复与辅助判断共用发送起点的十分钟时限，且结束识别固定最近一层容器并要求输入区存在。
- 参照本机CoS 2.1.55 chatgpt-dom.js 949–981、1090–1179与content.js 2498–2554、3335–3402：复用的原生主动作、实际审批标记、停止消失只是提示不是终态。CoS还有私有Fiber终态，PLA未复制；仍必须有明确归属的新回复操作栏、稳定正文及工具活动证据。
- 真实隔离Chromium DOM复现（运行旧0.4.7 dist）：outerToolbar=false、detachedComposer=false、approvalWaiting=false、localizedStop=false、deepContents=false；退出1。修复后同一用例全部18个字段断言通过：嵌套外层操作栏、输入区卸载、审批等待、原生停止方块/唯一主控件、深层display:contents；旧历史、代码复制按钮和不允许的主控件不能成为本轮终态或发送授权。
- v0.4.8：观察与续发前置分离，明确的外层原生turn容器可提供本轮回复操作；本轮正文/工具稳定8秒后归档。主回复10分钟、临时判断独立5分钟，总30分钟及8轮上限不变。暂停后保留无正文诊断和具体时限原因；阶段错误不会统一伪装成轮次上限。
- JS单测42/42（session 27648）：增加主回复超时保留最后观察、临近十分钟完成主回复后仍获得独立判断时限、总时限保护。ExtensionOnly构建及上述新DOM用例PASS。
- 隔离Chromium完整新结构后台用例（session 91443，--background-only --rendering --shell-dom --outer-toolbar）PASS：真实标签ID和隔离world隐藏事件回放；流式残片、Stop消失但仍忙不打开助手；嵌套操作栏且主输入区卸载时仍打开专用临时会话、实际通过fixture原生发送、验证新用户消息回执并清空待领提示；恢复输入区后恰好一次续发，第二次临时会话收到两轮结构化上下文，完成切回Chat；另一标签始终活跃且没有自动消息，调试与防丢弃租约正常恢复、导航撤销。布局21/21通过。模型回复和ChatGPT站点均受控，不等于真实登录验收。
- 同一最终构建旧结构完整工作流回归（session 43279）13项PASS、退出0：两轮Goal、临时会话原生回执、Plan单轮、Loop续发及明确停止、原生Enter、普通Chat与第二聊天隔离。
- 最终实际dist manifest 0.4.8，manifest、content、dom_adapter、window_workflow、temporary_judge、workflow_hub、judge_protocol七文件SHA256与源码一致（session 55893）。未新增权限、未修改用户数据或重启生产Runtime/Native Host。
- PENDING：用户实际登录的回复结束识别、真实临时会话提交和继续/完成链路；若再阻塞，先记录状态条及悬停诊断，不用等待十分钟。

## v0.4.7 — 运行上下文账本、流式终态与临时会话送达（2026-11-28）

用户确认v0.4.6第一轮Goal显示已经验收，指出Chat仍残留“匹配并发送”，要求继续实际获取对话信息并组织上下文发送至临时会话。v0.4.7在Chat/Goal隐藏独立配对发送，切Chat取消手工配对；保留被动配对及Plan/Loop的显式或首轮附带身份核验。未匹配仍显示状态，Goal不依赖配对。

参考CoS的记录/决策分离设计，PLA实现任务范围内的有序内存账本。原生新用户消息必须与本轮发送精确匹配；流式阶段持续观察新助手正文字符数、生成标记，工具块及正文稳定后才归档。原生属性变化亦唤醒观察；Stop消失、部分输出、工具忙、未获取最终正文、已归档但辅助页未送达均是不同状态。处理透明hover结束动作，排除工具/进度容器文本；工具长度变化重置稳定计时。本地已知后台忙时暂停判断/完成/续发，未知保持未知。仅记录开启Goal后新轮次，不读取先前历史正文。UI及诊断显示阶段、字符数、已归档轮数，不暴露内容。

judge_protocol按原始目标、轮号、human/automatic来源、指令、最终回复及后台活动状态组装结构化引用；后台核验来源文档、轮次、历史前缀指纹。提示最大24000字符，保护原始目标和最新完整轮次，较早轮次若超预算整轮省略并显式标记；有省略时后台拒绝complete，最新完整资料无法容纳则暂停。正文账本只在源文档内存，未领取提示暂存在当前浏览器会话RAM，领取即清除，后台保留指纹和一次性决定。临时判断页打开、领取、发起原生点击都不代表送达；新用户行精确匹配整个提示后提交helper_receipt，后台验证归属才允许helper_result。30秒无送达确认暂停，不重复发送。辅助结果仍以严格一次性ticket解析，完整后续任务仍仅可在原聊天内发送，不激活其他标签。

| 验证 | 实际结果 |
|---|---|
| 第一轮v0.4.7新结构后台专项 | PASS 17项（session 99506，exit 0）：在线未匹配Chat无独立发送、真实隔离Debugger、后台流式、Stop消失后busy等待、临时页原生消息确认及提示清除、第二轮实际收到两轮结构化资料、人类与自动来源区分、无旧历史或流式残片、准确续发及完成，另一标签未被写入、活动状态未抢占、租约释放。 |
| 经典渲染器全链路、布局、临时页错误正文 | PASS 13项经典工作流、21/21布局、临时页点击但新用户行不匹配时不提交判断、不续发不完成，显示“临时会话发送未确认”（session 41812，exit 0；在最后hover/诊断兼容改动前运行）。 |
| 最终JS与DOM专项 | PASS 40/40（session 56889，exit 0），包含上下文顺序/前缀承诺、预算省略禁止完成、原生送达必需、流式进度、工具活动重置稳定、完成前后台忙等待；实际隔离Chromium DOM测试通过透明结束按钮、排除工具正文、工具忙、仅工具无正文、重复ID与错误文本。 |
| 最终构建新结构后台全链路 | PASS 17项（session 94147，exit 0），最终hover/进度诊断改动后重新验证真实隔离浏览器后台两轮上下文送达、续发、完成及租约清理。 |
| 最终产物 | PASS ExtensionOnly（session 56889）；dist版本0.4.7，manifest/content/dom_adapter/temporary_judge/window_workflow/workflow_hub/background/judge_protocol/rendering_leases九文件SHA-256一致（session 94147）。 |
| 真实登录 | 用户已确认旧版第一轮显示；新版实际网站最终正文、临时模式、送达及判断仍待现场验收。 |

受控E2E使用真实Chromium及扩展、真实浏览器标签与Debugger API、原生DOM编辑和点击发送，ChatGPT网页、模型回复及在线未匹配状态为fixture，后台可见性在隔离world回放。不能把它等同于真实ChatGPT登录页面或真实模型判断。原有配对专项fixture已调整到Plan模式，未重新部署生产Runtime/Native Host、未改变账户/会话数据、未添加权限；本版不改变P31运行时工作。

## v0.4.6 — 原生发送确认与新消息DOM（2026-11-28）

用户实际截图出现Goal已暂停、发送未确认，未显示已运行轮次；源码分析表明可能是首条发送意图捕获后的消息确认超时，但未读取真实用户页面，不能确定截图的唯一根因。旧适配器优先取得旧结构最后一行，无法识别CoS当前已适配的data-content-search-unit-key / data-chatgpt-search-unit-key角色槽。真实隔离Chromium的混合结构fixture在v0.4.5确定性失败（session 95638，confirmed/settled/newest均为false）。

v0.4.6在DOM适配器中合并新旧角色结构、保持文档顺序、排除重复嵌套、读取真实正文及换行，忽略原生按钮文案。发送基线保留旧节点和消息/槽身份，不读取旧消息正文；同一消息在不同标识属性间重挂载也不会被当作新发送。主聊天与专用临时判断共用正文适配；首条确认超时细分无用户行、旧用户行和文本不符。不会改写首条或放宽为模糊匹配。未新增权限、未改生产Runtime/Host、未访问用户真实聊天。

| 验证 | 实际结果 |
|---|---|
| 新旧结构专项 | PASS（session 67133），嵌套折叠用户正文、换行、按钮排除、精确新消息、助手终态、拒绝错误正文及相同消息跨属性重挂载。 |
| 新结构后台完整Goal | PASS 13项（session 67133，exit 0）：真实隔离Debugger与防丢弃、源文档隐藏/失焦回放、输入区重挂载、持续9.5秒流式未完成回复不打开判断页、最终上下文不含流式残片/旧历史、临时会话一次续发、二轮完成、另一活动标签零消息、完成及导航后恢复渲染租约。 |
| JS单测 | PASS 37/37（session 87009）。 |
| 旧结构工作流及布局 | PASS 11项经典渲染器完整工作流、21/21布局（session 87009，exit 0）。 |
| 新结构错误正文反例 | PASS（session 87009）：新用户行不匹配，即使出现新回复也无helper、无续发；明确停止后恢复普通聊天。 |
| 最终产物 | PASS ExtensionOnly，dist manifest 0.4.6，manifest、content、dom_adapter、temporary_judge、window_workflow、workflow_hub、background、rendering_leases八文件SHA-256一致（session 98383及87009）。 |
| 真实登录页 | PENDING；实际页面的消息身份/内容确认、流式终态、临时模式及自然冻结仍需验证。 |

用户提出从流式输出开始监控并在结束时自动判断。已按只读参考本机CoS 2.1.55扩展及`resources/app.asar`中的`out/main/index.js`，确认其记录事件和Goal决策解耦、Stop变化紧急唤醒、区分终态、正文及工具活动稳定后请求草稿；App以记录的会话消息、进度及工具计数组成有序、去重、预算受限的上下文，保护原始用户目标/请求、交接锚点和近期结果，区分人工要求与自动续发，ChatGPT判断后端使用独立提示和引用规范。详见README“流式观察与上下文组织”。PLA现有状态机从原生消息确认起持续观察，当前版本仍只传原目标、本轮指令及新回复；完整多轮上下文账本、显式工具/流式生命周期和属性变化唤醒属于下一阶段，而非本版已交付能力。不照搬CoS的私有Fiber、API后端或持久化聊天记录。

## v0.4.5 — Debugger渲染租约（2026-11-28）

用户提出CoS具备浏览器调试权限这一差异，并明确允许PLA采用同级高权限。只读检查本机CoS 2.1.55：active-tabs.js使用chrome.debugger.attach、Emulation.setFocusEmulationEnabled、按活动范围持有及释放的渲染租约；background.js约3819–3864行从应用当前真实任务投影需要保护的标签，约3951–3996行管理防丢弃。PLA新增独立rendering_leases.js，保留既有工作流授权、消息判断与一次性发送协议。

manifest新增debugger、tabs、alarms，最低Chrome120；不新增Cookie权限或广域host匹配，不开放任意CDP入口。仅对已确认任务的主文档及其专用临时判断页使用调试附加、焦点模拟、防丢弃和释放。普通Chat及尚未发送的Goal不附加。任务投影依赖精确tab/document/route/run或辅助票据；只在原先允许丢弃时临时修改autoDiscardable，正常清理还原原值。独立会话RAM托管日志用于中断后的清理，不授予新任务授权；单标签迟到的副作用不阻塞其他标签，失败释放保留托管责任。用户取消浏览器调试会撤销对应任务并立即通知精确源文档；不重抢其他调试器，不自动重新附加同一取消租约。30秒alarm仅在有工作或清理责任时维护租约。

| 验证 | 实际结果 |
|---|---|
| JS单测 | PASS 37/37，新增6项渲染租约测试及1项工作流投影测试，覆盖目标验证、外部调试器、焦点失败、取消、恢复原设置、迟到附加隔离、遗留托管清理及精确文档撤销通知。 |
| 第一次真实隔离Chromium专项 | PASS 11项（session 77664），真实Debugger附加主标签、焦点模拟命令成功、防丢弃、临时判断页附加、两轮Goal、另一标签保持活动且无消息、完成后恢复原值。 |
| 最终源码后台专项 | PASS 12项（session 35746），增加第二次Goal后的真实SPA路由变更，确认释放工作流及渲染租约、恢复autoDiscardable。该版本包含调试取消时直达源文档的撤销通知。 |
| 最终全工作流及布局 | PASS 11项工作流及21/21布局（session 35746，exit 0、FINAL PASS），包括Plan单轮、Loop续发及明确停止、普通Chat、原生Enter、跨会话隔离、原生输入区重挂载与布局隐私回归。 |
| 构建 | PASS ExtensionOnly，dist manifest 0.4.5；manifest、content、window_workflow、workflow_hub、background、rendering_leases六文件SHA-256匹配。 |
| 真实登录及系统最小化/冻结、实际点击Chrome调试取消 | PENDING；单元取消事件及实际隔离附加/完成/导航清理已通过。 |

隔离浏览器使用真实Chrome API调试附加与tabs属性变更；ChatGPT页面及临时模型回复仍为fixture，隐藏/失焦属性仍通过扩展隔离world确定性回放，不能等同真实登录页面、操作系统最小化或自然浏览器冻结。Chrome118及以后活跃调试会话有保持Service Worker运行的官方生命周期支持，但不能保证操作系统休眠、浏览器关闭或所有冻结都能继续。强制禁用/卸载扩展时异步清理不可保证，应先停止任务；保留Chrome原生调试提示，权限增加需用户实际确认。未变更生产PLA Runtime、Native Host、Desktop、MCP会话配对或用户真实标签页；未修改CoS。

## v0.4.4 — 后台标签页工作流与MV3会话内存恢复（2026-11-28）

用户反馈切换标签页会中断Goal，要求系统性参考CoS成熟实现。旧v0.4.3的visibilitychange直接调用`pause(false)`，进而执行`workflow.stop("tab_hidden")`；blur同样可能撤销工作流。原生观察与发送还依赖前台焦点及扩展入口布局。受控Chromium重放隐藏/失焦事件时，旧版确定性显示“Goal已暂停 · 工作中切换标签页，已暂停”。

参考本机CoS 2.1.55的content.js（约11328–11535、15153–15234行）及background.js（约3951–3996行），采用独立轮次身份、事件与周期观察、瞬态等待及后台状态保存的通用机制。未复制其私有Fiber读取、内部接口或扩展权限。新版将UI布局与文档工作流调度分离；普通失焦和标签隐藏不撤销授权，重新可见立即补观察。明确导航、文档销毁、用户干预、身份冲突及安全校验失败仍停止。后台协调器通过chrome.storage.session保存最少会话内存状态，串行提交租约及一次性票据；只读轮询通信异常可等待恢复，已消费的续发许可不可重放。

| 验证 | 实际结果 |
|---|---|
| 旧v0.4.3后台切换复现 | FAIL（预期复现）：上述暂停提示，无法继续确认原生轮次。 |
| 后台专项Chromium E2E | PASS 8项，首条任务原样发送、延迟消息与Composer重挂载、另一标签活动期间完成两轮判断与可见续发、完成后回Chat且保留完成标记；另一标签无自动消息且不被抢占。后续只读通信恢复补丁后再次PASS（session 40542）。 |
| JS单测 | PASS 30/30（session 80490），包含模拟worker重建、90秒后恢复精确租约、helper单次领取与advance单次消费、只读轮询失败恢复。 |
| 完整工作流与布局回归 | v0.4.4主实现PASS 11项工作流、21/21布局（session 61841）；在最终只读poll恢复补丁之前。后续通信补丁通过上述JS与后台专项回归。 |
| CDP强制关闭真实worker实验 | 前两次FAIL：等待replacement service worker超时。第三次改用JS全局哨兵、只读消息唤醒及journal检查（session 74964），交接后无法取回结果（INVALID_ARGUMENT），故实际强制终止后的恢复仍未验证。CDP Target.closeTarget不等同于自然MV3 idle停止，不能据此确定唯一产品根因。 |
| 最终产物 | PASS：ExtensionOnly此前已成功，最终提示文字更新后的旧构建会话75358无法取回；交接后独立核验dist manifest为0.4.4，manifest.json、content.js、window_workflow.js、workflow_hub.js、background.js与源码SHA-256全部一致，并确认Goal/Loop明确提示后台运行不抢占活动标签（session 26904）。 |
| 真实登录ChatGPT | PENDING：重载0.4.4并刷新目标已有聊天后，仍需现场确认原生页面与临时会话实际行为。 |

浏览器专项使用真正的隔离Chromium、真实扩展及真实活动tab ID；由于headless页面未可靠反映实际可见性，隐藏/失焦信号在扩展隔离world中受控重放，网页和模型回复均为fixture。该结果不等同于用户真实登录、自然后台冻结或页面丢弃后的恢复。未强制改变autoDiscardable或浏览器节能设置；原文档被销毁、浏览器关闭、扩展重载或租约超时仍可能结束任务，不迁移旧文档授权。

未增加扩展权限，未修改或重启生产Runtime、Native Host、Desktop，保留用户配置、配对及会话数据。最后一次源码改动仅明确Goal/Loop后台运行确认与工具提示，不改变状态机。后续应优先依据README的分层适配合同和生命周期场景回归开展开发，避免把普通页面呈现事件逐个修补为特殊例外。

## v0.4.3 — 原生首条发送与Goal生命周期解耦（2026-11-28）

用户反馈实际网页刚发送首句就切回普通模式。旧v0.4.2把Goal运行的`current`与PLA入口仍挂载、原生输入区域仍满足布局条件绑定；受控Chromium原生首句发送后，移除输入表单800ms再挂回，旧版确定性失败（Goal错误退出）。这是具体可复现缺陷，不代表已经观察到真实登录页的同一DOM事件。

新版分离等待原生发送、确认新用户消息、运行及暂停状态。捕获真实原生按钮/Enter/表单提交意图时不再要求扩展布局状态或自动发送控件就绪；只捕获本次新任务，等待新用户行精确匹配后才取得窗口租约。Goal观察不依赖扩展宿主的挂载或几何，短暂原生控件不可用只等待；发送前继续核验当前文档/路由、前台状态、无草稿/附件和单次有效续发授权。未知结果保留Goal暂停和原因，不以Chat掩盖故障。完成后自动切Chat；明确停止或取消仍撤销发送授权。

| 验证 | 实际结果 |
|---|---|
| 旧v0.4.2重挂载复现 | FAIL（预期复现）：原生输入区移除再挂载后Goal选项错误取消。 |
| JS | PASS 28/28，新增判断期间DOM不可用、等待Composer且不消费续发授权、恢复后只发送一次。 |
| Chrome工作流E2E | PASS 11项：新用户消息延迟400ms、表单卸载800ms后仍处于“等待原生回复”，首轮原样、限定授权上下文、可见续发、完成自动回Chat、Plan/Loop、取消、Enter及其他聊天隔离。实际独立Chromium与受控网页/模拟模型。 |
| Chrome未确认发送反例 | PASS 两项（含开启焦点回归）：呈现的用户消息不同于本次发送内容，即使有助手回复仍不打开临时判断、不续发；明确停止清除等待状态。 |
| Chrome布局 | PASS 21/21，最终构建。 |
| 构建 | PASS ExtensionOnly，v0.4.3；manifest、content、dom_adapter、window_workflow的产物与源码SHA-256一致。 |
| 真实登录 | PENDING：需重载v0.4.3并刷新目标已有聊天；实际ChatGPT原生消息、完成控件及临时判断仍需现场验证。 |

未改变生产Runtime、Native Host、权限、用户配置、配对或会话数据；未接管真实已登录标签页。侧栏诊断新增pending状态，用于区分首轮尚未确认与已经开始运行。

## v0.4.2 — 修复Goal开启即停止（2026-11-28）

用户在实际登录网页看到点击Goal后直接“已停止”。旧构建在尚未发送首条任务时无条件响应window.blur和visibilitychange撤销开关；确认弹窗及普通焦点变化可能触发这一分支。使用隔离Chrome、受控网页，在同一确认操作后重放blur事件，v0.4.1确定性失败（Goal被关闭且没有发送任务）。这证实旧状态机存在该缺陷，但无法仅凭用户文字确定真实浏览器收到的是哪一种事件。

v0.4.2将“已授权、等待用户原生发送”和“已开始运行”分开：前者在相同文档及会话中不因普通失焦或标签隐藏撤销，不读取正文、不建立租约、不发送；导航、页面关闭、禁用入口和明确取消仍撤销。确认返回不再要求瞬时焦点状态，首条真实发送仍要求前台、精确文档/路由与安全Composer。运行中真实失焦/隐藏仍停止后续发送，增加相应UI状态及侧栏固定枚举诊断（armed、goalTransition），不增加正文或URL采集。

| 验证 | 实际结果 |
|---|---|
| v0.4.1失焦重现 | FAIL（预期复现）：确认后的blur事件关闭已开启Goal。 |
| v0.4.2针对性Chrome回归 | PASS 四项：确认后的blur及标签切换保留等待发送状态、不自动发送；明确切回Chat关闭；拒绝确认不启用；导航清除且返回旧路由不恢复。 |
| JS | PASS 27/27。 |
| Chrome最终工作流E2E | PASS 10项：新增开启后焦点变化与标签切换，原生首轮、两轮Goal判断及完成退出、Plan/Loop、手动关闭、Enter发送、其他聊天无自动消息。实际隔离浏览器，受控网页与模拟模型。 |
| Chrome布局 | PASS 21/21，最终扩展。 |
| 构建 | PASS ExtensionOnly，v0.4.2，content.js及manifest.json与源码SHA-256一致。 |
| 真实登录 | PENDING：需要用户重载v0.4.2并刷新目标已有聊天。 |

未增加权限、重启或替换生产Runtime/Native Host、改动现有会话数据或接管用户登录窗口。

## v0.4.1 — Goal开关及原生首轮发送（2026-11-28）

按用户要求取消Goal的“启动并发送”。选择Goal并确认一次上下文传递及自动续发授权后，只监听下一次用户真实原生发送（按钮或Enter）。首条消息不插入模式文本或配对挑战，不主动提交；捕获原生发送前的草稿与消息节点基线，严格核对新用户消息和本轮新助手回复，未确认不判断。继续决策仍经过独立临时会话、票据、窗口租约和原生安全条件校验；完成则不续发、切回Chat并保留绿色“任务已完成”（模型判断），其他暂停/停止结局也退出Goal。切换聊天、失焦、关闭功能时撤销尚未提交的Goal授权，不能自动恢复。第8轮仍可判断完成，但不得发送第9条。Plan/Loop及会话匹配保留独立机制。

| 验证 | 实际结果 |
|---|---|
| JS单测 | PASS 27/27，含原生首轮不自动发送及最终轮仍判断但不超限。 |
| Chrome最终窗口E2E | PASS 9项：开关不发送且首条原样、判断范围、可见续发、完成自动切回Chat并保留结果、Plan单轮、Loop续发停止、关闭已开启但未发送的Goal后普通聊天无新增判断、Enter原生发送及一次性完成、第二聊天无自动消息。受控网页及模拟模型，未访问已登录聊天。 |
| Chrome布局 | PASS 21/21，含模式选择保留草稿焦点、SPA会话选择隔离及键盘导航；在末次路由复核小补丁前通过。 |
| 构建 | PASS ExtensionOnly，产物v0.4.1，manifest/content/window_workflow/workflow_hub与源码SHA-256一致。 |
| 真实登录 | PENDING：需用户重载并刷新目标聊天，验证实际原生发送、临时判断与完成显示。 |

最初E2E的取消断言误要求所有先前临时标签页均已关闭；修正为验证关闭Goal后不存在新判断标签页或自动消息。先前辅助页如果无法核实关闭条件仍保留供检查，不能为清理而关闭归属不确定的标签页。生产Runtime/Native Host及现有绑定数据均未改动；未提交Git。

## v0.4.0 — 窗口独立工作流与临时会话判断（2026-11-28）

针对真实登录截图中的“未识别唯一可编辑输入框”和匹配阻塞模式启动问题，将DOM适配、窗口工作流、工具会话关联拆分。布局、原生发送和主动配对共用可见Composer适配器；支持合法的无固定ID、空属性及plaintext-only编辑器，仍拒绝歧义、已有附件、意外草稿及未确认发送状态。模式租约独立于MCP绑定，限定tab/document/route/run/round；未匹配的工具活动仍为空，不借用全局最近调用。仅用户明确开始并确认上下文传递后，Goal/Loop才将本次目标、当前指令及新回复交给专用临时会话判断，验证一次性票据及决策后，在原生主窗口发送可见续发消息。Plan保持单轮。借鉴本机CoS 2.1.55的临时判断和可见Composer适配思路，不采用私有Fiber、内部请求ID或私有API。无新浏览器权限、外部模型API或Runtime能力。

| 验证 | 本轮实际结果 |
|---|---|
| JS单测 | PASS 26/26（最终版）：模式、投影、独立窗口租约、临时判断协议、票据来源/重复消费/撤销、未匹配启动、草稿/任务/回复变化、停止及轮数限制。 |
| Chrome窗口工作流 | PASS 最终版7项：未匹配启动及备用Composer原生发送、仅传递授权范围、临时判断产生可见续发、Goal完成停止、Plan单轮、Loop续发及主动停止、第二个普通聊天无自动消息。真实MV3/Chromium标签页，受控网页和模拟模型回复，不是实际登录模型。 |
| Edge窗口工作流 | PASS 5项：未匹配启动、授权范围、可见续发、Goal停止、Plan单轮；在末次诊断与Loop测试补丁前通过。 |
| Chrome布局回归 | PASS 21/21：原生输入区挂载、附件、焦点/草稿保护、模式选择、动态导航、遮挡与有限诊断。 |
| 隔离Runtime与Native Messaging | PASS 14/14记录项：真实MCP能力及Native Host，另含备用Composer、未匹配时首条真实Plan任务携带一次性身份挑战、自动绑定且不额外发送匹配消息、原配对刷新恢复、多会话隔离、取消和导航拒绝迟到报告。受控网页，模型报告由测试驱动调用真实MCP。 |
| 构建 | PASS：最终版ExtensionOnly，v0.4.0；不更新生产Runtime v0.3.0及Native Host v0.3.1，不重启生产服务，不修改用户配置。 |
| 真实登录ChatGPT | PENDING：实际浏览器重载、页面DOM、真实模型临时会话判断及实际工具会话绑定尚未验收。 |

隔离浏览器发现真实plaintext-only编辑器多段插入会产生额外空行，已修正有限空白归一化比较，仍验证完整预期草稿和真实新用户消息。临时标签页先建立专用准备页及准确所有权再导航，避免未登记标签接收上下文。保留原配对方法；本次首轮附带挑战只复用既有可信MCP报告，失败不影响窗口工作流且不显示未确认归属的工具活动。无感MCP Apps真实宿主转发仍未验证。

初版仅前台已有明确路由的工作窗口；失焦、导航、编辑、未知发送结果或失去授权时停止，不自动重放。临时会话需要确认可见临时模式，提示模型不得调用工具并验证返回动作，但提示不是服务端工具沙箱。只使用本次目标与新增回复，不读取旧聊天历史；真实登录宿主兼容性、模型遵循程度及服务规则仍是使用条件。最多8次发送/30分钟、每轮10分钟。未接管日常浏览器，未提交或推送Git。

## v0.3.2 — 空输入匹配预检兼容性（2026-11-28）

真实登录截图显示v0.3.1在线、待匹配、空输入、点击后提示“需空白输入框且未生成”；生产只读账本未收到匹配报告。确认为浏览器预检拒绝，未能从截图确定具体子条件。代码修正两项可复现误判：明确的附件入口按钮不应视为已有附件；唯一原生编辑器的实际isContentEditable允许合法空属性及plaintext-only形式。依然拒绝草稿、真实预览/文件、异常发送控件、弹窗、失焦及生成中。各拒绝条件独立显示；侧栏诊断只含固定阶段和计数，不读取正文或原始DOM属性。

| 验证 | 本轮实际结果 |
|---|---|
| JS投影与模式状态机 | PASS 17/17 |
| Chrome隔离Runtime+Native Messaging配对 | PASS 13/13记录项；新增空属性编辑器、明确附件入口、语音与发送控件切换，真实预览和草稿仍阻止发送；独立会话绑定、刷新、取消和导航回归。受控网页，非真实登录验收。 |
| 构建 | PASS ExtensionOnly，v0.3.2；Native Host v0.3.1已安装，未重建或重新启动生产Runtime。 |
| 真实登录 | PENDING：重载v0.3.2，刷新目标聊天，先点击“匹配并发送”；如拒绝，具体状态或侧栏诊断用于定位剩余分支。 |

## v0.3.1 — 一次性主动配对及自动回执诊断（2026-11-28）

真实生产账本在v0.3.0 Runtime启动后、首次主动诊断前没有合格的新回执产生记录；真实PLA-TEST diagnose_client调用后核实生成browser.pairing_receipt，且会话编号与重启前一致。未取得真实ChatGPT宿主渲染和转发UI metadata的证据，不能据此判定缺陷一定发生在某一浏览器分支。

保留原MCP Apps回执和精确摘要匹配，新增受限配对阶段诊断及输入区“匹配并发送”。一次性主动路径使用现有MCP报告能力作为匹配证明：随机挑战、goal/complete/空steps，仅用于身份核验，不启动Plan/Goal/Loop、不授予文件操作权限。Native Host只读按精确挑战摘要查询，核验当前Runtime、注册时间、3分钟有效期与唯一报告；Service Worker限制文档/路由和租约，检查既有绑定冲突后保存。无需手抄编号；普通聊天、页面加载和切换不自动发送诊断。未匹配无全局活动，旧绑定仍按原证据核验。

| 验证 | 本轮实际结果 |
|---|---|
| Python Native Host / MCP | PASS 14/14：含唯一挑战、其他挑战拒绝、精确路由冲突、重复报告、错误语义、过期及重启前报告拒绝；原有会话与模式回归。 |
| JS Service Worker / 模式状态机 | PASS 17/17：新增文档绑定、挑战摘要、在途导航拒绝、双路由相同proof冲突、单次消费等；旧模式回归。 |
| Chrome / Edge 独立Runtime E2E | PASS 各11/11记录项：真实浏览器、MCP Broker、Native Messaging和冻结Host，受控页面及测试脚本模型报告。草稿保护、一次发送、无Goal续发、刷新恢复、独立第二会话、取消/导航后迟到报告拒绝。非真实登录宿主验收。 |
| 构建 | PASS：完整build.ps1，v0.3.1扩展及Native Host产物。 |
| 生产Runtime兼容性只读预检 | PASS：新版Host源码对实际安装配置及正在监听的生产Runtime进行随机未命中挑战查询，connected、challenge_supported=true、unmatched且活动/任务为空；未重启Runtime或写入生产数据库。 |
| 生产Native Host升级 | PASS：用户明确授权、生产主机空闲后先预复制并逐文件核对60个构建文件。首次验证命令因PowerShell原生参数引号解析错误在执行Python前失败，自动回滚成功；纠正为stdin传入脚本后，预复制主机和原位安装主机分别通过真实Native Messaging帧协议查询（connected、challenge_supported=true、unmatched且无其他会话数据）。原配置及注册清单SHA256、Chrome/Edge注册路径不变，Runtime未重新启动。备份保留于`%LOCALAPPDATA%\PLA Browser Companion\host.backup-v031-20261128-152949`。 |
| 真实浏览器扩展重载 | PENDING：产物v0.3.1，待用户重新启用、重载扩展并刷新目标聊天；未接管实际登录标签页。 |
| 真实登录配对及Goal | PENDING：用户主动点击“匹配并发送”并确认该聊天实际调用PLA-TEST，观察匹配与多聊天切换后再进行Goal实验。 |

主动配对是一次明确的用户发起的真实消息，不等于宿主无感自动回执已经修复。模型未访问对应PLA连接、真实DOM不兼容、用户离开当前页或报告错误时可能不能匹配，不自动重试。诊断有固定分类但不包含正文、原始挑战、回执、URL或任意origin。未提交Git。

## v0.3.0 — Plan / Goal / Loop首版运行机制（2026-11-28）

用户要求参考本机CoS的模式机制，开始实现PLA版。以ChatGPT原生Agent Loop作为唯一模型执行通道，不调用额外模型API，不读取历史消息或私有React状态，不增加浏览器权限、执行后端或顶层MCP工具。模式选中不启动；只有原生输入区“启动并发送”的真实操作才许可首轮。通过现有`capability_invoke`调用`runtime.browser_mode_report`，记录可信MCP会话的有限计划/终态报告与本轮挑战哈希；Native Host只读投影。复用现有会话匹配，未匹配或旧Runtime不上线自动模式。Plan展示进度且不自动续轮，Goal依据continue/complete/blocked，Loop依据continue/blocked。初版限8轮/30分钟，不自动恢复或跨页调度，不将模型报告当作独立验收。

| 验证 | 实际结果 |
|---|---|
| Python Native Host / MCP | PASS 12/12：原有协议、会话隔离、回执及活动/任务投影回归；新报告schema、真实FastMCP中间件注入会话、无元数据拒绝、错误会话、旧Runtime、重复终态、进行中的MCP调用和只读投影。 |
| JS模式状态机及Service Worker | PASS 16/16：原有摘要、模式轮数、终态与稳定条件、错误报告、后台任务、租约所有权、挑战消费、到期异步批准拒绝、批准在途时停止及重新发送保护。 |
| Chrome隔离Runtime + Native Messaging | PASS 最终版13/13：真实Chrome、源码Runtime、已打包Native Host，受控ChatGPT DOM及模拟模型报告；真实MCP报告更新Plan、Goal恰好一次自动续发及complete停止、Loop续发与停止、用户草稿和原生停止保护、错误会话和导航拒绝，早报告不覆盖原生生成。 |
| Edge隔离Runtime + Native Messaging | PASS 13/13：扩展版测试新增Loop真正续发、用户新草稿保护、原生Stop按钮阻断；随后补充的到期与异步确认保护使用JS单测及Chrome最终版测试。 |
| Chrome / Edge布局回归 | PASS 各21/21：UI选中不发送、不影响草稿/焦点，正常流、附件、窄窗、滚动、前景遮挡、主题、导航及侧栏诊断。截图`dist/goal-mode-e2e.png`为受控页面，已检查融合状态条、模式区及计划摘要布局。 |
| 构建 | PASS：完整`browser_extension/build.ps1`和最终`-ExtensionOnly`，v0.3.0；另用既有Desktop runtime.spec成功独立冻结`dist/runtime/pla-runtime`。新Runtime和新Native Host均为本地开发产物，不是发布安装包。 |
| 冻结Runtime联合smoke | PASS：随机端口及隔离数据根启动`dist/runtime/pla-runtime/pla-runtime.exe runtime --http`，真实MCP broker能力调用报告complete，已打包Native Host依据真实进程身份、会话及挑战读取终态，pending_tools=false；未打开浏览器。 |
| 生产Runtime / Native Host原位升级 | PASS：用户明确授权后，确认运行/排队任务和未结束MCP调用均为0，正常停止及退出Desktop；核对冻结产物后切换两个程序目录并保留完整旧目录。原配置、Native Host注册、数据根及端口不变。重新启动Desktop及Runtime，真实本地MCP能力描述、Runtime启动标记、安装后的Native Host只读快照均通过；原Tunnel恢复，PLA-TEST云端能力描述实际返回`runtime.browser_mode_report`可用。 |
| 浏览器重载与真实登录ChatGPT | PENDING：v0.3.0扩展构建已完成，未能从独立扩展管理窗口核实已加载版本及重载结果；需要用户在Chrome/Edge重载并刷新目标聊天。v0.2.9真实自动匹配和v0.3.0真实模型模式行为均待确认。 |

测试中仅停止测试自己创建的进程，独立临时Root、数据库及注册名。模式E2E不读取登录聊天记录或私有接口；模型报告由测试脚本有意识地产生，**不证明真实模型会遵守工作流协议、实际ChatGPT页面DOM兼容或P31任务自动完成**。首版工作流要求已匹配的现有会话、前台可安全操作的Composer；暂停后不重放，停止按钮不取消已发出的本轮生成或本机任务。正常使用Host仍只读SQLite，用户原配置保留。部署及人工验收见README。

本次实际升级为已验证冻结产物的原位替换，不是Desktop安装器发布；Desktop可执行文件未替换。回滚目录为`D:\PLA Desktop\resources\runtime.backup-v030-20261128-150252`和`%LOCALAPPDATA%\PLA Browser Companion\host.backup-v030-20261128-150252`，未删除旧程序。原host-config、Native Host注册清单及Chrome/Edge注册项核对一致。另一个旧`plus-local-agent`云端连接返回失效Tunnel错误，未改动其配置；本次实际连通验证使用PLA-TEST。运行中数据未清空。真实登录验收留待用户主动操作，不强制刷新或终止日常浏览器。

## v0.2.10 — 聊天输入框模式选择UI（2026-11-28）

用户要求先做模式选项UI，后续再补功能。保留已确认的完整输入容器首行、安全挂载及会话级工具/任务状态条；其下新增紧凑、可换行的Chat、Plan、Goal、Loop单选模式组和“UI 预览”标记。选择只更新闭合Shadow DOM内部UI，各明确网页会话在同一文档内分别记忆；刷新清除，初始Chat。没有接入执行、自动发送、权限、计划、目标或循环状态机，也未改变Runtime通信。模式按钮与打开侧栏的状态按钮是兄弟控件，支持方向键、Home/End及鼠标点击，输入焦点与草稿保持。未安装正式Native Host或修改用户配置、登录浏览器。

| 验证 | 结果 |
|---|---|
| Chrome受控页面布局及UI | PASS 21/21：新增真实指针点击、选中状态、输入草稿/焦点、原生表单不提交、侧栏不打开、SPA会话隔离及键盘导航；原18项附件、滚动、主题、前景遮挡、窄窗、正常流回退、模态、诊断及隐私保护回归通过。 |
| Edge受控页面布局及UI | PASS 21/21，同一针对性测试。 |
| 构建 | PASS：`build.ps1 -ExtensionOnly`退出码0，v0.2.10。截图`dist/inline-modes-attachments-e2e.png`为受控合成页面，已检查无附件或原生控件遮挡。 |
| 真实登录页面 | PENDING：请重新加载v0.2.10并刷新，确认四模式均可点击、切换后输入内容不变、布局与实际原生聊天容器协调。本次未接管登录浏览器。 |

两浏览器使用独立测试配置及仅测试副本中的无效Native Host名，不访问生产Native Host；UI即使桥未连接也可选。未重复Runtime执行回归或重编译Native Host，因为本次仅更改前端UI。v0.2.9真实登录自动配对的待验证项仍然保留。

## v0.2.9 — 真实工具回执的前端自动会话匹配（2026-11-28）

用户反馈v0.2.8无法自动匹配。通过已连接PLA TEST的真实`diagnose_client`调用确认MCP匿名会话元数据存在；对比前台ChatGPT可见地址栏的UUID及常见形式未命中返回的匿名摘要。只比较摘要，没有记录原始网页ID或读取聊天正文。公开OpenAI文档将`openai/session`定义为匿名化会话标识，未保证与网页UUID等价。

新增可选官方MCP Apps UI资源桥：普通`capability_invoke`及`diagnose_client`结果的UI专用元数据携带随机短期回执，Runtime记录其哈希与可信会话编号；隔离内容脚本以真实iframe来源、当前路由和随机挑战核验页面，Native Host核验对应注册指纹、时间和冲突后保存会话绑定。旧静态精确匹配及手动备用路径保留。无可靠证据保持待匹配；不新增顶层工具、页面权限、私有API、Cookie或聊天内容读取。组件收起为尽力而为，真实宿主渲染尚待复验。

| 验证 | 结果 |
|---|---|
| 真实FastMCP工具结果/Native Host集成 | PASS 1/1（多项断言）：工具结果内容不变、UI元数据、资源注册、两不同匿名会话、无会话不生成回执、哈希持久化、伪造/冲突/过期拒绝、已有绑定不受回执过期影响。 |
| 既有Native Host与JS投影回归 | PASS 7/7、6/6。 |
| Runtime会话中间件/工具schema回归 | PASS 10/10。 |
| Chrome隔离Runtime自动匹配E2E | PASS 11/11：真实孤立Runtime、真实MCP回执、已打包Native Host、受控ChatGPT顶层/跨域iframe、未匹配到自动绑定、错误来源与旧iframe拒绝、切换及恢复、真实工具结果和任务状态、输入区布局。 |
| Edge隔离Runtime自动匹配E2E | PASS 11/11：相同针对性自动回执链路，使用真实Edge可执行文件和独立配置。 |
| 构建 | PASS：完整browser_extension/build.ps1退出码0，dist/extension版本0.2.9，源码逐文件一致，独立Native Host存在。 |
| 生产主机安装 | PENDING：原主机配置、Runtime路径及数据根均存在，旧Native Host正在使用，未强制关闭或覆盖。 |
| 真实登录ChatGPT自动匹配 | PENDING：实际ChatGPT是否以可核验sandbox来源渲染官方MCP Apps资源及交付UI结果元数据尚未验证；测试宿主实现标准JSON-RPC握手，不能冒称登录页面通过。 |

交付包含扩展与Native Host构建，以及新增Runtime源码。当前生产Runtime未更新、未重启；需随常规Runtime构建和升级启用新工具元数据及资源，刷新ChatGPT端工具缓存后按README进行两聊天自动配对验收。安装及Runtime配置保持原样，不中断用户任务。v0.2.9使用启动时本机Companion注册选择UI桥，卸载注册后下一次Runtime启动默认关闭；关闭UI桥不影响核心执行。

## v0.2.8 — 网页会话与真实Runtime活动匹配（2026-11-28）

用户要求将工具调用信息匹配到对应ChatGPT聊天窗口。保留输入区布局和独立后台任务计数。网页会话路由仅提取UUID并计算摘要；Native Host精确匹配已存在的匿名会话注册表，或使用唯一回执和用户确认建立手动绑定。无匹配不返回全局记录；全局监控仍可显式选择。未依赖ChatGPT私有API、聊天正文、Cookie、工具名或时间猜测身份。绑定重核验包含节点、完整注册指纹和first_seen；正常重启保持；查询排除早于本次注册的活动和任务。

| 验证 | 结果 |
|---|---|
| Native Host单元测试 | PASS 7/7：精确/回执匹配、错误节点/指纹、编号复用、同前缀冲突、无匹配、SQL先筛选再LIMIT、无效JSON与非整数会话、原有只读投影。 |
| JS摘要及协议测试 | PASS 6/6：原字段边界、未知终态、跨会话请求串行与缓存、旧主机全局响应拒绝。 |
| Runtime已有活动与会话中间件回归 | PASS 25/25：tests/test_desktop_activity.py、tests/test_conversation_middleware.py。 |
| Chrome隔离Runtime E2E | PASS 18/18：独立真实Runtime、已打包Native Host、受控ChatGPT路由、两个不同MCP会话元数据的真实后台任务、未匹配清空、手动绑定后隔离、切回A、成功/失败/未确认状态、附件及焦点、停止/重启及绑定恢复、无自动重放、Native端口释放、卸载后MCP独立。 |
| Edge隔离Runtime针对性E2E | PASS 9/9：真实Native连接、会话匹配/手动绑定、多会话隔离、真实任务及失败、输入区状态与附件。已在Chrome验证的重启/卸载不重复。 |
| 构建 | PASS：完整build.ps1退出码0，v0.2.8产物与前端源码逐文件hash一致；核对受控页面截图inline-attachments-e2e.png。 |
| 生产Native Host注册 | Chrome/Edge注册均正确，原Runtime路径及状态目录存在；旧已安装主机仍有一个活动进程，因此未强制覆盖，尚未更新。 |
| 真实登录页面自动匹配 | PENDING：隔离测试使用显式合成的openai/session元数据，证明链路而非真实ChatGPT网页ID等价；本轮未成功取得真实Tunnel诊断回执。手动绑定依赖用户确认，实际浏览器侧栏配对UI及两个登录对话仍待用户测试。 |

生产Runtime、Desktop、Tunnel、权限和用户配置未修改或停止；本轮仅构建独立扩展与Native Host。没有新增顶层MCP工具。安装：在Chrome/Edge暂时禁用PLA扩展（不要卸载），等待旧主机退出，按README使用原配置重新安装Native Host，再启用及重新加载扩展、刷新网页。

注意：完整摘要精确相等是自动匹配的条件，不是平台已公开的通用会话ID契约；用户确认的回执不是对网页会话身份的独立密码学证明。真实登录验收保持PENDING。

## v0.2.7 — 最近调用时间与观测状态显示（2026-11-28）

用户要求在已认可的输入容器内布局中增加工具名称、相对/实际调用时间、状态。保留全局范围与右侧独立后台任务计数。最新调用按真实开始时间选取，保留最近记录，浏览器本地时区分钟显示（刚刚/X分钟前及具体时分，较早或跨日记录含必要日期）；仅显示成功、失败或终态未确认，不推断无终态的工具正在执行。失败原因及完整记录仍留在侧栏。网页状态投影仅新增受限的分钟时间、相对年龄及枚举；Native Host、Runtime、Desktop、权限配置不变。

| 验证 | 结果 |
|---|---|
| 摘要投影 | PASS 5/5：开始时间优先于结束时间，旧记录保留实际时间，恶意/未来数据拒绝，真实状态与计数分离，字段及发送方边界。 |
| 隔离Runtime集成 | PASS 8/8：实际list_directory成功、read_text失败、run_process未观察到终态三种情况，均验证最近调用名称、刚刚与真实时分、独立后台任务数；附件增长时输入底边、焦点及状态栏高度不变。 |
| Chrome、Edge布局回归 | PASS 各18/18：滚动层级、附件、窄窗口、焦点及遮挡防护维持通过。 |
| 构建及渲染 | PASS：ExtensionOnly构建退出码0；核对实际受控网页截图`dist/inline-attachments-e2e.png`，桌面宽度同一行显示名称、时间和状态。 |
| 真实登录页面 | PENDING：由用户重新加载后验证，未将受控页面视为真实登录验收。 |

## v0.2.6 — 滚动层级兼容及最近工具名称恢复（2026-11-27）

用户提供v0.2.5两张真实登录截图并确认：底部空闲输入框内的首行样式符合预期；添加附件、将聊天滚至历史消息经过输入框背后时仍发生消失；用户进一步要求恢复工具调用显示。L1/L2稳定性仍未通过，首行视觉已获得用户认可。

证据：在独立Chrome的受控页面增加真实可滚动的聊天层及原生操作按钮，当按钮几何矩形经过不透明输入框的后方时，确认两者发生坐标交叠、浏览器命中顺序中PLA位于该按钮之前。未修改的v0.2.5构建仍隐藏入口，测试以退出码1失败。定位到全页面控件矩形碰撞和命中列表中任意底层控件均被拒绝的规则。v0.2.6保持容器内部严格的几何校验，对外部控件改为交叠区域真实命中顺序检查；真正的前景控件仍受保护。没有读取用户实际登录DOM，不能确认该真实页面每次隐藏均是这一原因。

恢复独立的最近调用名称：从真实Runtime活动选择最近120秒内一条经过格式校验的工具名称，和TaskStore计数分开，失败结果、参数和历史详情仍仅在侧栏，工具名不暗示正在运行或成功。不改变连接协议及Runtime。

| 验证 | 结果 |
|---|---|
| Chrome、Edge布局回归 | PASS，各18/18；`scrolledChatBehindComposer`由旧构建失败转为通过，`smallForegroundControlProtected`验证小型真实前景控件仍可命中、移除后入口恢复且输入焦点保持。 |
| 摘要投影 | PASS，4/4；真实最近工具名称、未知/失败结果不改变后台数量、过期/未来/离线清除、字段及发送方边界。 |
| 隔离Runtime集成 | PASS，8/8；真实read_text失败仍在侧栏，网页中显示中性的最近调用名称且无失败提示；真实run_process后台运行时同时显示工具及运行计数，输入区高度及焦点不受影响。 |
| 构建及截图 | PASS：ExtensionOnly构建退出码0；实际受控网页截图`dist/inline-attachments-e2e.png`已核对，显示最近调用run_process、全局运行1及排队0。 |
| 真实登录网页 | PENDING：新版尚须在用户页面检验滚动及附件组合；未修改生产Runtime、Native Host、Desktop、用户配置或权限。 |

## v0.2.5 — 输入容器内任务摘要及工具失败分离（2026-11-27）

用户提供四张v0.2.4真实登录页面截图：空闲或出现返回底部按钮的部分位置入口消失；有附件时状态条可以对齐外层输入框，但原生提示可能被遮挡；状态条独立浅灰背景与原生白色输入框不一致；无后台任务时又出现近期失败提示和两条WPS工具失败记录。用户明确要求后台任务栏不显示工具调用失败。真实登录L1/L2及页面视觉仍未通过。截图支持外置布局存在空间冲突的判断，但没有读取该页面DOM，具体每次隐藏的拒绝原因尚未确认。

修复：优先在完整圆角输入表面内的垂直flex或block中插入独立首行，验证实际预留高度、对称内边距、附件等原生子区域、控件及命中测试；保留仅经验证安全的外部正常流回退，不浮动或覆盖。状态按钮透明、文本采用原生容器计算颜色；附着失败时仍可用工具栏打开侧栏。内容脚本的全局状态投影仅返回连接及真实后台任务运行/排队计数；不再传递工具事件，侧栏详细数据不变。

| 验证 | 结果 |
|---|---|
| 摘要投影单元测试 | PASS：4/4，验证仅返回四个允许字段、失败和未知工具终态不影响任务计数、离线和错误范围处理、侧栏仍可读取完整记录及发送者边界。 |
| Chrome与Edge受控网页 | PASS：各16/16项`entry_placement_e2e.cjs`；新增`scrollButtonNoteThemeAndAttachments`覆盖模拟原生返回底部按钮显隐、提示文字命中、深色容器颜色跟随、附件增长与焦点保持，原全局CSS重置、边界、诊断隐私与遮挡回归仍通过。 |
| 隔离Runtime真实任务布局 | PASS：`runtime_restart_e2e.cjs --layout-only` 8/8；真实后台完成及失败、真实运行计数、连接/全局范围、错误来源拒绝；`inlineFailureIsolatedToPanel`、`inlineIntegratedStableHeight`确认失败详情只在侧栏，输入区摘要不因失败记录膨胀，两个附件中心可命中、编辑焦点与输入底边不变。 |
| 渲染及构建 | PASS：已核对`dist/inline-attachments-e2e.png`实际受控网页截图，PLA、附件和编辑区共享同一圆角白色表面，真实运行计数可见；构建产物6个文件与源码SHA256一致，已安装Native Host与原构建SHA256一致。 |
| 真实登录页面 | PENDING：v0.2.5尚未在用户登录页面复测。未改变生产Runtime、Native Host、现有权限或Desktop配置，不重复已通过的隔离重启/卸载验证。 |

复测：重新加载v0.2.5并刷新ChatGPT，滚动到底部和向上滚动、添加/删除附件，确认任务摘要始终在完整输入容器内首行，原生提示和按钮无遮挡、背景统一、无工具失败提示。若仍消失，使用侧栏布局诊断提供新证据。

## v0.2.4 — 真实页面零间距拒绝修复（2026-11-27）

用户主动提供v0.2.3布局诊断：viewport=1125×705，入口启用且脚本运行，唯一可见fallback editor，完整外层视觉容器rect=[204,629,768,52]。四个候选的full与brief共8次挂载均左右对齐，实际垂直间距0px，拒绝原因均为`vertical_gap`，最终`no_safe_flow`。这是真实登录页面的诊断证据，说明选择边界正确但间距校验失败，并非安装问题。未获取真实网页样式原文，所以具体覆盖规则未直接识别。

新增等尺寸、包含原生全局`*{margin:0}`重置的flex/grid复合fixture，旧构建在实际Chrome浏览器中同样得到多次`vertical_gap=0`、入口隐藏、退出码1；证明页面样式覆盖普通Shadow DOM宿主外边距能复现该故障。修改仅将自身宿主的6px间距声明设为`!important`，不改变原生元素、挂载规则、阈值及碰撞/命中测试。

重新构建v0.2.4后，Chrome及Edge各15项`entry_placement_e2e.cjs`检查均通过，新增`cssResetGapAndAttachments`确认宿主保持6px间距、完整输入区左右对齐，增加两个附件后仍显示、对齐、附件中心可命中、编辑器焦点不变。此前诊断通道和遮挡等回归均通过。真实登录新版仍需用户重新加载验证；Native Host、Runtime及权限不变。

## v0.2.3 — 真实页面入口缺失诊断（2026-11-27）

用户确认v0.2.2正确重新加载、刷新后完全无入口，真实登录可见性为FAIL。不得用此前受控页面通过替代实际页面失败。具体拒绝条件未知，维持安全挂载规则，暂停猜测性布局修改。新增侧栏“布局诊断”：用户主动检查当前标签页，查看最后一次挂载决策、候选祖先几何与布局类型、拒绝原因。报告仅保存在内容脚本内存，扩展侧栏直接通过其自身消息通道读取；不向Native Host、网络、文件写入，不包含聊天文本、页面URL、账号、附件内容、属性原值或Runtime数据，不增加浏览器权限。

Chrome与Edge的`entry_placement_e2e.cjs`均退出码0，各14项通过，包括既有12项布局回归，新增`panelDiagnosticHidden`与`panelDiagnosticPlacedAndPrivate`。真实浏览器在受控页面中确认遮挡时诊断明确给出拒绝原因，遮挡解除后报告placed；测试注入的聊天文本及页面属性哨兵未被序列化。v0.2.3为诊断构建，**不宣称修复真实登录缺失**；真实原因等待用户主动复制诊断。生产Runtime、Native Host、用户配置及通信协议均未更改。

## v0.2.2 — 完整输入容器及附件布局修复（2026-11-27）

用户提供三张真实登录截图：空闲时状态条仅覆盖窄编辑器列，与整个圆角输入容器不齐；添加附件时进入原生附件区域并遮挡预览；附件进一步增加时入口消失。v0.2.1实际登录L1/L2为FAIL。旧适配器以最近的局部composer标记及编辑区相关高度上限选择边界，另有fixed回退；受控DOM新增窄内层与完整form的几何断言，旧版真实Chrome复现`above=false, aligned=false`（退出码1）。没有读取登录页面的DOM，因此不将受控复现视为该站点精确内部结构的证明。

v0.2.2优先识别完整语义form及包围可见输入控件/附件的外层圆角视觉容器，取消固定高度截断与缓存旧的局部锚点，使用ResizeObserver追踪附件、输入变化。仅正常文档流插入，验证与完整视觉容器不相交、左右边缘误差≤2px、上方间隙4–18px及命中测试；不再允许任何fixed/absolute浮动覆盖方式。无安全正常布局时隐藏，遮挡解除后重新尝试；不改变表单、附件、输入内容或核心Runtime数据。

| 检查 | 结果与证据 |
|---|---|
| Chrome、Edge布局回归 | PASS：各12项。新增完整窄编辑器外层对齐、270px附件区添加/移除、145px多行扩展、附件中心命中、外层圆角容器及网格布局、独立原生说明、上方遮挡解除后恢复；无法预留空间的全屏fixed表单主动隐藏。保留焦点、模态、窄窗、无关/歧义编辑器及遮挡检查 |
| Chrome生命周期 | PASS：合法Native连接、SPA重挂载、composer替换、刷新、模态、主题/入口设置、禁用/启用、卸载后原生输入；侧栏打开请求accepted |
| 隔离Runtime真实活动与附件 | PASS：`runtime_restart_e2e.cjs --layout-only`退出码0；8项均true，真实失败及后台运行同时显示，增加两个附件占位后状态条仍在完整容器上方、左右等宽、附件中心可命中、输入底边与焦点不变；实际受控页面截图`dist/inline-attachments-e2e.png`已检查。隔离Runtime的后台数据真实，网页和附件为测试fixture |
| 已登录ChatGPT页面 | PENDING：v0.2.1实际截图中布局失败；v0.2.2待用户重新加载，按README检查空闲、附件增删、多行草稿。若无法识别安全的完整边界，宁可隐藏，不覆盖控件 |

只调整扩展页面挂载及相关测试，未中断生产Runtime、重装Native Host或修改协议/权限。无需重复此前隔离Runtime重启及卸载后MCP独立性测试。

## v0.2.1 — 输入框上方等宽融合布局（2026-11-27）

用户提供v0.2.0真实登录页面截图，确认状态条在右下角而非设计示意中的输入框正上方。原测试只检查与输入区不相交，未约束正上方与左右对齐；新增这两项几何断言后，原构建在Chrome受控宽form页面复现失败（`above=false, aligned=false`，退出码1）。

修复：取消侧边及视口角落候选；有界输入容器允许普通布局插入时，状态条作为其前置兄弟节点，随输入区等宽伸缩、活动展开时占用正常布局空间。不替换原生表单、编辑器及按钮。旧式固定定位容器只能在正上方等宽放置，原生控件或可用空间冲突时压缩为摘要或隐藏，不移动至侧边。保留全局标识、只读状态投影、侧栏及既有权限。

| 检查 | 结果与证据 |
|---|---|
| Chrome、Edge受控布局 | PASS：两种浏览器各8项；宽form、隐藏旧composer、焦点/模态框、正常流挂载及窄屏重排、无关编辑器、歧义编辑器、全视口遮挡、仅上方遮挡时不再侧移均为true；可见时左右边缘误差≤2px、上方距离≤18px |
| Chrome生命周期 | PASS：真实Native连接、SPA唯一重挂载、焦点、不覆盖输入框、composer替换、模态框、刷新、主题/入口设置、禁用及重新启用、卸载后原生输入均通过；侧栏打开请求accepted |
| 隔离Runtime真实活动布局 | PASS：`node browser_extension/tests/runtime_restart_e2e.cjs --layout-only`退出码0；真实连接、完成、失败、后台运行及全局摘要均通过；新增`inlineDockExpansion`确认状态条高度实际增长>15px、仍在正常布局内等宽对齐，composer底边偏差≤2px、焦点保持。此模式不重复已验证的重启恢复及闲置释放流程 |
| 视觉检查 | PASS（受控网页）：`dist/inline-docked-e2e.png`是实际渲染截图，同步展示真实隔离Runtime运行数量、工具失败及原生测试输入框；已检查对齐和可读性。非已登录ChatGPT页面截图 |
| 已登录ChatGPT页面 | PENDING：v0.2.0位置不符合设计为用户实测；v0.2.1需重新加载后确认真实登录页位置、展开及交互。若真实DOM无法安全挂载，工具栏仍可打开侧栏 |

仅重新构建扩展前端，没有改变Native Host、生产Runtime、用户配置与消息协议。隔离模式在测试结束后清理自身进程及临时注册，不中断生产Runtime。前一版已经通过的Runtime停机恢复和MCP独立性证据继续有效。

## v0.2.0 — 页面内全局执行状态条（2026-11-27）

用户确认v0.1.2入口可见且稳定，并同意将重要运行信息融入输入区附近的独立PLA状态条。新版保留全量侧栏，常驻连接与TaskStore全局运行/排队数量，近期最多两条真实工具记录自动展开；失败优先提示。状态条根据可用空间压缩，无法安全放置时隐藏。不建立未证实的聊天归属，不推断模型生成或把缺少终态的工具记录标为运行中。

| 检查 | 结果与证据 |
|---|---|
| 状态摘要投影单元测试 | PASS：`node --test browser_extension/tests/test_inline_summary.cjs`，4/4；验证字段白名单、终态与观察时间、离线与错误范围清空、发送方边界及完整侧栏数据隔离 |
| Chrome、Edge入口布局（受控DOM） | PASS：两种真实浏览器各6项；宽form、替代composer、焦点与模态框、无关编辑器、多个歧义编辑器、无安全位置均符合预期 |
| Chrome页面生命周期与扩展启停（受控DOM） | PASS：Native连接、SPA唯一重挂载且不遮挡输入框、composer替换、模态框、无composer与刷新、设置开关、禁用后原生输入、启用恢复、卸载后原生输入均为true；侧栏打开请求accepted |
| 隔离Runtime与真实数据（受控DOM） | PASS：`node browser_extension/tests/runtime_restart_e2e.cjs`退出码0，15项均为true；真实后台运行及失败显示、离线清空、重启后恢复、未重放历史任务、闲置端口释放、卸载后MCP独立运行均通过 |
| 实际渲染与构建 | PASS：`dist/inline-e2e.png`是隔离Runtime真实运行/失败数据在受控网页所渲染的状态条截图，已检查可见文本；扩展为0.2.0，source/dist六个文件SHA256一致，已安装Native Host与既有构建SHA256一致，权限仍为nativeMessaging、sidePanel、storage |
| 已登录ChatGPT页面 | PENDING：v0.1.2入口稳定为用户报告；v0.2.0尚需用户重新加载扩展，观察展开、压缩、焦点、导航及实际主题效果。受控DOM和隔离Runtime证据不等于新版真实登录页面验收 |

隔离Runtime新增五项页面状态验证均通过：`inlineConnected`、`inlineFailure`、`inlineRunningGlobal`、`inlineOfflineCleared`、`inlineRecovered`。同次测试通过已有的`wrongOriginRejected`、`isolatedNativeConnected`、`realCompletedAndFailure`、`realRunning`、`realRuntimeStopClearsState`、`realRestartRecoveryNoReplay`、`newTaskAfterRestart`、`idlePortReleased`、`portReopened`、`mcpIndependentAfterUninstall`。

本轮只修改浏览器扩展、对应测试和文档；未重装Native Host或改变协议、生产Runtime及用户配置。网页仅收到限量状态摘要，不返回任务ID、设备信息、绝对时间或参数与错误原文。当前交付可安装试用，消息级归属仍待可靠映射。真实登录页面后续重点为新状态条的布局及交互，不需重复已有隔离中断恢复测试。

## v0.1.2 — 登录页面入口缺失修复（2026-11-27）

用户提供真实登录页面截图，输入框周围有空白区域但未显示PLA徽标；确认浏览器工具栏能打开侧栏且“在聊天页显示PLA入口”开启。记录v0.1.1的L1为FAIL。真实页面DOM受浏览器访问策略限制，无法直接确认截图对应的内部选择器/容器结构；未接管日常标签页或读取页面内容。

新增`tests/entry_placement_e2e.cjs`利用独立Chrome和Edge配置，所有ChatGPT测试导航在浏览器侧拦截并返回受控HTML，不访问登录站点。v0.1.1初次运行退出码1：`wideFormVisible=false, alternateComposerVisible=false, unrelatedEditorIgnored=true`。证实全视口form使四个定位候选全部失败，以及隐藏旧ID使可见替代输入框被忽略。修复可见输入候选选择、受限容器尺寸判断与安全位置候选，保留原生控件和模态框避让；候选不明确或没有安全位置时隐藏。

| 检查 | 结果 |
|---|---|
| Chrome与Edge新增回归 | PASS（受控DOM，每个浏览器6项）：wideFormVisible、alternateComposerVisible、focusAndModal、unrelatedEditorIgnored、ambiguousEditorsIgnored、blockedRegionHidden均true |
| 原有Chrome布局/浏览器生命周期回归 | PASS：nativeConnected、spaRemountFocusAndNoComposerOverlap、composerReplacement、modalAvoidance、missingComposerAndRefresh、settingsLifecycle、browserDisabledNativeInput、browserReenabled、uninstallNativeInput均true；sidePanelOpenRequest=accepted |
| 扩展构建 | PASS：新增`build.ps1 -ExtensionOnly`，扩展版本0.1.2，JS语法检查通过；Native Host未重编译、未重新安装。权限、固定扩展ID及协议不变 |
| 登录页面L1 | v0.1.1 FAIL；v0.1.2入口可见性PASS（用户在重新加载提示后确认“可以看到”）；重复挂载、遮挡等仍需实际操作确认 |
| L5真实Runtime状态 | 沿用v0.1.1用户实测通过及隔离Runtime证据；前端修复未改变通信、账本投影或全局身份边界 |

未中断生产Runtime。用户随后确认真实登录页面可以看到PLA入口，证明原入口缺失现象在修复版中已消失；此为用户观察证据，不是自动DOM检查，具体旧版内部成因仍无法直接确认。当前v0.1.2可实际试用，L1剩余布局检查及L2–L4、L6继续待人工验收。

## v0.1.1 — 登录验收等待用户启动（2026-11-27）

新增观察：Chrome调试连接可用；受控标签页列表为空（0个），未指定独立登录测试页，也没有日常浏览器已加载0.1.1的确认。现有浏览器接口未提供保证后台创建标签页、保持用户当前焦点的选项。本轮未创建或接管标签页，未读取页面正文、Cookie、凭据或页面DOM，未改变生产Runtime及用户配置。

真实登录页面L1–L6继续**PENDING**。README补充最小启动确认、非敏感后台任务提示词与逐项反馈模板；截图可选且只需裁剪相关界面。已有证据及产物未变，不重复构建、Native Host配置检查及端到端测试。待用户提供实际观察结果或明确指定已安装扩展的独立登录测试页后继续验收，不把本次连接/标签页元数据观察视为页面兼容性通过。

后续用户确认已安装v0.1.1并准备测试页，明确指定最近打开的ChatGPT标签页。浏览器对该页的连接成功，但对限定于PLA入口、输入区几何和可见性的只读检查返回站点访问策略拒绝。未获得DOM、聊天正文、Cookie、凭据或任何页面测量值；未刷新、点击、发送消息或改变其他标签页。安装及测试页准备为用户确认，并非自动验收证据。真实登录兼容性仍PENDING，后续仅采用用户亲自观察的L1–L6结果，不绕过浏览器访问限制。

### 用户实际操作反馈（2026-11-27）

| 验收项 | 结果 | 证据来源 |
|---|---|---|
| L1–L4网页界面 | PENDING | 用户报告尚未完成；已确认安装及测试页准备，但不等同入口、布局、焦点、主题、侧栏或导航逐项通过 |
| L5真实后台只读任务和工具时间线 | **PASS（用户实测）** | 用户报告新任务及工具时间线与Runtime一致；未观察到最近记录中的失败。该报告不是自动页面读取结果，失败显示仍沿用已通过的隔离Runtime证据 |
| L6扩展启停及独立运行 | PENDING | 用户报告尚未测试；原有隔离浏览器启停/卸载及MCP独立性证据仍有效 |

首阶段保持可安装试用状态，真实登录验收现有1项通过、5项待逐项确认。未确认的L项不计作通过；没有新增失败现象，因此不修改源码或重新构建。下一次仅补齐L1–L4及L6，不重复L5或已有隔离测试。若用户反馈真实缺陷，再开展针对性修复。

## v0.1.1 — 最终交付复核与登录页验收边界（2026-11-27）

本次基于下方已完成的真实浏览器与隔离Runtime证据，只核对尚未闭环的登录场景、当前安装状态及交付文件，未重复已通过的端到端测试。本轮未发现需要修改扩展或Native Host源码的新增缺陷，也未修改用户配置、注册表或生产Runtime。

| 项目 | 结论 | 本轮证据 |
|---|---|---|
| 浏览器调试能力及安全边界 | 已评估 | 已连接Chrome；通过浏览器标签页元数据统计得到独立验收页0个、用户ChatGPT标签页2个。未接管任何标签页、未读取DOM/正文/Cookie/凭据、未刷新、点击或安装扩展 |
| 当前扩展产物 | PASS（静态复核） | manifest版本0.1.1；source与dist各6个文件，逐项SHA256一致；仅nativeMessaging、sidePanel、storage权限 |
| 当前Native Host配置 | PASS（静态复核） | Chrome与Edge注册均指向现有主机清单；名称、stdio、唯一固定Origin、已安装EXE SHA256均符合构建产物；Runtime EXE和状态目录存在，配置键集合、设备ID格式、端口范围正常。未启动探针或改变配置 |
| 隐私及会话范围 | PASS（源码复核） | 网页适配仅查询composer、原生控件几何、导航变化及自身状态；Service Worker向网页仅返回连接状态；完整账本仅向扩展面板返回。失败投影使用既有白名单，面板明确全局监控与模型生成状态无法确认。未对实际登录页执行数据读取 |
| 已登录ChatGPT真实页面 | **PENDING** | 现有日常标签页不作为自动化试验对象；真实页面内入口定位、焦点、动态导航、侧栏实际开闭、主题视觉、时间线及启停兼容性仍需README的L1–L6人工验收 |

当前交付可直接加载至Chrome或Edge，已安装的Native Host无需重新安装。README明确了登录页各项通过标准及非敏感反馈格式；已通过的隔离Runtime故障恢复、安全来源、受控DOM及浏览器生命周期证据依旧有效，不能替代真实登录页面验收。未完成L1–L6前，首阶段状态为**可安装试用、自动化集成已通过、真实登录验收待完成**。无新增代码或配置变更，故本轮无需重新构建或重跑回归测试。

## v0.1.1 — 首阶段集成收尾（2026-11-27）

本轮以0.1.0为基线，新增真实Chrome和隔离Runtime中断验收，未改变PLA执行/权限/路由系统。最终产物为MV3 v0.1.1；Native Messaging协议保持1。生产Native Host已更新，原runtime_exe、data_root、port、device、device_id均逐项核对未变。正式PLA Desktop/Runtime没有停止或重启；最后探针确认仍在线。

| 验收项 | 结论 | 实际证据 |
|---|---|---|
| Chrome 158加载及通信 | PASS | 移除冲突的--load-extension启动参数后，浏览器级CDP加载成功、扩展enabled=true；真实面板读到30条活动 |
| Edge 158新版回归 | PASS | 真实安装版Runtime，实际新增只读后台任务在面板显示completed；三主题、入口、SPA fixture、Native Port重连、卸载均通过 |
| 独立Runtime停止 | PASS | 启动现有src/server.py，随机本地端口、独立数据库/工作区，测试工具实际运行中；仅终止测试启动的进程树 |
| 真正的Runtime重启恢复 | PASS | 离线清空计数和列表；重启后历史已完成任务保留、中断任务明确failed及interrupted_by_restart；工作区执行标记仅一次，未重放；新任务completed |
| 实际失败事件可见 | PASS | 隔离Runtime故意请求不存在的测试文件，TaskStore failed且read_text活动failed；无错误原文外泄 |
| 连接及消息生命周期 | PASS | 面板关闭后15秒闲置释放Native Port；重新打开建立连接；隐藏页面停止布局/轮询，异步过期响应丢弃 |
| 动态网页适配（受控DOM） | PASS | Chrome真实浏览器fixture：SPA路径变更、入口被移除后唯一重挂载、composer替换、刷新、焦点保持，入口与form几何区域不相交；模态框和无composer时隐藏 |
| 面板打开请求 | PASS（接口） | 通过鼠标点击入口，真实Chrome返回sidePanel.open accepted；不等于已登录页面实际侧栏视觉通过 |
| 浏览器真实启停及卸载 | PASS | Chrome自身chrome://extensions界面切换禁用/启用；刷新后的普通原生fixture输入仍可操作，卸载后入口消失；隔离Runtime卸载后仍可通过MCP探测和提交任务 |
| Origin与投影 | PASS | 编译后二进制被错误Origin启动返回2且stdout为空；协议非整数版本、非法操作拒绝；任务失败类型固定白名单、原文不输出；权限仅nativeMessaging/sidePanel/storage及chatgpt.com content script |
| 构建、安装及清理 | PASS | PyInstaller构建、三个JS语法检查、更新版5项单元测试均通过；source/dist文件SHA256逐项相同，已安装Native Host与dist SHA256相同；无临时隔离Native Host注册与工作区残留 |
| 实际未登录 ChatGPT 入口 | PASS（有限） | Edge真站点DOM中入口已挂载，但无composer，因此新版主动隐藏，正常使用工具栏 |
| 已登录ChatGPT实际聊天 | PENDING | 未接管日常登录浏览器，未读取会话消息/Cookie；真实输入区布局、真实页面会话切换及侧栏可见交互仍需README短人工验收 |

### 隔离Runtime端到端摘要（退出码0）

- wrongOriginRejected: true
- isolatedNativeConnected: true
- realCompletedAndFailure: true
- realRunning: true
- realRuntimeStopClearsState: true
- realRestartRecoveryNoReplay: true
- newTaskAfterRestart: true
- idlePortReleased: true
- portReopened: true
- mcpIndependentAfterUninstall: true

### Chrome布局及浏览器集成摘要（退出码0）

- nativeConnected: true
- spaRemountFocusAndNoComposerOverlap: true
- composerReplacement: true
- modalAvoidance: true
- missingComposerAndRefresh: true
- settingsLifecycle: true
- sidePanelOpenRequest: accepted
- browserDisabledNativeInput: true
- browserReenabled: true
- uninstallNativeInput: true

### Edge安装版回归摘要（退出码0）

extensionLoaded=true，liveActivityRows=30，liveTaskRows=30，newLiveTaskCompleted=true，actualPage={entryMounted:true, entryVisible:false, composerFound:false}，fixtureNavigationAndRefresh=true，entryToggle=true，themeModes=true，nativeReconnect=true，uninstallCleanPage=true。卸载后生产Native Host直接探针connected，scope=local_global，读取30条活动、30条任务；累计账本样本completed=197、failed=33、cancelled=5。

### 真实使用限制

1. Chrome/Edge已实际通过独立试验配置加载和Native Messaging通信；日常已登录浏览器需要手动加载或重新加载扩展。受控DOM通过不代替真登录界面的观察。
2. 开关入口立即生效；浏览器级禁用或卸载后，刷新已打开的页面确保旧DOM完全清除。浏览器实际卸载时不影响Runtime。测试未停止生产Runtime。
3. runtime_restart_e2e验证源码Runtime的普通in_process任务中断及持久账本恢复；不是Desktop Production Runner跨HTTP进程恢复的专项验收。扩展只呈现Runtime真实账本，不尝试重放或恢复执行。
4. 当前仍是单节点全局只读观察；模型生成状态与网页会话归属不可确认。未新增API、能力执行、权限确认、Plan/Goal/Loop或商业发布机制。
5. 徽标采用保守的几何/可见控件检测；站点DOM更新可能改变安全空间，无法放置时回退工具栏入口。手动登录验收通过后才将首阶段视为完整用户验收。

## v0.1.0 — 基线历史记录

下面保留初次开发的证据及当时的未验证事项；与0.1.1冲突的状态以本文开头最新记录为准。

日期：2026-11-27。测试目标为本机已安装的PLA Desktop 1.3.0 Runtime（固定本机监听端口18766）。未替换、重启或修改现有Runtime配置。

## 验收结果

| 项目 | 结果 | 证据 |
|---|---|---|
| 主机静态与协议测试 | PASS | unittest 5/5：非法操作与长度、只读任务投影、失败投影隐私、离线不返回旧数据、读取中途重启丢弃快照 |
| Windows主机构建 | PASS | PyInstaller onedir，包含SQLite、ctypes、crypto依赖；正常执行二进制原生协议探针 |
| MV3构建 | PASS | dist/extension，三个JS文件的node --check通过 |
| 安装版真实Runtime读取 | PASS | 原生协议响应connected/local_global；30条真实活动、30条近期任务，最终样本计数completed=196、failed=33、cancelled=5 |
| Edge 158实际加载 | PASS | 独立临时浏览器配置，通过CDP Extensions.loadUnpacked，固定扩展ID一致 |
| 实际网页入口 | PASS（有限） | 真实https://chatgpt.com页面挂载，隔离未登录浏览器未发现composer |
| 实际数据更新 | PASS | 通过现有本机MCP broker新建只读list_directory后台任务，扩展识别真实task ID并观察到completed |
| SPA切换/刷新 | PASS | 在真实Chromium中使用受控chatgpt.com页面fixture，history.pushState、刷新后只有一个PLA入口 |
| 入口开关/主题 | PASS | 无需刷新即可开关入口，深色、浅色、跟随系统状态全部同步 |
| 本地桥断线重连 | PASS | 实际Native Messaging端口断开，观察bridge_unavailable后自动恢复connected |
| 扩展卸载 | PASS | CDP卸载独立配置中的扩展，刷新后无PLA入口，再执行Native Host探针确认Runtime仍在线 |
| 狭窄侧栏布局 | PASS | 380px宽真实扩展页截图，工具与任务内区独立滚动，图见dist/panel-e2e.png |

最终浏览器脚本运行退出码0，其结构化摘要：

```json
{
  "extensionLoaded": true,
  "liveActivityRows": 30,
  "liveTaskRows": 30,
  "newLiveTaskCompleted": true,
  "actualPage": {"entryMounted": true, "composerFound": false},
  "fixtureNavigationAndRefresh": true,
  "entryToggle": true,
  "themeModes": true,
  "nativeReconnect": true,
  "uninstallCleanPage": true
}
```

## 测试中发现的问题

1. 初次PyInstaller构建未自动解析Conda DLL，构建脚本已添加对应解释器的Library/bin，重新构建后二进制探针通过。
2. 当前Chrome 158的CDP调试加载尝试出现Method not available或ERR_BLOCKED_BY_CLIENT；Edge 158通过浏览器级CDP完成完整验收。Chrome仍需开发者模式手动加载验证。
3. 当前源码支持runtime.submit_task的request_id，但当前安装版不支持该参数。测试使用安装版共享的任务提交协议及返回的真实task_id，不依赖未安装的新源码接口。
4. 受控fixture验证composer定位和SPA生命周期，真实网页入口已确认，已登录ChatGPT会话的具体输入区域、主题视觉协调及真实侧栏开闭仍需用户手动验收。隔离浏览器的扩展页已验证，不将其冒充真实登录状态下的侧栏UI。
5. 连接重连测试实际关闭Native Messaging通道，未停止用户正在使用的PLA Runtime。Runtime真实停止/启动时的完整浏览器观察尚未执行；只读快照的对应失效判断已有自动化测试。

## 下一阶段建议

先在用户现有Chrome/Edge登录会话加载扩展，检查入口与composer的布局、点击入口打开浏览器侧栏、侧栏关闭/再打开、实际工具状态。确认后保留本阶段无侵入只读架构，再设计网页会话与可信MCP会话的绑定信号。未验证绑定前保留全局视图。权限管理、任务取消、Capability Explorer及Plan/Goal/Loop均留到后续阶段。
