# 历史行程、地图与统计

[English](history.md) · [安装与选项](guide_zh.md) · [文档入口](README.md)

本页对应 2.3 系列。使用 v2.2.0 时，可查阅[随该版本发布的指南](https://github.com/Wuty-zju/ha_ninebot/blob/v2.2.0/docs/history_zh.md)。

使用随包仪表盘卡片回放及对比已保存行程，使用 HA 原生视图查看定位、日期和趋势。回放界面处于预览阶段，档案 Action 和存储可独立使用。

<a id="ride-keepsakes"></a>

## 两趟通勤同图回放、骑后小票与骑行月报

- **问这几趟。** 在地图上选择 2–5 趟后，点 **⋯ → 问这几趟**，可追问“去掉第二趟呢”，查看重算后的平均能耗、参与统计的行程和里程。[三趟示例](assistant_zh.md#ask-map-selection)
- **同图比较。** 打开[助手比较结果](assistant_zh.md#compare-saved-rides)的地图链接。每趟路线有独立编号，遇到重叠标记，按车辆和出发时间选择。选中行程后，距离、时长和耗电随之切换。只保存起终点的旧行程也参与整趟统计。
- **骑后小票。** [导入 Companion 通知蓝图](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.18%2Fblueprints%2Fautomation%2Fninebot%2Fride_receipt.yaml)，选择车辆的「车辆行程事件」实体，填写手机的 `notify.mobile_app_…` 通知动作。新行程完成时发送一次里程、时长和已知耗电量，点通知即可回看。短时间内数据修订沿用同一条通知标签，支持替换的客户端会更新原小票。启动补录及迟到的历史记录不触发新行程提醒。
- **收藏与月报。** 在 HA 侧栏打开 **Ninebot Ride Archive**，选择账号，点地图上方的日期，展开**行程收藏**后勾选行程，保存到当前浏览器的「周末路线」或「通勤路线」。选择月份即可生成 PNG 明信片。默认只显示里程、时长和耗电量，可单独勾选最多五趟的路线示意图。打开收藏、导出时重新读取获准行程。月报统计所选行程，缺失值附覆盖数。
- **用手机 GPX 对照骑行。** 在[独立网页示例](#standalone-replay)选择本机文件，同图可看虚线路线、GPS 里程与记录时长。浏览器按段累加相邻点距离，分段之间的间隔单独留出。各点有明确时区且按时间排列、各段时窗互不重叠时，显示各段累计时长。车辆统计和明信片仍取自九号行程档案。

<a id="offline-ride-journal"></a>

## 保存可离线打开的骑行记录

在**行程收藏**中按想阅读的顺序选车次，点**下载骑行记录（HTML）**。用手机或电脑打开文件即可查看、搜索或打印。逐趟列出里程、时长和耗电，合计同时注明每项有几趟提供了读数。缺少部分数值时，该项总量显示为**未知**。

需要日期时勾选**附上出发日期**，按上海时区显示到天。文件里只有所选读数和可选的日期，车辆名称、标识、路线及精确出发时刻留在档案内。下载时会逐趟读取摘要，并核对当前用户对文件中每辆车的权限。已下载的副本可由持有人继续离线阅读。[用合成行程体验](#standalone-replay)

## 下载行程表格

在仪表盘地图的日期筛选中选择一辆车和最多 31 天，点击**下载行程表格**。每行是一趟在所选日期内结束的本地行程，按上海日期归属。可以在 Numbers 或 Excel 中比较里程、耗电和平均能耗。缺少读数的单元格留空，实际为零的读数写为 0。

表格包含准确起止时间，并分别列出上报骑行时长和起止时间差。车辆标识和坐标保留在 HA 内。一次最多导出五页、500 趟。读取时档案变动或遇到日期矛盾，需核对范围后重新下载。超过上限可分段导出。

<a id="departure-hours"></a>

## 查看常用出发时段

导入脚本蓝图，为一辆九号车创建脚本，选择截至昨天的 1–31 个完整上海日期，默认 7 天。脚本读取本地档案，默认只向调用方返回报表。[导入蓝图](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.68%2Fblueprints%2Fscript%2Fninebot%2Fdeparture_hours.yaml) · [蓝图源码](../blueprints/script/ninebot/departure_hours.yaml)

为已保存的脚本指定响应变量，即可在其他动作中复用报表。报表包含起止日期 `start_date`、`end_date`、时区 `time_zone` 和状态 `status`。状态为 `observed` 或 `partial` 时，还会返回总趟数 `observed_rides`、从 00:00 到 23:00 的 24 个出发次数 `departure_hours`，以及所有并列高峰小时 `peak_hours`。档案覆盖成立且没有行程时，总趟数为零，`peak_hours` 为空数组。

档案覆盖要求每个所选月份的完整清单在该月最后一个所选上海日期结束后收到。若已存车次可能在所选日期出发，但缺少可信的起止时刻，也会视为覆盖不全。覆盖不全时，只要能统计出发记录，状态就是 `partial`；没有任何出发记录可归入小时，则为 `insufficient_evidence`。超过 500 趟时返回 `range_too_large`。后两种状态只返回日期、时区和状态。

如需运行后查看图表，启用 **Also show the chart in Home Assistant Notifications**（同时在此 Home Assistant 的通知中显示图表），并在 **Notification language** 中选择简体中文或英文。同一 Home Assistant 实例中的其他用户可以看到这条通知。通知列出所有并列的高峰时段，并注明覆盖是否不足。超过 500 趟时请缩短日期范围。

自定义脚本或手机快捷指令可调用 `ninebot.get_recorded_trips`，设置 `projection: departure_profile`、一辆车的 `device_id` 和含首尾两天的 `start_date`、`end_date`。一次本地读取即可返回相同报表，统计在所选上海日期出发且起止时刻有效的已结束行程。响应只包含汇总。

使用分页格式 `projection: departure_hours` 的调用方仍可逐页累加同一小时的次数，直到 `next_cursor` 为空。解读零次前，请核对月列表的回执时间和第一页的 `coverage.has_unplaced_departures`。

<a id="calendar-ride-summary"></a>

### 按日历时段统计通勤

选择一本标有实际通勤或其他骑行时段的日历。在 **开发者工具 → 动作** 选择 **Ninebot：统计日历时段内的行程**，选好一辆车和日历。起止日期都留空时默认查上海时间上一个周一至周日，也可以指定 1–7 个已经结束的日期。

行程须在所选日期出发，且从出发到结束都落在同一个定时日程内。两个日程重叠，同一趟只统计一次。在所选日期出发、但只与时段部分重叠的行程计入 `overlap_only_rides`。全天事件会单独计数。周日跨午夜的行程按出发日归周。

定时日程跨过所选日期的第一个零点或从该零点开始时，`rides_in_progress_at_start` 单独给出档案中当时已在途的最少趟数。证据不足时趟数留空。行程总计仍按出发日归属。

结果包含匹配趟数、公里、秒、Wh 和按里程加权的 Wh/km。明确上报的 0 Wh 参与计算。如果一趟没报耗电，总耗电与平均能耗留空，同时列出有读数的趟数。`partial` 表示只能说明已观测的匹配行程；`insufficient_evidence` 表示档案不足以判定趟数；`no_timed_windows` 表示这本日历在该范围没有可用的定时时段。一轮最多处理 128 条日程、500 趟已存行程，超过时可缩短日期范围。

调用者需要能读取该车辆的历史，并有权读取及使用所选 HA 日历。动作只从日程取时段，回执和脚本变量均省去标题、地点与备注。车辆数据取自本地档案，日历由用户已配置的 HA 提供方读取。[HA 日历动作](https://www.home-assistant.io/actions/calendar.get_events/)

```yaml
action: ninebot.get_calendar_ride_summary
data:
  device_id: YOUR_NINEBOT_DEVICE_ID
  calendar_entity_id: calendar.commute
response_variable: commutes
```

<a id="export-ride-calendar"></a>

## 把行程导入个人日历

**按日期导出。** 在仪表盘的行程卡片里打开**选择行程 → 日期与车辆筛选**，选一辆车和最多 31 天，再点**下载行程日历**。选定日期按上海时间的行程结束日计算，一份文件最多 500 趟。用户有这辆车的行程读取权限即可下载。文件包含起止时间、里程、时长和能耗。每个事件的匿名标识来自账号档案、车辆和行程三者。同账号重加、把该档案迁移到另一台 HA 或修订行程时间，标识都保持一致。重复导入同一标识如何处理，取决于日历应用。

如果月份缺少覆盖到所选日期之后的完整清单，或可能落入所选日期的车次缺少起止时间、起止倒置或时间互相矛盾，页面会提示本地记录可能不全。没有可用车次时不生成文件。下载前会重新核对权限和档案版本。自动化也可以调用 `ninebot.get_recorded_trips`，设置 `date_basis: end` 和 `projection: calendar_events`。[iCalendar 事件标识](https://www.rfc-editor.org/rfc/rfc5545#section-3.8.4.7)

**手选车次。** 在**行程收藏**中选择**导出格式 → 日历（含准确起止时间）→ 下载日历（ICS）**。下载时 HA 会重新核对所选车辆的权限。同一趟上报的两组时间互相矛盾时，日历跳过这一趟，已知耗电仍可参与比较。用日历应用打开文件，选择导入到哪个日历。Mac 上可在「日历」中选择「文件 → 导入」。选「在我的 Mac 上」即可将行程保存在本机。[Apple 日历导入说明](https://support.apple.com/zh-cn/guide/calendar/icl1023/mac)

每个事件包含已存起止时间、里程、时长和能耗，按日历自己的时区显示。事件标记为私密、空闲，文件还包含用于识别同一事件的匿名标识。生成前会逐趟复核权限，并报告成功导出的数量。同一行程出现多次只生成一个事件。起止时间缺失或互相矛盾时跳过。同一趟行程再次导出时，只要 HA 访问地址、登录用户、九号账号和车辆标识相同，就沿用同一事件标识。各日历应用自行处理重复导入。

收藏导出需要 HTTPS 或本机地址。按日期和按收藏导出的事件使用各自的标识；重复导入同一本日历时，建议一直使用同一种方式。配置中开启**行程日历**后，可在 HA 的日历侧栏浏览持续更新的本地档案。[HA 日历](https://www.home-assistant.io/integrations/calendar/)

<a id="ride-quiz"></a>

## 猜猜是哪趟行程

在**行程收藏**勾选两至五趟。点**看读数猜行程**，根据里程、时长和耗电量判断；点**看路线轮廓猜行程**，还可看到一段连续采样的线条，由浏览器在本地绘制。旧行程若只剩起点和终点，会使用已存读数出题。

按车辆和出发时间选择，也可直接点**揭晓行程**。点**在地图查看**可在原地图打开对应记录。出题、揭晓和打开回放都会复核当前权限；换账号或撤权会清空当前题目。也可用[独立示例](#standalone-replay)体验。

<a id="commute-scatter"></a>

## 比较最近四周的通勤

1. 在 HA 侧栏打开 **Ninebot Ride Archive**，选择账号，点日期，展开「行程收藏」并勾选车次，选择「通勤路线」，点击「保存所选到收藏」。下次查看时选择「通勤路线 → 打开收藏」。
2. 散点图按上海出发日期选取今天和前 27 天的通勤收藏。横轴为分钟，越靠左用时越短。纵轴为 Wh/km，越靠下每公里越省电。展开「用时最短」或「平均能耗最低」可查看所有并列车次，两项分别按有对应测量值的行程评选。 并列按原始读数判断。时长有冲突时，该车次仍可比较有读数的平均能耗，时长排名和散点图会略过它。
3. 点选散点即可在同一张地图打开该趟行程。标记重叠时，按车辆和出发时间选择。「图中行程」也支持键盘。只有起终点的行程显示两个标记，仅有摘要的行程仍可查看统计。

展开「兼顾用时和能耗」。例如，一趟要 6 分钟、平均 75 Wh/km，另一趟要 10 分钟、平均 50 Wh/km，两趟都入选。若第三趟要 11 分钟、平均仍是 50 Wh/km，第二趟用时更短，列表就保留第二趟。完全并列的车次保留原编号。缺少耗电量、里程无效或时长记录有冲突时，这趟不参与双指标比较。点选入选车次即可在同图回放。

平均能耗使用该趟已记录的 Wh 除以公里数。里程大于零时，实测 0 Wh 可按零计入。缺耗电量的行程单列，仍可参与最短用时比较。缺时长或有效里程的行程另列。图旁计数以期间内有出发日期且可读取的通勤收藏为准。打开收藏读取本地摘要，点选时重新核对权限，按需载入已保存的轨迹。

## 选择展示方式

| 需求 | 使用方式 | 来源 |
|---|---|---|
| 当前车辆位置 | 设备位置 tracker / HA Map | 新鲜云状态；Recorder 可以留存已观察位置。 |
| 一趟或多趟路线与关联指标 | 随包历史地图卡片 | 账号本地档案。 |
| 按日期看骑行 | 原生 Calendar | 本地记录，不自动补云、不带 GPS。 |
| 日/月变化趋势 | get_statistics 与显式 import_statistics | 已核验汇总，导入后使用原生统计图。 |
| 自动化/自定义仪表盘 | 有响应的 Action | 有界列表/详情分块、来源、覆盖范围。 |
| 行程上报与车辆转换 | 原生 Event 实体 | 基线后的新／修订行程、稳定完成，以及具体状态转换。 |

历史行程/点数组保存在档案与有界响应，不塞进实体属性，不为每趟/每点创建实体。打开历史页面不提高实时轮询频率。

## 开启保存与同步

在账号配置中检查**自动同步历史详情（Beta）、自动扫描历史行程（Beta）、历史存储额度、每小时历史请求限额**。行程日历、自动同步历史详情和自动扫描历史行程均标注Beta，新账号默认关闭，已有选择保留。需要后台采集时再开启详情同步与历史扫描。关闭详情同步会保留记录并暂停后台工作。位置响应/展示授权是另一个选项，仍须保护私有 GPS 档案与备份。

首次发现为每车保存固定 baseline，从客户端下界 `200001` 扫描到首次月份。这是**客户端搜索政策**，不是官方最早历史边界；空月不证明更早没有数据。工作按预算持续并可重启续接，初次可能较久。新月、当前/上月变化与旧缺口独立增量处理，稳定已存详情复用，不反复全量下载。

月页/详情共享账号持久预算，默认每小时60次逻辑请求，数字输入框支持1–120，填写0则取消每小时配额（不推荐），车间公平轮转，优先级低于实时状态/控制。重试/退避、认证、暂停、备份和容量守卫生效；重启不重置正数预算；0仅取消每小时配额，仍保留请求串行与云端退避。近期详情可以有限复查稳定性；迟到/修正不要求重扫全部旧月。150–180 天本地风险带优先更早结束的待保存详情，但这不是服务器保证删除日期。

### 手动与增量控制

设备页的**同步历史、暂停同步**诊断按钮（同步按钮同时恢复暂停任务）使用同一 scoped Action，不操作车辆锁。历史修改需 HA control 权限，查看状态只需读权限。保存必须开启；自动同步关闭时，明确排队的手动任务仍能执行，但不自动开启新的扫描。

```yaml
action: ninebot.sync_history
data:
  device_id: REPLACE_WITH_VEHICLE_DEVICE_ID
  operation: synchronize
  # 可选：1–12个不同月份，仅补指定月份。
  months: ["202609", "202610"]
response_variable: sync
```

重复触发合并到在途工作；`force: true` 重扫所选列表，无月份时为本月，不丢弃或强制重下已保护几何。`sync_status` 查看状态，`pause`/`resume` 保留断点。已发请求不能撤回，但提交前再次检查暂停/世代。

兼容保留 `start/continue/status/cancel` 范围任务（最多 360 月，每次最多三缺月）及 `repair/repair_continue/repair_status/repair_cancel` 散月任务。它们共享预算，“访问过范围”不等于完整云历史。现代增量优先使用 synchronize，不反复新建重叠任务。

<a id="saved-track-review"></a>

### 查看即将满 180 天的行程轨迹

部分较早的云端详情只剩起终点。要看哪些路线已经保存在本机，可以导入[行程轨迹保全检查脚本](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.79%2Fblueprints%2Fscript%2Fninebot%2Ftrack_preservation_window.yaml)，选择一辆车后运行。默认查看从今天起七个上海日期内满 180 天的行程，按行程结束日计算。180 天用于安排检查，某趟还能取到多少点以实际响应为准。

| 本机档案 | 如何读结果 |
|---|---|
| 有行程清单，详情还未保存 | `missing_detail`。有详情引用时可以另行尝试获取。 |
| 云端明确标记所存路线为简化 | `server_simplified`。只看到两个点且没有简化标记时，显示 `two_samples`。 |
| 已存多点轨迹 | `sampled_unverified` 附有效点数。之后收到简化响应时，`latest_simplified` 会单独标出，先前保留的较好轨迹仍可用。 |
| 详情只有单点、空轨迹、无效点、尚未扫完或等待分类 | 按实际情况分别返回。这些行程的详情已经保存。 |

在 HA 动作中使用 `ninebot.get_recorded_trips`，将 `projection` 设为 `track_availability`，也可自行选择日期。默认按结束日筛选，每页只读本机档案，不含坐标。`counts_on_page` 只统计当前页；若 `pagination.has_more` 为真，用相同参数和 `next_cursor` 继续查。空页先核对月份覆盖。翻页期间档案变化导致游标失效时，从第一页重读即可。整个检查不消耗云端额度。

### 正确理解进度

- **同步状态**是当前采集阶段。“等待请求预算”是本地调度，不是向九号申请权限。检查 next_request_at、retry_at、sync_phase 与错误。
- **月份扫描进度**区分已处理、已核验和有缺口的月份。页数、总数、成员和引用需一致。响应中的月份无效或与查询月份矛盾时，该响应不进入统计，历史扫描保留捕获的原页作为缺口证据。
- **详情保存进度**仅以已发现 ID 为分母，100% 不证明发现了所有云行程，也不代表每条详情都有完整路线。
- **已同步，部分轨迹受限**表示基线扫描和详情保存已完成，部分路线只有简化轨迹、单点，或存在几何缺失、无效点或校验不全。可查看 `simplified_tracks`、`single_point_tracks` 和 `unavailable_tracks`，这些计数可能重叠。**已完成，有缺口**用于仍有月份未通过核验的情况。
- **最近成功同步**在接受页/详情进度时记录；任务完成另外由 last_completed 表示。当前待核验不会抹掉历史完成时间。
- **本月行程列表完整率**优先使用与当前显示回执匹配的同车同月已验证分页。保存的行程通过时间校验、次数和总里程也与该回执一致时，可用本地核对结果。其余情况按该回执返回的行程数计算。可查看 `coverage_basis`、`returned_coverage` 和 `verified_pages`。

账号列表缺车时不凭过期归属继续查询；保留历史，重新正向发现后可接续。一次缺失不证明物理解绑。

同步进度与控制位于设备诊断区域；同步状态和最近成功实体还需开启调试模式，日历随独立选项。诊断分类不改变 Recorder 的保留规则。

每辆车的**诊断**分区另有两个档案计数。**行程数量**按去重后的本地行程统计，覆盖所有月份，包含只有摘要的记录。**简化行程数量**统计本地选用的轨迹已被服务器标记为简化的行程。若服务器后来只返回起终点，本地保留的详细轨迹仍按详细行程处理。详情缺失或轨迹类型尚未确认的行程不计入简化数量。属性 `details_pending_classification` 显示已有详情但质量元数据尚待核对的记录数。关闭后台同步或调试模式后，仍可查看这两个计数。

## 添加历史地图

通过随包的 **Ninebot 行程卡片**回放档案轨迹，使用日历实体或 Ninebot 车辆设备 ID 指定目标。它与 HA 原生地图卡使用相同的原生地图组件。HA 自带的**地图**卡片显示设备定位实体和 Recorder 中的位置历史。[Home Assistant 地图卡片](https://www.home-assistant.io/dashboards/map/)

1. 安装并加载集成，检查历史/位置选项。
2. **仪表盘 → 资源**（必要时开启高级模式），添加 `/ninebot-static/ninebot-trip-card.js`，类型 **JavaScript 模块**。
3. 添加手动卡片，使用真实车辆 Calendar 或 HA device ID：

```yaml
type: custom:ninebot-trip-card
entity: calendar.REPLACE_WITH_VEHICLE_RIDE_CALENDAR
limit: 20
```

资源和可视化编辑器随包提供，无需另装卡片仓库。集成注册静态路径，**不会自动修改资源/仪表盘**。若提示 `Custom element not found: ninebot-trip-card`，确认集成已加载、资源类型正确，再强刷浏览器/App 前端；已安装版本可在集成页面查看。

点地图上方的日期选择行程。地图先显示档案路线以及本趟的里程、时长和能耗。选择**记录时间**，可以查看所选车辆在某个时刻的位置。

![合成双车叠加回放，已选车次下方显示里程、时长和耗电。](assets/replay/ride-map-zh.png)

关闭日历时可改用 `device_id: REPLACE_WITH_VEHICLE_DEVICE_ID`。多车最多五辆，可来自不同的已加载账号：

```yaml
type: custom:ninebot-trip-card
title: 行程历史
vehicles:
  - entity: calendar.REPLACE_WITH_FIRST_VEHICLE
  - device_id: REPLACE_WITH_SECOND_VEHICLE_DEVICE_ID
    name: 第二辆车
limit: 40
# 可选：含两端的上海业务日期。
# start_date: "2026-09-01"
# end_date: "2026-09-30"
```

limit 是**整页总数** 1–100，可以小于选车数；多车真正按最新优先合并，每车源页有界，空车不重复从头。修改筛选后本地读取，普通 HA 状态更新不反复查询历史。

### 重放已保存的轨迹

1. 点地图上方的日期，再点**昨天**，即可列出上海时区上一天骑过的行程，含跨午夜的车次。仪表盘和 HA 行程档案都提供这个入口。点一趟回到地图，或在**筛选**中更换车辆和日期。仪表盘按 HA 时区显示出发日期和时间。
2. 需要叠图时，在选择器中开启**比较行程**，用每行的 **+** 或 **−** 调整所选车次。最多同图查看五趟。点击地图上重叠的路线标记，可按车名和出发时间选择。切换车次保留视角。
3. 点右上角 **⋯**，查看当前车次与全部所选行程的统计。在此可切换路线、仅保留当前行程或询问助手。
4. 点**记录时间**，拖动时钟，查看各车在当前行程时间范围内最后一次观测到的位置。没有连续定位时，该车的标记消失。拖动在浏览器内完成，整趟统计保持可见。
5. **跟随回放**让地图跟随游标。**显示全部轨迹**将所选车次纳入视野。出现本地记录更新提示后，可以读取最新档案。

比较使用选中行程的摘要，包含只有一个点、起终点或无坐标的行程。合计包括当前行程。仅选一趟时显示一列。

| 指标 | 所选行程计算方式 |
|---|---|
| 距离、时长、能耗 | 分别合计所选行程的 km、记录时长及 Wh。 |
| 每公里能耗 | 总 Wh ÷ 总 km。 |
| 平均速度 | 总 km ÷ 记录时长之和（小时）。时间重叠的行程分别计入各自时长。 |

每项指标分别检查所需数值。横线及 **2/3 趟可用**表示三趟行程中只有两趟具备该指标所需的可用数值。确认的零值可参与合计及分子计算。每公里能耗要求每趟里程大于零，平均速度要求每趟记录时长大于零且无冲突。例如两趟行程合计 12 km、45 分钟和 240 Wh，平均速度为 **16 km/h**，平均能耗为 **20 Wh/km**。上述均值描述整趟行程。

选车器、地图和统计表使用同一份选择。每趟行程都关联车辆与来源月份，即使两辆车的行程编号相同，也能分别选择。

使用 VoiceOver 时，可激活带有车辆及出发时间的编号路线按钮，当前路线带有「已按下」状态。在 iPhone 上对回放滑块上下轻扫。Mac 上可使用滑块调节命令。[Apple 旁白手势指南](https://support.apple.com/zh-cn/guide/iphone/iph3e2e2281/ios)

卡片每次最多取 4 块，每块 512 行源采样，浏览器每程最多保留 4,096 个点。选择**读取更多已存轨迹点**从下一偏移继续。简化路线有两个可用点时分别显示起点和终点，单点则只标一个位置。云端后来返回简化数据时，档案仍保留已存的更好路线。180 天详细轨迹窗口属于服务器上报观察值。

本地缺少详情时，可开启[历史详情保存](#开启保存与同步)，或通过[查询 Action](#查询-action)显式获取该行程的详情。确认已保存后选择**读取最新**。

详细档案路线上的**相对速度 · 慢 → 快**按这趟行程自身的速度采样着色。点图例可切回车辆配色，其他车次保留各自编号。采样中断处断线，只有起终点或只有一种速度时不显示渐变。

在仪表盘卡片或 HA 侧栏的 **Ninebot Ride Archive** 中，选择一趟行程查看已存路线。点**记录时间**，拖到某个时刻，即可在同一张地图上查看一辆或多辆车当时的位置。当前行程决定时间范围，最长六小时。某辆车缺少 Recorder 定位时保留其档案路线，有定位观测的车辆才显示时间游标。保持当前选区时，关闭再打开记录时间会复用已读定位。切换到其他时段时，面板会读取那段时间的记录。

点选有颜色的档案采样点，可以看到整趟行程的出发时间。缺少逐点时间时，浮层会标明“采样时刻未知”。切到**记录时间**，定位点显示 HA 实际记录它的时刻。同时查看两辆有档案访问权限的车时，一辆车停用定位实体，另一辆车仍可按时间查看。

拖动时看到「5 秒前」，表示地图仍在显示游标时刻之前五秒的最后一次定位。「同点两次上报之间」表示这个时刻前后，Recorder 都收到过相同的坐标。定位失效或连续超过五分钟没有上报，该车的标记就会消失。读屏会逐车读出编号、名称和观测状态，方便区分同名车辆。

选中至少两辆车时，如果当前行程的时间轴后面有一段能显示每辆车的 Recorder 位置，就会出现**下一段各车均有定位**。点按可跳到这段的开头，再点可前往后续独立的一段。按钮复用已读取的记录；在跳到的时刻，各车各自显示最近有效的位置及观测状态。

HA 按定位实体 ID 保存历史。时间轴从当前定位实体最近的注册表变更起显示实测位置。替换、重命名或编辑该实体的注册设置，都可能缩短可见时段。打开地图时若定位实体重新绑定，页面会清除已读位置。行程档案中保存的路线仍可单独查看。旧注册表缺少有效日期时，时间轴从本次加载账号后首次确认该定位实体的时刻开始积累。

位置和时刻来自 HA Recorder。每次选定范围读取一次，拖动在浏览器内完成。定位实体不可用或超过五分钟没有观测时，路线断开，该车的游标消失。可查看的范围取决于 Recorder 保留期、实体读取权限和账号的定位开关。Recorder 的旧明细到期后，仍可查看已存的九号档案路线。[HA 历史记录](https://www.home-assistant.io/integrations/history/)

### 两趟车都经过了哪里？

在卡片或 **Ninebot 行程档案**中选至少两趟，打开地图下方的**共同采样区域**。每个编号方块表示在这个固定网格中，至少两趟行程有已保存的采样。点击图上方块或下方同编号的区域按钮，再按车辆和出发时间选趟。键盘也可以用 Tab 移动焦点，用回车或空格选择。

计算在浏览器内使用已经加载的档案。缩放地图或拖动 Recorder 时间轴时，网格保持固定。同一趟在同一格内出现多次只计一趟。仅有端点、已抽稀或未读取完整的轨迹分别列出覆盖情况。要判断两辆车是否同时经过，还需要各自的时间观测。

### 导出一趟行程的轨迹采样

在仪表盘卡片或侧栏 **Ninebot Ride Archive** 中选择一趟已保存的行程，打开**详情 → 下载归档轨迹采样（CSV）**。文件下载到当前设备，包含精确坐标。每行保留原始序号、经纬度、速度采样和辅助读数。序号缺段可见，只剩起终点的旧行程会分别标明两个端点。

云端采样的逐点时间、坐标系和速度单位仍待确认，CSV 的采样时间列留空。要查看带实测时刻的位置，可在地图中切到**记录时间**。每次下载最多读取 5,000 个本地档案源采样，保存前会再次核对位置访问权限。

### 地图隐私与单位

当 Home Assistant 提供 Map Tiles 和匹配的地图前端时，卡片使用系统底图和深浅色主题。瓦片请求由 Home Assistant 的地图服务处理。旧版使用随包分发的 [Leaflet](../custom_components/ninebot/frontend/vendor/leaflet/LICENSE) 展示和重放轨迹，无底图。[Home Assistant Map Tiles](https://www.home-assistant.io/integrations/map_tiles/)

开启“显示车辆位置”可查看保存的原始坐标。坐标系和轨迹第四列的物理含义均待验证。详情动作保留该列原键 `distance_delta_raw`，包括数值 0。

切换用户、连接或车辆范围，失去档案访问权限或移除卡片时，卡片会清理轨迹缓存。只改日期时，档案通知连接正常才会保留已选路线。档案更新后，旧列表页失效。轨迹在卡片打开时保留于浏览器内存。显式动作返回的 GPS 数据可能进入自动化 trace。

行程日历和长期统计图可在同一仪表板上各自配置原生卡片。已有 YAML 中的 `statistics_entities` 仍可保留。

<a id="local-archive-replay"></a>

## 打开本地行程档案

在 Home Assistant 侧栏打开 **Ninebot Ride Archive**，或访问 `/ninebot-archive`。有多个账号时先选账号。点地图上方的日期，在**日期与车辆**中选择车辆和上海业务日期，点击**查看行程**。点一趟回到地图。叠加时重新打开日期，点**对比另一趟**再选车次。点 **⋯** 看整趟统计和助手入口。

如果昨天只有一趟，点**对比另一趟**会展开日期筛选。选另一趟通勤的日期，点**查看行程**。即使第一趟在新日期范围以外，地图仍保留它和刚才看到的采样点。选中第二趟即可同图比较。

面板使用当前 HA 登录身份，读取本地档案分页和已保存的详情。账号需开启“显示车辆位置”，受限用户需有车辆日历和定位实体的读取权限。切换账号或断开连接会清空选择、轨迹与统计。面板收到撤权通知后清空当前视图，丢弃仍在途的旧结果；连接期间另有每十秒一次的内存权限复核。HA 提供 Map Tiles 时，面板使用系统地图与已配置的底图服务。行程轨迹在浏览器内绘制。旧版前端或未提供 Map Tiles 时使用随包附带的本地网格。

每页显示 20 条行程，内存保留最近浏览的五页。返回缓存页时复用已读列表。面板退到后台即清空地图并暂停回放。回到前台后先核对当前账号和定位权限；档案版本一致时恢复页码，再从本地重新读取当前行程的轨迹。档案有变化时重新分页，已撤权的路线和统计保持清空。

<a id="standalone-replay"></a>

## 在 Home Assistant 外试用回放

在本预览版本源码根目录运行 `node examples/ride-replay/serve.mjs`，用浏览器打开 **http://127.0.0.1:8765/replay/**。选取两辆车分别在 8 月和 9 月的行程，对比统计，再拖动回放滑块。两条行程的上游编号相同。切换行程或拖动滑块会更新当前轨迹点，每条行程的整程里程和耗电量保持不变。

[独立示例](../examples/ride-replay/) 在本机读取随源码附带的合成路线，与仪表盘卡片共用行程选择、轨迹读取与回放统计。查看自己的档案可用 [HA 本地行程档案面板](#local-archive-replay)或仪表盘卡片。

## 行程摘要与车辆事件

月/日/最近行程数值继续使用Sensor，保留有意义的身份、单位与历史。Wh/km统一称为**平均能耗**。本月/今日/昨日都有距离、次数、时长、能耗、平均能耗；日均能耗使用同一个完整行程集合的能耗/距离，不拿日图距离混算部分列表能耗。无行程或零距离时不虚构平均值。最近行程是单条记录，保留距离、时长、能耗、平均能耗和最高/平均速度，不新增恒为1的重复次数实体。

**车辆行程事件**合并此前两个最近起止Timestamp实体。通过原事件的`latest_start_time`、`latest_end_time`和小体积、不含GPS的`latest_ride`属性读取，事件身份保持，引用旧Timestamp的自动化需改用这些属性。Event状态是HA观察到事件的时间，不是物理起止时间。`reported`为新近行程上报，`updated`为上报内容修订，`completed`为稳定完成确认，`late_reported`为迟到完成确认。不会仅凭上电状态推断骑行开始，历史导入只更新最新记录属性，不补发旧事件。

**车辆状态事件**逐项发布具体类型：`powered_on/off`上电/断电、`charging_started/stopped`充电开始/停止、`locked/unlocked`车辆上锁/解锁、`seat_locked/unlocked`座桶锁定/解锁。每个事件的`changes`保留同轮完整变化，`summary`为该项本地化摘要；`observed_at`为云观测时间，`observation_revision`标识同一回执。旧`state_changed`只用于恢复旧显示，不再新发，相关自动化过滤条件需更新。

默认开启的**启用车辆事件（Beta）**同时控制两类事件，保留用户逐实体禁用选择。启动、重新开启、重连、未知值及观测断档只建基线。完成确认保持持久去重；实时上报/修订采用有界运行时游标，不宣称物理推送，不新增云端轮询。

时长底层原始秒保持，默认以小时显示**四位小数**，日历详情同步。显示迁移只执行一次，之后用户自定义单位/精度继续保留。重放卡片显示仍按秒表达**45秒、31分46秒、1小时2分3秒**。

诊断实体可以进入 Recorder，可按需显式配置排除。月度和每日汇总的校验条件见[覆盖与统计](#覆盖与统计)。

## 查询 Action

在开发者工具动作或支持响应的脚本中使用，目标为 **HA 车辆 device ID**，不是九号 SN。月份 YYYYMM，日期含两端并按上海业务日。可按已安装版本查阅[2.3 动作字段](../custom_components/ninebot/services.yaml)或[正式版 2.2.0 动作字段](https://github.com/Wuty-zju/ha_ninebot/blob/v2.2.0/custom_components/ninebot/services.yaml)。

| Action | 范围 | 云与写入行为 |
|---|---|---|
| get_first_ride_date | 查询单车本地全档案的首趟出发日及周年数。 | 本机只读，按上海日期归属。 |
| get_recorded_trips | 按日期分页，每页 1–100 条，默认从早到晚。`sort: desc` 可从近到远；`date_basis` 可选 `overlap`（默认，有重叠）、`departure`（出发日）或 `end`（结束日，与周回顾一致）。已有调用的 `departures_only: true` 继续按出发日筛选。翻页沿用原日期规则和顺序。设置 `projection: departure_profile` 可一次取得[出发时段报表](#departure-hours)。 | 纯本地读取。行程页返回标量、回执、精度、来源、覆盖和 `detail_saved`。 |
| get_trips | 单月 page/limit、可选详情 | 本地优先，缺数据或显式 refresh 可抓云；返回页不证明全量分页。 |
| get_trip_detail | ID、已验证 query_month、点分块 | 默认本地优先；local_only: true 才保证无云 fallback。 |
| get_history | 月份范围 continuation | 可以补缺月，不是本地日期浏览。 |
| get_statistics | 1–6 月，按需日统计 | 默认纯本地；refresh: true 显式读月观察，不抓详情。 |
| import_statistics | 已结束核验周期 | 写 Recorder，不抓云，不接受 refresh: true。 |
| sync_history | 同步/进度/校验/重建 | 同步可抓云，verify/reconstruct 纯本地。 |
| get_entity_migration | 身份映射 | 纯本地，包含私有身份信息。 |

```yaml
action: ninebot.get_recorded_trips
data:
  device_id: REPLACE_WITH_VEHICLE_DEVICE_ID
  start_date: "2026-09-01"
  end_date: "2026-10-08"
  limit: 20
  sort: desc
response_variable: rides
```

下一页带回 next_cursor 为 cursor，设备/日期/排序不变；默认 asc 兼容旧自动化。desc 游标成功授权读取后单次使用，15 分钟过期，每账号最多八个 continuation。单次日期范围最多 1,830 天、5,000 扫描记录、8 MiB；超限缩小范围，不静默丢记录。未来/进行中/冲突/无日期行程不伪造为已完成。

desc 绑定本车目录版本，不因别车/纯进度改变失效；旧 asc 保留账号级 revision。重载/重开连接失效；覆盖/收据每次新读，不是跨请求/跨账号不可变快照。

```yaml
action: ninebot.get_trip_detail
data:
  device_id: REPLACE_WITH_VEHICLE_DEVICE_ID
  ride_id: REPLACE_WITH_RIDE_ID_FROM_RECORDED_LIST
  query_month: "202610"
  local_only: true
  include_track: true
  point_offset: 0
  max_points: 500
response_variable: detail
```

每次 1–2,000 点，按 track_summary.next_offset 继续，包括无效行；GPS 需位置开关和日历/tracker 读权限。local_only 不可与 refresh: true 同用。抓云需当前有效归属/认证及唯一车辆/月份/详情映射；缺映射先以正确月份 Get trips，不能猜另一车详情 ID。

field_states、来源、单位、精度和 detail_context 区分缺失/null/零、列表/详情、旧几何/新标量及部分原件完整性，不返回任意完整 raw。相同纯本地详情在途合并，无持久 GPS 缓存；消耗型分页不共享，卡片不自动重放云请求。

受限用户需车辆 Ninebot 日历读权限，GPS 另需 tracker；full reader 依 HA 权限。执行前/返回前再次验证归属与世代；同步修改/统计导入需 control。无 user context 内部自动化遵循 HA 可信自动化行为。

历史详情同步关闭时，已启用的日统计仍会按需逐页补齐当月列表，每账号每轮最多一页，共享每小时额度、归属/暂停守卫和有界退避，只保存规范化列表事实。全历史扫描、详情/轨迹下载仍关闭；完整索引直接复用，缺报或冲突指标仍明确显示未知，不补成零。

### 查询档案中的首趟行程日期

进入**开发者工具 → 动作 → Ninebot：首趟行程日期**，选择车辆。该动作从本地档案中找到起止时间有效且已结束的最早一趟，按上海出发日期归属。跨午夜的行程计入出发当天，补入更早的历史行程可能提前这个日期。

自动化可以调用 `ninebot.get_first_ride_date`，读取返回的 `first_departure_date`。每逢同月同日，`anniversary_years_today` 给出已满周年数。2 月 29 日的行程仅在闰年的 2 月 29 日匹配。没有有效行程时，返回 `status: no_valid_record` 和空日期。这一日期描述本地骑行记录，购车、激活和绑定各有各自的时间。

需要周年提醒时，在**设置 → 设备与服务 → 辅助元素**为这辆车创建一个空的**文本**辅助元素。导入蓝图，选好车辆和辅助元素，再选择手机通知或音箱播报。提醒按 HA 本地日历的月、日发送，动作中用 `{{ anniversary_years }}` 填入周年数。动作执行成功后记下已提醒的年份，当年再补入更早的行程不会重复提醒。[导入首骑周年提醒蓝图](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.60%2Fblueprints%2Fautomation%2Fninebot%2Fride_anniversary.yaml)

## 覆盖与统计

日历、行程列表和最近已存车次使用同一套本地筛选。长档案只需检查有旧车次从新列表消失的月份。新列表不完整时保留旧车次，确认完整的替换列表则更新可见车次。

要找一段时间内最早从本地查到的出发车次，选择升序，勾选**仅显示所选日期内出发的行程**，每页取一条。默认的重叠查询还会返回第一天零点时正在骑的车次。两种查询都采用上海业务日期，列出缺少的月份，翻页沿用同一组条件。

云月汇总、单次列表、累计本地行程、已存详情、几何质量、完整性检查是**不同证据范围**。已存列表完整或缺月为零不证明云端全历史；upstream_history_complete 仍未验证。

今日/昨日次数、时长、Wh 需完整选择，或本地累计 ID/次数/里程与月汇总对账；能量/时长另外独立核对。缺失/冲突未知，确认空窗才为 0。按上海**结束日**整趟归属，不虚构午夜分摊；月边界可能需相邻月证据。

每日里程优先使用服务端每日里程图（`server_daily_chart`），缺报时可使用已核验的行程里程（`returned_unique_rides`）。次数、时长、能量及对应的行程平均能耗使用整趟结束日选择。比较这些投影时，应核对返回的 `distance_basis`。行程分页选择与查询日期有重叠的记录；浏览范围与按日统计归属分别表达。

数值实体在短暂断网或重启后保留同一日期／月份的已验证值。属性保留实际采集时间，区分 current（当前）、cached（缓存）、awaiting_day_close（等待日结回报）、reported_history（历史回报）；缓存不会冒充新云回报。昨日可先显示当日最后一次已验证数据，等待日结刷新；新日期／月份不会沿用上个周期的总数。配置完成、上海零点会及时调度有需求的行程刷新，沿用请求合并与退避；本地归档更新会直接通知实体，无需再轮询。

同月已有行程活动时，冲突的空回复会保留上次验证的数值和原采样时间，并按现有策略重试。已识别为摩托车业务线的车辆，分页沿用月查询的业务线。继续下载已有部分分页的月份时，沿用该月首页的查询路径。

严格的 get_statistics 日响应和 Recorder 导入仍要求历史日在结束后被观察、今日来源足够新；实体连续展示不等于历史导入已确认完整。首次添加账号仍可能在补齐索引期间未知；零里程的平均能耗没有定义，以 availability_reason: zero_distance 标明，不虚构平均值。

get_statistics 分开云月总数与有条件日值；未来填充不当 0，缺月使对应完整范围汇总未知。Wh/km 为同数据集 sum(Wh)/sum(km)，不是各趟比例均值；距离为零不能算强度。日/月归零汇总不强设 total_increasing。

<a id="shortcut-receipt"></a>

### 在手机上查看骑行小票

进入 **开发者工具 → 动作**，选择 Ninebot 的时段统计动作和车辆。在「日或周」中填写 `yesterday`（昨天）或 `last_week`（上周），起止月份留空。上周按上海日期从周一算到周日。也支持 `today`、`this_week`、具体日期（`2026-11-30`）、ISO 周（`2026-W49`）以及最多七个连续日期（`2026-11-30/2026-12-02`）。本周只统计到今天。

在 **iOS 17 及以上的快捷指令**中，添加 Home Assistant 的 **Perform action**，选自己的服务器，动作填 `ninebot.get_statistics`。车辆的 HA 设备 ID 可在动作编辑器选车后切到 YAML 视图复制。将以下 JSON 填入 **Action data**。

```json
{"device_id":"你的HA设备ID","period":"yesterday","include_daily":false}
```

把动作输出交给「从输入中获取词典」，从 `summary` 取 `ride_count`（次数）、`distance_km`（公里）、`duration_s`（秒）和 `energy_wh`（瓦时），接「显示结果」或「朗读文本」。保留真实的 0；某项为空时看 `known_days`。例如七天中 `summary.known_days.energy_wh = 5` 表示五天有能耗读数，整周耗电仍未知。[Companion 快捷指令说明](https://companion.home-assistant.io/docs/integrations/siri-shortcuts/#perform-action)

小票只读一次本地档案。当前 HA 用户需要该车行程的读取权限；受限用户需要能读取已启用的 Ninebot 行程日历。`include_daily: true` 会附上每天的日期、观测时间和来源。里程可能来自服务端日图，次数、时长和耗电按行程结束日归属。汇总里有各来源提供里程的天数。需要服务端整月汇总或主动刷新时，使用起止月份参数。

从 `summary.energy_intensity_wh_per_km` 读取平均能耗。小票将同一批行程的总耗电除以总里程。例如两次通勤分别骑了 2 km 和 8 km，各耗电 80 Wh，合计就是 **16 Wh/km**。有一天缺少行程里程或耗电，整个时段的均耗就留空。`summary.energy_intensity_coverage` 给出已覆盖的天数、这些天的行程里程、耗电与加权均耗。已确认没有骑行的一天也计入覆盖，整个时段里程为零时均耗留空。精简小票同样包含这些字段。

比较两个已经结束的自然周时，选定一辆车，调用 `ninebot.get_statistics`，设置 `period: last_week`、`compare_previous_week: true`、`include_daily: false`。也可填写已结束的 ISO 周，例如 `2026-W40`。`comparison.periods` 列出两周的日期、Wh、Wh/km 及各自覆盖天数，`comparison.difference` 给出所选周减前一周的差值。[用助手比较两周](assistant_zh.md#weekly-energy-comparison)

<a id="weekly-ride-summary"></a>

### 每周收一份骑行简报

导入每周骑行简报蓝图，选择一辆车，按 HA 本地时区设置周一的送达时间。最后一步可选 Companion 手机通知或语音播报，消息填 `{{ weekly_message }}`，可选简中或英文。

简报列出上海时区上一个完整自然周的行程次数、里程、耗电和按里程加权的平均能耗。有缺口时逐项标注覆盖天数，例如“待补全 (6/7)”。两周的平均能耗都有完整依据时，才显示与前一周的差值。自定义消息可读取同一动作中的 `weekly` 结构化结果。[导入每周骑行简报](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.63%2Fblueprints%2Fautomation%2Fninebot%2Fweekly_rides.yaml)

<a id="ride-yearbook"></a>

### 在手机上看骑行年报

导入脚本蓝图并选择一辆车。按上海时间选择本年截至上月，或上一完整自然年。要在手机上看，可在 **Action when the yearbook is ready** 添加 Companion 通知，将消息设为 `{{ yearbook_message }}`，并选择简体中文或英文。要在其他 Home Assistant 动作中使用结果，调用该脚本时指定响应变量。[导入骑行年报](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.83%2Fblueprints%2Fscript%2Fninebot%2Fride_yearbook.yaml) · [蓝图源码](../blueprints/script/ninebot/ride_yearbook.yaml)

年报最多读两次本地月报，只使用每个月结束后收到的观测。里程用 km，时长用秒，耗电用 Wh，同时报告行程次数。每项的 `observed` 是观测值之和，`covered_months` 少于 `month_count` 时应视为小计，真实的 0 也计入覆盖。只有全年 12 个月都有里程数据且有骑行里程时，`farthest_months` 才列出所有并列里程最高的月份。一月份选本年时会显示尚无已结束月份。当前 Home Assistant 用户需要该车行程的读取权限。

<a id="android-ride-glance"></a>

### 在 Android 桌面或 Wear OS 表盘旁看昨日骑行

在 Android 桌面添加 Home Assistant 的 **Template** 小组件，或在手机 Companion 的 Wear OS 设置里添加 **Template** 磁贴。将前三项换为同一车辆的昨日行程次数、里程和能耗实体 ID。

```jinja
{% set count = 'sensor.example_yesterday_ride_count' %}
{% set distance = 'sensor.example_yesterday_mileage' %}
{% set energy = 'sensor.example_yesterday_ride_energy' %}
{% macro value(id) -%}
  {{ ([states(id), state_attr(id, 'unit_of_measurement')] | reject('none') | join(' ')) if has_value(id) else '待补' }}
{%- endmacro %}
<b>昨日骑行</b><br>次数 {{ value(count) }} · 里程 {{ value(distance) }}<br>耗电 {{ value(energy) }}
```

摘要随这三个实体及其显示单位更新，缺报的一项显示“待补”。手表的磁贴由 Wear OS 安排刷新。想问其他时段，可从 **Assist** 磁贴进入已启用 Ninebot 的对话代理。 [Android 小组件](https://companion.home-assistant.io/docs/integrations/android-widgets/#template) · [Wear OS 磁贴](https://companion.home-assistant.io/docs/wear-os/#tiles)

<a id="empty-archive-month"></a>

### 云端更正行程清单时

一辆车收到完整月清单，或所有分页的编号与记录总数都已核对时，档案就记下这次确认的车次。比如完整清单只有 A，随后的一页只返回 A、C，总数却报了三趟；地图和日历显示 A、C，并保留一趟缺口。旧车次 B 已下载的轨迹继续随备份保存。只有 B 再次被明确列出，才会重新参与当前统计。

这些依据随同账号、所选车辆导出和恢复。升级会利用旧库里尚存的完整来源；若较早的完整清单已经被覆盖，先沿用手头的记录，等待下次完整核对。

### 恢复后，某个月显示零趟

旧备份可能保存了三趟行程，又记录过一次“本月零趟”，却缺少当次清单。地图、日历和本地助手会继续列出这三趟，可打开已保存的详情，清单的完整性暂时未知。同次原始空清单或经过核验的完整空分页可以确认零趟。届时这三趟退出当前列表，原记录和详情留在档案中供恢复。若正在分页，无论正序还是倒序，请重新发起查询。

### 原生趋势图

```yaml
action: ninebot.import_statistics
data:
  device_id: REPLACE_WITH_VEHICLE_DEVICE_ID
  start_month: "202608"
  end_month: "202609"
  include_daily: true
response_variable: imported
```

读取已有库，最多八条原生系列：日/月 km、Wh、次数、秒。需 Recorder 与 HA 时区 Asia/Shanghai；只导入已结束且核验周期，不把月 Wh 摊到日。queued 是队列接受，不是数据库持久提交。重复导入先核对已提交的数值、累计值与元数据；完全一致时返回 status: unchanged 和 unchanged_points，不重复写入，仍返回统计图配置。周期值发生变化时覆盖同周期，并修正后续累计避免重复计数；新值缺失保留旧已核验点并提示。元数据/单位冲突或每系列超 12,000 点拒绝批次。

新的 Recorder 统计 ID 按认证账号和车辆生成。在同一台 HA 上删除再添加同账号，会沿用原系列。对 2.2.x 已有统计，只要能从本机条目记录确认归属，就继续更新原系列。若同一指标已有多个系列，回执的 `statistic_id` 指明本次更新哪一个，`other_statistic_ids` 列出其余系列。已有图表保留原 ID 和 Recorder 名称。返回的卡片采用当前车辆名称及语言。仅修改显示名称时，导入不会重写统计。升级前已删除且失去对应关系的旧条目，可保留原图表查看历史。行程数据库导出只包含行程；整机迁移时用 HA 备份还原本机对应关系，并一并迁移 Recorder 数据库。若 Recorder 使用外部数据库，请另行备份该库。

使用返回的 dashboard_cards，或实际 statistic_id：

```yaml
type: statistics-graph
title: 每日骑行里程
chart_type: bar
period: day
days_to_show: 90
stat_types: [change]
entities:
  - entity: ninebot:REPLACE_WITH_RETURNED_DAY_DISTANCE_ID
    name: 里程
```

统计卡片需要 HA History 集成，通常由 `default_config` 加载。月系列使用 `period: month`，不同单位分别制图。原生日历与统计图都能独立选日期，查看旧导入时可调整日期范围。精确时段使用 `get_statistics(refresh: false)`。

### 日历与事件

```yaml
type: calendar
entities: [calendar.REPLACE_WITH_VEHICLE_RIDE_CALENDAR]
initial_view: dayGridMonth
```

只读日历展示本地有效过去行程，不补月/详情、不写 Recorder。只有过去记录时 state 可能 off，应按日期浏览。完整列表撤回影响当前选择但保留证据；部分遗漏保留已知。最多五年、5,000 条、8 MiB；新版 HA 可订阅变更范围，旧支持版正常读/导航。

行程事件是最近上报、修订或完成事件的观察时间，不是行程起止。相关行程内容至少十分钟保持不变，且收到至少两次独立成功的行程查询，才按本地规则确认完成；启动/重启用 baseline，不重播历史。完成事件先持久去重，后修订可发修订事件但不重复发完成事件；首次未知正常。恢复旧 timestamp 不触发自动化，停机期间行程可能漏事件。

原生 `type: map` 加 tracker 和 `hours_to_show: 24` 仅显示 Recorder 实际观察位置，不会重建下载的历史 trail，指定历史路线用本卡片。

完整历史月页有来源、成员和完整性核验记录。历史查询中断后，在途占用到期或暂缓重试到期时，调度器会先检查已有页面。通过校验即可推进进度，即使本小时额度已经用完。活动查询或尚未到期的退避仍会被保留。

## 校验与恢复

分账号 SQLite 保存归一化事实及去凭据/个人资料的压缩业务原件。详情保留最新候选和独立选中的更佳几何，简化/空响应不覆盖旧好轨迹。同一车辆的同一行程在多个查询月被索引时，每份已保存的详情仍保留自己的来源月。**无自动 TTL**，但容量/磁盘/备份政策仍适用；180 天样本不是云保留契约，尽早保全可能被简化的详情。

空间满暂停写入，不静默淘汰；允许时健康读/实时状态仍可用，结构启动错误严格处理。HA 备份钩子暂停/排空写入，保留允许的读取；它本身不创建或上传备份。见[升级与回滚](migration_zh.md#存储升级与回滚)。

| 本地操作 | 边界 |
|---|---|
| verify/verify_continue/verify_status | 有界原件/引用校验，手动最多八对象；后台共用低优先 timer/断点，不用云预算。 |
| 对象凭据 | 身份/hash/来源/checker 绑定，未变可免重复解码，日常有界深扫仍保留；不是未来磁盘保证。 |
| quarantine | 有界复制坏字节但保留源；超大原位，缺失只登记，不伪装复制。 |
| 部分读取 | 最新/选中几何独立核验，幸存角色可读且标来源/警告；写入严格，读通不清 Repair。 |
| reconstruct 系列 | reconstruct/continue/status/pause/cancel，持久本地重建、私有恢复点、归属/身份/引用/字节预算，不猜值不抓云。 |
| 恢复源搜索 | 仅受管理副本、持久有界 continuation、精确摘要/归属/ride/来源；文件名捕获范围不等于不可变文件系统快照。 |
| 启动缺原件恢复 | schema5 窄范围验证，保留源后原子发布；不自动修复任意 schema/index。 |

重建旁存 `.recovery-<job_id>.sqlite3`，复制前查空间并验证 hash，活动恢复点随任务保留；账号整合校验成功后清理已纳入主库的非活动副本。缺失/损坏进入 blocked_recovery，不无限重试，先恢复匹配原件再明确继续。备份本身可包含坏派生索引，不是认证可加载镜像。

仅质量索引修正保留新标量与选中几何；身份冲突、缺父/链接、无法证明成员保持不可用/阻塞。坏字节仅按精确匹配管理原件恢复，先有界隔离，部分修复保留可读角色并报告缺口。旧 checker 断点不追认更大新契约。原件、引用、归一化投影与云完整性分别验证。

用最新 sync_status/verify_status/重建响应区分 pending/invalid/repaired/with_gaps。不为提高百分比删库或覆盖运行库，保留未解决 Repair。技术边界见[架构](architecture.md#storage-and-integrity)，版本性原始变化留[发布历史](../CHANGELOG.md)。

历史归档归属于已认证账号，而非某次配置条目。默认删除／重加账号会保留并接回原库。使用[归档导出／导入工具](guide_zh.md#导出和导入历史数据库)选择车辆或多个账号；导入合并行程与更完整轨迹，不启动云端请求。合并来源的独立历史月页原始证据保存在账号主库内，没有本机扫描基线时，可恢复经过校验的已提交分页证据并重置进行中的请求；不覆盖已有基线，不将外机任务状态直接认定为本机已完成。

跨月备份中可能包含同一行程。合并前须在同一账号、同一车辆的一份已校验档案中确认该行程属于两个来源月，并核对详情标识。满足条件时，按任一顺序导入都可保留最新测量与最佳轨迹。归属或身份冲突会终止导入，原档案仍可使用。
