# P7: Office 写入完整性与数据安全（Windows WPS 源码验证）

日期：2026-11-27（用户时区 Asia/Tokyo）

## 基线及范围

继承 P4 的 476 registry 行、238 个 WPS 源码映射审计和 P5/P6 修复。P7 聚焦三个已确认的数据破坏/部分成功风险，不宣称 476 个工具逐个实机成功。仅修改仓库源码、测试、清单和维护报告；未构建、安装、重启、修改已安装 Provider/Runtime/Desktop，未操作用户业务文档，未提交或推送 Git。

新增 provider_patches/wps-office/windows-write-integrity-contract.patch（第八个补丁）。上游四个文件：scripts/wps-com.ps1、src/tools/excel/data.ts、src/tools/excel/chart.ts、src/tools/ppt/image.ts。更新 provider_specs/wps-office.source.json 及两项发布/Provider 期望列表测试。新增 tests/test_wps_windows_write_integrity.py。

## cleanData

- 先验证全部 operations 及单个局部矩形 A1 区域所属工作表，拒绝空操作、未知操作、合并/混合合并区域、跨表区域；任一预检失败时不开始清洗。
- trim 仅处理非公式文本；暂时用文本格式写入，再恢复原 NumberFormat 并读回文字、公式状态和格式，避免 "001" 转数字及 "=1+1" 转公式；真正空白与零值、false、空字符串公式分开识别。
- unify_date 只对已经采用可识别日期格式的数值单元格改显示格式为 yyyy-mm-dd；不把数值改成字符串，不推测普通数值或日期文本的含义，不动公式。读回底层值、类型、格式与公式状态；跳过数量返回。原时间小数仍保留。
- remove_empty_rows 只对全部非公式、Value2 为 null 的行执行显式 xlShiftUp。所选范围必须含 UsedRange 的列宽及底行，否则拒绝，避免移动/错位范围外数据。保守限制可能拒绝有额外格式、其他独立数据块的工作表。按 operations 顺序执行，先 trim 可能使纯空白文本成为空单元格。
- remove_duplicates 保留首行表头；含公式或混合公式的范围拒绝（避免按计算值删掉公式行）。原生删除/去重合约只代表 COM 确认，不捏造删除后的全部内容及数量读回。清洗执行中失败报告已完成阶段、当前阶段已确认变更数，以及可能部分改变的状态，未声称回滚。

## updateChart

- chartName/chartIndex 二选一，不在错误名称与索引之间回退。预检属性类型、图表类型、legend position、隐藏图例冲突、十六进制颜色、源范围归属、可预判的系列数量。先更新数据源/图表类型，再更新标题、图例、标签、颜色。
- 标题、图例可见性/位置、图表类型、各系列 HasDataLabels、各系列填充颜色逐项读回。颜色列表可覆盖前 N 个系列，超出系列数拒绝；源/类型改变后重新获取系列集合。
- 显式 false 和空标题不被忽略。数据源 SetSourceData 为原生确认，未做跨图表类型普适的数据源读回；明确列出 verifiedProperties 和 unverifiedProperties。系列 hasDataLabels 的读回不等价于验证每个点最终渲染。
- COM 抛错或读回不匹配时 success=false，失败属性及已完成列表在错误文本和 bridge data 中返回；同一工具可能已有部分变更，无通用自动回滚，要求检查后再试。P6 client 会把错误文本返回到工具 handler。

## replacePptImage

- 校验页码、唯一形状索引/名称、原形状为图片、明确路径对应现有普通文件及原布局可读。预先记录原有 shape IDs，杜绝返回错误既有 ID 时清理其他原形状。
- 新图嵌入，确认新 ID 不属于原有集合，读回形状类型、几何、旋转和层级，将新图移至旧图之上（msoSendBackward，须观察到进度）。确认新旧同时存在、总数符合预期后才调用 old.Delete()。
- 按 ID 检查删除后的旧图缺失、新图存在及原图层级、几何。失败时只有证明原图仍存在才尝试清理已知新图；如果原图已删除，则保留新图。如果 AddPicture 在返回 ID 前已插入、返回错误 ID、清理失败等，报告不确定状态而非删除未知形状。不能保证保留图片裁剪、动画、特效、超链接或原名。
- 恢复验证仅确认原图存在和 staged replacement 缺失/形状数量匹配，不宣称恢复所有可能版式；用户再次调用前须检查。没有通用事务原子性。

## 验证

八补丁栈在隔离源中成功应用；全量 PowerShell AST、TypeScript tsc --noEmit -p tsconfig.json 通过。TypeScript 使用既有 pinned 上游依赖的隔离目录联接，未安装依赖、未生成编译产物。模拟器包含可观察写入计数、数据类型、公式、原生调用、错误注入、COM no-op、形状身份及图层。新增 58 项全部通过；P6 全桥接 132 项及 Provider/发布/Excel 读写/npm 打包源码约束 72 项回归通过。

最终 XML 位于 .test-venv/_p7_integrity_audit_20261127/：

| 报告 | 通过 | 失败 | 跳过 |
|---|---:|---:|---:|
| integrity_final.xml | 58 | 0 | 0 |
| bridge_a.xml | 71 | 0 | 0 |
| bridge_b.xml | 61 | 0 | 0 |
| provider_final.xml | 72 | 0 | 0 |

合计 262 个不同用例，0 failed / 0 skipped（不重复计入早期 smoke.xml/preflight.xml/provider.xml）。所有行为测试是源代码 + synthetic COM，不操作真实 Office。

## 空 catch 全量源审计及 P8

P6 Windows bridge 文本中精确空 catch 共 47 处；P7 三个 action 删除 7 处，剩余 40 处，详见 tool_reliability_p7_empty_catch_audit_20261127.csv。分类不是已修复标记。Get-Wps* 可选探测应保留语义，不机械替换。只读捕获须避免把不可读取当作不存在；写入相关捕获优先明确目标、预检、失败状态与读回：

1. updatePivotTable：查找回退、removeValueFields、refresh failure。
2. PPT Replace-InShapeTree、slide.add/addSlide 内容写入、smartDistribute、slide.unifyFont/unifyFont、配色/美化/动画等批量写入漏报；setSlideSubtitle/setSlideContent 的占位符识别。
3. exportRangeAsImage 的临时图表清理失败，以及只读诊断/发现工具部分读取的警告。
4. 后续转入其他 Provider 的工具源合同及端到端不确定状态审计，不将本轮 262 测试计为全部工具实机验证。

## 实机验收尚未进行

最终集中构建/安装后，需实际用独立临时 WPS 工作簿/演示文稿确认 P6 ROT 和对象 identity、P7 COM Value2/NumberFormat/HasFormula/MergeCells/UsedRange/Chart.Series.HasDataLabels/Shape.ZOrder 等兼容性；PPT 换图对真实图片裁剪及视觉效果需另行检查。COM 写操作本身可能部分生效或跨进程争用，仍需失败后先查状态，不盲目重试。

分类计数：cleanup_failure=1, compatibility_probe=5, partial_write=18, read_partial=9, write_target_probe=7。
