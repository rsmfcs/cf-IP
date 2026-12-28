# 全球志愿者出口候选采集（实验模块）

本目录与 `cf-IP` 的 Cloudflare IP 扫描、筛选和订阅完全隔离。当前已接入 VPN Gate、Nym 官方 dVPN Exit Directory，以及 SentNodes Residential 标签筛选 + Sentinel 链上公开连接地址的只读候选采集，并使用 OpenASN 做 IPv4/IPv6 网络分类交叉核验；不建立 VPN 隧道、不保存连接凭据，也不把网络分类标签直接认定为家庭宽带。

## 数据源

- VPN Gate 官方 API：<https://www.vpngate.net/api/iphone/>
- 上游性质：全球志愿者运营的公共 VPN 中继。志愿者网络可能是家庭宽带，也可能是校园、企业、移动网络或数据中心。
- 当前明确排除规则：主机名以 `public-vpn-` 开头，以及 IPv4 `219.100.37.0/24`。这只是已知官方节点排除规则，不构成完整的住宅真实性识别。

## ASN 归属补充

采集完成后，工作流会使用 Team Cymru 的 BGP 起源映射补充 ASN、公告前缀、注册机构和 ASN 名称。查询通过 Google Public DNS 的 HTTPS JSON 接口完成，不需要 API Token。参考：<https://www.team-cymru.com/ip-asn-mapping>、<https://dns.google/>.

`network_type_hint` 只是基于 ASN 名称关键词的弱提示，可能为 `hosting_or_cloud_hint`、`mobile_or_wireless_hint`、`fixed_access_isp_hint` 或 `unknown`。它不是运营商官方业务分类，也不等于实际出口接入方式；`residential_status` 始终保持 `unverified`。查询失败会保留原始候选并标记 `asn_lookup_status=error`，不会让整批采集失败。

## 独立 ASN 分类数据源（只做交叉核验，不产生出口 IP）

### OpenASN

项目：<https://github.com/openasn/openasn>，每日构建 IPv4/IPv6 网络分类数据，并提供 SQLite、CSV、MMDB 等离线格式。其数据说明区分 `residential_isp`、`mobile`、`hosting`、`vpn`、`relay` 和 `unknown`；`residential_isp` 的含义是“ISP 网络且没有发现基础设施信号”，并不代表某个 IP 是家庭用户，也无法识别住宅代理。项目还明确说明 VPN/Hosting 列表可能覆盖整个网段，不能据此证明具体 IP 正在运行 VPN 或作为出口。

OpenASN 自有分类覆盖层为 CC0，但其完整发布包包含 RouteViews 等需要署名的上游数据，使用时必须保留对应 `ATTRIBUTION.md`。本仓库已接入其官方 SQLite 发布包：校验 manifest、压缩包与解压后数据库 SHA-256，检查 SQLite 完整性和构建 ID，再对 VPN Gate 与 Nym 候选做 IPv4/IPv6 前缀查询。它只提供网络类型交叉核验，不产生 IP，也不能把 `residential_isp` 等同于真实家庭用户。

### NanoIP Open Residential Carrier ASN Dataset

项目：<https://github.com/nanoip-org/residential-asn-dataset>，发布 1,390 个跨 33 个国家的运营商 ASN 清单，许可为 CC BY 4.0，使用需署名并标明修改。它是 ASN 名录，不是公网 IP 清单，也不直接提供可连接的出口节点。

本次检查的国家覆盖数量：日本 7 个 ASN、韩国 7 个、香港 1 个；没有新加坡条目。更重要的是，`countries-summary.csv` 中日本、韩国、香港的 `bgp_verified_flagships` 均为 0。其验证脚本仅检查 BGP 起源 ASN 是否命中名单，不能证明 ASN 下的每个前缀都属于家庭用户。清单中还出现 Cogent 等全球骨干网络名称被归入国家运营商清单的情况，因此不能无条件将命中结果视为住宅 ISP 证据。

**处理决定：** OpenASN 已作为分类交叉核验模块接入；NanoIP 仍只作 ASN 名录参考，不作为 IP 来源。两者都不能证明具体 IP 属于家庭用户，也不会据此自动升级 `residential_status`。

## Mysterium 来源审计（仅统计，不导出 IP）

另一个值得跟踪的公开来源是 Mysterium Discovery API：`https://discovery.mysterium.network/api/v4`。官方节点客户端源码确认其支持按 `ip_type` 查询 proposals 和 countries，并包含 `residential`、`hosting`、`business`、`cellular`、`dialup`、`college` 等分类。

本仓库的 `residential/mysterium_audit.py` 只调用 `/countries?ip_type=...`，按类型和国家保存节点提案数量，用来衡量地区覆盖和来源规模。**它不导出节点 IP、节点身份或连接凭据。** Mysterium 的 proposal 数据结构公开的是 provider identity、location、contacts 和 quality；location 包含国家、城市、ASN、ISP、IP 类型，但并没有一个可直接作为出口 IP 清单的顶层 IP 字段。因此不能把 Discovery 的 residential 数量误当成可下载的公网 IP 数量。

Mysterium 的 `residential` 是其网络/IP 情报分类，不等同于确认设备物理上位于家庭宽带。分类可能反映 ISP 注册归属，而非实际线路位置。该来源目前用于统计研究，不会被加入 VPN Gate 候选 IP 列表，也不会自动连接节点。

## 运行

```bash
python -m residential.vpngate_collector
```

使用保存的 API 响应离线测试：

```bash
python -m residential.vpngate_collector --input sample-vpngate.csv --output /tmp/vpngate.json
```

输出默认写入 `residential/data/vpngate-candidates.json`。只保存公开节点元数据，不保存 `OpenVPN_ConfigData_Base64`、证书、密钥或连接配置。

## 数据状态定义

- `candidate_only`：从公开 API 收集到的候选，尚未验证可连接。
- `residential_status=unverified`：尚未证明是家庭宽带。

不得仅凭国家、ISP 名称、非官方主机名或 ASN 类型将节点标为“已验证家宽”。后续要增加住宅识别，至少需要 ASN/网络类型交叉核验、实际隧道连接后的出口 IP 核对，以及持续可用性测试。

## 使用与风险

VPN Gate 是公共志愿者中继，不保证可用性、速度、隐私或长期在线。官方项目会记录部分连接信息；不要用于敏感账号、隐私流量或违反上游使用规则的用途。接入任何自动连接功能前，必须先审查官方使用条款和当地法律。

## 外部项目方法对照（2026-12-28）

### PSM / Proxy Stack Manager

参考项目：<https://github.com/jinqians/proxy-stack>，相关实现位于 `lib/vpngate/core.sh`。

PSM 的公开实现提供了一个有用的筛选流程：从 VPN Gate CSV 按国家、评分和性能预筛；再通过 IP 归属查询排除 hosting，并识别 mobile；候选连接后，再查询隧道真实出口 IP 和归属信息。其住宅出口功能仍然使用 VPN Gate，因此它是**筛选方法参考，不是第二个独立 IP 来源**。

本仓库不直接照搬 PSM 的 `hosting=false => home` 规则。该规则过于宽松：未被数据库标记为 hosting，不足以证明是固定家庭宽带。当前本仓库采用更保守的 ASN 归属提示，并始终将 `residential_status` 保持为 `unverified`。后续若加入多数据库交叉验证，也只会产生“高可信 ISP 候选”等级，不会仅凭单一字段认定真家宽。

PSM 的另一个值得借鉴的点是：必须区分“VPNGate 公共中继节点 IP”和“中继隧道实际出口 IP”。本仓库目前只采集 VPN Gate 中继目录元数据和 Nym 公布的 Exit Gateway 主机地址，没有建立 VPN 隧道，因此**尚未验证实际出口 IP**，不能把候选 IP 当成已确认的家宽出口地址。

### Nym residential 节点

Nym 官方住宅 IP 文档引用了第三方脚本 `get_nym_residential_ip_nodes.sh`，用于列出当前被标记为 residential 的 Nym exit nodes：<https://nym.com/docs/operators/residential-ip>。该脚本的固定版本地址为：

`https://gist.githubusercontent.com/serinko/81d2565bea4b0a32b57d1f5981497d7a/raw/c9e03a9c6542fe417ec65c93ec69db6f098aba36/get_nym_residential_ip_nodes.sh`

本轮已确认脚本的发布入口，但当前可用的代码读取渠道无法取得脚本正文，因此**尚未审查脚本内部调用的 API、过滤条件和字段来源**；不会执行远程 Shell 脚本，也不会仅凭官方文档引用就信任其输出。

同时发现第三方仪表板 <https://load.nymte.ch/residential.html> 公开展示 residential gateway 列表。其 Swagger 页面声明了临时只读数据接口：

- Base URL：`https://load.nymte.ch/api/v0`
- `/residential.json`：住宅分类节点列表
- `/latest.json`：全量网络汇总
- `/countries.json`：国家统计
- `/history.json`：历史统计
- `/openapi.json`：接口描述

该仪表板说明数据以静态文件提供、约每 5 分钟刷新；它是**非官方 interim API**，不由 Nym Technologies 运营，也没有稳定性保证，且计划迁移至 Nym Node Status API。该页面 2026-12-27 快照显示 40 个 residential 节点、覆盖 8 个国家。列表可见多条节点集中在比利时布鲁塞尔、ASN 为 VERIXI SA；也有日本东京、瑞士 Init7、美国 Cogent 等记录。节点名称中带有 JP/US 并不保证其目录国家就是 JP/US，必须以结构化 location 字段为准。

Nym 官方明确解释，`location.asn.kind=residential` 是基于 IP 注册组织和 ASN 的网络分类，不证明设备物理上位于家庭。机房内服务器使用 ISP 注册地址，也可能被归为 residential。Nym 还指出，实际出口 IP 可从其网络 API 被公开枚举。因此，这批节点更准确的定义是“被 Nym/IP 情报标记为 residential 的公开 Exit Gateway”，不能直接称为真实家庭宽带。

Nym 官方 Node Status API 的结构和实现已完成审查。当前采集器直接请求官方 `/dvpn/v1/directory/gateways/exit`，只保留 `location.asn.kind=residential` 的可用出口节点，再读取 `ip_addresses` 中的公网地址。该字段是节点公布的主机地址，不等于已验证的隧道最终出口 IP。第三方 `/residential.json` 和 Gist Shell 脚本仍不作为数据依赖；脚本正文没有完成独立审查，因此不会执行。

### 当前来源分级

| 来源 | 是否直接提供 IP | 是否独立于 VPN Gate | 当前处理 |
|---|---:|---:|---|
| VPN Gate 官方志愿者目录 | 是，目录中继 IP | 是（基准来源） | 已接入；83 个候选，OpenASN 已交叉分类，仍未验证物理线路 |
| Nym 官方 dVPN Exit Directory | 是，节点公布的主机 IP | 是 | 已接入；当前快照 45 个 IP，OpenASN 仅 12 个分类相互印证，31 个冲突；不等同真实家宽 |
| PSM residential exit | 底层仍是 VPN Gate | 否 | 仅参考筛选和实际出口验证流程 |
| Mysterium Discovery | 否，仅国家/类型计数 | 是 | 已接入统计审计，不生成 IP 清单 |
| Nym 第三方 residential.json / Gist | 第三方清单线索 | 是 | 不作为依赖；未执行远程脚本 |
| OpenRung 社区 Relay Broker | 是，公开客户端目录中的 relay endpoint；部分家用节点经 Hub 时真实出口不公开 | 是 | 高相关研究线索；暂不批量归档，缺少家宽类型标记且目录有限额 |
| OpenASN | 否，提供网络分类数据库 | 是 | 已接入 IPv4/IPv6 分类交叉核验，不作为 IP 来源 |
| NanoIP ASN Dataset | 否，仅 ASN 名录 | 是 | 仅作参考；不进入 IP 池 |

**验收原则：** 一个来源必须能说明 IP 是什么角色（目录入口还是实际出口）、谁主动公开了它、国家/ASN 如何确定、是否有住宅分类证据、数据是否可重复更新。无法满足这些条件时，只登记为研究来源，不进入候选 IP 池。


### OpenASN 离线交叉核验（已接入，非 IP 来源）

工作流在 Team Cymru ASN enrichment 后，使用 OpenASN 官方 `openasn.sqlite.gz` 进行 IPv4/IPv6 前缀查询。采集器先读取同一发布版本的 `manifest.json`，验证压缩包大小和 SHA-256，再解压并验证数据库大小和 SHA-256；随后检查 SQLite `integrity_check`、schema/profile/policy 和数据库内 `build_id`。不符合预期时整项交叉核验降级为 best-effort，不会丢弃或阻断 VPN Gate 原始候选。

每个候选增加独立的 `openasn` 分类字段，记录 core verdict、ASN、组织、分类、角色、信号和来源；未命中记录为 `unrouted`。仅处理公网地址，IPv4-mapped IPv6 会规范化为 IPv4。该步骤不更改 Team Cymru 原字段，也不改变候选的筛选/测速结果。

**重要边界：** `residential_isp` 是网络/ASN 层面的分类，不等于具体节点由家庭宽带承载；VPN Gate 候选即使 OpenASN 命中 `residential_isp`，其 `residential_status` 仍保持 `unverified`。OpenASN 数据仅用于识别 hosting、VPN、mobile、ISP 等网络属性，不会把它当作出口 IP 来源或住宅真实性证明。

- 项目与数据许可：<https://github.com/openasn/openasn>
- SQLite schema / 导出规范：<https://github.com/openasn/openasn/blob/main/EXPORT_FORMATS.md>
- 上游署名清单：<https://github.com/openasn/openasn/blob/main/ATTRIBUTION.md>
- 动态发布清单：<https://github.com/openasn/openasn/releases/tag/latest>

该模块使用 Python 标准库，不增加第三方 Python 依赖；数据库仅在 Actions 临时目录中使用，不提交解压后的数据库文件。


### Nym 来源再评估（2026-12-28）

补充核对 Nym 官方 Residential IP 与 Home-hosted Nym Nodes 文档后，需要进一步区分两个概念：

1. **Nym residential gateway**：Nym API 的 `location.asn.kind=residential` 来自 IP 注册组织/ASN 的 ISP 类型判断（官方说明其映射自 ipinfo 的 `as_type=isp`）。这说明出口 IP 所属网络被识别为 ISP，不证明设备物理上位于家庭；Nym 官方明确承认，机房服务器只要使用 ISP 注册并公告的地址，也可能得到 residential 分类。
2. **Home-hosted node**：官方另有独立的家庭线路运行说明，要求 ISP 提供可用的静态公网 IP、允许服务器和相关端口；官方将其称为不易规模化的方案，并以瑞士 Init7 AS13030 的 Fiber7 家宽作为可行案例。这才更接近“真实家庭宽带出口”的目标，但目前没有证据显示全球存在一个公开、持续更新的 home-hosted IP 清单。

官方 Node Status API 文档说明其提供节点身份、角色和主机信息，并公开 dVPN gateway directory；官方还明确指出 Nym Exit Gateway IP 可从主网 API 枚举。第三方 residential 仪表板当前展示约 40 个 ISP-classified 节点、8 个国家（页面快照日期 2026-12-27），可作为独立于 VPN Gate 的 ISP 出口候选线索，但不能当作 40 个已验证家宽节点。

**下一步处理：** 优先审查官方 gateway directory 的实际 JSON schema，确认 identity、host/IP、exit role、location 和 `location.asn.kind` 是否在同一条记录中；若需要与第三方 `/residential.json` 按 identity 合并，也必须先核对其原始字段和更新机制。未完成字段审计前不接入采集器、不导入 IP、不执行 Gist 中的远程 Shell 脚本。

参考：
- Nym Residential IP 分类机制：<https://nym.com/docs/operators/residential-ip>
- Nym Home-hosted Nodes：<https://nym.com/docs/operators/residential-ip/home>
- Nym Node Status API：<https://nym.com/docs/apis/ns-api>
- Nym 官方 gateway directory：<https://mainnet-node-status-api.nymtech.cc/dvpn/v1/directory/gateways>
- 第三方 residential 节点观察页：<https://load.nymte.ch/residential.html>


### Nym 官方 ISP 分类出口 IP 采集器（已接入）

已审查 Nym 官方 Node Status API 的实现和数据结构，确认可以直接使用：

`GET https://mainnet-node-status-api.nymtech.cc/dvpn/v1/directory/gateways/exit`

该端点返回已通过 Nym Exit Gateway 探测的出口节点数组。每条 `DVpnGateway` 记录包含：
- `identity_key`、`name`、`performance`
- `ip_addresses`：节点公开声明的 IPv4/IPv6 主机地址
- `location.two_letter_iso_country_code`、`city`、`region`
- `location.asn.asn/name/domain/route/kind`

官方实现中的 `get_exit_dvpn_gateways` 会对目录再执行 `can_route_exit` 筛选；`location.asn.kind` 则由 ASN 类型映射为 `residential` 或 `other`。采集器只保留 `kind=residential` 的节点和公网 IP，并按 IP 去重。它不调用第三方 residential proxy，也不执行 Gist Shell 脚本。

独立输出：`residential/data/nym-exit-candidates.json`，与 VPN Gate 清单分开保存。字段明确标记：
- `network_type_hint=isp_classified`
- `residential_status=unverified`
- `actual_exit_ip_status=not_verified`

这里的 `ip_addresses` 是 Nym 节点公布的主机地址。虽然它来自可路由 Exit Gateway 目录，但不能在没有隧道出口验证的情况下断言它就是用户流量最终 NAT 出口，也不能证明设备在家庭物理位置。采集失败时保留上一份成功快照，不覆盖旧数据。


### Nym × OpenASN 实际交叉核验（2026-12-28）

本次 GitHub Actions 实际请求 Nym 官方 Exit Directory：
- 最近一次验收运行发现 434 个可用 Exit Gateway（前一轮为 435，目录会动态变化）；
- 其中 38 个的 Nym ASN 类型标记为 `residential`；
- 展开其公开主机地址并去重后得到 45 个 IP（IPv4 38、IPv6 7），全部通过公网地址校验；
- OpenASN 成功匹配 45/45。

OpenASN 对这 45 个地址的网络分类为：

| OpenASN verdict | IP 数 | 解释 |
|---|---:|---|
| `hosting` | 31 | 与 Nym 的 ISP/residential 标签冲突 |
| `residential_isp` | 12 | 两个网络分类来源相互印证，但仍不证明物理家宽 |
| `unknown` | 2 | 无法交叉确认 |

主要集中情况：
- 比利时 BE：29 个，全部来自 VERIXI SA / AS6696，OpenASN 全部判为 `hosting`；
- 瑞士 CH：8 个，来自 Init7 / AS13030，OpenASN 全部判为 `residential_isp`；
- 日本 JP：仅 1 个（AS55391），OpenASN 为 `residential_isp`；
- 美国 US：2 个（Cogent AS174），OpenASN 为 `unknown`；
- 韩国 KR、香港 HK、新加坡 SG：本次官方 Exit Directory 没有符合 Nym residential 标签的节点。

**结论：** Nym 的 `location.asn.kind=residential` 不能单独作为家宽证据。本次 45 个地址中，31 个与 OpenASN 的 hosting 分类冲突。当前采集器保留完整原始候选，但会写入 `classification_crosscheck`，把 `corroborated/conflict/inconclusive/not_checked` 明确区分；不把冲突地址自动混入已验证家宽池。即使两边都判为 ISP/residential，也只能说明网络分类一致，不能证明节点设备实际放在家庭。


### BelNet 公共 Exit Node Directory（新发现，暂不接入）

官方入口：<https://belnet.beldex.io/>；节点目录：<https://belnet.beldex.io/belnet-exit-node-list>

该目录公开了 Beldex Foundation 与社区贡献者运行的活跃 Exit Node、国家、标称带宽和节点类型。当前页面列出的节点类型均为 `Dedicated`，并非家庭宽带目录；列表使用 `.bdx` 名称，不直接提供可核验的公网主机 IP，也没有公开说明节点物理接入线路。

页面确实覆盖日本、美国、新加坡等目标地区，因此可作为“独立社区 Exit Node 网络”的后续研究对象，但不满足本项目当前的“公开可核验家宽 IP”准入标准。即使解析 `.bdx` 名称得到地址，也只能证明该名称解析到一个节点地址，不能证明其住宅属性或实际隧道出口。

**处理决定：** 记录为独立 dVPN 目录线索，不解析/导入其节点地址，不作为家宽来源；只有在官方提供可复核的 IP/出口字段、线路类型证据及稳定更新接口后，才重新评估。

### 本轮候选数据的地区分布（2026-12-28）

Nym 最新成功快照为 434 个可用 Exit Gateway，其中 38 个被 Nym 标记为 ISP/residential，去重后 45 个公开主机 IP。OpenASN 对其分类结果如下：

| 国家/地区 | IP 数 | IPv4 | IPv6 | OpenASN 分类 |
|---|---:|---:|---:|---|
| 比利时 BE | 29 | 29 | 0 | hosting 29 |
| 瑞士 CH | 8 | 4 | 4 | residential_isp 8 |
| 德国 DE | 1 | 1 | 0 | residential_isp 1 |
| 日本 JP | 1 | 1 | 0 | residential_isp 1 |
| 柬埔寨 KH | 2 | 1 | 1 | hosting 2 |
| 俄罗斯 RU | 2 | 1 | 1 | residential_isp 2 |
| 美国 US | 2 | 1 | 1 | unknown 2 |

本次 Nym 快照没有韩国、香港、新加坡候选。日本仅 1 个 IPv4，没有 IPv6；不能因为 Nym 节点名称带有 JP 就将其算作日本节点，必须以 API 的国家字段为准。

**重要运行安全提示：** Nym 官方说明 Exit Gateway 地址可从主网 API 枚举，聚合公开地址也可能方便第三方建立出口封锁列表。仓库只将其作为研究候选并明确标注来源与未验证状态；不得把它宣传成稳定、匿名或长期不被识别的住宅出口池。当前采集器不连接节点、不转发用户流量。



### Mysterium Discovery API：字段级复核（2026-12-28）

本轮进一步对照了 Mysterium 官方节点实现，而不只依赖 Swagger 摘要：

- 官方 `market.ServiceProposal` 的顶层字段包括 `id`、`provider_id`、`service_type`、`location`、`contacts`、`quality`；没有顶层 `ip` 或 `exit_ip` 字段。
- `location` 只包含 continent、country、region、city、ASN、ISP、IP type 等地理/网络分类元数据。
- `contacts` 是按类型反序列化的多态连接信息；官方 P2P contact 定义包含 `broker_addresses`，它是连接 broker 的地址，不应直接当作节点实际出口 IP。
- 官方节点客户端另有 `connectionIp()`，这是节点建立连接后查询连接实际出口 IP 的本地 TequilAPI 能力；它不是 Discovery 的公开匿名节点清单字段。

因此，Discovery 的国家/IP 类型计数可以做来源规模审计，proposal 可以提供服务定位与连接元数据，但当前不能据此把所有 residential proposal 转换成一份可靠的实际公网出口 IP 池。尤其不能把 broker 地址或 proposal 的 ISP 分类字段误当成隧道出口地址。

代码依据：
- <https://github.com/mysteriumnetwork/node/blob/master/market/service_proposal.go>
- <https://github.com/mysteriumnetwork/node/blob/master/market/location.go>
- <https://github.com/mysteriumnetwork/node/blob/master/p2p/contact.go>
- <https://github.com/mysteriumnetwork/node/blob/master/core/discovery/apidiscovery/repository.go>

**处理决定：** 保留 Mysterium 国家统计审计，不新增 IP 抓取器。除非其公开 Discovery API 明确提供可验证的出口主机地址，并能区分 broker/relay 地址与真正的流量出口，否则不导入 IP 候选。


### Mysterium Discovery API 字段级审计（2026-12-28）

本轮进一步检查了 Mysterium Discovery 服务端源码 `mysteriumnetwork/discovery` 的 `proposal/v3/proposal.go`、`proposal/api.go` 和 Swagger schema，并与公开节点公告样例交叉核对。

**结论：公开 Discovery API 能提供住宅分类的服务提案及节点身份，但没有直接提供节点公网主机 IP 或隧道实际出口 IP。**

Proposal 的公开字段包括：
- `provider_id`：提供者身份标识；
- `service_type`：服务类型；
- `location`：国家、城市、ASN、ISP、`ip_type` 等位置/网络分类；
- `contacts`：联系协议类型及其定义；
- `quality`：质量、延迟、带宽、在线时间等指标。

公开样例中的 `contacts.type=nats/p2p/v1`，其 `definition.broker_addresses` 是 NATS/P2P rendezvous broker 地址，不是提供者节点的公网出口地址。不能把这些 broker IP 错当成 residential provider IP。Provider ID 也不是 IP 地址；从公开字段不能可靠地将身份直接还原为节点公网地址。

因此，Mysterium 当前公开接口适合做**国家覆盖、服务提案数量、网络分类和质量指标研究**，但不适合作为可导出的公网 IP 来源。若要获得真实节点连接地址，需要通过其客户端协议建立服务会话并验证连接后的出口 IP；本项目目前不具备这套会话流程，也不应尝试从 P2P 网络反查或枚举节点地址。

另外，`/countries?ip_type=residential` 的数字是服务提案计数，不应描述成独立节点数或独立家庭宽带数。一个 provider 可以发布多个 service proposal。当前统计快照中 22,403 是 residential proposal count，不是 22,403 个不同 IP/节点。

**处理决定：** 保留 Mysterium country/IP-type audit；不增加 `/proposals` 大列表抓取，不保存 provider identity/contact broker 列表，不将 broker 地址或 provider ID 转成 IP 候选。这样可以避免将控制平面基础设施误收集为用户出口地址，也避免采集与目标无关的节点身份数据。

源码与说明：
- Discovery proposal schema：<https://github.com/mysteriumnetwork/discovery/blob/master/proposal/v3/proposal.go>
- Discovery API implementation：<https://github.com/mysteriumnetwork/discovery/blob/master/proposal/api.go>
- Mysterium 官方 FAQ 的公开 provider proposal 查询示例：<https://docs.mysterium.network/faq>
- Mysterium API 的 proposal 数量与国家统计接口：<https://discovery.mysterium.network/api/v4/countries?ip_type=residential>



### OpenRung 社区志愿者 Relay（高相关线索，暂不采集 IP）

官方项目：<https://openrung.org/>；源码：<https://github.com/openrung/openrung>；Broker API 文档：<https://github.com/openrung/openrung/blob/main/docs/api.md>

OpenRung 是非营利基金会运营、社区志愿者参与的开放网络中继。官方明确说明志愿者可以在 VPS 或家用设备运行 Relay，且提供桌面志愿者应用，支持家用 NAT 场景。这比单纯的 dVPN 商业节点目录更接近本项目希望研究的“主动参与的家庭网络出口”。

其公开 Broker API：
- `GET https://broker.openrung.org/api/v1/relays?limit=...`
- 返回签名的 Relay directory，包含 `id`、`public_host`、`public_port`、国家/城市、`node_class`、`exit_mode`、在线与有效期等字段。
- 公共目录按客户端质量指标排序并截断，`limit` 最大 400；不是完整、无截断的运营库存。
- 目录快照带 Ed25519 签名和 `not_after`，正常有效窗口约 30 分钟。

**关键限制：**
1. `node_class=volunteer` 只表示社区运营者身份，不代表家宽；官方志愿者快速部署文档也明确支持 VPS。
2. 对直连 Relay，`public_host` 是其公开连接地址，通常也是该 Relay 的出口地址，但不能据此判断是家庭宽带还是机房。
3. 对通过 Relay Hub 的 CGNAT 志愿者，公开目录里的 `public_host` 指向 Hub；真实志愿者出口 `exit_host` 只用于 Broker 内部地理定位，不通过公开端点披露。因此，公开目录无法还原这类家庭节点的实际公网出口 IP。
4. 公开列表是为客户端连接而设计的、签名且有限额的候选列表，不是授权第三方长期镜像全部志愿者地址的完整数据集。批量归档家庭志愿者出口可能增加节点被封锁和运营者受到骚扰的风险。

**处理决定：** 将 OpenRung 作为目前发现的最接近“家用设备主动共享出口”的独立社区网络进行方法研究；暂不调用公开目录批量收集或保存 IP，不纳入 Residential 候选池。未来若项目方提供明确许可的研究数据集或合作接口，并能区分 direct/home 与 VPS/Hub 出口，再评估有限、低频的合规接入。

参考：
- 官方项目说明与志愿者家用 NAT 方案：<https://openrung.org/>
- Relay directory 与签名/截断规则：<https://github.com/openrung/openrung/blob/main/docs/api.md>
- Broker API 中 direct 与 tunnel relay 的地址差异：<https://github.com/openrung/openrung/blob/main/docs/api.md>
### 真正家庭线路与 ISP 分类的区别（2026-12-28 补充）

Nym 官方进一步区分了 **Home-hosted node** 和 **ISP-classified residential gateway**：

- Home-hosted node 是节点实际运行在家庭宽带线路上。Nym 官方称这种方式能提供更强的 ISP/住宅归属证据，但通常要求 ISP 提供静态公网地址、允许运行服务并开放所需端口；共享光纤上行和家庭出口运行节点的法律风险也会影响可行性。官方目前仅记录了瑞士 Init7 Fiber7 的可行案例，并明确认为这种方式难以规模化。
- ISP-classified residential gateway 只是 IP 注册机构/ASN 被情报库识别为 ISP。它可能是家宽，也可能是机房服务器使用 ISP 注册地址，不能证明设备实际在家庭。

因此，Nym 当前公开 gateway directory 的 38 条 ISP-classified gateway 记录、45 个唯一公网地址，仍然只是网络归属候选。最近快照中 OpenASN 交叉核验结果为：31 个 hosting 冲突、12 个 residential_isp 相互印证、2 个 unknown/无法判断。相互印证也只是网络层证据，不是家庭设备或真实隧道出口证明。

Nym 官方还提出与小型固定宽带 ISP 合作、由 ISP 保留其地址块注册和公告关系，作为更可扩展的 ISP 归属路线。这是潜在合作/招募渠道，不是公开家庭 IP 清单；在没有运营者明确授权和实际出口验证前，不应导入其 ASN 下的所有地址。

**对本项目的影响：** 不把 Nym 的 `residential` 字段改成“已验证家宽”；不将 OpenASN `residential_isp` 自动升级为家庭线路；不通过扫描 ISP 前缀来猜测家用设备。后续优先寻找由家庭用户主动加入、明确同意公开出口信息、并能持续验证真实出口的志愿者计划。若只能证明 ISP 网络归属，则保留为低置信度研究候选。

参考：
- Nym Home-hosted Nodes：<https://nym.com/docs/operators/residential-ip/home>
- Nym Residential IP classification：<https://nym.com/docs/operators/residential-ip>
- Nym ISP partnership route：<https://nym.com/docs/operators/residential-ip/isp>

### Sentinel dVPN / SentNodes 第三方节点监测（2026-12-28 审查）

监测站：<https://sentnodes.com/>，运营方标注为 Busurnode；它是 Sentinel dVPN 的第三方节点监测服务，不是 Sentinel 官方节点目录。

本次页面快照显示全网 1,286 个节点、1,188 个健康节点、48 个标记为 Residential（约 3.7%）、414 个网络类型 Unknown（约 32.2%）。监测站展示节点的链上地址、国家/城市、ASN/ISP、协议、健康状态、会话与流量统计；节点详情中的 Operator Address 是 Sentinel 链上地址，不是公网 IP。页面没有直接提供可供本仓库长期导入的公开公网 IP 清单。

**分类可靠性限制：** 页面将网络类型分为 Cloud / Datacenter、Residential、Unknown，但未在公开页面说明分类数据库、判定规则、更新周期或误报率。抽样检索到的日本节点 `DumbleDumble-WG` 被标为 Residential，但页面同时显示 ASN AS132203、组织为 Shenzhen Tencent Computer Systems Company Limited。这种 ASN/地理位置/网络类型组合至少需要复核，不能仅凭 Residential 标签认定为日本家宽。另有 Singapore 节点被标为 Residential，但其 ASN 为 AKILE LTD；这同样只是线索，不是家庭线路证明。 另一个美国 Atlanta 节点被标为 Residential，但 ASN 组织为 RAVNIX LLC；在缺少其分类来源和运营商线路证据时，也不能认定为家宽。

**处理决定：** 将 SentNodes 列为高价值的 Sentinel 网络规模与候选覆盖观察来源；只记录国家、ASN、节点健康和网络类型统计，不抓取/归档节点公网 IP，不把节点链上地址误当成 IP。若未来需要接入，先向 SentNodes / Busurnode 确认其 Residential 分类方法、数据许可及是否能提供明确授权的匿名汇总或研究接口。

参考：
- SentNodes 网络总览与更新时间：<https://sentnodes.com/>
- SentNodes 全节点列表：<https://sentnodes.com/node>
- Sentinel 官方文档与链上节点查询说明：<https://docs.sentinel.co/>
- 公开样本：<https://sentnodes.com/node/sentnode10geksjrpyrem3qqyrs0lgzw5hxdyr63gsekh8e>
- 公开样本：<https://sentnodes.com/node/sentnode1xdzszkj3nxj3nlagzrwrp7tg44axtylmu2pa32>

### DeVPN CGNAT 家庭出口方案（2026-12-28 审查）

项目：<https://devpn.org/>。DeVPN 白皮书声称其 CGNAT Relay System 可让位于运营商级 NAT 后面的家庭节点成为 VPN 出口：家庭节点主动建立 WireGuard 隧道到中继节点，再由控制面分配会话。白皮书称 2026-04-03 已完成 Athens（Greece）经 Lynbrook（New York）中继的首次生产验证，并自述网络有 34 个 provider、覆盖 12 个国家。这是项目方自述，尚未取得独立验证。

该方案在技术方向上值得关注，因为它试图绕开家庭宽带没有公网 IPv4/端口映射的问题。但本次审查发现以下限制：

1. DeVPN 白皮书明确写明当前连接仅支持 IPv4，Agent 会剥除 IPv6 地址；因此它不满足本项目 IPv4/IPv6 双栈候选来源的要求。
2. 官方 Network Explorer 当前公开页面的 Providers、Countries、Verified 等关键统计显示为空/短横线，没有可用的公开节点明细或可下载清单。
3. 隐私政策说明平台收集 provider node 的公网 IP、端口、城市/国家、速度、在线状态、版本和 uptime；公开展示节点城市和网络运营商，但没有承诺向第三方公开原始 IP 列表。
4. 白皮书所称的 CGNAT 住宅出口架构、生产状态、节点数量均属于运营方自述；本次未找到独立审计报告、公开可重复的匿名节点数据集或无需账号即可使用的授权 API。
5. 该项目采用商业订阅、硬件销售和 DVPN token 奖励模式。服务条款将节点软件 OTA 更新列为运营要求，并明确节点提供者需承担所在地法律义务；这不是一个可直接镜像其 IP 的开放社区数据集。

**处理决定：** DeVPN 作为 CGNAT 家庭节点技术方案登记为重点研究对象，但不注册账号、不购买硬件、不执行个性化安装脚本、不调用未公开 API，也不导入节点 IP。后续只有在项目方提供明确授权的公开数据接口、说明节点真实出口与中继的对应关系、允许研究用途且能提供 IPv6 计划时，才重新评估。

参考：
- DeVPN Whitepaper（CGNAT Relay、IPv4 限制、网络规模自述）：<https://devpn.org/whitepaper>
- DeVPN Network Explorer：<https://devpn.org/network>
- DeVPN Privacy Policy（provider IP 与 telemetry 字段）：<https://devpn.org/privacy>
- DeVPN Terms of Service：<https://devpn.org/terms>

### 当前新增来源结论

| 来源 | 是否支持真实家庭/CGNAT 节点 | 是否公开可用 IP 清单 | 当前处理 |
|---|---|---|---|
| Sentinel / SentNodes | 网络有 48 个 Residential 标签节点，但分类方法未公开且有 ASN/地区疑点 | 否；展示链上节点地址和网络元数据，不展示可直接导入的 IP 清单 | 仅观察规模与候选覆盖，不采集 IP |
| DeVPN | 白皮书声称支持 CGNAT 家庭出口，尚待独立验证 | 否；公开 Explorer 当前无可用节点数据，隐私政策只说明平台持有 IP telemetry | 技术路线重点跟踪，不接入 |
| Mass Mesh / People's Open Network | 有真实家庭网络共享和社区 mesh 节点 | 否；以局部社区网络建设为目标，没有全球公开出口 IP 目录 | 社区网络方法参考 |

这些项目说明“家庭用户愿意共享带宽”并非不存在；真正缺失的是：经许可公开的全球节点数据、家庭线路真实性证明、可持续更新接口，以及真实出口 IP 的可核验映射。

### Sentinel 官方链上节点目录：发现可查询的公开出口地址（2026-12-28 重要补充）

此前将 Sentinel / SentNodes 归为“没有可用公网 IP 清单”过于保守，需要修正。SentNodes 页面本身主要展示 `sentnode1...` 链上节点地址、国家/城市、健康状态、会话和网络类型，并不直接展示节点公网 IP；但 Sentinel 官方链上 v3 节点记录包含 `remote_addrs` 数组，记录节点运营者主动发布给客户端连接的地址。该字段可通过官方只读 LCD 查询：

- 官方 REST endpoint：`GET https://lcd.sentinel.co/sentinel/node/v3/nodes?status=1`
- 节点详情：`GET https://lcd.sentinel.co/sentinel/node/v3/nodes/{sentnode_address}`
- 字段定义：`sentinelhub/proto/sentinel/node/v3/node.proto` 中 `Node.remote_addrs` 为 repeated string。
- 分页：使用 `pagination.limit`、`pagination.key` 等 Cosmos 标准参数；必须按 `next_key` 遍历，不能依赖 `count_total`。公开文档记录过 `count_total` 可能返回不准确计数。
- 运营者配置文档明确要求节点初始化时检测并登记公网 IPv4/IPv6，并将它们写入 `remote_addrs`；家庭节点需要在路由器上为 API 和服务端口设置端口转发。

这意味着 Sentinel 是目前发现的少数同时具备 **公开节点目录、链上登记的实际连接地址、IPv4/IPv6 字段、官方健康检查** 的全球 dVPN 网络。节点运营者本来就将 `remote_addrs` 公布给客户端使用，因此从官方只读链上接口读取少量必要元数据，与从第三方页面猜测 IP 不同。

**但不能把 Sentinel 所有节点都当成家宽：**

1. 官方部署文档同时支持家庭设备和 VPS；端口转发说明证明“家庭可以运行”，不证明某个已登记节点实际在家庭。
2. SentNodes 当前（2026-12-28 页面快照）显示 1,286 个 active nodes、1,188 个 healthy、48 个 Residential（3.7%）、824 个 Cloud/Datacenter、414 个 Unknown。该 Residential 分类由第三方 SentNodes / Busurnode 展示，公开页面没有披露分类数据源、判定规则或误报率。
3. SentNodes 页面只展示链上 `sentnode` 地址，不展示 `remote_addrs`；需要通过 Sentinel 官方 LCD 的节点详情接口将链上身份映射到运营者公开的连接地址。只应查询被明确列为 Residential 的少量节点，避免无必要地镜像全网所有出口地址。
4. 官方节点健康检查验证 endpoint、配置、价格和连通性，不能证明物理设备在家庭。官方还设置 subnet / ASN / city 的节点分布限制，Residential 节点可豁免 /24 数量限制；这进一步说明“Residential”是其网络准入/分类维度，但不是家庭设备远程证明。
5. 对每个候选仍需独立做 OpenASN、BGP ASN、地理位置和真实出口验证。即使 OpenASN 给出 `residential_isp`，也只能说明 ISP 网络属性，不能证明家庭物理位置。

**本项目处理决定：** 将 Sentinel 链上 v3 `remote_addrs` 列为一个真正可查询的公开节点地址来源，并将 SentNodes 的 Residential 标签作为低置信度筛选线索；暂不全量采集 1,286 个节点。下一步应先确认 SentNodes 的 Residential 筛选是否可通过公开页面/API稳定获得，再只对该小集合查询官方 LCD，保存最少字段（IP、IP 版本、国家、ASN、节点健康、来源和时间），不保存钱包密钥、会话凭据或无关运营者身份信息。所有记录仍标记 `residential_status=unverified`、`validation_status=candidate_only`，直到有真实家庭线路证据。

参考：
- Sentinel 官方节点配置（自动检测并登记公网 IPv4/IPv6）：<https://docs.sentinel.co/dvpn-nodes/setup/manual/node-config>
- Sentinel 官方家庭节点端口转发要求：<https://docs.sentinel.co/dvpn-nodes/setup/manual/node-config>
- Sentinel 官方 REST 查询与分页说明：<https://docs.sentinel.co/apis/interact-rest>
- Sentinel 官方 LCD 节点 API：<https://docs.sentinel.co/api?v=LCD>
- 官方 v3 节点字段定义：<https://github.com/sentinel-official/sentinelhub/blob/development/proto/sentinel/node/v3/node.proto>
- 官方 v3 节点查询定义：<https://github.com/sentinel-official/sentinelhub/blob/development/proto/sentinel/node/v3/querier.proto>
- Sentinel 官方节点健康检查：<https://docs.sentinel.co/dvpn-nodes/health-check/overview>
- SentNodes 网络统计与分类：<https://sentnodes.com/>

**对之前结论的更正：** Sentinel 并非没有公开出口地址。公开 IP 并不在 SentNodes 页面直接显示，而是在官方链上 `remote_addrs` 字段中。它已经从“仅观察网络规模”升级为“可做有限、合规的公开地址候选采集”，但仍不是已经验证的全球家宽 IP 库。

#### SentNodes 样本复核：Residential 标签仍不能独立复现

对 SentNodes 列表中的 `FASTNET-RESIDENTIAL-HU`（节点地址 `sentnode1r60pnygh6ty968qhqzwgv5tjwf32wr68gm3ur2`）打开详情页后，页面显示 Budapest、Hungary，ISP 为 AS20845 / 2Connect Telecommunications Infrastructure & Network Services Ltd.，但 Network Type 字段显示 `—`，详情页也没有单独的 Residential 状态徽标。节点名含有 `RESIDENTIAL`，不构成家庭线路证明。

因此，虽然 SentNodes 总览和列表有 Residential 统计/筛选入口，但单个节点详情尚不能稳定复现该分类的判定来源。不能把节点名称、ISP 名称或页面筛选数量当作住宅证明。正式采集前，必须先弄清楚 SentNodes 的筛选条件是否基于 OpenASN、第三方 IP intelligence、人工标注还是运营者自填，并确认其 API/页面数据是否授权研究使用。

样本：<https://sentnodes.com/node/sentnode1r60pnygh6ty968qhqzwgv5tjwf32wr68gm3ur2>


### Sentinel / SentNodes Residential 候选采集（新增，有限范围）

SentNodes 官方公开 API 文档：<https://docs.sentinel.co/dvpn-nodes/health-check/busurnode>。其 `GET https://api.sentnodes.com/v2/nodes` 返回分页目录（每页 200 条），节点记录包含 `address`、`country`、`city`、`asn`、`isResidential`、`isActive`、`isHealthy` 和 `isDuplicate`。单节点 API 也公开同类状态字段。此处的 `isResidential` 是 Busurnode/SentNodes 第三方监测标签，不是设备物理位置证明。

本仓库新增 `residential/sentinel_collector.py`，处理流程为：

1. 按页读取 SentNodes 公开目录，校验分页连续性并设置最多 20 页的安全上限。
2. 仅挑选 `isResidential=true`、`isActive=true`、`isHealthy=true` 且非重复的节点。
3. 对上述小集合逐个查询 Sentinel 官方 LCD v3 单节点接口：`https://lcd.sentinel.co/sentinel/node/v3/nodes/{sentnode_address}`。
4. 只从链上 `remote_addrs` 提取字面公网 IPv4/IPv6；不解析主机名、不扫描端口、不建立 VPN 会话、不读取节点凭据。
5. 使用 OpenASN 对候选网络类型进行交叉核验，单独标记分类相互印证、冲突或无法判断的情况。

Sentinel LCD v3 的节点查询路径与分页规则见官方 REST 文档：<https://docs.sentinel.co/apis/interact-rest>。官方文档说明节点服务使用 v3 路径，列表支持 Cosmos 分页参数；本采集器只查选中节点的详情，不遍历全链节点清单。

输出文件：`residential/data/sentinel-residential-candidates.json`。

**重要限制：** SentNodes 的 Residential 标签不代表真实家宽；链上 `remote_addrs` 是节点运营者公开登记的连接地址，不是已验证的隧道最终出口 IP。即使 OpenASN 也判定为 `residential_isp`，仍只能说明网络分类相互印证，不能证明设备位于家庭。所有记录继续保持 `residential_status=unverified`、`actual_exit_ip_status=not_verified`、`validation_status=candidate_only`。若 LCD 查询全部失败，采集器拒绝写入空快照，保留上次成功数据。

该采集器只运行在独立 Residential 研究工作流，不接入 CF-IP 主扫描、测速或订阅生成。
