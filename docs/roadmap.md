# Roadmap / 开发方向

[Stable installation / 正式版安装](../README.md#installation) · [中文安装](../README_zh.md#安装) · [Release notes / 版本记录](https://github.com/Wuty-zju/ha_ninebot/releases)

<a id="preview-26"></a>

## 2.6 previews / 预览版

| Version / 版本 | What changed | 使用变化 |
|---|---|---|
| [2.6.4](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.6.4) | [New sampled areas](history.md#new-sampled-areas) compares the highlighted ride with other selected rides. The standalone viewer also accepts a local GPX file. | [本趟新增区域](history_zh.md#new-sampled-areas)对比高亮行程与其余选中行程的采样格，独立回放页还可对照本机 GPX。 |
| [2.6.3](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.6.3) | [Two riders](history.md#two-riders) assigns two routes to different vehicles and accounts for shared vehicles, range and battery requirements. | [两人分车](history_zh.md#two-riders)为两条路线建议不同的车辆，考虑共享车、预留里程和最低电量。 |
| [2.6.2](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.6.2) | [After the ride](history.md#ride-review) compares one reference with the other selected rides. Incomplete totals show the count with readings. | [骑后核对](history_zh.md#ride-review)对比一趟参考和其余各趟的合计，缺耗电时显示有记录的趟数。 |
| [2.6.1](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.6.1) | [Pick a route](history.md#map-departure) using one vehicle’s reported range, reserve and optional charge threshold. Select a result to return to the map. | [选一条骑](history_zh.md#map-departure)用一辆车的同一份读数逐趟比较。可设置预留里程和最低电量，点结果回到原图。 |

<a id="stable-26"></a>

## 2.6.0

[Upgrade from 2.4](migration.md#upgrade-from-24-to-26) · [从 2.4 升级](migration_zh.md#upgrade-from-24-to-26)

Plan trips from [saved rides](history.md#map-departure), compare the reported range and charge of up to five vehicles, and check again before a [calendar event](guide.md#calendar-departure). Each account supplies one consistent set of ride summaries. The map shows when HA received the readings and clears a decision when the readings expire. The [Assistant](assistant.md#ride-departure) checks the same route and current permissions when you change a condition.

从[历史行程](history_zh.md#map-departure)生成出发检查，比较最多五辆车的续航和电量，也可以在[日历活动前](guide_zh.md#calendar-departure)自动检查。同一账号的行程摘要一次读齐。地图标明上报时间，读数过期后撤下结论。通过[助手](assistant_zh.md#ride-departure)更改预留里程或电量条件时，会重新核对行程与当前权限。

<a id="preview-25"></a>

## 2.5 previews / 预览版

| Version / 版本 | What changed | 使用变化 |
|---|---|---|
| [2.5.9](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.5.9) | [Check a departure on the map](history.md#map-departure) and [change one condition](assistant.md#ride-departure) in the Assistant. | [从地图选中的行程检查出发条件](history_zh.md#map-departure)，[连续追问](assistant_zh.md#ride-departure)保留车序和骑法。 |
| [2.5.8](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.5.8) | [Ask about distance or overlap through an AI Task](assistant.md#ride-follow-up) and remove one numbered ride in a distance question. | [通过 AI Task 查总里程或时间重叠](assistant_zh.md#ride-follow-up)，可在追问总里程时排除指定车次。 |
| [2.5.7](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.5.7) | [See total distance for selected rides](assistant.md#selected-distance) even when one ride lacks energy data. | [查看所选行程总里程](assistant_zh.md#selected-distance)，独立核对能耗的统计范围。 |
| [2.5.6](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.5.6) | [Check one to five vehicles before a calendar event](guide.md#calendar-departure) with optional Home Assistant conditions. | [出发前按日历核对 1–5 辆车](guide_zh.md#calendar-departure)，按附加条件过滤日程。 |
| [2.5.5](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.5.5) | [Notify on a charging threshold](guide.md#charge-ready) when the same vehicle reaches both the range and battery targets. | 用[原生触发器](guide_zh.md#charge-ready)在充电时提醒，电量和精准续航须同时达标。 |
| [2.5.4](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.5.4) | [Ask which vehicles meet both requirements](assistant.md#departure-plan) with current permissions and one local reading per vehicle. | [问助手哪辆车的续航和电量都够](assistant_zh.md#departure-plan)，按当前权限读取每辆车同一次上报。 |
| [2.5.3](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.5.3) | [Check charge and range together](guide.md#departure-plan) for each selected vehicle from one observed status. | [出发前同时核对电量与续航](guide_zh.md#departure-plan)，同一辆车的两项读数来自同一次上报。 |
| [2.5.2](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.5.2) | [Check charging progress](guide.md#charge-progress) through the latest vehicle observation, even without a smart plug. | [查看本次充电进度](guide_zh.md#charge-progress)，以最近成功上报为准，无需智能插座。 |
| [2.5.1](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.5.1) | [Ask the Assistant](assistant.md#compare-trip-range) to compare a planned journey across authorized vehicles. | [让助手比较续航](assistant_zh.md#compare-trip-range)，逐车核对授权、余量和读数时间。 |
| [2.5.0](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.5.0) | [Check the same route](guide.md#compare-trip-range) against each vehicle’s latest reported range. Use a separate automation branch for missing readings. | [比较多车续航](guide_zh.md#compare-trip-range)，按实际路程和预留里程逐车计算余量，读数不全时可单独提醒。 |

## 2.4 scope / 版本范围

2.4 brings the 2.3 previews together. The release keeps the account archive, vehicle identities and existing permissions. Start with the [upgrade checklist](migration.md#upgrade-from-23-to-24) and [cycle summary](../CHANGELOG.md#240). The ride map and reviewable Assistant tasks retain their individual preview labels.

2.4 汇集下表各次预览改动，沿用账号档案、车辆身份和已有授权。升级后可依次核对[账号续期](guide_zh.md#session-renewal)、[轨迹保全](history_zh.md#saved-track-review)、[家庭月报](guide_zh.md#household-calendar-month)和[助手诊断](assistant_zh.md#data-diagnosis)。行程地图和助手历史任务仍保留各自的试用标识。[升级清单](migration_zh.md#upgrade-from-23-to-24)

## 2.3 releases / 版本对照

The stable installer follows [Latest](https://github.com/Wuty-zju/ha_ninebot/releases/latest). Each preview includes the preceding changes. Use the guide for the version you install.

默认安装跟随正式版。预览版按顺序包含此前改进，可按下表找到所需功能的起始版本。

| Version / 版本 | What changed | 使用变化 |
|---|---|---|
| [2.3.0](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.0) · Stable baseline | Multi-vehicle replay, ride receipts, day and week totals and account-based statistics. | 多车同图回看、骑行小票、家庭日周汇总及按账号接续的统计。 |
| [2.3.1](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.1) · Preview | Improved trip detail requests for motorcycles with [#413](https://github.com/Wuty-zju/ha_ninebot/pull/413) by [yang605256182](https://github.com/yang605256182). | 调整电动摩托车的行程详情请求。 |
| [2.3.2](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.2) | Fixed first map load in the archive sidebar. | 修复档案侧栏首次打开时的底图加载。 |
| [2.3.3](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.3) · [2.3.4](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.4) | Reuse verified pages, resume interrupted details and keep live reads responsive. | 复用已核验的月页，续取中断的详情，减少后台同步对实时查询的影响。 |
| [2.3.5](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.5) | Compare distance, energy and weighted Wh/km for a [closed calendar month](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.9/docs/guide.md#household-calendar-month). | 按[上海自然月](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.9/docs/guide_zh.md#household-calendar-month)汇总多车里程、耗电和加权平均能耗。 |
| [2.3.6](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.6) | Put [plug readings and ride energy](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.9/docs/guide.md#home-charging-comparison) side by side. | [家充仪表盘](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.9/docs/guide_zh.md#home-charging-comparison)分别显示插座用电和行程耗电，标出缺数和共用插座。 |
| [2.3.7](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.7) · [2.3.8](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.8) | [Export up to five rides](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.9/docs/history.md#portable-rides), read them offline and distinguish overlapping routes. | [离线文件](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.9/docs/history_zh.md#portable-rides)最多包含五趟，精确轨迹单独勾选。重叠路线可按编号选择。 |
| [2.3.9](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.9) | Prevent repeated event notifications during delayed updates and backfill. Look up offline rides and home charging in [Assistant help](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.9/docs/assistant.md). | 减少迟到和补录数据造成的重复通知。[助手](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.9/docs/assistant_zh.md)可查离线行程与家充对照的操作说明。 |
| [2.3.10](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.10) | Review [all local pages](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.10/docs/history.md#saved-track-review) for rides approaching 180 days and opt into reminders about new gaps. | 复查[快满 180 天的行程](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.10/docs/history_zh.md#saved-track-review)，跨页核对本地详情，按需提醒新增缺口。 |
| [2.3.11](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.11) | Compare battery level and dedicated plug readings for [one observed charge](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.11/docs/guide.md#charge-session). | 用[单次充电报告](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.11/docs/guide_zh.md#charge-session)对照充电时长、主电池电量和专用插座实测用电。 |
| [2.3.12](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.12) | Ask [why a reading stopped yesterday](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.12/docs/assistant.md#data-diagnosis), when a zero is verified and when a waiting sync can make its next request. | 让助手核对[数据停在昨天的原因](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.12/docs/assistant_zh.md#data-diagnosis)，分清覆盖不足和已核实的零值，查看同步最早可再次请求的时间。 |
| [2.3.13](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.13) | [Renew sessions](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.13/docs/guide.md#session-renewal) once per account and keep [calendar event IDs](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.13/docs/history.md#retained-calendar) in retained archives. | 多车共享[账号续期](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.13/docs/guide_zh.md#session-renewal)，同账号保留档案后重加可沿用[日历事件 ID](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.13/docs/history_zh.md#retained-calendar)。 |
| [2.3.14](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.14) | [Choose when to renew](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.14/docs/guide.md#session-renewal) for each account or request one renewal after saving. Vehicle update speed stays the same. | 按账号设置[自动续期档位](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.14/docs/guide_zh.md#session-renewal)，也可在保存后立即刷新一次登录凭据。车辆查询频率不变。 |
| [2.3.15](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.15) | [Compare renewal intervals](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.15/docs/guide.md#session-renewal) in account settings and find the one-time option just above diagnostics. | 在账号选项中[对比续期周期](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.15/docs/guide_zh.md#session-renewal)，在诊断实体开关上方查看单次刷新说明。 |
| [2.3.16](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.16) | [Check expiry and renewal history](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.16/docs/guide.md#session-renewal) for each account. Automatic and manual attempts keep separate results. | 按账号[查看凭据有效期和续期记录](https://github.com/Wuty-zju/ha_ninebot/blob/v2.3.16/docs/guide_zh.md#session-renewal)，区分自动续期和手动刷新。 |

<a id="next-candidates"></a>
<a id="next-in-23x"></a>
<a id="offline-replay"></a>

## Maintenance alongside features

| Area | Trigger and check |
|---|---|
| Account renewal | Compare automatic and manual outcomes at the next natural window. An observed change in expiry confirms renewal. A manual success cannot verify automatic scheduling. |
| Acquisition | When status feels slow or a month is read twice, replay the two-vehicle month boundary and the large synthetic archive. Count cloud reads, time status queueing and local list reads, then interrupt and resume one detail. Preserve the best stored track. [Acquisition design](architecture.md#historical-acquisition) |
| Data semantics | Check a new vehicle reading against its endpoint, unit, observation time and a fixture. Missing data, zero and unsupported equipment have different meanings. Absolute point speed, the fourth track sample and per-point time still need evidence. [Source data](architecture.md#raw-evidence-and-normalized-models) |
| Assist and maps | Recheck the requesting user’s access when returning a result or opening a route. Use actual Recorder timestamps for time-based playback. Verify focus and spoken ride selection on an iPhone when a device is available. [Assistant](assistant.md) · [Map](history.md#add-the-history-map) |

维护以可重放的问题为起点，记录请求数、延迟、恢复位置和轨迹质量。助手与地图分别核对授权。欧洲账号登录仍需该地区的脱敏证据。[地区支持反馈](https://github.com/Wuty-zju/ha_ninebot/issues/2)

<a id="research-not-committed-features"></a>

Share a new source or a reproducible example through [Discussions](https://github.com/Wuty-zju/ha_ninebot/discussions). The [development guide](development.md#branch-and-release-channels) explains how a validated change reaches a preview and then a stable release.

<a id="added-in-200rc4"></a>
<a id="available-in-200rc1"></a>
<a id="added-in-200rc3"></a>
<a id="added-in-200rc2"></a>
<a id="available-in-200"></a>
<a id="optional-assistant--21-preview"></a>
<a id="ninebot-assistant-in-22"></a>
<a id="early-alpha-visualization-and-cards"></a>
<a id="ride-map-and-replay-preview"></a>

## Earlier releases

[2.0 architecture and release candidates](releases/2.0.md) · [2.1–2.2 release history](../CHANGELOG.md) · [Assistant setup](assistant.md) · [Ride maps](history.md#add-the-history-map)

[2.0 开发回顾](releases/2.0.md#简体中文) · [助手设置](assistant_zh.md) · [添加历史地图](history_zh.md#添加历史地图)
