# P5: 长任务超时与不确定状态恢复（源码验证）

日期：2026-11-27（用户时区 Asia/Tokyo）

## 范围与基线

- 继承 P4 的全工具可靠性审计基线（476 个 registry 行；WPS 源码 238 个工具映射审计）。本轮不把共享机制测试计为 476 个工具逐一实机通过。
- 先前问题：一次包含 42 个测试文件的 `runtime.run_process` 请求指定超时 290s，MCP 请求先行超时，实际本地 pytest 仍运行并随后退出，首次请求没有返回结果。不得据此推断测试通过或重试有副作用的命令。
- 本轮仅改仓库源码、测试和文档；没有 Desktop 构建、安装、重启、Provider 修复或提交 Git。

## 已修复

1. `runtime.run_process` 同步默认执行超时为 90s；显式 timeout 91–300s 自动交接持久化 TaskStore。`runtime.run_powershell` 同步默认 30s，显式 timeout >90s 也交接 TaskStore。允许 caller 提供 `request_id`，使任意时长任务直接异步受理。
2. `runtime.execute_actions` 在任何 action 执行之前估算 run_process timeout + 每项 10s 的预算；超过 90s 或提供 request_id 时整个 batch 进入 TaskStore，保持顺序和 stop_on_error。估算不覆盖所有文件 I/O 耗时。
3. 自动交接返回 outer/data status=accepted + task_id + task_status + execution_complete + retry_safe=false + next=runtime.task_result；accepted 仅代表受理。task_status 为 completed/failed/cancelled 时 execution_complete=true（终态不是成功保证）；完整结果仍须读取 task_result。实际执行由既有权限、steering、Runner、TaskStore 路径处理。
4. request_id 为调用方提前生成的 32 位小写十六进制字符串，等于 task_id；同一 conversation 与同一规范化请求复用原任务，含并发/重启后重试。不同请求或 conversation 冲突；不执行第二次。未提供 request_id 的已有 submit_task 调用仍正常，但受理响应丢失时无法保证调用方已知 ID。
5. 事务上下文禁止作为事务步骤异步提交 run_process/run_powershell/execute_actions/submit_task；避免误将排队当成事务完成。TaskStore worker 启动失败不再报告 queued。受理 audit 保留 task_id、observed_status=accepted；task_queued event 记录 submission_trace；最终结果单独查询。
6. 额外检出的 Windows 根目录路径问题：内部已解析的本地扩展盘符路径（\\?\D:\...）曾被 _relative_path 二次当成外部 UNC 输入拒绝。现在仅对此内部 Path 重新建立根目录相对路径，再经过公共 RootPolicy 校验并验证 target 一致；外部设备路径、UNC、越界路径及保护文件依然拒绝。

## 接口兼容与恢复路径

- 未新增公开工具 ID。旧短进程同步调用仍返回原进程结构；默认 timeout 从 120 改为 90（仅发现/调用 broker 公共接口）。显式长 timeout 现在先返回 accepted，调用方必须继续查询。直接 TaskStore/native 本地函数 timeout 仍保留既有规则。
- 推荐有副作用或长耗时任务：预先生成随机 UUID hex，作为 request_id；若提交请求断开，先按该 ID 读取 task_result，必要时只用同一 ID 和相同参数尝试恢复受理。不得用新 ID 盲目重放。
- task_result 支持 0–60s 服务端等待、cursor 增量事件；建议 30s 等待。任务失败不意味着 task_result 调用失败，检查 data.status 和实际 result/error。
- 既有 Runner 恢复与取消能力保持原状；accepted 状态不代表命令通过后续语义/路径权限检查。
- 任务存储包含原请求及结果（既有 TaskStore 数据特性），自动交接的进程亦然。

## 源码与测试

修改 5 个生产源码文件：src/capabilities/native_capabilities.py、src/capabilities/capability_broker.py、src/runtime/task_store.py、src/server.py、src/tooling/local_tools.py。
修改 2 个测试文件：tests/test_native_capabilities.py、tests/test_multi_root.py，增加 21 个用例（含参数化）。
7 个文件 AST 检查通过。

第一次扩大回归 75 passed / 5 failed：全部为旧版 Desktop 注入的 AGENT_PLA_ROOT 扩展路径导致源码测试引用安装目录；保留失败报告，不计入最终成绩。在独立测试环境复测全过，再修复共享路径问题，并以扩展盘符格式的源码根目录实测 Runner。

最终报告（.test-venv/ 下）：

| 报告 | 通过 | 失败 | 跳过 |
|---|---:|---:|---:|
| p0-handoff-runner-isolated-20261127.xml | 80 | 0 | 0 |
| p0-handoff-path-schema-20261127.xml | 96 | 0 | 0 |
| p0-handoff-policy-20261127.xml | 140 | 0 | 0 |
| p0-handoff-extended-root-20261127.xml | 8 | 0 | 0 |
| p0-handoff-native-final-20261127.xml | 38 | 0 | 0 |

按 classname + name 去重：23 个文件、308 个不同测试通过、0 failed、0 skipped。后续 38 项为最终 handoff 状态契约复验，不新计数。真实短时 Python 进程（声明 timeout=290）和实际 Runner 均测试通过；长任务未实等 120s 或在当前已安装 MCP 上复验新代码。

隔离环境：PLA_DESKTOP_RUNTIME=0；AGENT_PLA_ROOT 和 PLA_RESOURCE_ROOT 指向仓库；PLA_DATA_ROOT、AGENT_WORKSPACE、AGENT_WORKSPACES_CONFIG、AGENT_TASK_DB、AGENT_TRANSACTION_DB 指向 .test-venv/_p5_source_env_20261127 下隔离目录。扩展根验证将 AGENT_PLA_ROOT 改成仓库的 \\?\D:\... 表示。避免从已安装 Desktop 继承运行数据路径。

## 尚待处理（不算已修复）

- 90s 是按过往约 120s MCP 超时观察选择的保守预算，并非端到端硬保证。Named pipe 的认证、发送、接收仍存在阻塞边界；短调用也可能因为链路故障失联。
- 确认型 external_process/environment_process/local_mutation_process 与第三方 Provider 长调用不直接通过普通 TaskStore；其授权、确认保留及未知状态恢复另需设计。不能绕过原确认策略。
- 长 batch 遇运行时重启，不能自动重放此前已发生的 action；目前仅单独生产 Runner run_process 有专门恢复路径。多 action 需要逐步持久化和副作用判定。
- WPS 多文档/窗口 ActiveDocument、ActiveWorkbook 目标漂移；cleanData 0/false/日期/公式；updateChart 部分失败；replacePptImage 先删后加；通用 Office save/getAppInfo/selectedText app 优先级歧义；空 catch 分级及其他组件源合同仍待审计。
- 最终 consolidated Desktop 构建/安装及 Office 组件修复后，必须实际验证跨 MCP 长任务受理、失联、查询/取消、权限，及新增 WPS 源码修复；不要将本轮源码结果等同于已安装版本可用性。

## 下一步

处理 WPS/其他 Office 的多窗口、多文档目标绑定及写操作部分成功/数据破坏风险，继续源码验证，确认完成后集中构建一次。
