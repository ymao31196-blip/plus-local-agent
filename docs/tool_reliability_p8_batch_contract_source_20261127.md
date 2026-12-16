# P8：Windows WPS 批量操作、部分失败与清理合同（源码验证）

日期：2026-11-27（用户时区 Asia/Tokyo）

## 范围

承接 P4 的 476 registry 行、238 个 WPS 源码映射审计及 P5–P7 修复。不宣称全部工具实机通过。本轮只修改仓库补丁、测试、清单与文档，未构建、安装、重启或操作真实 Office/用户业务文档，未提交或推送 Git。

新增第九补丁 \`provider_patches/wps-office/windows-batch-operation-contract.patch\`，登记 \`provider_specs/wps-office.source.json\`，更新两处预期补丁列表。补丁 SHA-256: \`47e8e80960d6fbc229fae3db738c611c849e756716048cb6239fd1cb009b07e8\`。涉及 bridge PowerShell 与 TypeScript 6 个工具/客户端模块。17 个写入 action 重做，7 个只读 action 的异常处理修改（9 处原空捕获）。新增 synthetic COM 测试 \`tests/test_wps_windows_batch_contract.py\`。

## 批量写入约束

- 先验证完整目标集合及参数，避免在第二项无效时第一项已经写入；执行阶段逐步读回，失败返回已确认完成步骤数量、最后完成步骤和失败步骤；明确可能已部分写入、检查后再重试。此处不是事务，无通用自动回滚，不保证真实 COM 无并发争用。
- PPT replacePptText 遍历组合/表格与普通文本，精确、区分大小写字面匹配；按出现次数计数（另返回改变的 frame 数）；取消模糊换行替换，读回允许 Office 换行归一。写整个 TextRange 可能改变混合字符样式，真实 Office 需验收。预检不允许无法读取的目标变成缺失项；已有编辑造成 stale text 时拒绝覆盖。
- smartDistribute 严格接受 shapeIndices 或旧式精确 shape name 集合，拒绝重复、无效索引、隐式全选及几何非法；按方向执行并读回。addAnimationPreset 严格选择形状及类型；验证动画序列增量、形状身份、效果和时长。使用正式 COM 枚举而非默认猜测。
- addSlide/slide.add 验证 layout/position 和文字目标；空白版式不得塞入无目标文字，多正文占位符时拒绝模糊填入。新增页后核对数量、位置及唯一标题/正文占位符。setSlideTitle/Subtitle/Content 使用实际角色（标题 1/3/5，副标题 4，正文 2/7）而非混用枚举或随意取第一文本框。新增页后填充失败仍可能留页，返回已确认步骤。
- unifyFont/slide.unifyFont 按指定页及 includeTitle/includeBody；applyColorScheme 按指定页，拒绝未知配色，RGB 转 COM BGR；四个美化 action 明确只执行可验证字体/文字颜色，不承诺几何排版。对混合格式、WPS 形状标志、组与合并表格的真实 COM 兼容性仍需验收。
- updatePivotTable：name/cell 二选一、目标工作表绑定，所有行列筛选及值字段预检；值字段按唯一源名称或精确显示名定位；新增值字段显示名 AGGREGATION of FIELD；验证相应 orientation / aggregation / value field existence。refresh ACK 不等于独立核实源值；后续字段变更可影响原字段顺序，未承诺全局顺序或整表渲染读回。

## 临时图表和读不完整

- exportRangeAsImage：绝对路径与格式相符、不覆盖既有输出。验证范围归属，把图片导出到同目录随机临时文件；检查文件格式头、COM 导出 ACK、原图表名称集合，证明新对象身份才清理，避免删掉未知/原有图表。清理失败或未知图表残留不发布新文件，明确不确定状态；移动 staged 文件前检查图表清理，后检查最终文件头。文件头通过不代表内容/渲染正确；实际 WPS 剪贴板、图表粘贴与并发调度仍需测试。
- getAppInfo/getActivePresentation/getSlideInfo/getTextBoxes/findPptText/getTrackChangesStatus/diagnoseFormula：读取异常警告、未知修订数/选择状态为 null 的场景；显式验证 null 文本/修订集合和直接前驱可读性（PowerShell ScriptProperty/COM getter 可能吞异常返回 null）。没有可验证直接前驱也不宣称无依赖。只读警告最多保留 20 条加超额计数，bridge complete=false。Windows TypeScript 请求局部 AsyncLocalStorage 收集并附加警告，不串到其他请求，保留部分可读结果。findPptText 原顶层形状查询范围未扩展为递归；未承诺所有只读覆盖及所有依赖引用均能被 COM 枚举。
- P7 40 个精确空 catch：移除/替换 35 个，其中 partial_write 18、write_target_probe 7、cleanup_failure 1、read_partial 9；保留 5 个 Get-Wps* 可选兼容性探测，不把兼容性回退等同业务写入成功。详见 P8 CSV。本统计只描述精确空 catch，不是所有异常处理、工具调用或运行故障的覆盖率。

## 测试夹具修复

首次 25 个 smoke：20 通过、5 个读取警告用例失败，发现 PowerShell 属性读取可能返回 null，修正后重新验证。随后并行测试使用仓库下 basetemp，原 stack fixture 的 git apply 在父仓库子目录可对补丁全数跳过但返回 0，错误测试结果不纳入源码验证。修复 \`tests/test_wps_windows_bridge_contract.py\` ：隔离测试树 git init，git apply --verbose 并断言没有 skipped patch；确认最终测试实际加载完整九补丁。正式 source_provider_setup 使用独立 Git 克隆，不是该测试夹具路径。未改已安装运行时。

## 最终验证

- 隔离九补丁 stack 测试实际加载且应用成功；最终完整 PowerShell AST PASS，TypeScript tsc --noEmit -p tsconfig.json PASS（既有依赖、未安装、未生成编译产物）。
- P8 行为测试 86/86 passed，0 failed、0 skipped。
- 54 个 PPT/并发警告用例（batch-ppt-final.xml），32 个 Excel/读不完整用例（batch-excel-read-final.xml）。
- 测试 XML：\`.test-venv/_p8_batch_audit_20261127/\`。全部最终回归通过：

| 最终报告 | 用例 | 失败 | 跳过 |
|---|---:|---:|---:|
| batch-ppt-final.xml | 54 | 0 | 0 |
| batch-excel-read-final.xml | 32 | 0 | 0 |
| bridge-a-final.xml | 71 | 0 | 0 |
| bridge-b-final.xml | 61 | 0 | 0 |
| integrity-final.xml | 58 | 0 | 0 |
| provider-final.xml | 72 | 0 | 0 |
| 合计不同用例 | 348 | 0 | 0 |

独立解析 XML 并按 classname/name 去重验证 348 个成功用例；不重复计入 smoke 或无效跳过补丁的测试。测试夹具真实应用结果与 AST/tsc 被检源码的七个文件逐字节一致。Git diff --check 默认提示原文件 CRLF；保留已有行尾格式，使用 core.whitespace=cr-at-eol 验证无空白错误。

## 后续

P9 转向其余 Provider 与 Native 能力，对 P4 inventory 中未进入 WPS 映射的 238 行（core 64、runtime 42、windows-management 24、额外 office 22、computer 18、skill-library 18、browser 15、其他 35）重新按风险分组，先核对 P0–P5 已修复项，避免重复工作：执行入口、参数、超时/取消、错误传递、部分副作用、幂等与状态恢复，重点排查文件/浏览器/其他 Office 引擎及技能执行等。此阶段继续只做源码和隔离测试。最终集中构建/安装后，用独立临时 Office 文档进行实机验收，尤其 P8 透视表、PPT 占位符、组合表格、动画及导出。不要把模拟通过等同安装版本或用户业务文档实机通过。
