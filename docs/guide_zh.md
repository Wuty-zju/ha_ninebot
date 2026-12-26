# 安装与日常使用

[English](guide.md) · [文档入口](README.md) · [历史与地图](history_zh.md)

本分支对应 **2.5 预览版**。使用正式版时请查阅 [2.4.0 指南](https://github.com/Wuty-zju/ha_ninebot/blob/v2.4.0/docs/guide_zh.md)。

## 环境要求

| 安装前检查 | 要求 |
|---|---|
| Home Assistant | **2026.1.0 及以上**，使用兼容的 64 位主机或容器。HA 2026.11+ 使用 Marketplace，较早的受支持版本可使用 HACS。 |
| 车辆与账号 | 官方九号 App 中能看到车辆，且能用密码登录。 |
| 网络 | HA 主机需能连接九号云服务。已验证中国大陆 App 服务。 |
| 版本 | 安装[最新正式版](https://github.com/Wuty-zju/ha_ninebot/releases/latest)。各版本可用的功能见[变更记录](../CHANGELOG.md)。 |

已安装的用户请先备份 HA 配置和私有存储。[升级前检查](migration_zh.md#升级前)

### 刷新速度

在选项中选择**极快、更快、均衡（默认）、更慢、极慢**。下表为目标周期，单位秒，每辆车独立根据状态调整。状态包包含主电池电量、续航、锁、充电、ACC和位置；电池包包含BMS数据；行程读取当前月份的摘要和列表。

| 档位 | 停车：状态／电池／行程 | 充电：状态／电池 | ACC活跃：状态／电池／行程 |
|---|---|---|---|
| 极快 | 15 / 30 / 300 | 5 / 10 | 2 / 10 / 30 |
| 更快 | 30 / 30 / 600 | 10 / 15 | 5 / 15 / 60 |
| 均衡 | 60 / 60 / 600 | 15 / 30 | 10 / 30 / 120 |
| 更慢 | 120 / 180 / 1200 | 30 / 60 | 30 / 60 / 300 |
| 极慢 | 300 / 600 / 1800 | 60 / 120 | 60 / 180 / 600 |

车辆资料每小时更新。提高速度会增加云请求，实际仍受共享准入、排队和服务端退避约束。状态与BMS是不同请求；单独需要电量或位置时共享状态包。仅调整刷新速度会保留当前会话、本地档案和实体身份；功能、隐私及认证变化保留原来的重载行为。

## 通过 Marketplace 安装（HA 2026.11+）

1. 使用管理员账号进入**设置 → Marketplace**，打开 **⋮ → 通过链接添加**，按提示连接 GitHub。
2. 输入 `Wuty-zju/ha_ninebot`，类别选择**集成**。
3. 打开 **Ninebot**，安装正式版并按提示添加账号。HA 已加载 Ninebot 时，按**修复**提示重启。

[Home Assistant Marketplace 使用说明](https://www.home-assistant.io/integrations/marketplace/) · [默认目录收录申请](https://github.com/hacs/default/pull/6217)

## 通过 HACS 安装

1. 进入 **HACS → ⋮ → 自定义仓库**，添加 `https://github.com/Wuty-zju/ha_ninebot`，类别选**集成**。如已启用国家筛选，选择中国或**全部**。
2. 打开 **Ninebot**，下载正式版并按提示重启。
3. 在**设置 → 设备与服务 → 添加集成**中选择 **Ninebot**。

升级到 HA 2026.11 时，Marketplace 会接管已安装项目、自定义仓库和更新实体。[HACS 迁移说明](https://www.home-assistant.io/integrations/marketplace/#coming-from-hacs)

## 手动安装

下载[最新正式安装包 `ninebot.zip`](https://github.com/Wuty-zju/ha_ninebot/releases/latest/download/ninebot.zip)，解压后确认清单位于 `<config>/custom_components/ninebot/manifest.json`。重启 Home Assistant，在**设备与服务**中添加 Ninebot。翻译和仪表盘资源已随包提供。[发行说明与校验值](https://github.com/Wuty-zju/ha_ninebot/releases/latest)

## 更新已安装的集成

1. 先备份 HA。在**设置 → 更新**或 HACS 中选择目标版本，手动安装则从 GitHub 下载。Marketplace 和 HACS 需启用预发布选项才能选择预览版。
2. 手动更新时用完整发行包替换 Ninebot 集成目录，然后按 HA 提示重启。
3. 在**设备与服务 → Ninebot**确认运行版本与车辆。更新随包卡片后重新载入仪表盘。继续使用原有账号条目和档案。

[升级与回退](migration_zh.md) · [Marketplace 更新说明](https://www.home-assistant.io/integrations/marketplace/#keeping-installations-up-to-date)

## 添加账号与车辆

使用官方 App 的账号和密码登录。新版 HA 验证后进入账号配置，较早的受支持版本在同一向导中选择车辆功能。密码用于登录验证，请妥善保护生成的本地会话和包含会话的 HA 备份。

每个配置条目对应**一个账号**，档案独立保存。要接入另一个账号，请添加 Ninebot 条目。共享的同一辆实车可能分别出现在两个账号下。选择[历史行程](history_zh.md#添加历史地图)、[控制](#控制与反馈)和 [Assistant](assistant_zh.md#开启方式)的目标时，请核对账号。

条目标题按实际上报的 `用户名：账号` 展示，保留用户自定义标题。使用**重新配置**更新原账号。[登录排障](#账号尚未添加成功时的登录排障)

<a id="session-renewal"></a>

### 登录凭据自动续期

在 **设置 → 设备与服务 → Ninebot** 中找到账号，点击 **配置**。**登录凭据自动续期** 的下拉选项标明提前量。下方小字以 30 天有效期为例，显示已保存档位的目标周期。同一账号下的车辆共用一次续期，车辆查询频率不变。

| 档位 | 开始尝试续期的时间 | 以有效期 30 天为例 |
|---|---|---|
| 更快 | 到期前 10 天 | 约第 20 天 |
| 默认 | 到期前 8 天 | 约第 22 天 |
| 更慢 | 到期前 7 天零 1 分钟 | 接近第 23 天 |

进入窗口后的首次正常请求会触发续期。实际有效期由服务端决定，短期凭据会相应缩短提前量。已有账号升级后使用默认档，手动调整后沿用所选档位。

在档位下方可以查看当前凭据到期时间、预计下次续期窗口，以及上次自动续期和手动刷新的时间与结果。时间采用 Home Assistant 时区。重新打开配置页可查看最新记录。集成从 2.3.16 开始记录，尚无数据时显示「—」。

**下次续期时间到了，仍没有新记录？** 窗口开始后，账号的下一次常规请求才会触发续期。若服务端暂时拒绝提前续期，集成会在凭据仍能安全使用的时段内推迟自动重试。切换档位会保留本次会话的等待时间。收到 HA 重新认证提示时，请登录原账号。

要核对有效期变化，打开账号菜单，选择 **下载诊断**。在 `session_renewal` 的 `automatic`（自动）和 `manual`（手动）中，分别对照 `previous_expires_at` 与 `renewed_expires_at`。文件中的时间采用 UTC。失败时，`last_success_at` 保留该方式上次成功的时间。例如自动续期失败后手动刷新成功，仍可查到自动续期失败的记录。两条记录在重启后保留，删除账号时清除。

如需立即续期，在页面底部 **显示诊断实体** 上方勾选 **保存后立即刷新一次登录凭据**，完成后续配置并保存。结果见 Home Assistant 通知。再次打开时该选项自动取消勾选。一分钟内刚刚续期成功会复用结果，重复保存无法跳过重试等待或服务限流。

打开配置页或下载诊断仅查看本地数据。复用近期成功结果或等待重试时，两条记录均保持不变。

如果 Home Assistant 提示重新登录，打开**设置 → 设备与服务 → Ninebot**，在原条目选择**重新认证**，用同一个账号登录即可。保留原条目可以沿用设备设置和本地历史。

## 实体与数据

可用信息取决于车型、权限与云端上报。普通实体随对应功能启用并显示；调试诊断随调试开关，事件和日历另有独立选项。保留用户已有的禁用／隐藏选择。

| 分类 | 信息 | 含义与限制 |
|---|---|---|
| 车辆 | 主电池电量、精准/预估/AI 续航、充电、上电、ACC、电池存在、智能服务 | 三种续航分别取值；AI 续航属诊断。ACC 开启不等于正在移动。 |
| 主电池 | 电压、温度、循环及支持、充电功率、健康评分、电池组身份/数量/类型、Find My 支持 | 主电池电量代表动力电池；健康评分不是 SOH，0 可表示不支持。 |
| 通信 | 应急通信电池电量 | 独立百分比，不替代车辆的主电池摘要。 |
| 位置与图片 | 设备位置 tracker、车辆图片 | 需要两个有效且新鲜的坐标，不做未经验证的坐标转换；图片位于诊断。 |
| 骑行 | 今日/昨日/本月、最近行程、单次月列表覆盖率 | 各指标分别核验完整性，缺证据不假装为 0。 |
| 历史同步 | 状态、月份扫描进度、已发现详情保存进度、最近成功时间 | 统计范围不同；详情 100% 不代表已发现全部云历史。 |
| 控制 | 车辆锁/座桶锁与保留的远程按钮 | 受控制开关、允许车辆、权限及归属检查约束。 |
| HA 原生能力 | 行程日历、车辆／行程事件、查询 Action、统计导入 | 不为每趟历史或每个 GPS 点创建实体。 |

时长保存原生秒值，使用 HA 原生换算，默认显示 **h、四位小数**。里程/续航和 Wh/km 默认一位小数；能耗与最高速度默认整数。显示舍入不改变归档原值，HA 用户自定义单位/精度优先。额定 V/Ah 得到的 kWh 是规格，不是实测容量或健康。

只有循环支持明确为不支持时，次数才显示不支持；未知仍未知。总里程缺报显示未上报，不猜数值/单位。英中是主要文档语言，实体/设置标签另覆盖多种语言，部分长说明回退英语。

历史详情同步关闭时，已启用的今日／昨日统计仍可按需补齐被截断的当月行程列表，每账号每轮最多一页，共享历史请求额度、暂停和退避；月初必要时包括相邻月份。完整本地索引直接复用，不下载详情／轨迹，也不自动开启全历史扫描。

## 仪表盘分组

| 目的 | HA 展示方式 | 数据来源 |
|---|---|---|
| 查看一辆车目前在哪里 | 地图卡片选择该车的设备定位实体 | 最近获准展示的车辆坐标 |
| 选择和比较已骑过的路线 | Ninebot 行程卡片配置一个或多个设备 ID | 私有档案、路线选择和逐点回放 |
| 查看长期趋势 | 统计图或日历 | 导入的每日／每月统计或按时间排列的行程 |

地图位置需要开启**显示车辆位置**。关闭行程日历时，档案卡片仍可用设备 ID 指定车辆。[卡片设置](history_zh.md#添加历史地图)

在仪表盘创建 **Sections（区块）** 视图，按用途分组；数值实体保留其传感器类型和统计能力。HA 2026.11+ 的**自动区块 → Device／Entities** 可按车辆或所选实体生成区块；旧版可使用手动区块和原生卡片。

| 区块 | 建议内容 | 原生展示 |
|---|---|---|
| 车辆当前状态 | 主电量、续航、充电、车辆锁、座桶锁 | Tile／Entities；按需打开更多信息。 |
| 本月／今日／昨日／最近 | 里程、次数、时长、能耗、平均能耗、最近速度 | 每个周期一个 Entities 卡片或子区块；保留单位与历史图。 |
| 本地历史 | 行程日历、已导入的日／月统计 | Calendar／Statistics graph；完整列表和轨迹按需查询。 |
| 位置 | 当前设备位置 | Map；已记录的位置历史受 Recorder 保留时间约束。 |

实体 ID 请从本机实体选择器复制，显示名称由 HA 结合设备上下文生成。下例为合成占位 ID，不要求重命名现有实体：

```yaml
type: sections
sections:
  - type: grid
    cards:
      - type: heading
        heading: 车辆
      - type: tile
        entity: sensor.my_vehicle_battery
  - type: grid
    cards:
      - type: entities
        title: 今日行程
        entities:
          - sensor.my_vehicle_today_mileage
          - sensor.my_vehicle_today_ride_count
          - sensor.my_vehicle_today_duration
```

设备详情页的标准实体区域由 HA 管理。仪表盘区块可按用途独立分组并沿用原实体与 Recorder 历史。设备位置用原生地图卡查看，档案路线通过随包的 [Ninebot 行程卡片](history_zh.md#添加历史地图)回放。

## 配置选项

**设置 → 设备与服务 → Ninebot → 配置**。

| 选项 | 默认与范围 | 作用 |
|---|---|---|
| 刷新速度 | 均衡；五档可选 | 逐车逐组根据充电／ACC调整。仅换档不重载账号。 |
| 显示车辆位置 | 开启 | 允许位置展示与轨迹响应，保留已有关闭选择；不会新增一次高精定位请求。 |
| 车辆事件（Beta） | 开启 | 同时控制行程上报/修订/完成与车辆状态转换事件，关闭保留身份，重新开启不重放旧事件。 |
| 行程日历（Beta） | 新账号关闭，保留已有选择 | 按日期查看行程。关闭后保留历史和定位设置。[重加账号后的日历](history_zh.md#retained-calendar) |
| 自动同步历史详情（Beta） | 新账号关闭，保留已有选择 | 保存私有历史详情/轨迹并启用预算化采集，注意位置和备份隐私。 |
| 自动扫描历史行程（Beta） | 新账号关闭，保留已有选择 | 保存详情开启时，首次发现与后续增量持续执行。 |
| 历史空间（Beta） | 每账号 100 MiB；32–2048 MiB | 超额暂停写入，已有内容仍可读取；降低上限不删历史。 |
| 历史请求预算（Beta） | 每账号每小时 60；0–120 | 月份与详情共享逻辑请求预算；不是向官方申请权限，传输内部重试不计入此逻辑数。数字输入框填写0则取消每小时配额（不推荐），仍保留请求串行与云端退避。 |
| 控制与允许车辆 | 新账号开启/登录时核验的全部车辆 | 位于页面顶部，通过原生多选下拉框选取该账号的一辆或多辆车；启用控制须至少选择一辆，关闭保留选择。历史同步权限单独管理。 |
| 保留本地历史数据库（Beta） | 开启 | 移除账号后保留历史，重新登录同账号接回。 |
| 额定参数 | 关闭 | 额定电压/容量默认留空，可分别填写或清空；两项齐全才计算额定能量。保存失败会保留待保存状态并提示存储修复，处理后可重新保存；不恢复退役的低信电量估算。 |
| 配置 Ninebot 助手（2.2.9 起支持逐车配置） | 助手关闭，车辆默认无权限 | 为账号启用助手，再为每辆车选择允许读取的数据和历史任务权限。[设置与隐私](assistant_zh.md) |
| [登录凭据自动续期](#session-renewal) | 默认档，常规会话提前 8 天 | 同账号各车共用，进入窗口后的常规请求触发。 |
| 保存后立即刷新一次登录凭据 | 未勾选 | 只对本次保存生效。结果出现在 HA 通知和续期记录中。 |
| 显示诊断实体 | 关闭 | 有界当前解析信息，不额外轮询、不公开完整 raw。 |

HA 2026.11+ 在启用控制时显示允许控制的车辆；开启自动同步历史详情后显示自动扫描、容量和请求额度。隐藏字段保留此前保存的设置。旧版 HA 直接显示这些字段；档案管理与删除账号后保留选项始终可用。

默认策略下，充电时状态／电池目标为15／30秒；ACC活跃时状态／电池／行程为10／30／120秒。充电切换、外部解锁和停止会开启有限观察窗口。ACC表示活跃，单独上电不能证明车辆移动。

停止后最多补查六次当前月摘要，复用在途读取，不下载旧行程详情。锁确认及后续回读保持原规则，不自动重复控制命令。

周期读取采用本地准入保护：每账号每秒1次、突发3次，全局每秒2次、突发6次；请求过多时公平延期。这是本地调度策略；首次初始化、主动查询、控制及独立预算的历史同步沿用各自有界通道。服务器重试要求优先，诊断可区分目标间隔、实际间隔、排队耗时与延期原因。

按需求请求，各组独立 freshness/退避，合并相同在途读取；重载/卸载回收任务。读取缓存不会伪装成新测量。

## 控制与反馈

车辆解锁请求远程开启，上锁请求远程关闭；车辆/云端决定移动或 P 档要求。集成不猜测移动状态来禁用关闭。座桶仅远程解锁，上锁需本地完成；按钮与 Lock 走同一执行器。

每次明确操作只发一次命令，不自动重放。十五秒内最多十六次查询目标状态，再以 10/20/25 秒短期观察自动回锁；30 秒内或错误/卸载/新操作时结束。按新云端观测确认目标状态，结果区分待确认／失败／未确认。新指令可替换之前的确认观察；同一物理车辆仅在命令发送期间互斥。

座桶解锁指令已接受、但未观察到解锁时，提示“解锁指令已发送，请检查座桶状态。”

观察到座桶解锁后，Lock 实体至少显示解锁五秒，期间继续查询状态。“上报锁舌状态”属性及车辆状态事件始终保留真实上报；五秒后，Lock 按最新有效锁舌状态显示。另开最多六十秒的状态观察：前十五秒约每秒查询，之后在第20/30/45/59.9秒查询。慢响应错过的时点会跳过，不集中补发。

锁舌复位时座桶盖仍可能打开。现有数据没有经核实的独立开盖／关盖字段，因此暂不推断盖子位置或创建“座桶状态”实体。五秒显示窗口不代表盖子已打开。新操作、卸载、认证失效、限流或读取错误会结束后续观察。

历史同步与暂停位于设备诊断区域；同步按钮也会恢复已暂停的任务。运行、暂停及等待额度通过图标与同步状态属性显示。同步状态、最近成功时间和原始解析视图仅在显示诊断实体开启时显示；日历仍由独立开关控制。诊断分类不等于Recorder排除，可按需配置Recorder过滤。

<a id="charge-alert"></a>

## 充电达标提醒

选择自己的目标电量和提醒动作，例如给手机发 Companion 通知。选同一辆车的主电池电量与充电状态。上报电量从低于目标升至目标或更高时，HA 会再核对充电状态和电量，然后执行所选动作。[导入充电提醒蓝图](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.32%2Fblueprints%2Fautomation%2Fninebot%2Fcharge_target.yaml)

通知正文可写「当前电量 {{ current_pct | round(1) }}%」。电量越线后，如果充电状态稍后才上报，自动化最多等 30 秒，并在提醒前复核电量。自动化持续运行时，同一轮充电只提醒一次。充电状态连续 30 秒为关闭后可再次提醒。重启或从未知电量恢复时，等待下一次实际越线。提醒使用本地实体更新。

<a id="charge-ready"></a>

### 充到够往返时提醒我

从 2.5.5 起，在 **设置 → 自动化与场景** 中新建自动化，添加 Ninebot 的 **充电时电量和续航达标** 触发器。选一辆车，填写全程、预留里程和主电池目标电量，再选择手机通知等动作。下面的例子要求往返 24 km，另留 8 km，电量至少 80%。电量和精准续航谁先达标都可以。

使用 YAML 时，把 `YOUR_VEHICLE_DEVICE_ID` 换成 HA 车辆设备 ID。

```yaml
triggers:
  - trigger: ninebot.charge_ready
    options:
      device_id: YOUR_VEHICLE_DEVICE_ID
      distance_km: 24
      reserve_km: 8
      target_percent: 80
actions:
  - action: persistent_notification.create
    data:
      title: 出行电量和续航已达标
      message: >-
        主电池 {{ trigger.battery_soc_percent }}%，精准续航 {{ trigger.precise_range_km }} km，
        扣除往返和预留里程后还剩 {{ trigger.margin_km | round(1) }} km。
```

HA 订阅这辆车已有的状态更新。充电期间先观察到至少一项不足，随后在同一条有效上报中看到两项都达标，才会提醒。上述例子中 32 km 和 80% 刚好达标。一次连续充电只提醒一次，明确停止充电后才能再次触发。启动、重载或数据中断后首次看到已经达标，均不补发。如需立即核对，请使用[出行检查](#departure-plan)。

动作还可读取 `trigger.received_at`（收到上报的时间）、`trigger.device_id` 和三个目标值。提醒使用车辆上报的续航估算，实际里程受路况和骑行方式影响。

### 充电结束小票

开启账号的车辆事件后，可以在每次观察到一轮充电结束时，把观测时长和主电池起止电量发到手机。导入蓝图，选这辆车的**车辆状态事件**及自己的通知动作。也可以在自动化中直接订阅 `ninebot_charge_receipt`，用事件实体 ID 选车。[导入充电小票](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.51%2Fblueprints%2Fautomation%2Fninebot%2Fcharge_receipt.yaml)

例如，两次充电状态转折相隔 48 分钟，电量从 42% 到 80%，小票记录 48 分钟和 +38 个百分点。通知模板可使用 `receipt.observed_duration_s`、`receipt.start_percent`、`receipt.end_percent`、`receipt.change_percentage_points`。缺少任一端的电量时，变化量留空。轮询只能确定观察到转折的时间，实际插拔时刻可能略早。重启、换车或状态采集中断后，从下一段完整观测重新计数。

<a id="charge-progress"></a>

### 这次充了多久，电量涨了多少？

在接上充电器前开启车辆事件。打开 **开发者工具 → 动作 → 九号 → 查询单次充电报告**，选车并勾选**查看当前充电进度**。电表和结束时间留空，无需勾选专用插座。

```yaml
action: ninebot.get_charge_report
data:
  device_id: YOUR_VEHICLE_DEVICE_ID
  current: true
response_variable: charge
```

假如 HA 观察到开始充电时电量为 40%，35 分钟后收到 58% 的读数，`session.observed_duration_s` 为 2100 秒，`session.change_percentage_points` 为 18 个百分点。时长只算到 `received_at`，下次成功上报前保持不变。缺少任一端电量时，变化量未知。0% 是有效读数。

| `status` | 如何理解 |
|---|---|
| `charging` | 有连续观测的起点和时长，两端电量均有效时可查看变化量。 |
| `start_unobserved` | 正在充电。中途上线、连续观测中断或未启用事件时，只能使用当前上报的电量。 |
| `not_charging` / `not_reported` | 分别表示当前未充电、未上报充电标志。 |
| `unavailable` | 暂无有效的新读数，等待下一次成功更新。 |

只有 `charging` 会返回 `session`。权限受限的用户需要能读取主电池电量、充电状态和车辆状态事件。查询只读本地观测，不触发轮询，也不查插座历史。充电结束后取消勾选，可查询下面的实测用电。

<a id="charge-session"></a>

### 这一次充电用了多少电？

在账号选项中开启车辆事件。等 HA 观察到一次充电开始和停止，在 **开发者工具 → 动作** 运行 **九号 → 查询单次充电报告**（`ninebot.get_charge_report`），选择车辆。如果还要看插座实测用电，选择累计电量传感器（Wh 或 kWh），确认这个插座只供该车充电。两辆车轮流使用同一插座时，保留默认的未勾选状态。

报告分别显示主电池电量（SOC）和插座用电。例如车辆在 90 秒内从 20% 升至 23%，电量增加 **3 个百分点**。插座在开始后 5 秒读到 200 Wh，结束前 5 秒读到 242 Wh，实测结果为 **80 秒内用电 0.042 kWh**。首尾各 5 秒没有计入。仅凭这两个数无法确定充电损耗或电池容量。

| 发生了什么 | 报告如何显示 |
|---|---|
| 停止后重新充电 | 每次完整观测单独生成小票。再次开始充电时，动作清空上一对读数。重启、重载、车辆归属变化或状态观测中断时，未完成的记录不拼接。`no_complete_session` 表示内存中没有匹配的小票。 |
| 缺一端电量 | 缺失的电量和变化量留空，仍可看到时长和核实过的插座用电。 |
| 未选插座、共用或用途不明 | 只显示车辆记录，跳过电表查询。 |
| 断报、读数过稀或不可用 | 用电量留空，请核对 Recorder 中的插座历史。两条有效的累计值相同可以确认用电为零。 |
| 电表归零、回退或中途换单位 | 不跨断点相减，即使随后又涨过原值。[家充月卡](#home-charging-comparison)另按每小时的统计序列核算。 |

`session` 保留充电小票中的字段，`outlet` 提供 `status` 和 `kwh`。实测成功时还会给出源单位、读数条数、首末时间、两端偏差和最长间隔。自动化可传入小票中带时区的 `ended_at`，防止延迟执行时误取另一轮数据。动作只查询本次加载后保留的最近一对完整观测，无需刷新九号云端。

**添加卡片** · [导入单次充电模板蓝图](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.3.11%2Fblueprints%2Ftemplate%2Fninebot%2Fcharge_session.yaml)，在 `template:` 列表中加入下例。按实际导入路径填写 `path`，将两个实体替换为对应的**车辆状态事件**和**插座累计电量**。只有专用插座才填写 `dedicated: true`。

```yaml
template:
  - use_blueprint:
      path: Wuty-zju/charge_session.yaml
      input:
        vehicle_event: event.my_bike_vehicle_event
        meter_entity_id: sensor.garage_plug_energy
        dedicated: false
    name: Ninebot last charging session
    unique_id: ninebot_last_charging_session
```

重新加载模板实体，在仪表盘手动添加[原生 Markdown 卡片](../examples/home-charging/session_zh.yaml)。下次收到完整的 `ninebot_charge_receipt` 时更新。新一轮充电期间，卡片仍显示上次报告的时间和读数。添加第二辆车时请另取名称和唯一 ID，并修改卡片中的传感器 ID。只对有权查看车辆和插座数据的用户开放报告传感器。

<details>
<summary>怎样判断插座读数是否足够</summary>

在充电观测时段内，Recorder 至少需要两条按时间排列的真实读数。首尾偏差分别不得超过 2 分钟或总时长的四分之一，取较小值。相邻读数超过 5 分钟、读数无效或单次超过 24 小时，用电量留空。请使用单位一致的累计电量传感器（`total` 或 `total_increasing`）。不沿用上一次读数填补边界，也不按功率估算。若 Recorder 较迟写入，可以在下一轮充电前重新运行动作。

</details>

<a id="ride-activity-log"></a>

### 在活动里看骑行与充电手账

在 Ninebot 账号选项中开启**车辆事件**，导入自动化蓝图，选择一辆车和小票语言。启用自动化后，每次确认一趟新行程，或完整观察到一次充电的起止，都会在 Home Assistant 的**活动**里留一条小票。在**来源 → 添加目标**选择这辆车，或选择它的行程事件和车辆状态事件实体。[导入骑行与充电手账](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.85%2Fblueprints%2Fautomation%2Fninebot%2Fride_activity_log.yaml) · [Home Assistant 活动说明](https://www.home-assistant.io/integrations/logbook/#custom-entries)

小票显示已经观测到的读数，真实的 0 也会显示。活动时间以 Home Assistant 写入小票的时刻为准，保留时间沿用 Recorder 设置。行程起止时间和修订后的数据可在九号档案里查看。

### 出门前检查电量

选择车辆、出门时间、星期和主电池目标电量，低于目标时运行你指定的动作。例如，目标 80%、当前 60%，相差 20 个百分点。选择手机通知动作，就能在出门前收到提醒。[导入出门前电量检查](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.64%2Fblueprints%2Fautomation%2Fninebot%2Fdeparture_charge.yaml)

想在出门时再查一次，可在 **Additional triggers（附加触发条件）** 中选择 **标签** 并选中门边的 NFC 标签。用 Companion 扫描时，会在已选星期运行同一次电量检查。只用定时提醒时留空即可。[配置 HA 标签](https://www.home-assistant.io/integrations/tag/)

自动化也可直接调用 `ninebot.check_charge_target`，传入车辆设备 ID 和 `target_percent`。它读取 HA 最近收到的状态，分别返回低于目标、已达目标、未上报主电池电量或读数不可用。`received_at` 是 HA 收到状态的时间。读数过期或缺失时，蓝图保持安静。

<a id="trip-range-check"></a>

### 出发前核对路程与精准续航

例如准备骑 24 公里，希望到达时还留 8 公里。在 **开发者工具 → 动作** 中选择 Ninebot 的**核对行程续航**，选车并填写这两个距离。如果车辆最近上报的精准续航为 40 公里，结果为 `within_reported_range`，扣除路程和预留后还余 8 公里。余量为负时返回 `exceeds_reported_range`。回执附带车辆状态的接收时刻，实际能骑多远还取决于骑行条件。

```yaml
action: ninebot.check_trip_range
data:
  device_id: YOUR_NINEBOT_DEVICE_ID
  distance_km: 24
  reserve_km: 8
response_variable: trip_range
```

在自动化中先读 `state`。精准续航缺报（`not_reported`）、状态过期（`stale`）或读数不可用（`unavailable`）时，余量 `margin_km` 留空。动作读取 HA 已有的状态，调用者需要这辆车精准续航实体的读取权限。

<a id="compare-trip-range"></a>

### 出发前选哪辆车？

从 2.5.0 起，在 **开发者工具 → 动作** 中选 **Ninebot → 比较多车续航**。选 2 至 5 辆车，填入**全程里程**和到达时希望保留的里程。如果还要骑回来，把返程也算进去。比较直接读取 HA 已有的车辆状态，无需定位权限，也不会请求云端。

```yaml
action: ninebot.compare_trip_range
data:
  device_id: [FIRST_DEVICE_ID, SECOND_DEVICE_ID]
  distance_km: 24
  reserve_km: 8
response_variable: comparison
```

| 上报精准续航 | 扣除全程 24 km 和预留 8 km 后 | 判断 |
|---|---|---|
| 32 km | 0 km | 刚好满足预留要求 |
| 28 km | −4 km | 还差 4 km |
| 过期或缺报 | 未知 | 查看接收时间或等待下一次更新 |

`vehicles` 按选车顺序返回 HA 设备 ID、接收时间 `received_at`、状态 `state`、精准续航 `precise_range_km` 和余量 `margin_km`。只采用精准续航。最近一次查询失败、读数过期或精准续航缺报时，两项距离都留空。调用者须能读取**每一辆**所选车辆的精准续航实体。

[出发前续航比较蓝图](../blueprints/automation/ninebot/trip_range.yaml)可以自选触发条件并为三种结果分别安排动作。例如早上 7:30 检查一次，或扫标签时检查。自己写脚本时可判断 `comparison.any_within_range`。

| 返回值 | 含义 |
|---|---|
| `true` | 至少一辆车的读数能覆盖全程和预留。符合的车辆数见 `within_count`。 |
| `false` | 所有车辆都有有效读数，且全部不足。 |
| `null` | 暂时没有符合的车辆，部分车辆缺少有效读数。可用读数的车辆数见 `known_count`。 |

每辆车的接收时间可能不同。出发前请留意读数时间，并为实际路况留出余量。

<a id="departure-plan"></a>

### 续航够用，电量也够吗？

从 2.5.3 起，在 `ninebot.check_trip_range` 或 `ninebot.compare_trip_range` 中填写**主电池最低电量**。每辆车的精准续航与主电池电量取自同一次上报，调用者需能读取这两项实体。留空时沿用原来的续航检查和权限。

```yaml
action: ninebot.compare_trip_range
data:
  device_id: [FIRST_DEVICE_ID, SECOND_DEVICE_ID]
  distance_km: 24
  reserve_km: 8
  target_percent: 80
response_variable: comparison
```

| 精准续航 | 主电池电量 | `meets_plan` | 判断依据 |
|---|---|---|---|
| 32 km | 79% | `false` | 电量差 1 个百分点 |
| 31.9 km | 90% | `false` | 续航差 0.1 km |
| 32 km | 80% | `true` | 两项刚好达标 |
| 32 km | 缺报 | `null` | 还需等待电量读数 |

只选择前两辆车时，`any_within_range` 为真，`any_meets_plan` 为假。自动化用后者判断是否有车同时满足两项条件。没有确认达标的车且仍有待定车辆时，结果为未知。`matching_count` 为确认达标的车辆数。每辆车还会返回主电池电量 `battery_soc_percent` 和距目标所差的百分点 `remaining_to_target_pp`。任一项确定不足，就能排除该车。

在[出发前自动化蓝图](../blueprints/automation/ninebot/trip_range.yaml)中把最低电量设为 1% 至 100% 即可启用，设为 0 时只比较续航。结果只反映最近一次有效上报，出发前仍需留意实际车况和路况。

<a id="calendar-departure"></a>

### 按日历提前检查

[导入 v2.5.6 出发检查蓝图](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.5.6%2Fblueprints%2Fautomation%2Fninebot%2Ftrip_range.yaml)。HA 会单独保存已导入的蓝图。已有用户重新导入后才能使用单车检查、附加条件和排队执行。替换本地副本前，请先核对使用它的自动化。

1. 选 **1–5 辆车**，填写全程和预留里程，可选最低电量。选一辆时调用 `ninebot.check_trip_range`，选多辆时调用 `ninebot.compare_trip_range`，均仅读取本地状态。
2. 在 **When to check** 里选个人日历上的日程开始时间，设为**提前 30 分钟**。例如次日 00:20 出发，会在前一天 23:50 检查。请用安排未来出行的日历，Ninebot 行程日历记录的是已完成的行程。
3. 在共用日历上可用 **Additional conditions** 添加模板条件。日历触发时，`{{ not trigger.calendar_event.all_day and trigger.calendar_event.summary == '骑行' }}` 只接受标题为“骑行”的非全天日程。无需筛选时留空。
4. 为至少一辆达标、全部不足、暂时无法判断分别选择动作。通知内容可写成 `{{ ready_device_ids | count }} 辆达标，{{ unknown_device_ids | count }} 辆数据待补`。

两个列表按选车顺序保留 HA 设备 ID，同名车也可区分。若一辆达标、另一辆缺报，走达标分支，缺报车辆仍可单独列出。`readings` 每辆车一行，`comparison` 保留原始动作响应。日程时间、描述和地点均不传给 Ninebot 动作。

[HA 定期读取日历](https://www.home-assistant.io/integrations/calendar/)，测试时应在提醒时间之前留足同步时间。同时触发的检查按顺序排队。HA 已经排好提醒后临时取消日程，仍可能收到一次提醒。

<a id="charging-history"></a>

### 在家回看一次充电

打开 **历史记录**，选择同一辆车的充电状态、主电池电量和充电功率，再选日期并放大到一次充电时段。几张图共享时间范围，可以对照电量上升和功率变化的时刻。在仪表盘添加 **历史图表** 卡片、选入相同实体，就能保留这个视图。[HA 历史记录](https://www.home-assistant.io/integrations/history/) · [历史图表卡片](https://www.home-assistant.io/dashboards/history-graph/)

充电器配有独立计量插座时，还可以选入插座的累计电能。例如读数从 1.84 增至 2.12 kWh，表示两个观测时刻之间插座供电 0.28 kWh。将差值计入一次充电前，先核对期间有无电表清零或其他电器用电。按月结算可用 Utility Meter 从首个完整周期开始计量。行程中的 Wh 则记录车辆骑行耗电。[Utility Meter](https://www.home-assistant.io/integrations/utility_meter/)

<a id="home-charging-cost"></a>

### 上月在家充电花了多少钱

选择充电器独用插座的累计 Wh 或 kWh 传感器。使用峰谷电价时，可以再选同一插座的累计电费传感器，填写整月使用的币种。使用固定电价时，留空电费传感器并填写每度电的价格。导入蓝图、保存脚本后，用 HA 管理员账号运行。结算月份按 Home Assistant 时区计算。[导入充电费用蓝图](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.3.6%2Fblueprints%2Fscript%2Fninebot%2Fhome_charging_estimate.yaml) · [Recorder 统计](https://www.home-assistant.io/actions/recorder.get_statistics/)

| 费用来源 | 同样是插座供电 0.28 度 | 回执 |
|---|---|---|
| 插座累计电费 | 计费 0.10 元，抵扣 0.06 元 | `recorded_charging_cost` 为 0.04 元 |
| 整月固定电价 | 0.28 度 × 每度 0.62 元 | `estimated_energy_cost` 为 0.1736 元 |

Recorder 需要月初基线及其后连续的小时累计值。用电量和费用分别核对，电费缺报时仍可看到记录完整的用电量。实记费用可以为零，也可以因抵扣而为负。插座跨午夜离线，恢复时上报的用电量可能归入次月。当地月界落在两条整点记录之间时，回执标明 `unavailable_hour_alignment`。

要收到月度小票，可在每月一日凌晨一点以后运行脚本，在 **Action when the report is ready** 选择手机通知并填写以下消息。插座记录从电网取用的电量，车辆行程耗电另按 Wh 统计。

```jinja
{% if report.status == 'recorded' %}
  实记充电费用 {{ report.recorded_charging_cost | round(2) }} {{ report.currency }}
{% elif report.status == 'estimate' %}
  充电 {{ report.recorded_wall_energy_kwh }} 度，估算 {{ report.estimated_energy_cost | round(2) }} {{ report.currency }}
{% else %}
  充电费用暂缺（{{ report.status }}）。
{% endif %}
```

<a id="home-charging-comparison"></a>

### 上月行程耗电与家充用电

一张 HA 原生 Markdown 卡片并排列出所选车辆的行程耗电（Wh）和插座实测用电（kWh），两侧都按上海时区的上一个自然月统计。部分车辆缺耗电时，卡片标出已有车辆的小计。这两项数据的计量位置不同，要测充电损耗，还需要知道实际充入电池的能量。

1. 导入或重新导入**家充脚本蓝图**，用它创建一个脚本，选择两辆车和插座的累计电能传感器后保存。如果该月只有这两辆车的充电器用过此插座，选 **Only the selected vehicles**，两车轮流充电时合计一次。用于对照时可留空电价。[导入脚本蓝图](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.3.6%2Fblueprints%2Fscript%2Fninebot%2Fhome_charging_estimate.yaml)
2. 导入**家庭家充月报模板蓝图**。将下面的配置添加到 `configuration.yaml`，已有 `template:` 时追加到现有列表。将 `script.family_charging` 换成刚保存的脚本实体 ID，蓝图路径采用 HA 显示的导入路径。在**开发者工具 → YAML** 重新加载模板实体，首次启用模板集成也可以重启 HA 加载。[导入模板传感器蓝图](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.3.6%2Fblueprints%2Ftemplate%2Fninebot%2Fhome_charging_month.yaml) · [HA 模板蓝图](https://www.home-assistant.io/integrations/template/#using-blueprints)

```yaml
template:
  - use_blueprint:
      path: Wuty-zju/home_charging_month.yaml
      input:
        report_script: script.family_charging
    name: Ninebot home charging month
    unique_id: ninebot_home_charging_month
```

3. 在仪表盘选**编辑 → 添加卡片 → 手动**，粘贴卡片 YAML。若传感器改过名，同步更换卡片里的实体 ID。报告在 HA 启动、模板重载、上海自然月切换时更新，每天 HA 本地时间 01:15 再核对一次。打开卡片直接读取已存结果。共享仪表盘时，按家庭汇总的可见范围授权。[复制中文原生卡片](../examples/home-charging/dashboard_zh.yaml)

| 情况 | 卡片怎样显示 |
|---|---|
| 某天缺小时统计 | 列出缺测日和完整天数。例如 29/30 天时，整月插座用电留空，仍显示行程耗电。 |
| 插座还接了其他设备，或用途不明 | 显示“整个插座”，保留总量，不分摊到车辆。 |
| 表头读数回退或归零 | Recorder 累计用电仍连续时可计算整月值。累计值也回退、或缺月初基线时，整月值留空。换过电表应核对统计 ID 和计数是否连续。 |

覆盖按每天 24 个有效小时累计值计算。插座长时间读数相同时，仅凭这些记录无法区分闲置和设备停报，可结合电表的可用性历史检查。[Recorder 统计](https://www.home-assistant.io/actions/recorder.get_statistics/)

<a id="monthly-distance-goal"></a>

## 查看月里程目标

为一辆车设定公里数，选择上海时间的本月或上月。脚本读取本地档案，返回已上报里程、观测时刻，以及当时距离目标还差多少公里。过期读数带有原日期，上月尚无闭月后的观测时会标明待确认。[导入月里程目标蓝图](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.75%2Fblueprints%2Fscript%2Fninebot%2Fmonthly_distance_goal.yaml)

保存的脚本可供自动化及 iOS 快捷指令的 **Perform action** 调用。想在仪表板常看进度，可添加原生仪表卡，选择单位为公里的「本月里程」实体，将最大值填为目标公里数。[仪表卡](https://www.home-assistant.io/dashboards/gauge/) · [Companion 快捷指令](https://companion.home-assistant.io/docs/integrations/siri-shortcuts/#perform-action)

<a id="household-ride-totals"></a>

## 家里的几辆车一共骑了多少？

在**开发者工具 → 动作**选择 **Ninebot：家庭行程汇总**，选择一至五辆车，填写日期、周或已结束的自然月。默认统计上海时间上周一至周日。每辆车只读一次本地档案，也可以选择分属不同九号账号且有权读取的车辆。

```yaml
action: ninebot.get_household_statistics
data:
  device_id:
    - <第一辆车的 HA 设备 ID>
    - <第二辆车的 HA 设备 ID>
  period: last_month
response_variable: riding
```

通知或快捷指令可读取 `riding.totals`。如果一辆车缺耗电数据，仍可汇总已完整上报的里程；总耗电保持未知，`known_vehicles.energy_wh` 给出整个时段耗电数据齐全的车辆数。每辆车另有最近观测时间和逐项有读数的天数。平均能耗按同一批行程的总 Wh 除以总公里数。两辆车分别骑 10 km 用 200 Wh、骑 2 km 用 100 Wh，合计为 **25 Wh/km**。跨午夜时，仪表盘的日里程图和按结束日归集的行程里程可能不同。

<a id="household-calendar-month"></a>

### 对照一个完整自然月

填入 `last_month` 或已结束的月份，如 `2026-11`。也可以向助手选定两辆车，问「上个月这两辆车一共骑了多远、用了多少电，平均每公里耗电多少？」两辆车都需要开放「汇总统计」。返回结果前会再次核对每辆车的权限。

每个指标比较本地保存的两种读数。一种是月结后收到的月报，另一种按上海时间的行程结束日统计，包含上月出发、本月结束的跨夜行程。采用完整覆盖车辆较多的一种，覆盖相同时优先月报。每辆车的 `measurements_by_basis` 保留两种读数，`known_days` 给出按结束日有据可查的天数。

如果部分车辆缺读数，`known_subtotals` 给出所选口径下资料完整车辆的小计。`energy_intensity_coverage` 列出配对的 Wh、km、车辆数及其加权平均能耗；按日配对时还给出覆盖的车辆日数。已确认的 0 Wh 按零计，里程为零时每公里能耗无定义。查询直接读取档案，无需触发同步。

## 到达区域后执行动作

例如骑车到家后打开玄关灯，先启用车辆位置显示，再选择这辆车的**定位实体**、**家**区域和开灯动作。也可以选择其他 Home Assistant 区域，调整停留时间，或改用自己的 Companion 通知。默认停留 30 秒。[导入区域到达蓝图](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FWuty-zju%2Fha_ninebot%2Fblob%2Fv2.2.64%2Fblueprints%2Fautomation%2Fninebot%2Fzone_arrival.yaml)

从五分钟内更新的有效区域外位置进入后，Home Assistant 才开始计时。离开区域或定位失效会取消等待。重启后或从定位不可用恢复时，自动化会等到下一次观测到从外面进入。区域判断在 Home Assistant 内使用已有的定位更新。

## 常见问题

| 问题 | 先检查 |
|---|---|
| 安装后找不到集成 | 目录、domain、运行架构，按提示重启。 |
| 首次升级持续初始化 | 旧库校验和整合先于设置完成，多个库可能需要数分钟。检查日志最新时间并等待迁移完成；若重复失败，保留错误堆栈和诊断。 |
| 登录失败 | 官方 App 与服务地区，重新认证；不要公开凭据/token。 |
| 查看车辆类型 | 打开设备的**诊断 → 车辆类型**。电动自行车和电动摩托车显示翻译名称，属性 `business_line` 保留原始值。 |
| 额定参数选车报错 | 确认新版已加载，关闭并重新打开表单，选择当前发现的车辆。 |
| 今日/昨日未知 | 配置完成及跨天会及时刷新；缺失列表或指标仍需补证据。同周期已验证值可跨短暂断网保留，见[覆盖与统计](history_zh.md#覆盖与统计)。 |
| 骑行/车辆事件未知 | 等待基线后的新行程上报、修订、稳定完成或已知状态转换；历史导入和断线恢复不补发。详见[事件语义](history_zh.md#行程摘要与车辆事件)。 |
| 等待请求预算 | 查看 next_request_at/retry_at/sync_phase、暂停/认证/容量，不反复全量扫描。 |
| 日历显示“无当前行程”/off | 历史日历没有当前活动事件，并非停用。请在HA日历中浏览已保存日期；账号选项才控制启用/关闭。 |
| Custom element not found | [注册卡片模块](history_zh.md#添加历史地图)，刷新浏览器。 |
| 无轨迹/只有单点 | 已存详情、坐标开关/权限、服务器质量；简化数据不能还原已丢路线。 |
| 存储 Repair | 留住文件，读[校验与恢复](history_zh.md#校验与恢复)，不要删除库/registry 消除提示。 |
| HA 提示未测试自定义集成 | 第三方集成标准提示，不屏蔽。 |

### 账号尚未添加成功时的登录排障

在**开发者工具 → 操作**中为本集成开启日志：

```yaml
action: logger.set_level
data:
  custom_components.ninebot: debug
```

2.0.1起提供逐次登录的 `Account setup failed` 记录及 `support` 关联编号；2.0.0不包含这两个字段。

提交一次登录表单，记录时间和表单错误，然后从**设置 → 系统 → 日志**下载 **Home Assistant Core** 日志。查找 `Account setup failed` 及其 `support` 关联编号。记录包含实际观察到的本地阶段、错误类型和代理响应状态；代理状态不能用于判断云端地区或内部鉴权阶段。 `loopback_auth` 配合 `loopback_auth_probe` 表示本地服务握手失败，`vehicles` 表示车辆发现。正常握手响应（未授权401、授权探测404）不会生成错误日志。HA2026.11起，也可通过集成的实时日志视图观察复现过程。完成后恢复原日志级别，通常为 `warning`。

已有账号可从集成菜单**启用调试日志**，复现后停用并下载；另行下载**诊断信息**。**显示诊断实体**用于显示当前解析视图和进度实体，DEBUG 日志通过集成菜单开启。未完成启动或已卸载运行时的账号也能导出基本版本与平台诊断。

反馈登录问题时，提供关联编号、表单错误、软件版本、已知的 App 账号／服务地区，以及使用手机号、邮箱还是用户名登录。省略真实账号、密码、token、车辆和位置数据，历史数据库导出包保持私密。开启日志本身不会发送认证请求。

### 数据缺失与控制排障

先对齐App与HA中的账号、车辆和业务月份。电量或电压已有值，说明这些值已取得；行程和控制仍有各自的请求与权限。

| 显示 | 含义与下一步 |
|---|---|
| 行程0条，列表／详情进度100% | 进度只针对已知分母；已确认的空列表也可以完整。检查上报／返回次数、发现状态和扫描范围。 |
| 距离0而平均能耗未知 | 无法计算单位距离平均值。总能耗为0与平均能耗未知是不同情况。 |
| 最近行程或行程事件未知 | 尚无可用最近记录，或启动基线后还没有新事件；事件实体不重放全部历史。 |
| BMS显示“不支持” | 按已核实映射尚无受支持的上游数值，不能据此判断电池故障。反馈前对比App中的同一字段。 |
| 未充电而剩余充电时间未知 | 接口可能在非充电状态省略估计；结合字段可用性和充电状态检查。 |
| 可发送命令／指令已接受 | 前者是本地准入，后者是指令回执；需要随后新的状态上报确认目标已实现。 |

已有账号先启用HA原生调试日志，记录准确时间、具体动作和完整提示，再下载诊断信息、停用并下载日志。仅排查数据不需要操作车辆。若实体不可用、操作尚未到达集成，HA可能直接拒绝而不生成控制记录。

2.1.23起，诊断最多包含32辆车及各车当前／前一缓存月份的计数、列表字段状态和分别标明的来源；历史进度附已知分子分母与缓存扫描范围。没有缓存就标为未观察，下载诊断不会刷新云端或扫描数据库，超出范围会明确标注。

`groups.status/battery/travel.failure_context`保留当前安全查询错误，区分请求、规范化和归档阶段；恢复成功后清除。`control_policy`解释当前本地门控，`control_results`保留各动作最近一次结果。原生DEBUG中的`Control result`行包含短`support`编号、接受／拒绝、回读和确认状态；拒绝表示没有发送，不确定的调用不能当成可安全自动重试。请及时导出，这些观察只留内存，重载后重置。

2.1.25起，`confirmation_deadline_reached`表示本地15秒确认窗口结束。此前已完成的回读保留结果及实际传输错误，窗口到期本身不代表连接失败；尚无完成回读时，确认状态保持未知。代理`502 / upstream_error`属于指令响应，单独记录，尚不能据此得知云端的具体业务拒绝原因。

2.1.26起，支持记录会在后端提供时保留有界数字`upstream_code`，以及响应解密等已识别的`backend_error`类别，不自动据此判定认证或权限问题，也不输出错误原文。显式操作后，逐车诊断的`control_routing`包含原生缓存的业务线、观察时间和所选通路，不含身份值。明确为motor的控制使用[架构说明](architecture.md#protocol-adapter)中的原生通路，启用条件、单次尝试和确认窗口保持不变。

开启「显示诊断实体」后，可在设备页的「车辆信息」实体详情中查看「车辆业务线」。下载的诊断包含逐车 `business_line` 和当前账号的在册车辆分类数。缺失、冲突和未识别的分类分别显示为 `unobserved`、`ambiguous` 和 `unsupported`。两个入口都读取已有的车辆发现缓存。

若月份接口报告零条行程且列表为null，提高详情额度也无法发现该响应没有给出的行程ID。请提供App在同一月份可见的一条行程日期，省略位置；控制失败时说明App对应操作使用近场蓝牙还是远程网络，蓝牙成功不能证明云控受支持。采集这些信息不需要重装或删除历史库。

反馈时提供集成与HA版本、车型系列、主账号／分享状态、受影响的日期范围，以及具体缺失字段或失败动作。仅分享审阅过的诊断或少量相关日志，省略原始响应、账号／车辆标识、坐标和历史导出包。**显示诊断实体**复选框不会开启这些日志。

## 隐私、备份与移除

位置默认开启，详情保全可能保留精确路线；私有库与 HA 备份均包含位置记录，即使某次响应没带坐标。自动化 trace 可能保存请求的响应。诊断只输出审核后的 schema/状态，不包含凭据、身份或轨迹，分享前仍需检查。

兼容 HA 前端的底图请求使用 Home Assistant Map Tiles 服务。保护会话目录和备份，限制其他用户和特权进程对这些文件的访问。[地图隐私](history_zh.md#地图隐私与单位)

**保留本地历史行程信息数据库（Beta）**默认勾选。移除账号会停止任务，保留行程、详细轨迹与恢复证据；重新添加同一已认证账号后接回原库，按已有选项继续同步。取消勾选后，下次删除账号会删除该账号的受管归档及恢复副本。无法识别的文件会保留并提示 Repair；该选项不会删除 Recorder 历史。不手工修改运行中的库或 registry，升级/降级见[迁移指南](migration_zh.md)。



## 导出和导入历史数据库

在账号的**配置**表单中勾选**导出或导入历史数据库（Beta）**并提交，下一步菜单提供**导出数据库**和**上传并导入数据库**。这些操作仅限 Home Assistant 管理员。

- **导出：**选择已加载账号下的一个或多个车辆，点击有效期十分钟、绑定当前管理员的下载链接获取 ZIP。文件名包含 UTC 时间、账号／车辆数、范围摘要和导出 ID；清单另含 schema、数量和时间范围。包内包含一致的 SQLite 快照、历史源证据与版本化 SHA256 清单，不包含密码或登录会话。
- **导入：**先登录包内所有账号，再上传 ZIP（或受支持旧格式的单个 SQLite 数据库）、选择车辆并确认备份和合并。写入前校验账号归属、schema、引用、原始响应哈希及行程身份。新简化响应不会覆盖更完整的旧轨迹；重复导入去重。
- 每个账号的全部选中来源在同一事务内合并。校验提交成功后删除临时恢复快照；失败时保留恢复点。后续账号失败时，已完成账号仍保留，可安全重试同一包。现有选项、实时授权与正在运行的同步任务不被替换。

归档包是私密 GPS 记录，不是诊断文件；请安全传输，集成不对包加密。上传限制为压缩后100 MiB、解压后512 MiB，最多16个账号。旧包每账号最多16个来源快照会实际合并，不再长期保留为多个数据库；新导出每账号只有一个 SQLite。独立历史原始响应纳入主库并计入容量，校验合并成功的旧迁移／导入副本会自动清理；失败或无法识别的文件保留待检查。升级前备份完整 HA 配置，迁移或回退另保留外部导出包。

内容完全相同的月度响应只保存一份，每次观测仍保留自己的时间、车辆和分页依据。首次从档案格式 8 升级时，已有行程可以继续读取，集成会保留恢复副本。账号达到配置额度后，只要磁盘空间充足，仍可打开和导出档案。按车导出时只携带所选车辆需要的原件。

如果之前导入后地图仍只有起终点，可重新导入一次含完整路线的原备份。即使等红灯时连续记录了同一位置，档案也可以恢复较早的详细路线，同时保留最近收到的行程详情。如果所有副本都只剩起终点，地图继续显示这两个点。

## 连接中断

云端或车辆发现暂时异常时，保留已验证的同周期行程统计和本地历史。实时读数保留真实响应时间，过期后如实显示不可用。集成会自动重试恢复，无需删除并重新添加账号；车辆未在发现结果中出现时，其控制保持暂停，等待重新核验。可下载集成诊断查看发现重试、连接冷却及实际状态间隔。配置的轮询周期是目标，云端故障和限流可能延迟新读数。
