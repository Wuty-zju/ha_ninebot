<div align="center">

# Ninebot for Home Assistant

**在 Home Assistant 中查看车况、回看行程、核对充电用电。**

[English](README.md) · 简体中文

<!-- ha-marketplace:exclude-start -->
[![Release](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fapi.github.com%2Frepos%2FWuty-zju%2Fha_ninebot%2Freleases%2Flatest&query=%24.tag_name&label=release&color=0ea5e9)](https://github.com/Wuty-zju/ha_ninebot/releases/latest) [![Checks](https://github.com/Wuty-zju/ha_ninebot/actions/workflows/checks.yaml/badge.svg?branch=main)](https://github.com/Wuty-zju/ha_ninebot/actions/workflows/checks.yaml) [![Stars](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fapi.github.com%2Frepos%2FWuty-zju%2Fha_ninebot&query=%24.stargazers_count&label=Stars&color=f5b301)](https://github.com/Wuty-zju/ha_ninebot/stargazers) [![Downloads](https://img.shields.io/github/downloads/Wuty-zju/ha_ninebot/ninebot.zip?label=Downloads&displayAssetName=false&color=22c55e)](https://github.com/Wuty-zju/ha_ninebot/releases)
<!-- ha-marketplace:exclude-end -->

[安装](#安装) · [历史行程](#历史行程轨迹与详情同步) · [Assistant](#ninebot-assistant) · [文档导航](docs/README.md)

</div>

从主电池还剩多少电，到过去一周哪趟通勤更省电，都可以在 Home Assistant 查看。每个账号的行程档案独立保存在本机，车辆离线时也能查询已保存的行程。

[2.6 预览](docs/roadmap.md#preview-26) · **正式版 2.6.0** · [版本变化](docs/roadmap.md#stable-26) · [升级指南](docs/migration_zh.md#upgrade-from-24-to-26) · [最新正式版](https://github.com/Wuty-zju/ha_ninebot/releases/latest)

| 想知道什么 | 从哪里看 |
|---|---|
| 今天还能按昨天的路线骑个来回吗？ | 在[历史地图](docs/history_zh.md#map-departure)上选一趟，按单程或往返检查。选多趟时可以连骑，也可以按一条路线比较不同车辆。 |
| 哪辆车的续航够骑一个来回？ | 按全程和预留里程[比较最多五辆车](docs/guide_zh.md#compare-trip-range)的上报续航。[问助手](docs/assistant_zh.md#departure-plan)和[设置自动化](docs/guide_zh.md#departure-plan)时还可以指定主电池最低电量。 |
| 车充到可以骑一个来回时，能提醒我吗？ | [设置充电达标提醒](docs/guide_zh.md#charge-ready)。充电时，同一条上报里的精准续航够往返加预留里程，主电池也达到目标，就触发一次。 |
| 日历上有通勤安排，出发前能自动检查吗？ | [导入出发检查蓝图](docs/guide_zh.md#calendar-departure)，选 1–5 辆车，按日历提前检查，也可以扫标签触发。 |
| 上个月家里几辆车一共骑了多远？ | 选择 [2–5 辆车](docs/guide_zh.md#household-calendar-month)，按已结束的自然月汇总里程、耗电和加权平均能耗，逐项查看统计范围。 |
| 这次充了多久，电量涨了多少？ | [查看当前充电进度](docs/guide_zh.md#charge-progress)，或[问助手](docs/assistant_zh.md#charge-progress)观测时长和主电池电量变化。 |
| 家里给车充电用了多少电？ | 用专用插座核对[单次充电](docs/guide_zh.md#charge-session)，或在仪表盘[对照整月行程耗电与插座用电](docs/guide_zh.md#home-charging-comparison)。 |
| 以后还能看到这条路线吗？ | [检查临近 180 天的行程](docs/history_zh.md#saved-track-review)，确认哪些轨迹已保存在本机。可[导出离线副本](docs/history_zh.md#portable-rides)，按需附带路线。 |
| 数据为什么停在昨天？ | 分别核对[自动续期和手动刷新记录](docs/guide_zh.md#session-renewal)。也可让[助手](docs/assistant_zh.md#data-diagnosis)区分观测过期、记录缺失和真实零值。 |

## 可以做什么

| 从哪里开始 | 可以看到什么 |
|---|---|
| **设备页面** | 查看车辆上报的主电池电量、续航、温度、位置和已确认的锁状态。这些实体可直接用于仪表盘与自动化。 |
| **行程档案** | 查询日／月统计，启用行程日历，长期保存已经取得的详细轨迹。 |
| **历史地图** | 跨车辆和日期同图比较最多五趟行程，[查看总里程和能耗小计](docs/assistant_zh.md#selected-distance)。切到**记录时间**，可回看 HA 当时观测到的车辆位置。 |
| **家庭自动化** | 保存[骑行和充电手账](docs/guide_zh.md#ride-activity-log)，生成[骑行年报](docs/history_zh.md#ride-yearbook)，或用专用插座核对[上月家充电费](docs/guide_zh.md#home-charging-cost)。 |
| **Assistant** · 可选 | 查询单车最近读数、已存行程和使用指南。可选择 2–5 辆车，询问[合计耗电与里程](docs/guide_zh.md#household-ride-totals)，每辆车单独授权。 |

<a id="升级与开发"></a>
<a id="安装与账号"></a>

## 安装

### 环境要求

需要 Home Assistant **2026.1.0 或更新版本**、受支持的 64 位运行环境，以及在九号 App 中可以查看车辆的账号。登录和实时数据需要联网，已保存的行程可以在本地读取。可选的原生 Assistant 工具需要 **HA 2026.11 或更新版本**及支持工具调用的宿主。[运行环境与账号](docs/guide_zh.md#环境要求)

目前已在中国大陆版九号 App 的账号上验证登录。其他地区的服务可用性仍待确认。

<!-- ha-marketplace:exclude-start -->
<a id="marketplacehome-assistant-202611"></a>

### Marketplace · Home Assistant 2026.11 及更新版本

[![在 Marketplace 中打开 Ninebot](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Wuty-zju&repository=ha_ninebot&category=integration)

打开 **设置 → Marketplace → ⋮ → 通过链接添加**，按提示连接 GitHub，输入 `Wuty-zju/ha_ninebot`，类别选 **集成**。安装正式版后进入 Ninebot 的账号设置。[Marketplace 安装指南](docs/guide_zh.md#通过-marketplace-安装ha-202611)

<a id="hacs--推荐"></a>
<a id="hacs"></a>

### 旧版本 Home Assistant 上的 HACS

1. 打开 **HACS → ⋮ → 自定义仓库**，添加 `https://github.com/Wuty-zju/ha_ninebot`，类型选 **集成**。
2. 选择 **Ninebot**，安装正式版并按提示重启。
3. 前往 **设置 → 设备与服务 → 添加集成 → Ninebot**。

[![打开 HACS 仓库](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Wuty-zju&repository=ha_ninebot&category=integration)
[![添加集成](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ninebot)

### 手动安装

从[最新正式版](https://github.com/Wuty-zju/ha_ninebot/releases/latest)下载 `ninebot.zip`，解压至 `<config>/custom_components/ninebot/`，使该目录直接包含 `manifest.json`。重启后在「设备与服务」添加 Ninebot。发行版同时提供 `SHA256SUMS`。

**试用预览版** 先备份 Home Assistant。若安装器未列出所需版本，可从对应版本的发布页下载 `ninebot.zip`，按手动安装步骤更新。保留已有账号，在重启后检查版本并打开一趟已保存的行程。

<!-- ha-marketplace:exclude-end -->

### 从 2.4 或 2.5 预览版升级

直接更新并重启 Home Assistant，保留原账号、行程和权限。重新载入已打开的仪表盘。若已配置出发提醒，请核对全程里程、预留里程和电量条件。[升级与回滚](docs/migration_zh.md#upgrade-from-24-to-26)

### 从 2.3 升级

备份 Home Assistant，保留现有账号，直接更新 Ninebot 并按提示重启。2.4 可直接读取已有档案。重新载入仪表盘，打开一趟已保存的行程进行核对。[升级与回滚清单](docs/migration_zh.md#upgrade-from-23-to-24)

### 从 2.2 升级

先备份 Home Assistant，保留原账号条目更新。更新后打开一趟已保存的行程。若 Assist 或 MCP 客户端曾选择 **Ninebot tasks**，改选 **Ninebot** 再开始新会话。[2.2 → 2.3 升级检查](docs/migration_zh.md#upgrade-from-22-to-23)

### 从 1.x 升级

2.0 重构了账号模型，并将部分控制迁移到原生锁实体。请先备份 Home Assistant，再对照迁移指南核对原有自动化。[迁移与回退](docs/migration_zh.md)

## 添加账号

在 **设置 → 设备与服务 → 添加集成 → Ninebot** 登录。新账号默认使用**均衡**档位，显示车辆位置，并为登录时验证的合资格车辆开启控制。在**配置**中可分别关闭位置与控制，或调整允许控制的车辆。

**建立本地轨迹库** 在配置中先开启**自动同步历史详情**，再开启**自动扫描历史行程**。两项默认关闭。HA 2026.11 起，开启第一项后才会显示第二项。行程日历与 Assistant 可单独启用。电池额定参数可留空。[默认值与选项](docs/guide_zh.md#配置选项)

<a id="地图上的历史行程"></a>

<a id="你的行程历史地图"></a>
<a id="保存哪些信息"></a>
<a id="历史同步进度与本地限速"></a>
<a id="历史按需采集随后本地复用"></a>
<a id="同步如何推进"></a>
<a id="复用已核验历史月份"></a>
<a id="实时状态与历史采用独立生命周期"></a>
<a id="行程事件与控制"></a>
<a id="近期行程收尾"></a>

## 历史行程、轨迹与详情同步

在设备页查看今日、昨日、本月和最近行程。打开行程卡，直接查看当前车次的路线、里程、时长和耗电。点日期选车次，开启**比较行程**可叠加最多五趟。两条路线重叠时，按车名和出发时间选中一趟。点 **⋯** 查看整趟统计。

| 地图操作 | 读数含义 |
|---|---|
| 已保存路线 | 光标按档案中的采样顺序移动。侧边读数仍显示整趟里程、时长与耗电量。 |
| 记录时间 | 拖动时间轴查看 HA Recorder 的位置记录。每辆车显示实际观测时间，缺少可用记录时暂时收起车标。 |
| 当前行程与全部所选行程 | 对照当前这趟和所选合计，含当前行程最多五趟。平均速度取总里程除以各趟时长之和，平均能耗取总耗电量除以总里程。缺少输入时显示有数据的行程数。 |
| 专看一趟 | 选择只保留当前行程可移除其余路线，保留当前回放位置。仅有起终点的记录以两个独立点展示。 |

自动化只查本地档案时，用 `ninebot.get_recorded_trips` 列出行程，再给 `ninebot.get_trip_detail` 传入 `local_only: true`。省略这个选项时，缺少详情可能触发云端查询。[添加地图与理解覆盖情况](docs/history_zh.md)

**离线副本**默认只带所选行程的里程、时长和耗电。每次导出时单独勾选**附带精确轨迹**才会写入已保存的坐标。持有文件的人都能看到其中的位置，请妥善保管。[导出与重新打开行程](docs/history_zh.md#portable-rides)

<a id="optional-assistant--21-preview"></a>

<a id="可选-assistant--21-预览"></a>

## Ninebot Assistant

为车辆选择可供助手读取的数据，再在 Assist 宿主或 Home Assistant MCP Server 中选择 **Ninebot**。外部客户端可连接 `/api/mcp/ninebot`。自动化可通过 `ninebot.ask` 指定车辆和已有的 `ai_task` 实体。模型由宿主选择。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture/assistant-zh-dark.svg">
  <img src="docs/assets/architecture/assistant-zh.svg" alt="Assist、MCP 和 AI Task 复用同一套用户与车辆权限，按需读取观测值或带引用的公开指南。" width="960">
</picture>

| 问题或请求 | 回答依据或后续操作 |
|---|---|
| “昨天骑了几趟？” | 返回所选车辆的业务日期、次数、覆盖情况与观测时间。同名车辆可以用 HA 设备标识区分。 |
| “这个次数为什么未知？” | 助手只查指定指标。已经结束、覆盖完整且值已核实的周期读一次即止。仍有疑问时可取带出处的帮助；获得该车的同步权限后才读取同步状态。 |
| “上个月两辆车一共用了多少电？” | [家庭月报](docs/guide_zh.md#household-calendar-month)分别核对两辆车，区分完整合计与有数据部分的小计。 |
| “把这几天缺少的详情存下来。” | 助手可预览本地缺口或提交有范围的申请。申请人在 Home Assistant 中审核日期和请求预算，确认后调度器才会开始。 |

精确轨迹保存在地图与档案中。使用外部模型前可逐车检查允许传出的指标、日期和名称。[配置 Assistant 与逐车授权](docs/assistant_zh.md)

<details>
<summary>查看本地查询与人工审核的任务流程</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture/assistant-tasks-zh-dark.svg">
  <img src="docs/assets/architecture/assistant-tasks-zh.svg" alt="查询返回带来源的本地值，历史任务先预览和审核，再按额度同步。" width="960">
</picture>

</details>

<a id="控制通过新状态确认"></a>

## 工作原理

每个账号分别调度实时观测与历史采集。同组实体共享最近一次成功读取。打开已存行程或拖动回放时，卡片使用本地数据。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture/overview-zh-dark.svg">
  <img src="docs/assets/architecture/overview-zh.svg" alt="一次车辆查询供多个 HA 实体复用；历史调度器另行校验月页及详情，写入本地档案。" width="960">
</picture>

**均衡**档位下，停车时状态和电池均以 60 秒为目标。充电时分别为 15 秒和 30 秒，ACC 开启时分别为 10 秒和 30 秒。控制指令使用独立的短时回读窗口。[刷新档位](docs/guide_zh.md#配置选项) · [技术架构](docs/architecture.md)

<a id="隐私与数据含义"></a>
<a id="隐私与限制"></a>

## 本地行程数据库

每个账号用 SQLite 保存行程、归属月份、来源依据和已取得的最佳轨迹。每页数据与断点一起提交，中断后可接着同步。云端后续只返回起终点时，标量数据仍可更新，之前保存的多点轨迹可继续查看。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture/archive-zh-dark.svg">
  <img src="docs/assets/architecture/archive-zh.svg" alt="同一账号可重新连接保留的 SQLite 档案，也可按车辆导出，再经校验导入新实例。" width="960">
</picture>

每个账号默认 **100 MiB** 存储空间，后台采集默认共享**每小时 60 次逻辑请求**。删除账号默认保留档案。可导出一辆或多辆车用于迁移，也可重新添加同账号接续增量同步。含位置的导出文件和 HA 备份需要妥善保管。[备份与恢复](docs/guide_zh.md#导出和导入历史数据库) · [存储机制](docs/architecture.md#storage-and-integrity)

<a id="20-重构内容"></a>
<a id="22-正式版更新"></a>
<a id="使用已存信息"></a>
<a id="后续方向"></a>
<a id="当前数据与选项"></a>
<a id="当前月份来源校验"></a>
<a id="支持与贡献"></a>
<a id="缺失本地详情原件"></a>
<a id="选择运行功能"></a>

## 文档与贡献

| 用途 | 入口 |
|---|---|
| 安装与升级 | [日常使用](docs/guide_zh.md) · [迁移和实体身份](docs/migration_zh.md) |
| 仪表盘与自动化 | [行程与地图](docs/history_zh.md) · [Assistant 工具与权限](docs/assistant_zh.md) |
| 开发与审阅 | [源码与测试导航](docs/development.md) · [架构](docs/architecture.md) · [贡献流程](CONTRIBUTING.md) · [Agent 手册](AGENTS.md) |
| 跟踪进展 | [开发路线](docs/roadmap.md) · [版本记录](CHANGELOG.md) · [全部文档](docs/README.md) |

**Downloads** 统计 GitHub 各版本 `ninebot.zip` 安装包的下载次数，包含更新与重复下载。[下载量口径](docs/development.md#package-download-audit)

## 许可证与致谢

本项目独立维护，采用 MIT 许可证。九号、Segway 名称与相关图像归其权利人所有。[许可证](LICENSE) · [依赖与致谢](NOTICE) · [安全反馈](SECURITY.md)
