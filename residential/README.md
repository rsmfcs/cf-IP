# Residential 出口来源研究（独立实验模块）

本模块只研究公开、自愿参与的网络出口来源，与 CF-IP 主扫描、测速、筛选和订阅生成隔离。**当前没有任何候选被证明是实际家庭宽带出口**。候选目录分类、隧道实拨和家庭线路证明是不同验证等级；已实拨成功的节点仍保持 `residential_status=unverified`。

## 当前接入来源

| 来源 | 当前采集内容 | 最新快照（2026-12-30 UTC） | 证据边界 |
|---|---|---:|---|
| VPN Gate | 官方志愿者 OpenVPN 中继目录与研究元数据 | 83 个候选（全部 IPv4）；OpenVPN 批量验证改为手动研究，不再每日运行，也不再生成 `.ovpn` 试用订阅 | OpenVPN 不能直接导入 V2rayN；该来源保留为研究数据，不进入 V2rayN 订阅 |
| Nym Exit Directory | 官方可用 Exit Gateway 的 ISP-classified 节点及公布主机 IP | 44 个候选 IP（IPv4 37、IPv6 7）；OpenASN：`residential_isp` 12、`hosting` 30、`unknown` 2；每个地址独立查询 RIPEstat network-info，记录 RIS 路由前缀及起源 ASN | Nym 的 residential 是 ASN/IP 网络分类，不证明节点实际在家庭，也不证明公布 IP 是隧道最终出口；RIPEstat 路由查询不依赖 RIPE Atlas |
| Sentinel / SentNodes | SentNodes 第三方 Residential 标签筛选 + Sentinel 链上 `remote_addrs`，并读取节点公开 `service_type` / `service_metadata` | 31 个候选 IP（IPv4 24、IPv6 7）；V2Ray/Xray 协议发现改为每日只读检查，等待首轮报告确认实际协议分布 | `remote_addrs` 只是节点入口；V2Ray 仍需创建链上 session 并完成节点握手，不能直接把 IP:port 当作 V2rayN 节点 |
| Mysterium | 按国家和网络类型统计公开服务提案数 | residential 21,962 proposals | 不是独立节点数，也不是 IP 数；不导出节点地址 |

### OpenASN 交叉核验

OpenASN 只提供 IPv4/IPv6 网络分类，不产生 IP。最新快照结果：

- **Nym 44 个 IP：** 12 `residential_isp`、30 `hosting`、2 `unknown`；与 Nym 标签相互印证 12 个、冲突 29 个、无法判断 2 个。
- **Sentinel 30 个 IP：** 13 `residential_isp`、13 `hosting`、4 `business`；与 SentNodes Residential 标签相互印证 13 个、冲突 17 个。
- **VPN Gate：** 当前 83 条记录全部完成 ASN 与 OpenASN 查询，81 `residential_isp`、2 `business`、2 `hosting`、1 `vpn`。它们仍是志愿者中继，不等于已验证家宽。

即使两个分类来源都判定为 ISP/residential，也只能说明网络分类相互印证，不能证明设备位于家庭。OpenASN 的 `residential_isp` 不等于真实家庭用户，也无法检测 residential proxy。

### 地区覆盖提示

Mysterium 当前 residential proposal 计数中，US 13,866、KR 224、SG 223、JP 108、HK 93。它们只是服务提案计数，不是 IP 资源。Sentinel 当前 30 个候选仅有 JP 1 个，未发现 HK、KR、SG。Nym 当前快照也没有 HK、KR、SG 候选，日本仅 1 个。**香港、韩国、新加坡的真实家宽来源仍未解决。**


> **免费来源原则（2026-12-29 更新）：** VPN Gate 官方 CSV/API 是唯一上游，第三方镜像不重复计数；OpenASN 只做离线网络分类；Strait 属于邀请式熟人共享，People's Open 属于社区 Mesh，均不是可批量下载的全球家宽出口目录。未经节点所有者明确授权，不自动连接、不扫描、不把候选升级为已验证家宽。详见 [来源调查补充](SOURCE-RESEARCH.md)。

## 采集流程

工作流：`.github/workflows/residential-candidates.yml`

- 每日 UTC 04:23（北京时间 12:23）运行，也支持手动触发；本阶段保持每日一次，不为堆高观测次数而重复启动同日采集。
- 并发组为 `residential-candidate-collection`，`cancel-in-progress: false`，不因后续运行取消正在执行的采集。
- 顺序：VPN Gate → Team Cymru ASN enrichment → OpenASN → Nym → Nym OpenASN → Sentinel → Sentinel OpenASN → Mysterium 国家统计 → 提交数据。
- 提交前校验三个 IP 清单的 `candidate_count`、数组长度及 ASN/OpenASN lookup_count 必须一致；同时统计跨来源记录数、去重 IP 数和重复 IP，避免把同一地址按多个来源重复计数。
- 数据变更才提交；提交前 fetch/rebase，最多重试 push 3 次。rebase 后从本次运行的原始快照整体恢复 `residential/data/`，避免 Git 文本合并把两轮 JSON 数组拼接、却保留另一轮计数元数据。
- 代码路径变更触发工作流；`residential/data/**` 数据提交不会再次触发采集，避免重复运行。
- 任一来源失败应保留其上次成功快照；来源不可用不应导致其他独立来源的数据被错误清空。
- 完成数据提交（或确认数据未变化）后，在同一工作流内构建并上传 `residential-research-outputs` artifact，保留 30 天；这样不依赖 `GITHUB_TOKEN` 推送再次触发其他工作流。

## 各来源说明

最新一次完整采集（2026-12-30 03:14 UTC）成功，三个 IP 清单均通过数量一致性校验：VPN Gate 83、Nym 44、Sentinel 30；共 157 条来源记录（跨来源去重数以本轮 artifact summary 为准）。其中严格优先核验池仍为 25 个 IP（IPv4 18、IPv6 7）：Nym 12、Sentinel 13。Nym 目录观测历史目前保留 45 个 IP 记录；当前 44 个候选的成功快照出现次数为 7–11 次，首次至最近观测跨度约 19.18 小时。该跨度仍不足以证明长期稳定，且不代表连续在线。

### VPN Gate

官方 API：<https://www.vpngate.net/api/iphone/>

筑波大学运营的全球志愿者 VPN 中继项目。采集器仅保存 IP、IP 版本、国家、主机名、运营者、评分、延迟、速度、运行时间和活跃会话等元数据；不保存 `OpenVPN_ConfigData_Base64`、证书、密钥或连接配置，也不自动连接节点。当前排除已知官方节点主机名前缀 `public-vpn-` 和 IPv4 `219.100.37.0/24`，但这不是完整的住宅识别规则。

### Nym

官方目录：<https://mainnet-node-status-api.nymtech.cc/dvpn/v1/directory/gateways/exit>

只采集官方 Exit Directory 中 `location.asn.kind=residential` 的可用节点及其公开 `ip_addresses`。不执行 Nym 文档引用的第三方 Gist Shell 脚本，也不依赖第三方临时 residential JSON API。Nym 官方明确说明，`kind=residential` 来自 IP/ASN 注册归属分类；即使节点实际放在数据中心机柜，也可能显示为 residential。另有独立的部署证据：Nym 的 [Home-hosted Nym Nodes](https://nym.com/docs/operators/residential-ip/home) 明确称瑞士家庭节点方案由 Oceanus 建立，并将 Init7 Fiber7 描述为可在住宅线路运行服务器、提供静态 IPv4/IPv6 且不封锁端口的案例；[Swiss Setup](https://nym.com/docs/operators/residential-ip/home/swiss) 也将其定义为 Oceanus 在瑞士建立的 home-hosted 设计。

当前目录/节点状态数据显示 4 个 Oceanus Switzerland CH 节点位于 Thalwil、ASN AS13030 Init7，对应 4 个节点身份、8 个公布地址（4 IPv4 + 4 IPv6）。这 4 个节点身份与 Nym 官方记录的 Oceanus 瑞士 home-hosted 运营者方案相对应，因此现在有**运营者级官方家庭部署证据**，不再只是“ASN 看起来像家宽”的推断。为避免过度外推，证据只标记在这 4 个节点身份上：公开资料没有逐个披露节点的物理安装地点、每个地址是否都绑定到消费者 Fiber7 订阅，也没有证明这些公布地址就是客户端隧道最终出口。4 个节点同属 Oceanus、同一城市和同一 ASN，当前仍只按一个运营者/站点集群处理，不计算为 4 户家庭。 本项目已决定跳过 Oceanus 单节点授权联系与实际隧道验证，不再为这一路线安排后续任务；该公开资料仅作为运营者级背景证据保留，不改变候选的 `residential_status=unverified` 和 `actual_exit_ip_status=not_verified`。

Nym gateway performance 是滚动 24 小时性能评分，不等于独立测得的 24 小时在线率，更不能证明家宽。采集器现记录每个 IP 的首次出现时间、最近出现时间和成功目录快照出现次数；这些字段只表示反复出现在公开目录，不表示连续在线。 严格 shortlist 同步展示首次/最近出现时间、成功快照次数及两次观测之间的时间跨度，便于比较候选的目录持续性；时间跨度不是在线时长，也不作为住宅验证或自动准入条件。当前 shortlist 仍未自动升级住宅验证等级。后续以公开目录跨日持续性、节点身份稳定性、Nym 官方探测变化及 BGP 路由一致性为主；只有未来出现可公开复核且符合授权边界的独立证据时，才考虑人工审核升级验证等级。

**Nym 官方功能探测：** 采集器还会按节点 identity key 查询 Node Status API `/v2/gateways/{identity_key}` 的 `last_probe_result`，记录最近一次成功探测时间、IPv4/IPv6 外网路由布尔值、WireGuard 注册/握手/DNS 状态，以及 API 提供的下载时长和文件大小。最新快照（2026-12-30 01:56 UTC）44/44 个地址均有新鲜探测，44/44 个均报告 IPv4 和 IPv6 WireGuard handshake、DNS 成功；IPv4 和 IPv6 各有 43/44 个地址报告非零下载结果，44/44 个地址至少有一个地址族下载成功。6 小时以上标记为 stale；API 查询失败或缺少探测记录时保留明确状态，不把未知值当作通过。相同 identity 的多个 IP 共用一次查询。优先名单现在要求至少一个地址族同时满足 handshake、DNS 和非零下载结果，并把验证地址族、握手状态、下载字节数和耗时写入 shortlist，避免仅凭 `probe available` 入选。该数据是 Nym 运营方探测器通过节点执行的功能测试，不是我们独立观察到的客户端出口 IP，也不能证明住宅部署。官方说明探测通常每约两小时执行一次，失败后数据可能过期。参考 [Node Status API](https://nym.com/docs/apis/ns-api)、[Gateway Probe Details](https://nym.com/docs/operators/performance-and-testing/gateway-probe-details) 和 [Probe Freshness](https://nym.com/docs/operators/performance-and-testing)。

**BGP 路由核验：** Nym 的 `asn.route` 只保留为 `asn_route_hint`，不再作为独立 BGP 证据。采集器对每个 IPv4/IPv6 候选分别调用 RIPEstat `network-info`，基于 RIPE RIS/RISwhois 返回的前缀和起源 ASN 填充 `bgp_prefix`、`bgp_origin_asns`，并验证前缀确实包含候选 IP、地址族一致。记录 `bgp_origin_asn_match` 用于比较 Nym ASN 与 BGP 起源 ASN；多起源或缺少 ASN 时保留不确定状态。API 失败、无路由或响应异常均单独标记，不回退使用跨地址族前缀。每轮最多 6 个并发查询，单次超时 12 秒；不需要 RIPE Atlas 探针或 token。RIPEstat 数据基于 RIS 路由观测，属于路由归属证据，不是家庭宽带或隧道出口证明。参考 [RIPEstat Network Info API](https://stat.ripe.net/docs/data-api/api-endpoints/network-info)。

### Sentinel V2Ray 接入路线（当前重点）

参考项目 [Sentinel Node Tester](https://github.com/Sentinel-Bluebuilder/sentinel-node-tester) 并核对 Sentinel SDK/官方文档后，确认 Sentinel 的 V2Ray 节点可以通过 V2Ray 客户端建立本地 SOCKS5 代理，再由 V2rayN 使用；但这不是裸 IP 直连。

正确流程是：读取节点公开协议元数据 → 确认节点服务类型为 V2Ray → 创建链上 session → 使用 SDK 生成客户端 UUID/凭据并执行节点握手 → 解析握手返回的 VMess/VLESS 配置 → 启动 V2Ray 本地 SOCKS5 代理。官方 SDK 文档明确将 V2Ray 模式定义为本地 SOCKS5 代理，并要求先创建 session、再握手和解析配置。

**费用限制：** Sentinel session 可能产生 P2P 费用。当前项目坚持免费路线，因此本次改造只安排公开 API/协议元数据只读检查，不创建 session、不连接隧道、不调用钱包、不消耗代币。只有确认存在不收费且允许公开使用的方式，或用户明确授权具体费用上限后，才继续真实握手和配置生成。在此之前不发布伪造的 VMess/VLESS 订阅。

工作流 `.github/workflows/sentinel-health-check.yml` 每日北京时间 13:00 运行，读取当前 shortlist 中的节点公开信息，并生成 `sentinel-v2ray-protocol-discovery` artifact，统计 V2Ray/Xray 节点及公布端点。该结果只证明节点声明/返回的协议类型，不证明客户端握手成功、实际出口 IP 或住宅身份。

### Sentinel / SentNodes

SentNodes API：<https://api.sentnodes.com/v2/nodes>  
Sentinel LCD：<https://lcd.sentinel.co/sentinel/node/v3/nodes>

采集器先从 SentNodes 分页目录筛选 `isResidential=true`、`isActive=true`、`isHealthy=true` 且非重复节点，再查询对应 Sentinel 链上 v3 节点详情中的 `remote_addrs`。只提取字面公网 IPv4/IPv6，不解析主机名、不扫描端口、不建立 VPN 会话、不读取凭据。全部链上查询失败时拒绝写入空快照。

SentNodes 的 Residential 分类来源、判定规则和误报率没有得到独立证明。Sentinel 节点可运行在 VPS 或家庭设备；链上登记地址用于客户端连接，不代表实际家庭宽带出口。当前 OpenASN 显示 13/29 个候选与 ISP 分类相互印证，其余 16 个与 hosting/business 分类冲突。13 个候选分布在 11 个节点身份、8 个 ASN（加拿大 4、法国 4、瑞典 1、泰国 1、美国 1 个节点；法国的两个 Free 节点各有 IPv4+IPv6）。它们是下一批优先核验对象，不是已证明的 11 户家庭。

### Mysterium

Discovery API：<https://discovery.mysterium.network/api/v4>

只调用国家/网络类型统计接口。公开 proposal 的 `provider_id`、`location`、`contacts` 和 `quality` 不包含可直接导出的顶层实际出口 IP；NATS/P2P 的 `broker_addresses` 是 rendezvous broker 地址，不是 provider 的流量出口。统计数字按 proposal 计数，不是唯一节点或 IP 数。

## 其他项目研究结论

| 项目 | 研究结论 | 当前处理 |
|---|---|---|
| PSM / Proxy Stack Manager、mygate、aimili-vpngate、cf-sstp-home-broadband-skill | 均以 VPN Gate 志愿者中继为上游；后者增加 SSTP/PPP 实拨与端到端出口检查，但没有形成独立 IP 来源 | 只参考验证方法，不重复计为来源；不复制其节点清单或配置 |
| PSM 的 `hosting=false => home` | 非 hosting 不能证明家宽，可能包含企业、校园或其他 ISP 网络 | 不照搬 |
| OpenRung | Volunteer 可由 VPS 或家庭设备运行；CGNAT 节点通过 Hub 转发，公开目录中的 `public_host` 是 Hub 入口，真实 `exit_host` 不对公众公开 | 不把 `public_host` 当家庭出口 IP；暂不采集目录 IP，保留为未来授权验证渠道 |
| Globalping | 全球社区志愿者探针，可从多地区发起网络测试；探针可能位于家庭 NAT 后。公开 API 不向普通用户返回探针公网 IP（仅管理员响应含 ipAddress） | 作为候选连通性/路由验证网络，不作为 IP 来源 |
| DeVPN | 白皮书声称 CGNAT 家庭出口，但公开 Explorer 无可用节点明细，当前方案 IPv4-only | 仅跟踪技术路线，不接入 |
| BelNet | 公开目录目前标为 Dedicated，缺少可核验公网 IP 和家庭线路证据 | 不接入 |
| Mass Mesh / People's Open Network | 存在真实社区家庭网络共享，但属于局部 mesh，没有全球公网出口目录 | 方法参考 |
| Freifunk / Meshviewer | 有地方社区 API、节点拓扑和在线统计；社区 API 不是节点库，mesh 节点地址不是公网出口 | 发现地方社区与联系入口，不导入 IP |
| Guifi.net / Network Commons | 管理社区基础设施、参与者、设备和链路；未发现公开授权的家庭公网出口目录 | 基础设施登记模式参考 |
| FunkFeuer Wien | 有节点监控和拓扑数据；完整节点 IP/身份数据需要 Redeemer 登录，公开地图匿名化 | 不绕过访问控制，不导入节点地址 |
| Ninux / AWMN / AlterMundi / Coolab | 已确认社区网络组织入口，尚未核实逐户公网出口 API | 待逐一联系，不计入可用 IP 来源 |
| OpenASN / NanoIP | 网络分类或 ASN 名录，不是 IP 来源 | 仅作交叉核验/参考 |
| Lantern Unbounded / Action Mode | 志愿者设备提供临时桥接，但 Lantern 服务器是最终互联网出口 | 不提供第三方可批量使用的志愿者出口 IP 目录 | 不符合家庭公网出口目标；排除 |
| ByteConnect | 明确 opt-in、Wi-Fi/外接电源限制及客户 KYC 的商业住宅网络 | 无匿名公开 IP 目录或免合作测试 API | 仅商业合作评估，不抓取动态出口 |
| BentoProxy | 开源 ESP32 家庭节点代理架构 | Alpha 阶段，无成熟公开节点池 | 技术参考，不采集 IP |
| Mass Mesh | 邻里志愿者共享家庭互联网的社区 mesh | 无独立家庭公网出口目录 | 社区合作入口，不采集 mesh 地址 |
| Psiphon Conduit | 志愿者设备只转发加密流量，Psiphon 服务器完成最终互联网访问 | 官方明确不是 exit point | 不符合家庭公网出口目标；排除 |
| Tor Exit Relays | 有公开、可核验的实际出口 IP 目录 | 公开目录可用，但 Tor 官方明确不建议在家庭网络运行 Exit Relay | 不作为家宽来源，避免把家庭线路置于高风险出口角色 |


### VPN Gate 配置安全预检

新增手动工作流 `.github/workflows/vpngate-profile-preflight.yml`：输入一个当前 VPN Gate 候选 IP，读取官方 API 中对应的 OpenVPN 配置，仅做严格指令白名单检查，不建立连接、不写入配置或凭据。脚本/插件、外部配置文件、管理接口、任意路由和非目标远端地址均会被拒绝。预检通过只表示配置结构符合当前白名单，**不代表隧道可连接，也不代表实际出口或家庭宽带属性已验证**。

### VPN Gate 单节点真实出口验证

独立工作流 `.github/workflows/vpngate-tunnel-probe.yml` 只用于人工选择的单节点验证，不属于每日采集，也不会自动批量连接。它先从当前官方 API 取得单个候选配置，经严格白名单校验后才尝试连接；凭据仅在运行器临时目录中以权限 0600 保存，结束后清理，不上传配置、证书、密钥或日志。

为避免 VPN 节点接管整个运行器网络，测试配置启用 `route-nopull`，只为三个固定 HTTPS 测试服务添加 /32 主机路由，并在发送请求前核对默认路由未改变、两个目标路由均指向隧道接口。随后分别通过 ipify 与 ipinfo 查询出口 IP，要求两者一致，并记录出口国家、地区及网络组织字段。出口核验成功后，才在隧道内执行 5 次 HTTPS 请求计时，并从 speed.cloudflare.com 下载最多 5,000,000 字节的测试数据；记录中位请求耗时、HTTPS 请求失败率和下载 Mbps。该失败率不是 ICMP 丢包率。连接失败、路由不符合预期或出口查询不一致时均判定失败。

**验证边界：** 这只能证明指定时刻该 VPN Gate 中继可连接并呈现某个实际出口；IPinfo 的 ASN/组织名称只能作为网络类型线索。它不能证明节点设备位于住宅，也不能证明长期稳定。每次仅对人工指定的一个节点做 5 次轻量 HTTPS 计时和最多 5 MB 下载；不会自动批量连接。质量样本至少需要 3 次且跨度不少于 24 小时才参与准入评估。质量通过仍不等于家宽身份通过，结果不会进入 CF-IP 主订阅。

**首次实拨结果（2026-12-28 10:20 UTC）：** 日本候选 `59.135.146.174:1598` 成功建立 `tun0`；ipify 与 ipinfo 均返回出口 `59.135.146.174`，IPinfo 标记为 JP / Ehime / Niihama / AS2516 KDDI，反向主机名为 `zv146174.ppp.dion.ne.jp`。两个探测目标均经 `tun0`，运行器默认路由未改变。该结果证明单节点隧道和真实出口核验链路可用；`ppp.dion.ne.jp` 是住宅 ISP 线索，但仍不等于物理家庭线路证明。运行记录：[Actions #52274540248](https://github.com/rsmfcs/cf-IP/actions/runs/52274540248)。

## 外部项目调查

已核查 OpenRung、VPN Gate 派生项目、HY2 SCALE、OrbMesh/Hylon、Globalping，以及 Freifunk、Guifi Network Commons、FunkFeuer、Ninux、AWMN、AlterMundi、Coolab、Lantern Unbounded、Psiphon Conduit、Tor Exit、ByteConnect、BentoProxy 和 Mass Mesh。新核查确认 Unbounded/Conduit 都不是志愿者最终公网出口；Tor Exit 虽有公开出口目录，但官方不建议家庭线路运行。当前最强的真实家宽线索来自 Nym 的 Init7 瑞士 home-hosted 节点组（4 节点、8 个地址，尚待逐节点出口验证）。详细核查、技术边界和后续准入条件见 [来源调查补充](SOURCE-RESEARCH.md)。

## 数据准入与安全原则

1. 明确区分目录入口、节点公布的连接地址、隧道实际出口 IP；不能混用。
2. 只有公开、自愿参与且来源许可允许研究使用的数据才可评估接入；不抓取不透明住宅代理池。
3. 不把 ASN、ISP 名称、国家、`residential` 标签或 `hosting=false` 单独当作家庭线路证明。
4. 不扫描 ISP 地址段猜测家庭设备，不反查隐藏节点 IP，不执行未经审查的远程 Shell。
5. 所有来源保持独立数据文件，不接入 CF-IP 主订阅；未来若要用于测速，必须先单独制定授权、隐私、连接安全和出口验证规则。

## 关键参考

- [VPN Gate 官方 API](https://www.vpngate.net/api/iphone/)
- [Nym Residential IP 说明](https://nym.com/docs/operators/residential-ip)
- [Sentinel 节点配置与家庭端口转发说明](https://docs.sentinel.co/dvpn-nodes/setup/manual/node-config)
- [Sentinel REST API](https://docs.sentinel.co/apis/interact-rest)
- [Sentinel 节点健康检查](https://docs.sentinel.co/dvpn-nodes/health-check/overview)
- [SentNodes](https://sentnodes.com/)
- [Mysterium Discovery API](https://discovery.mysterium.network/api/v4)
- [OpenASN 数据与方法](https://github.com/openasn/openasn)
- [OpenASN 上游署名清单](https://github.com/openasn/openasn/blob/main/ATTRIBUTION.md)
- [PSM VPN Gate residential 实现说明](https://psm-docs.pages.dev/en/features/residential)
- [OpenRung](https://openrung.org/)
- [DeVPN 白皮书](https://devpn.org/whitepaper)

## 独立输出与准入流水线

工作流：`.github/workflows/residential-publish.yml`（用于手动构建，或手动修改数据/发布脚本时由 push 触发）。

- 日常采集在 `.github/workflows/residential-candidates.yml` 的同一次运行中完成构建和 artifact 上传；不再设置独立的每日 04:43 构建任务，避免重复构建。
- 输出只作为独立研究 artifact，不写入 `src/`、Cloudflare 扫描候选池或现有订阅。
- `candidate-inventory.json` 汇总三个来源并按 IP 去重，保留来源记录；候选默认标记 `candidate_only / unverified`。
- `tunnel-verified.json` 只收录成功建立隧道、至少两个探测目标均走 tun 接口且默认路由未改变的实测出口。
- `residential-verified.json` 与 IPv4/IPv6 文本订阅只接收同时满足 `validation_level=residential_verified`、`residential_status=verified`、`residential_review_status=approved` 且附有非空 `residential_evidence` 的记录。当前没有这样的批准记录，因此正式家宽 IPv4/IPv6 文件应为空。
- 手动发布工作流以只读权限运行，产物保留 30 天，不会自动把 ISP/ASN 分类升级成家宽，也不会自动连接候选节点。

这一步建立了住宅项目独立的数据输出层；并不表示当前已发现可发布的真实家宽 IP。真实家宽订阅只有在人工审核的证据达到准入要求后才会出现。

## 连接质量验证与订阅准入（新增）

工作流：`.github/workflows/residential-quality.yml`；评估器：`residential/quality_gate.py`；证据账本：`residential/data/quality-results.json`。

- 质量评估与每日候选采集分离，不会启动第二轮候选扫描，也不会修改 CF-IP 主订阅。
- 只有明确授权的协议隧道测试，且独立出口查询确认最终出口 IP 与候选地址一致，才计入质量样本。Nym 运营方探测、ASN 分类、目录测速和单纯 TCP 端口连通均不能替代客户端实际隧道测试。
- 初始质量门槛：至少 3 个有效样本、首末样本跨度至少 24 小时、成功率至少 95%、成功样本延迟中位数不超过 300ms、下载速度中位数至少 2Mbps、丢包中位数不超过 5%。门槛集中定义在 `residential/quality_gate.py`。
- 质量达标只表示连接质量达标，不自动证明真实家宽。住宅身份仍需独立证据和人工审核。
- 即使质量通过，裸 IP 也不是可用代理订阅条目。只有取得与节点协议兼容、可供客户端使用的配置/配置 URI，并核实实际出口后，才可以生成独立家宽订阅；不得把 VPN Gate 中继 IP、Nym 公布地址或 Sentinel `remote_addrs` 直接写成代理 IP。
- 因此当前阶段只生成质量报告，不输出可导入的订阅。将来可用的订阅条目在名称/备注中标注“家宽”；证据未完成时标注“家宽候选”，不得伪标为已验证家宽。
- 目前质量账本为空，尚无候选完成这套授权协议隧道测试。后续按来源协议逐一建立测试适配器；不得批量探测未公布/未授权端口或自动连接志愿者节点。
