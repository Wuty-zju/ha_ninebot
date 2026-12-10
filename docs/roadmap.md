# Roadmap / 开发方向

| Channel | What you can use |
|---|---|
| Stable | Account-isolated vehicle readings, a resumable local ride archive, trip maps, household day/week reports and an optional Assist/MCP API. [Stable release](https://github.com/Wuty-zju/ha_ninebot/releases/latest) · [2.3.0 changes](../CHANGELOG.md#230) |
| 2.3.x previews | [2.3.1](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.1) added motorcycle detail routing. [2.3.2](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.2) fixed the archive sidebar’s first map load. [2.3.3](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.3) and [2.3.4](https://github.com/Wuty-zju/ha_ninebot/releases/tag/v2.3.4) improved page reuse, restart recovery and live-read latency during history sync. [2.3.5](guide.md#household-calendar-month) adds closed calendar months to household ride totals. [2.3.6](guide.md#home-charging-comparison) pairs those totals with the household charging plug on a native dashboard. [2.3.7](history.md#portable-rides) adds offline exports from the map. |

日常安装选[正式版](https://github.com/Wuty-zju/ha_ninebot/releases/latest)。2.3.1 至 2.3.4 的预览分别改进了电摩详情、侧栏首次加载底图，以及多车同步期间的续跑、去重与实时响应。2.3.5 支持按上海自然月查多车里程、耗电和加权平均能耗。2.3.6 在原生仪表盘上对照同月的行程耗电和插座实测用电。[家充对照](guide_zh.md#home-charging-comparison) · [家庭月报](guide_zh.md#household-calendar-month) · [按版本查看变更](https://github.com/Wuty-zju/ha_ninebot/releases)

<a id="next-candidates"></a>

## Offline replay

2.3.8 gives each exported ride a heading and keeps every measurement visible in a static document preview. Overlapping routes, their details and the focus returned to the map use the same ride identity. [Offline rides](history.md#portable-rides)

2.3.8 的离线文件按车次列出全部读数。回放页可按编号区分重叠路线，关闭详情后可从同一车次继续操作。[离线行程](history_zh.md#portable-rides)

## Maintenance alongside features

| Area | Trigger and check |
|---|---|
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
