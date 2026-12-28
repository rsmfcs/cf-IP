# Residential 出口来源研究（独立实验模块）

本模块只研究公开、自愿参与的网络出口来源，与 CF-IP 主扫描、测速、筛选和订阅生成隔离。**当前没有任何候选被证明是实际家庭宽带出口**；所有记录都保持 `residential_status=unverified`、`validation_status=candidate_only` 或对应的未验证状态。

## 当前接入来源

| 来源 | 当前采集内容 | 最新快照（2026-12-28 UTC） | 证据边界 |
|---|---|---:|---|
| VPN Gate | 官方志愿者 VPN 中继目录 IP 与公开性能元数据 | 78 个候选（IPv4/IPv6 混合），`candidate_count` 与数组长度一致；国家分布 JP 29、KR 38、TH 5、AR/FR/IR/MX/RO/UA 各 1 | 志愿者可能使用家宽、校园、企业、移动或机房网络；不是全部家宽 |
| Nym Exit Directory | 官方可用 Exit Gateway 的 ISP-classified 节点及公布主机 IP | 437 个出口网关；38 个 ISP/residential 分类节点；45 个唯一 IP（IPv4 38、IPv6 7） | Nym 的 residential 是 ASN/IP 网络分类，不证明节点实际在家庭，也不证明公布 IP 是隧道最终出口 |
| Sentinel / SentNodes | SentNodes 第三方 Residential 标签筛选 + Sentinel 链上 `remote_addrs` | 2,129 个目录节点；36 个活跃健康非重复筛选节点；31 个唯一 IP（IPv4 24、IPv6 7） | `isResidential` 是第三方标签；`remote_addrs` 是运营者公布的连接地址，不是物理家宽证明或最终 NAT 出口验证 |
| Mysterium | 按国家和网络类型统计公开服务提案数 | residential 22,361 proposals | 不是独立节点数，也不是 IP 数；不导出节点地址 |

### OpenASN 交叉核验

OpenASN 只提供 IPv4/IPv6 网络分类，不产生 IP。最新快照结果：

- **Nym 45 个 IP：** 12 residential_isp、31 hosting、2 unknown；与 Nym 标签相互印证 12 个、冲突 31 个、无法判断 2 个。
- **Sentinel 31 个 IP：** 13 residential_isp、13 hosting、5 business；与 SentNodes Residential 标签相互印证 13 个、冲突 18 个。
- **VPN Gate：** 当前 78 条记录全部完成 ASN 与 OpenASN 查询，73 residential_isp、3 business、1 hosting、1 vpn。它们仍是志愿者中继，不等于 82 条已验证家宽。

即使两个分类来源都判定为 ISP/residential，也只能说明网络分类相互印证，不能证明设备位于家庭。OpenASN 的 `residential_isp` 不等于真实家庭用户，也无法检测 residential proxy。

### 地区覆盖提示

Mysterium 当前 residential proposal 计数中，US 13,956、KR 304、SG 256、JP 109、HK 94。它们只是服务提案计数，不是 IP 资源。Sentinel 当前 31 个候选仅有 JP 1 个，未发现 HK、KR、SG。Nym 当前快照也没有 HK、KR、SG 候选，日本仅 1 个。**香港、韩国、新加坡的真实家宽来源仍未解决。**

## 采集流程

工作流：`.github/workflows/residential-candidates.yml`

- 每日 UTC 04:23（北京时间 12:23）运行，也支持手动触发。
- 并发组为 `residential-candidate-collection`，`cancel-in-progress: false`，不因后续运行取消正在执行的采集。
- 顺序：VPN Gate → Team Cymru ASN enrichment → OpenASN → Nym → Nym OpenASN → Sentinel → Sentinel OpenASN → Mysterium 国家统计 → 提交数据。
- 提交前校验三个 IP 清单的 `candidate_count`、数组长度及 ASN/OpenASN lookup_count 必须一致；同时统计跨来源记录数、去重 IP 数和重复 IP，避免把同一地址按多个来源重复计数。
- 数据变更才提交；提交前 fetch/rebase，最多重试 push 3 次。rebase 后从本次运行的原始快照整体恢复 `residential/data/`，避免 Git 文本合并把两轮 JSON 数组拼接、却保留另一轮计数元数据。
- 代码路径变更触发工作流；`residential/data/**` 数据提交不会再次触发采集，避免重复运行。
- 任一来源失败应保留其上次成功快照；来源不可用不应导致其他独立来源的数据被错误清空。

## 各来源说明

最新一次完整采集（2026-12-28 09:59 UTC）成功，三个 IP 清单均通过数量一致性校验：VPN Gate 78、Nym 45、Sentinel 31；共 154 条记录，跨来源去重后仍为 154 个唯一 IP（当前快照无跨来源重复）。

### VPN Gate

官方 API：<https://www.vpngate.net/api/iphone/>

筑波大学运营的全球志愿者 VPN 中继项目。采集器仅保存 IP、IP 版本、国家、主机名、运营者、评分、延迟、速度、运行时间和活跃会话等元数据；不保存 `OpenVPN_ConfigData_Base64`、证书、密钥或连接配置，也不自动连接节点。当前排除已知官方节点主机名前缀 `public-vpn-` 和 IPv4 `219.100.37.0/24`，但这不是完整的住宅识别规则。

### Nym

官方目录：<https://mainnet-node-status-api.nymtech.cc/dvpn/v1/directory/gateways/exit>

只采集官方 Exit Directory 中 `location.asn.kind=residential` 的可用节点及其公开 `ip_addresses`。不执行 Nym 文档引用的第三方 Gist Shell 脚本，也不依赖第三方临时 residential JSON API。Nym 官方区分 ISP-classified gateway 与 home-hosted node：前者是网络归属分类，后者才涉及节点实际运行在家庭线路上；目前没有发现可公开、稳定、全球化的 home-hosted IP 清单。

### Sentinel / SentNodes

SentNodes API：<https://api.sentnodes.com/v2/nodes>  
Sentinel LCD：<https://lcd.sentinel.co/sentinel/node/v3/nodes>

采集器先从 SentNodes 分页目录筛选 `isResidential=true`、`isActive=true`、`isHealthy=true` 且非重复节点，再查询对应 Sentinel 链上 v3 节点详情中的 `remote_addrs`。只提取字面公网 IPv4/IPv6，不解析主机名、不扫描端口、不建立 VPN 会话、不读取凭据。全部链上查询失败时拒绝写入空快照。

SentNodes 的 Residential 分类来源、判定规则和误报率没有得到独立证明。Sentinel 节点可运行在 VPS 或家庭设备；链上登记地址用于客户端连接，不代表实际家庭宽带出口。当前 OpenASN 已显示 18/31 个候选与 hosting/business 分类冲突，不能直接当成家宽池。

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
| OpenASN / NanoIP | 网络分类或 ASN 名录，不是 IP 来源 | 仅作交叉核验/参考 |


### OpenRung 志愿者 Relay：家庭节点与公开地址的区别

官方志愿者说明允许使用 Linux VPS，也提供可在 Windows、macOS、Linux 家庭设备运行的桌面 Relay；因此 `node_class=volunteer` 只说明志愿者来源，不代表家宽。对直连 Relay，`public_host` 就是客户端访问的出口地址；对 CGNAT/tunnel Relay，`public_host` 指向 Hub 分配的公开入口，注册时提交的 `exit_host` 是 Hub 观察到的志愿者真实出口地址，但 Broker 文档明确说明该字段仅用于定位，不会通过公开接口暴露。公开目录因此不能还原 CGNAT 家庭节点的真实出口 IP。

当前不接入 OpenRung 公共目录作为家宽来源：它会混入 VPS 直连节点，而家庭 NAT 节点的真实出口又不可公开获取。只有在取得运营方明确授权、并提供家庭志愿者明确标记及出口地址用途许可后，才考虑建立独立的验证接入；不尝试反查或绕过隐藏字段。

参考：[志愿者运行说明](https://openrung.org/volunteer/)、[Broker API](https://github.com/openrung/openrung/blob/main/docs/api.md)、[Relay Hub 架构](https://github.com/openrung/openrung/blob/main/docs/architecture.md)。

### cf-sstp-home-broadband-skill：有价值的是验证链路，不是新增来源

参考仓库：[free-dam-man/cf-sstp-home-broadband-skill](https://github.com/free-dam-man/cf-sstp-home-broadband-skill)。

**来源核实：** 该项目 README 明确说明常驻版和 Worker 版的出口均来自 VPN Gate 公共志愿者网关；其自动刷新脚本也直接读取 VPN Gate 官方 API。因此它宣称的 13 国/22 国覆盖不是第二个独立家宽来源，不能与本模块 VPN Gate 候选相加。README 中不同版本的覆盖数字和测试批次并不一致（常驻版 13 国、Worker 版 22 国、另有 2026-12-19 的 16 条/6 国实测描述），应视为作者自述的不同版本结果，不应当成当前可复现的稳定目录。

**值得借鉴的验证思路：**
1. 先做协议级实拨：TCP/TLS → SSTP → PPP LCP/PAP/IPCP，确认服务端不只是端口开放，而是真的能分配隧道地址。
2. 再经隧道发起实际 HTTPS 请求，检查真实出口 IP、出口国家和运营商；仅有 SSTP 握手成功仍不够。
3. 对出口 IP 做独立网络分类交叉检查，并保留测试时间、出口 IP、国家、ASN、HTTP 成功状态和失败原因。

**必须保留的限制：** 该仓库使用的 IPPure `/v1/info` 是“当前调用者出口信息”接口，不是输入任意候选 IP 的查询 API。只有请求确实经候选隧道发出时，返回信息才对应候选出口。IPPure 官方将接口标注为 beta；`isResidential=true` 和 fraud score 是第三方分类信号，不是家庭住址、物理线路或志愿者身份的证明。该项目的 TCP 可达性筛选也不能代替端到端出口核验。

**本模块的处理决定：** 暂不把自动 VPN 拨号和第三方出口服务接入每日采集工作流，避免在无人值守情况下反复占用志愿者带宽、增加外部依赖或把第三方分类误当事实。保留分层验证设计：目录候选 → 协议可用性 → 实际出口一致性 → ASN/住宅分类交叉检查 → 多时段稳定性。只有取得明确授权并确定安全、低频的测试策略后，才启用端到端拨测。

### HY2 SCALE / hy2scale：自托管 Mesh 软件，不是公共家宽 IP 目录

参考仓库：[FrankoonG/hy2scale](https://github.com/FrankoonG/hy2scale)。

它是用户自行部署的 Hysteria 2 Mesh/中继管理软件，支持 NAT 打洞、多跳转发和多种 VPN/代理服务。README 截图展示了一个新加坡 home 节点及东京、大阪、首尔、香港等对等节点，但没有公开、可授权批量使用的全球家庭出口 IP 目录或公共节点发现 API。节点地图和截图只能说明作者部署过相应拓扑，不能证明这些地址对公众开放，也不能证明其为可共享家宽。

**处理决定：** 不采集截图、节点地址或用户私有 Mesh 信息；仅参考其 NAT 穿透、节点健康状态和多跳拓扑的设计思路。若未来出现由节点所有者主动公开、明确允许研究使用的目录，再单独评估。

### OrbMesh / Hylon：目前不能作为出口来源

OrbVPN 文档把 Hylon 社区节点描述为 beta 阶段的验证/基准任务节点，并明确说明当前不转发 VPN 流量；OrbMesh 的带宽共享和全球用户节点仍属于规划/产品路线描述。没有可供本模块使用的公开家庭出口 IP API。

**处理决定：** 仅列入观察名单，不接入、不从宣传页推算节点数或国家覆盖。

### Globalping 社区探针（验证网络，不是 IP 来源）

官方 API：<https://api.globalping.io/v1/probes>；公开 API 规范：<https://github.com/jsdelivr/globalping/blob/master/public/v1/spec.yaml>。

Globalping 是社区志愿者提供的全球网络测量探针，适合从不同国家、城市和 ASN 对候选地址做 ping、traceroute、MTR、DNS 和 HTTP 测试。官方说明探针可以位于 NAT 后，不要求独立公网 IP；每个公网 IP 限制一个探针。

但公开 `GET /v1/probes` 只返回位置、ASN、网络名称、标签等元数据。服务端实现明确将 `ipAddress`、`altIpAddresses` 等字段仅返回给管理员，普通公开响应不包含探针公网 IP。因此它不能作为公开家庭 IP 清单，也不能把测量探针的 IP 反推出口候选。

**处理决定：** 不采集或尝试反查 Globalping 探针 IP；将其保留为候选 IP 的跨地区连通性与路由验证工具。公开测量结果可帮助判断一个候选从不同网络是否可达，但不能证明候选本身是家宽。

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
