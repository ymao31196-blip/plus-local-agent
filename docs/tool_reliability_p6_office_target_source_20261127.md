# P6: Windows WPS 多文档与多窗口目标绑定（源码验证）

日期：2026-11-27（用户时区 Asia/Tokyo）

## 范围及实现

- 继承 P4 476 registry 行及 WPS 238 个工具的源码动作映射，继承 P5 长任务修复。P6 只处理 Windows WPS 文档目标解析；不等同于 476 个工具或 238 个 WPS 工具逐个实机成功。
- 新增 provider_patches/wps-office/windows-document-target-contract.patch，位于原有六个补丁之后；更新 provider_specs/wps-office.source.json、tests/test_office_unified_provider.py、tests/test_opensource_release_metadata.py、tests/test_wps_windows_bridge_contract.py。
- 补丁覆盖五个上游文件：scripts/wps-com.ps1、src/client/office-target.ts（新增）、src/client/wps-client.ts、src/server/tool-registry.ts、src/tools/ppt/presentation.ts。
- 对现有文档操作使用 ExistingOnly 获取已有 COM 应用；不隐式启动应用。显式 open/create 保持原行为。文档集合以 Windows 不区分大小写、统一斜杠的名称/全路径精确匹配；无 selector 只允许唯一文档（显式 getActive* 发现例外）。查不到或歧义均中止，不回退到活动文档。旧 name、presentationName 参数仍受冲突检查。
- Excel worksheet 绑定目标 workbook.ActiveSheet 或目标工作簿中命名工作表；窗口操作要求目标工作簿拥有唯一窗口及正确活动工作表；选择操作须额外验证活动工作簿及 RangeSelection 所属工作表。冻结窗格不再任意选择活动区域。
- Word 对象写入使用目标 document；光标/选择依赖单窗口，必须实际激活目标文档，捕获 Duplicate range 且验证其 Document COM identity。PPT 窗口选自目标 presentation.Windows，验证所属 Presentation；结束放映绑定匹配的唯一 slideshow window。
- 公共 save/saveAs/getAppInfo/getSelectedText/setSelectedText 和 convertToPDF/convertFormat：多个应用有文档时须显式 appType，不再按应用固定优先级或输出扩展名判断源应用。
- 工具注册处给 226/238 个现有 Windows 工具发布可选 targetDocument；其中 7 个共享工具同时拥有 appType。用 AsyncLocalStorage 为单次工具调用绑定上下文，首次 bridge result 的 resolved target 用于后续 bridge steps；成功输出标记实际 Office target。PS 结构化失败向 TS 抛出，不再返回伪成功。
- Windows wps_ppt_set_active_target 改为验证目标并提示调用方传入精确路径；不再设置跨对话的进程全局锁。Mac/Linux 保留原行为。目标选择只在一次工具请求内部有效，跨请求必须重新携带 targetDocument。若同一文档有多个窗口，需要调用方先消除窗口歧义。
- 以 P4 CSV 逐项生成 P6 schema 分类（tool_reliability_p6_wps_target_audit_20261127.csv）：226 个 targetDocument、12 个例外（创建/打开/枚举、诊断、纯 TS 校对、PPT target 验证）。源码共享机制覆盖不代表逐项行为测试。

## 源码验证

- 隔离六补丁基线：.test-venv/_p4_source_audit_20261127/wps-office-mcp。P6 补丁在独立 materialized 源码中 git apply --check 成功；PS 全量 AST 检查通过；既有上游 node_modules 依赖连接到隔离材料化目录，TypeScript tsc --noEmit -p tsconfig.json 通过（没有编译产物、没有安装依赖）。
- 旧 bridge 用例分组通过 35 + 61；完成模拟集合修订后复跑首组 35 项通过，全部 bridge 最终结果均基于最终模拟器；新增用例首轮 33 passed/2 failed，原因是模拟集合的 Item 只接受数字索引；修正为按名称或数字索引后复测并新增缺表反向用例，36 passed。
- 新增模拟覆盖 Excel/Word/PPT 同名文件、无目标歧义、精确路径及大小写/斜杠、错误名称、缺表不回退、不同应用的公共 save、非活动 Word 光标拒绝、PPT/Excel 窗口归属、同文档多窗口拒绝、并发 TS request-local context。
- 最终分组报告位于 .test-venv/_p6_target_audit_20261127/：

| XML | 通过 | 失败 | 跳过 |
|---|---:|---:|---:|
| first_final.xml | 35 | 0 | 0 |
| old_remaining.xml | 61 | 0 | 0 |
| new_final.xml | 36 | 0 | 0 |
| provider.xml | 72 | 0 | 0 |

针对本轮已有 tracked 文件的 CRLF-aware git diff --check 通过（保留已有 CRLF 文件行尾）。

合计 204 个不同用例通过（96 既有 bridge、36 新增 bridge/TS、72 Provider/release metadata/Excel readback/writeback/bundled npm），0 最终失败、0 跳过。保留 new.xml 的首轮失败记录，不计入最终数字。所有测试使用隔离源码及 mock，不运行真实 WPS，不接触真实业务文档，不修改已安装 Provider/Runtime/Desktop，不提交或推送 Git。

## 未验证及后续风险

1. WPS 的 ROT GetActiveObject、IUnknown identity、文档/窗口属性在真实 WPS 不同版本中可能不同：如果 COM 无法取得已运行对象、归属不能证明，就失败关闭而不盲目启动/修改。最终集中构建后须以无商业数据的临时文件验证多文档同名路径、Word 选择、Excel 窗口、PPT 播放、公共保存/转换与 MCP schema，尤其 WPS 已打开却不可访问的情况。
2. 本轮只解决文档/窗口目标漂移，本身不保证任意工具写入完整性、回滚、结果读回，也不消除其他用户在同一文档上的并发编辑或跨进程竞争；应明确携带 targetDocument，避免边操作边关闭/重开同路径文件。
3. 后续优先：Excel cleanData 0/false/日期/公式保真；updateChart 部分成功/失败处理；replacePptImage 先删后加的破坏性顺序；空 catch 分级；其他组件和 Office 操作的异常结果、读回与不确定状态。
4. 本轮不代表已安装版本生效。集中构建、安装、实机验证推迟至后续源码优化收敛后。
