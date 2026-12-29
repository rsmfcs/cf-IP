# Residential 来源调查补充

本文记录公开志愿者网络、住宅出口验证项目和社区 Mesh 项目的核查结论。它是 `residential/README.md` 的详细附录，不代表这些项目均为可直接接入的 IP 来源。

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

### ProxyPi：有明确家庭线路来源，但属于商业代理服务

官方资料：[来源与家庭线路说明](https://www.proxypi.co.uk/how-it-works)、[开发者接入文档](https://www.proxypi.co.uk/developers)、[运营者加入计划](https://www.proxypi.co.uk/join)。

**来源真实性线索：** ProxyPi 自述其出口运行在英国用户自愿部署的专用 Raspberry Pi 上，接入用户自有家庭宽带；运营者须为宽带账单持有人或取得明确许可，平台会对线路公网 IP 做住宅属性与信誉筛查。与单纯 ASN 标签或公开 VPN 目录不同，这套模式明确描述了家庭设备、账单持有人许可和实际代理出口的关系，属于目前调查中较强的家庭线路来源证据。

**不能直接接入的原因：**
1. 当前公开产品只提供英国住宅代理服务，不是全球公开志愿者出口目录；官方说明暂未提供英国以外家庭出口。
2. IP、代理主机、端口和凭据需通过用户账户仪表板取得；开发者接入需要认证的 SOCKS5/HTTP 代理凭据。公开网页没有提供可匿名查询的实时 IP 清单或公共候选 API。
3. 服务按流量收费（有 100 MB 试用额度，正式套餐收费），专用静态出口另有费用；不能将其当作可免费批量采集的开放来源。
4. 即使某个出口经代理连接后验证成功，也只能证明当时代理出口 IP；持续测速或纳入订阅仍需取得服务条款许可，并遵守流量配额、禁止用途和隐私要求。

**处理决定：** 记录为“商业化、明确家庭宽带来源”的参考案例，不采集账户仪表板、试用凭据或代理出口 IP，不把它混入公共志愿者来源，也不接入 CF-IP。它证明专用家庭设备 + 运营者明确授权 + 真实出口检查是一种可行模式，但当前不满足本项目需要的免费、公开、全球化候选源条件。

### 商业化 P2P 家宽代理池：来源模式真实，但不等于可公开采集的 IP 清单

本轮补充核查了 PacketStream、IPRoyal/Pawns.app、ProxyRack Peer Program 和 LuminaProxy Peer Network。它们比单纯 ASN/Residential 标签更接近“用户主动分享家庭网络”的来源模式，但都不是可直接导入的公共 IP 目录。

| 网络 | 官方披露的来源模式 | 对本项目的限制 |
|---|---|---|
| PacketStream | 用户运行 Packeter 客户端并主动分享带宽；代理客户流量经用户家庭连接出口，用户按流量获得报酬 | 通过账户购买代理流量并使用代理网关；官方公开资料未提供可匿名下载的出口 IP 清单。客户看到的出口 IP 不能因此自动获得批量复用或订阅分发许可 |
| IPRoyal / Pawns.app | Pawns.app 用户通过应用明确同意分享带宽并获得奖励；IPRoyal 提供自有 IP Transparency 页面核对当前访问 IP 近 30 天是否出现在其网络 | Transparency 页面用于检查访问者自己的 IP，不是查询任意 IP 或导出节点目录；商业代理池需账户访问，且来源 IP 会随用户连接变化 |
| ProxyRack Peer Program | 用户安装 Peer app 并分享网络，按代理客户实际使用的流量获得报酬 | 属于商业代理接入，不公开可复用的住宅出口 IP 列表；需要注册和使用其代理服务 |
| LuminaProxy Peer Network | 官方称设备所有者自行安装公开 agent、主动加入并按流量获酬；限制转发 Web 流量 | 通过认证代理网关和按 GB 计费的流量使用；没有公开的节点 IP 清单或独立公开出口目录 |

官方资料：
- [PacketStream FAQ](https://packetstream.io/faq/) 与 [Residential Proxies](https://packetstream.io/residential-proxies)
- [IPRoyal IP Transparency](https://iproyal.com/ip-transparency/) 与 [住宅代理来源说明](https://help.iproyal.com/en/articles/7959923-how-do-you-source-your-residential-proxies)
- [ProxyRack Peer Program](https://www.proxyrack.com/become-a-peer/)
- [LuminaProxy Peer Network](https://www.luminaproxy.com/products/p2p)

**处理决定：** 这些网络列为“商业化、用户主动加入的住宅带宽池”，不作为免费公共来源采集，不抓取或推断其动态出口 IP，也不将付费代理出口转存为 CF-IP 候选。它们可证明全球住宅带宽共享存在成熟的运营模式，但要把出口用于本项目，必须另行取得供应商明确许可，并确认允许自动化低频连通性测试、长期保存 IP 和再分发；当前没有满足这些条件的公开 API 或公开 IP 库证据。

### OpenRung：公开志愿者中继目录，适合作为“待核验节点发现源”，不是家宽 IP 库

官方项目：[OpenRung 源码](https://github.com/openrung/openrung)、[Broker API 文档](https://github.com/openrung/openrung/blob/main/docs/api.md)、[志愿者桌面端说明](https://github.com/openrung/openrung/blob/main/desktop-volunteer/README.md)、[安全与滥用说明](https://github.com/openrung/openrung/blob/main/docs/security-abuse.md)。

**确认的能力与数据：**
- 项目由非营利基金会运营，网络由基金会节点和社区志愿者节点共同组成。
- 志愿者可使用家用电脑运行桌面志愿者程序；文档明确支持 NAT/CGNAT 场景。
- 客户端目录接口为 `GET /api/v1/relays?limit=5`，无需账户；API 文档说明返回的中继目录带 Ed25519 detached signature、有效期和候选描述符。
- 公开描述符含 `public_host`、`public_port`、`country_code`、`node_class`、`exit_mode`、注册/心跳/到期时间等字段。目录按近期连接成功/失败、会话数、客户端延迟和 TCP 握手重传情况排序。
- `node_class=volunteer` 是经 Broker 证明的运营者类别，但只代表社区志愿者运营，不代表家庭宽带、住宅 ASN 或非数据中心网络。

**关键限制：**
1. 项目同时明确允许 Linux VPS 运行志愿者中继，因此 volunteer 不能作为住宅属性。
2. 桌面志愿者可在家用 NAT 后运行，但直连出口需要公网可达；CGNAT/无入站端口时可经 RelayHub 或 NAT punching。经 Hub 的节点，其公开 `public_host` 是 Hub 的地址，不是家庭公网出口。
3. API 文档明确指出，tunnel 模式的真实 `exit_host` 仅供 Broker 内部地理定位，不通过公共端点暴露。因此不能从公开目录还原或猜测真实家庭出口 IP。
4. 官方安全文档指出当前志愿者中继作为 direct exit，目标网站会看到志愿者公网 IP；志愿者承担相应滥用、隐私和法律风险。不得把这些节点当作无风险测速代理。
5. Broker 对匿名目录接口设有速率限制；客户端应遵守 `429` 和 `Retry-After`，不能高频轮询、批量扫描或绕过限制。
6. 本轮只核实了 API 文档和字段定义，未成功读取生产 Broker 的实时目录；因此没有声称已经取得任何 OpenRung 实际节点或出口 IP。

**本项目处理决定：**
- 将 OpenRung 标记为“公开、志愿者授权网络；住宅属性未证实”的高价值研究来源。
- 当前不接入 CF-IP 正式候选、不抓取或批量扫描生产节点、不尝试还原隐藏的 tunnel exit_host。
- 后续如要做只读低频目录评估，必须先确认其服务条款/运营方允许第三方研究使用，并实现签名验证、有效期检查、遵守速率限制、去重和来源留档。
- 即使获得公开目录，也只可把 direct volunteer 节点作为“志愿者出口候选”；只有独立证据能证明家庭线路，才可升级为“家宽已验证”。tunnel/Hub 节点不得把 Hub IP 标成家宽出口。

### 其他开源项目的边界

| 项目 | 研究结论 | 本项目用途 |
|---|---|---|
| [BentoProxy](https://github.com/bentoproxy/bentoproxy) | ESP32 家庭 Wi-Fi 节点住宅代理的开源原型；仓库自述仍处 Alpha/早期开发，支付系统和移动/桌面节点尚未完成 | 研究设备端与用户授权机制；当前没有成熟公开在线节点池，不接入候选源 |
| [People's Open Network](https://peoplesopen.net/learn/build/) / [sudomesh](https://github.com/sudomesh) | 社区 Mesh 网络，包含 OpenWrt 家庭 Home Node、隧道和独立 Exit Node；Exit Node 不一定是家庭出口 | 研究社区网络拓扑，不把 Home Node 地址当作公网出口 |
| [Warren](https://github.com/doedja/warren) | 用户自有设备组成的私有住宅代理池，设备主动连到用户自己的 Hub | 适合个人设备自测；不是陌生用户可访问的公共节点目录 |
| [TetherProxy](https://github.com/xhusnain/tetherproxy) | Android 设备通过自建 Relay 将家中 Wi-Fi 或移动网络作为个人出口 | 适合设备所有者授权的单点出口验证，不是全球公共 IP 池 |

### peerproxy：可信小群体共享住宅出口，值得借鉴反向隧道设计

项目：[shaxbozaka/peerproxy](https://github.com/shaxbozaka/peerproxy)。

**架构特点：**
- 每个成员在自己的 Mac/Linux 设备运行 peer-agent，主动向协调服务器建立反向 SOCKS5 隧道。
- 协调端可运行在 VPS；成员设备无需公网入站端口，适合 NAT 后的家庭设备。
- 设计目标是小型可信群体共享住宅出口，不是匿名开放代理目录。

**限制与决定：**
1. 仓库目前规模很小（本轮检索时仅一个提交、极少公开使用者），没有证据证明有持续运营的全球节点网络。
2. 节点加入需要协调端管理员授权/注册；没有公开、匿名、可查询的节点目录或公开出口 IP API。
3. 住宅属性取决于实际加入设备及其接入网络，软件名称或成员身份本身不能证明是家宽。
4. 不尝试加入第三方私有协调端、不扫描其成员，也不收集他人代理凭据。

**处理决定：** 作为“用户明确授权的家庭设备反向隧道”架构参考，不接入公共候选源。若未来本项目要建立自愿测试节点计划，可借鉴设备主动连接、成员审批、出口 IP 自报后由独立探测复核、随时撤销授权等机制。

### Warren：个人自有设备出口池，不是公共志愿者目录

项目：[doedja/warren](https://github.com/doedja/warren)。

Warren 让用户在自有设备上主动连接自建 Hub，Hub 通过设备隧道转发请求，用户可以选择某台设备作为互联网出口。设备可在 NAT/CGNAT 和手机网络后运行；官方文档强调网络由用户自己控制，不经过第三方服务。

**处理决定：** 归类为“个人/组织自有设备池”。可借鉴明确设备授权、出口健康检查和选择出口的机制；不能把它描述为全球共享家宽来源，也不能从项目源码推断存在公共在线节点。

### OpenRung 官方部署说明的进一步澄清

本轮重新核对了 [OpenRung 志愿者部署页面](https://openrung.org/volunteer/) 和 [核心仓库](https://github.com/openrung/openrung)：
- CLI 志愿者部署指南要求 Linux 服务器和公网 IPv4，并明确表示小型云 VPS 即可，因此该路径本身不能视为家庭宽带来源。
- 桌面志愿者应用支持 Windows、macOS、Linux，并可在家庭 NAT 后运行；这是更值得研究的家用设备路径。
- CGNAT 的 RelayHub 路径会让公共目录中的地址指向 Hub，不能把该地址当作家庭设备公网出口。
- 官方说明当前志愿者中继作为 direct exit，运行者需要承担出口滥用和法律风险。

因此，OpenRung 的桌面志愿者路径可以作为“可能的家庭设备来源”研究，但只有在获得志愿者明确授权并能独立确认真实出口后才有资格标记为家宽。公开目录的 volunteer 标签仍不等于住宅属性。

### Tor Snowflake：真实志愿者家用网络，但不是可用的住宅出口

项目：[Tor Snowflake](https://snowflake.torproject.org/)；技术实现：[torproject/snowflake](https://gitlab.torproject.org/tpo/anti-censorship/pluggable-transports/snowflake)。

Snowflake 确实有大量志愿者在浏览器、桌面端或手机端提供临时 WebRTC 代理，志愿者可以位于家庭 NAT 后。它因此能证明“分布式志愿者家庭网络接入”这一组织方式可行。

但其流量角色必须准确区分：
- Snowflake 志愿者只充当 Tor 网络的入口桥接/传输代理，将客户端流量送往 Tor bridge。
- 志愿者不是 Tor circuit 的互联网出口；目标网站看到的是 Tor exit relay 的地址，而不是 Snowflake 志愿者的家庭公网地址。
- Broker 分配临时代理用于建立连接，不是公开、长期稳定的家宽出口 IP 目录。
- 志愿者节点是临时的，且 WebRTC 连接/NAT 路径不适合直接当作 CF-IP 的 TCP 443 目标候选。

**处理决定：** 不把 Snowflake 节点纳入住宅出口候选池，也不通过 Snowflake broker 枚举志愿者地址。它只作为“如何低门槛招募志愿者、支持 NAT 穿透、让节点临时上线”的架构参考。不要把志愿者桥接 IP 误标为可供网站访问的家庭出口。

参考：
- [Tor Project 对 Snowflake 的说明](https://snowflake.torproject.org/)
- [Tor Snowflake 架构说明](https://keroserene.net/snowflake/)
- [Tor Project 讨论：Snowflake 是入口而非出口](https://forum.torproject.org/t/snowflake-proxy-volunteer-confusion/22045)

### VPN Gate + PSM：当前最有操作价值的公开志愿者候选源

来源：
- [VPN Gate 官方志愿者中继列表](https://www.vpngate.net/en/)
- [VPN Gate 官方 CSV/API](https://www.vpngate.net/api/iphone/)
- [PSM 的 VPN Gate 家宽出口说明](https://psm-docs.pages.dev/en/features/residential)
- [PSM 开源实现](https://github.com/jinqians/proxy-stack/tree/main/lib/vpngate)

VPN Gate 是筑波大学运营的公开志愿者 VPN 中继项目。官方 CSV 提供主机名、IP、国家、评分、Ping、速度、在线时长、会话数、运营者信息及 OpenVPN 配置。它不是纯家宽目录：志愿者可以自行部署中继，可能使用家宽、移动网络、企业线路或 VPS。

PSM 的实现值得借鉴，但必须准确理解它的“家宽判定”：
1. 从官方 CSV 取按国家和评分排序的候选，默认最多送 100 个 IP 做归属查询。
2. 使用 ip-api.com 批量接口，读取 hosting、mobile、isp、as、proxy 等字段。
3. hosting=true 或 ISP/AS 含 SoftEther 的节点归为机房；mobile=true 单独标记；hosting=false 且非 SoftEther 的归为 home。
4. home_only 实际保留 home 和 mobile，因此它并不是严格意义上的“仅家宽”。proxy=true 也不直接作为剔除条件，因为 VPN Gate 节点天然会被代理库标记。

**本项目应采用更严格的分类，不照搬 PSM 的命名：**
- hosting=true：排除数据中心候选。
- mobile=true：标为蜂窝网络，不能混入家宽。
- hosting=false：只标记“非托管网络候选”，不能单凭此字段证明住宅。
- ISP/ASN、反向 DNS、线路行为和志愿者运营信息作为佐证，不单独作为定论。
- 成功建立隧道后，必须从隧道内读取实际出口 IP，并与公开清单 IP 比对；出口不一致则不能归因于该志愿者节点。
- 只有多个独立证据一致时才升级为“家宽高置信候选”；否则保留“志愿者 VPN 出口/住宅待核验”。

**对 CF-IP 的价值：** VPN Gate 有公开清单和实际连接能力，是当前能低成本复核的志愿者出口发现源；但它提供的是 VPN 隧道入口候选，不是原生 TCP 443 Cloudflare anycast 优选 IP。必须把“隧道出口核验”和“用户本地直接连接 Cloudflare IP 测速”分成两个独立实验，不能把 VPN Gate 服务器 IP 填入 Cloudflare IP 订阅。

**风险与边界：** 官方项目公开提供志愿者列表和配置，仍应遵守项目使用政策；低频读取官方 CSV，避免全网端口扫描。测试流量只用于验证连通性和出口归属，不转发敏感流量，不把第三方志愿者出口包装成自有/稳定家宽资源。

### Mysterium：公开发现服务提供 IP 类型字段，但属于付费 P2P 市场

来源：
- [Mysterium 官方网络说明](https://docs.mysterium.network/general-information/about-mysterium-network)
- [Mysterium 官方 FAQ](https://docs.mysterium.network/faq)
- [Discovery 服务源码](https://github.com/mysteriumnetwork/discovery)
- [官方 API 查询示例](https://discovery.mysterium.network/api/v3/proposals?include_monitoring_failed=true)

Mysterium 的节点运营者主动分享 IP，网络面向全球消费者提供付费 VPN/代理服务。其客户端发现接口支持按 ip_type、国家、服务类型、带宽、质量等字段筛选 proposal；官方 FAQ 也说明 residential 与 non-residential 节点在定价中有区别。

**限制：**
- 它是有偿使用的商业化 P2P 市场，不是免费公开家宽 IP 下载库。
- ip_type=residential 是平台分类，不等于用户独立证明了物理线路一定是家庭宽带。
- 节点连接需要通过其网络协议和付费/身份机制，不能仅凭公开 proposal 元数据就认定可自由使用。
- 当前未能从本轮公开网页工具读取生产 Discovery API 的实时列表，因此不报告实时节点数量，也不宣称已经验证任何 Mysterium 节点。

**处理决定：** 列为“可研究的商业志愿者节点市场”，不纳入免费来源、不批量连接、不采集其付费节点为 CF-IP 候选。若以后要评估，必须先确认条款、测试权限和实际出口核验方式。

### WLAN Slovenija / nodewatcher：居民自愿共享家庭宽带，模式高度匹配，但当前活跃度待核实

来源：
- [WLAN Slovenija 官方网站](https://wlan-si.net/)
- [历史节点地图](https://nodes.wlan-si.net/map/)
- [nodewatcher 开源管理平台](https://github.com/wlanslovenija/nodewatcher)
- [1 World Connected 项目案例](https://1worldconnected.org/project/europe_communitynetwork_wlanslovenia/)

这是目前找到的、组织模式最接近“居民自愿贡献真实家庭宽带”的社区网络之一。历史资料描述居民在家部署路由器、同意分享一部分既有互联网连接，节点通过 nodewatcher 登记、监控并展示网络拓扑。2017 年案例记录了 400 多个活跃节点；该数字是历史数据，不能当作 2026 年现状。

**关键架构限制：**
- 其目标是社区 Wi-Fi/mesh 接入，不是公开住宅代理出口池。
- 参与者贡献的家庭宽带可能通过社区 VPN/tunnel 或集中出口节点汇聚；节点地图中的无线 AP 地址、mesh 内网地址不等于家庭公网出口 IP。
- 历史资料能证明居民自愿共享带宽的组织模式，但不能证明当前目录仍在线、节点仍活跃或可以把公网出口用于第三方测速。
- 旧资料提到节点目录约每 10 分钟更新，但这是早期报道，不能推断当前接口仍然如此。

**当前处理决定：**
1. 将其列为“真实居民带宽共享网络”的高价值架构案例。
2. 不从历史节点地图提取或扫描公网 IP；不把地图坐标、节点名或 mesh 地址当作可用出口。
3. 若未来联系项目维护者并获准合作，优先请求自愿节点主明确提供一个临时测试出口，或由节点本机主动运行一次出口 IP 自检并签名回报。
4. 在确认维护状态、许可范围、家庭线路归属和真实公网出口前，不纳入 CF-IP 住宅候选库。

### 其他社区网络：证明共享带宽真实存在，但出口通常由社区网关管理

**People's Open Network / Sudo Mesh（美国旧金山湾区）**
- 官方 FAQ 描述这是社区拥有和运营的 mesh 网络，居民与商户节点共享付费 ISP 连接，公开资料称网络有 40 多个节点。
- 它主要为邻里提供互联网接入；公共 SSID 流量由 Sudo Mesh 服务器路由，且 Home Node 与 Exit Node 是分开的组件。
- 因此它能证明社区居民共享带宽的现实存在，但不能把每个家庭 mesh 节点视为独立公网出口。

来源：[官方 FAQ](https://peoplesopen.net/learn/faqs/)；[构建文档](https://peoplesopen.net/learn/build/)。

**TakNet / InterLab（泰国）**
- Community Network Exchange 的案例记录了泰国乡村 TakNet 社区 mesh：在多个村落部署节点，部分家庭通过无线 mesh 连接到村级互联网网关。
- 这说明亚洲也有真实的居民/社区网络共享案例，但家庭节点通过村级 ADSL 网关出网，公开资料没有提供可单独验证的每户公网出口目录。
- 不应将村级网关误标为每个参与家庭的独立住宅 IP。

来源：[Community Network Exchange 案例](https://cnxapac.org/index.php/report/)。

**处理决定：** 这些项目可作为将来征求自愿贡献者合作的联系对象，但不是公开可直接采集的 IP 源。必须把“参与家庭节点”“社区 mesh 中继”“实际互联网出口网关”作为三个不同角色保存。

### Mysterium Discovery 的 IP 类型枚举：分类模型可借鉴，标签不能当作事实证明

本轮查阅到的 Mysterium Discovery 相关 API/Go 类型文档明确列出 residential、hosting、business、cellular、dialup、college 等 IP 类型。这比单一 residential/hosting 二分类更细，尤其有助于避免把蜂窝网络混进家宽。

但这些仍是网络平台的类型标签，不是线路合同、用户授权或物理接入方式的独立证明。我们的记录模型可以借鉴多类别枚举，但应同时保存 evidence、source、observed_at、confidence 和 verification_method，不应只保存一个 residential 布尔值。

参考：[Discovery API 文档](https://discovery.testnet.mysterium.network/swagger/index.html)；[Mysterium proposal filter 类型](https://pkg.go.dev/github.com/mysteriumnetwork/node/core/discovery/proposal)。

### 2026 年 nodewatcher 状态复核：出现重启信号，但不能据此认定 WLAN Slovenija 公共节点目录已恢复

本轮发现一条 2026-01-05 的公开邮件列表记录：曾参与 wlan slovenija 和克罗地亚 Otvorena mreža 的 Valent Turkovic 表示，他们正在重启 nodewatcher，用于克罗地亚和斯洛文尼亚社区网络的节点监控及固件生成。这是值得继续跟踪的新进展，但邮件内容没有提供已上线的公共节点目录、可查询 API 或任何可验证的公网出口列表。

同时核对了原始项目的维护状态：
- [wlanslovenija/nodewatcher](https://github.com/wlanslovenija/nodewatcher) 最新提交记录仍停留在 2018 年；development 分支 README 还注明 3.0 仍在开发中，稳定 2.0 在 master。
- [wlanslovenija/nodewatcher-agent](https://github.com/wlanslovenija/nodewatcher-agent) 仓库没有归档，但 GitHub API 显示最近更新在 2024 年；这不能证明生产网络仍在运行。
- 官方 nodewatcher 2.0 schema 描述的节点字段包括 UUID、维护者、位置、节点类型、是否 border router、last_seen、状态、peer 数、RTT、丢包等。这些数据用于管理 mesh 节点，不是公网出口 IP 目录。
- 旧 nodewatcher 状态中的 Up/Visible/Down 描述 mesh 路由可见性和 ICMP 响应，不等同于互联网出口可用性。telemetry 还包括无线接口、VPN 接口和客户端统计，说明一个 mesh 节点可能是接入点、中继或 VPN 节点，不能直接推断为独立家庭出口。

**结论修正：** WLAN Slovenija 的历史网络是居民共享带宽的真实案例；nodewatcher 有重启讨论，但原始软件仓库较旧，且没有找到足够证据确认 2026 年公共目录已恢复。现阶段将其状态标记为“社区项目重启信号，目录/出口不可验证”，不采集旧地图 IP、不扫描节点、不纳入候选池。

**下一步验证路径：** 只跟踪公开维护者公告和公开发布的目录/API。如果项目方重新开放数据，应先确认数据许可、节点在线时间、节点角色、border-router/出口网关归属，再请求明确授权的出口验证。不得从 mesh 节点 IP 推测家庭公网出口。

### 2026-12-28 新一轮社区网络目录核查：Freifunk、Guifi Commons、FunkFeuer / Ninux

本轮重点核对的是“公开目录究竟暴露什么数据”，而不是仅凭社区网络规模推断可用家宽出口。

#### Freifunk：有持续维护的社区 API 和节点状态格式，但不是公网出口清单

来源：
- [Freifunk 官方社区网络说明](https://freifunk.net/)
- [社区目录仓库](https://github.com/freifunk/directory.api.freifunk.net)
- [Meshviewer 节点地图项目](https://github.com/freifunk/meshviewer)
- [HopGlass Server 数据接口](https://github.com/hopglass/hopglass-server)
- [Karlsruhe 社区公开 API 示例](https://api.karlsruhe.freifunk.net/)

核查结果：
- Freifunk 的社区目录由各地方社区自行提供 API 文件，中央目录主要登记社区名称和其元数据 URL；官方仓库明确说明它不是 Freifunk 单节点数据库。
- 部分社区另行公开 Meshviewer/HopGlass 的 `nodes.json`、`graph.json`、`meshviewer.json`，可以看到 mesh 节点、邻居拓扑和部分运行统计。HopGlass 还支持按节点统计 uptime、clients、traffic、load 等。
- 这些节点数据描述的是社区无线网络设备及其 mesh 地址/拓扑，不等于家庭公网出口 IP。一个节点可能只是 AP、中继或客户端接入点，互联网流量可能经社区 VPN gateway 汇聚。
- Freifunk 官方明确说明参与者把自己的 WLAN 路由器用于转发其他人的数据；但各地方社区架构、网关和政策不同，不能将整个 Freifunk 目录统一标记为独立家庭出口。
- 一些社区 API 明确提醒爬取者提供联系信息；节点数据可能包含个人联系信息，不能无差别批量抓取或保存。

**处理决定：** Freifunk 是新的高价值社区网络发现目录，可用于寻找愿意合作的地方组织和理解节点/网关角色；不把社区目录、Meshviewer 节点数或 mesh IP 导入住宅候选池。未来若某个社区明确允许研究使用，应只申请其出口网关清单或由家庭节点所有者主动回报的出口验证结果，并遵守该社区 API 的爬取要求。

#### Guifi.net / Network Commons：基础设施登记和治理平台，不是家庭出口 IP 数据源

来源：
- [Commons 平台说明](https://commons.guifi.net/)
- [Commons 数据库模型](https://commons.guifi.net/database)
- [Network Commons 用户指南](https://network.guifi.net/)

核查结果：
- Guifi.net 是开放社区网络基础设施模式；新 Network Commons 平台面向社区、组织、服务提供商和参与者，管理网络基础设施、位置、设备、连接、参与关系和治理。
- 2026 年公布的数据模型以 Open Fibre Data Standard 为基础，并借鉴 Guifi 历史 CNML 的节点、设备、接口、无线链路和节点状态概念。
- 这类数据适合描述网络拓扑、资产和服务关系，但平台介绍没有提供可匿名批量下载、可供第三方使用的家庭公网出口 IP 目录。
- 节点/链路登记也不能证明其公网出口是家庭 ISP；社区可能由多个家庭、组织、运营商和共享骨干共同组成。

**处理决定：** 将 Guifi/Network Commons 列为“社区基础设施登记/合作联系人”而非 IP 来源。可关注未来是否公开授权导出网关角色与运营者自愿提交的出口证明；不解析或猜测登记设备的公网 IP。

#### FunkFeuer Wien：公开地图匿名化，完整节点数据需要成员授权

来源：
- [FunkFeuer 社区目录条目](https://api-viewer.freifunk.net/wien.html)
- [FunkFeuer 节点监控说明](https://wiki.funkfeuer.at/wiki/Services/Organisation/Node_Monitoring)
- [FunkFeuer BaseMap/API 说明](https://wiki.funkfeuer.at/wiki/Services/Organisation/BaseMap)

核查结果：
- 社区公开目录条目登记了维也纳 FunkFeuer 网络、网络前缀、地图和拓扑协议等信息，但条目的社区元数据更新时间与目录聚合更新时间不同；不能仅凭目录页面近期被重新抓取，就认为节点数据近期活跃。
- FunkFeuer 的节点监控系统有 last-seen、SmokePing、拓扑和路由统计，证明其内部确有持续监控能力。
- BaseMap 文档明确说明：未登录访问只能看到匿名化节点和模糊化位置；完整节点名、运营者联系方式和 IP 地址需要有效 Redeemer 账号。部分精确地图数据还限制从 FunkFeuer 网络内访问。
- 因此不应尝试绕过登录、访问控制或从路由拓扑推断家庭公网地址。公开可见的 mesh 节点地址也不能自动视为互联网出口。

**处理决定：** 作为“有节点监控、但敏感节点数据受访问控制”的社区案例。只使用公开匿名资料；若需要出口数据，应通过社区正式联系并取得明确授权。

#### Ninux / AWMN / AlterMundi / Coolab：社区网络名单可作为进一步联系入口，当前未核实独立出口目录

来源：
- [LibreMesh 支持组织与社区网络列表](https://libremesh.org/)
- [社区网络项目索引](https://buildyourowninter.net/networks.html)

本轮确认这些组织/项目属于真实社区无线网络或 LibreMesh 生态，包括意大利 Ninux、希腊 AWMN、阿根廷 AlterMundi、巴西 Coolab 等。但目前检索到的资料主要是项目/社区入口和网络架构介绍，尚不足以证明它们公开发布可授权使用的逐户公网出口 IP、家庭节点在线目录或稳定的出口验证接口。

**处理决定：** 将它们列入“待逐个联系/核查的社区组织名单”，不计入可用 IP 来源数量；不从地图或自治系统前缀推导家庭用户 IP。

#### 本轮来源结论

| 网络/目录 | 新增发现价值 | 可否作为住宅 IP 来源 |
|---|---|---|
| Freifunk 社区目录 + Meshviewer | 社区发现、mesh 节点状态和拓扑 | 否；节点地址不是出口证明 |
| Guifi Network Commons | 基础设施、参与者、链路和治理数据模型 | 否；未发现公开授权出口目录 |
| FunkFeuer | 有节点监控，但完整 IP/身份数据受登录和网络访问限制 | 否；不绕过访问控制 |
| Ninux / AWMN / AlterMundi / Coolab | 新的社区合作联系入口 | 尚未核实，不计入来源 |

**本轮没有增加第四个可采集 IP 源。** 这不是研究没有进展，而是确认了几个看似拥有大量节点的社区目录，实际发布的是 mesh 节点或基础设施元数据，不是可合法复用的家庭公网出口。下一步应把精力放在维护者许可、志愿者自愿出口自检和明确网关角色上，而不是扩大未经核验的 IP 清单。

## 关键判定原则

- 公共目录中的 relay 地址、Hub 地址、节点登记地址和隧道最终出口地址是不同概念。
- ASN/住宅标签、第三方风险分数、国家标记和节点截图均不能单独证明真实家庭宽带。
- 只评估公开且有明确使用许可的数据；不反查隐藏地址、不扫描 ISP 地址段、不执行未经审查的远程脚本。
- 当前没有新增独立、可公开批量获取的真实家宽 IP 来源。


### 2026-12-29 新一轮住宅共享网络复核：Unbounded、ByteConnect、BentoProxy

本轮优先检查“用户主动分享住宅连接”的网络，而不是继续扩大普通 VPN/代理目录。

#### Lantern Unbounded / Action Mode：高优先级研究对象，但不是公开 IP 清单

项目：
- [getlantern/unbounded](https://github.com/getlantern/unbounded)
- [Lantern Action Mode](https://actionmode.lantern.io/)
- [Lantern 2026 技术介绍](https://devblog.getlantern.org/presentations/ioda-atlanta-2026/)

**本轮核实：**
- Unbounded 是 Lantern Action Mode 使用的 P2P 志愿者网络引擎；项目说明其组织由志愿者提供的短时住宅网络路径，用于帮助受限制地区用户访问互联网。
- README 列出 clientcore、Freddie discovery/signaling/matchmaking、egress 等组件；志愿者通过 WebRTC 与消费者配对，连接具有临时性和动态性。
- 项目近期仍有维护活动：GitHub 仓库最近推送记录为 2026-12-15；2026 年 Lantern 技术介绍也说明志愿者分享连接已整合进客户端。
- 这证明其技术模式和志愿者网络具有现实运行基础，但不代表公开提供逐个志愿者 IP、可供第三方自由连接的节点目录。
- README 的开发 quickstart 使用自建 Freddie 与 egress 服务，不能据此推断生产网络的内部发现服务、志愿者身份或 IP 信息可以由第三方匿名查询。
- 不能把 WebRTC peer 的连接地址、信令对端地址、egress 地址混为同一个“住宅出口 IP”。要作为出口候选，必须确认最终互联网请求实际从哪个网络发出，并得到运营方与志愿者许可。

**处理决定：**
1. 将 Unbounded 标记为“高优先级、真实志愿者住宅路径研究对象”，优先级高于普通 VPN 派生项目。
2. 不枚举 Freddie 生产发现服务、不抓取临时 peer、不反查 WebRTC 地址、不尝试绕过认证或客户端配对。
3. 不将其志愿者地址加入 candidate inventory；不运行生产志愿者连接或用他人带宽做测速。
4. 后续只通过公开开发文档、官方公开接口和正式合作/许可渠道，确认是否有专门的研究/测试接入方式，以及出口归属、流量用途、频率、留存和再分发许可。
5. 如果将来获得明确许可，先做单次、低流量、只访问自有验证端点的出口实验；由对端返回出口 IP，并与授权节点身份关联。无法证明最终请求确实从志愿者家庭线路发出时，只标记为 peer-relay tested，不标记 residential verified。

**价值判断：** 这是目前最值得继续联系和研究的志愿者网络技术路线，但当前没有可合法直接导入的公开 IP 来源，故不新增自动采集器。

#### ByteConnect：有明确 opt-in 与使用方审核机制，属于商业合作渠道

官方：
- [ByteConnect](https://byteconnect.io/)
- [来源模式说明](https://byteconnect.io/how-it-works)

官方页面描述其住宅网络由自营应用、第三方应用和设备集成组成，要求参与者明确主动同意，并设置 Wi-Fi-only、外接电源、客户 KYC、合法用途审核和网站黑名单等控制。其模式比不透明 SDK/代理池更重视参与者知情同意与客户责任。

但公开页面没有提供可匿名下载的节点目录、出口 IP 清单或无需合作的测试 API。它是供应商/合作伙伴模式，不是公共志愿者 IP 源。

**处理决定：** 作为“明确 opt-in 的商业合作渠道”记录；不注册、不购买、不抓取动态 IP。若未来考虑合作，必须先确认允许低频自动化连通性验证、出口 IP 留存、用途范围和是否允许再分发；没有书面许可不接入。

#### BentoProxy：开源家庭节点架构有参考价值，当前仍是 Alpha

项目：[bentoproxy/bentoproxy](https://github.com/bentoproxy/bentoproxy)。

README 描述 ESP32 家庭 Wi-Fi 节点、Rust orchestrator、WebSocket/TLS 管理以及 SOCKS5/HTTP CONNECT 出口，并披露设备速率限制、并发限制和默认端口封锁。项目当前自述为 Alpha / Early Development；ESP32 性能优化仍在进行，支付系统及移动/桌面节点支持尚未完成。

**处理决定：** 仅借鉴设备端显式加入、速率限制、端口封锁和节点管理思路。当前没有证据证明存在规模化在线节点池或公开节点目录；不接入 IP 采集，不部署未知第三方节点。

#### Mass Mesh：真实社区共享带宽，但属于邻里 mesh 而非住宅代理出口池

项目：[Mass Mesh](https://massmesh.github.io/)。

公开页面招募志愿者分享家庭互联网连接给邻居，并提供社区网络与志愿者参与方式。这证明家庭宽带自愿共享确实存在，但节点承担的是社区接入/mesh 转发角色，不能推断每个接入点都是可供外部使用的独立互联网出口。

**处理决定：** 作为社区合作联系入口，不采集节点地址、不扫描 mesh、不将 AP 或中继地址当作家庭出口。只有社区运营方明确授权并指定出口网关，才考虑做单点验证。

#### 本轮来源分级更新

| 项目 | 真实住宅分享证据 | 公开可用出口目录 | 后续优先级 |
|---|---|---|---|
| Lantern Unbounded | 官方明确描述志愿者短时住宅网络路径 | 未发现可供第三方批量使用的公开目录 | 高：优先研究正式合作/测试方式 |
| ByteConnect | 明确 opt-in、参与者收益及客户 KYC | 未发现匿名公开目录/API | 中：商业合作评估 |
| BentoProxy | 设计目标为家庭 Wi-Fi 节点 | 无；项目仍 Alpha | 中低：技术架构参考 |
| Mass Mesh | 志愿者共享家庭互联网给邻居 | 无独立住宅出口目录 | 低：社区合作入口 |

**本轮没有新增任何可采集住宅 IP。** 下一步工作重点应转向 Unbounded 的官方合作/测试许可和出口角色确认，并保持当前三类公共候选源与主订阅完全隔离。

### 2026-12-29 出口路径复核与首组真实家宽线索

本轮重点不再只看项目是否宣传“志愿者住宅网络”，而是核实**最终互联网请求从哪个网络出口**，并寻找可证明设备实际接入家庭宽带的节点。

#### 首组高可信度家宽线索：Nym / Oceanus Switzerland / Init7

Nym 官方文档明确说明：
- location.asn.kind=residential 是 IP/ASN 注册归属分类，不等于机器实际在家中；机房设备只要使用 ISP 注册并由该 ISP 宣告的地址，也可能被分类为 residential。
- Nym 将真实 home-hosted 节点单独定义为运行在消费者家庭线路上的节点，并说明目前可行的具体案例在瑞士 Init7 Fiber7。
- Nym 文档指出 Init7 的住宅 Fiber7 支持服务器、提供静态 IPv4 和 IPv6、无端口封锁；这使家庭安装节点成为可能，但不代表所有 AS13030 地址都来自家庭用户。

公开节点状态目录与现有本仓库 Nym 快照交叉核对：
- 发现 4 个 Oceanus Switzerland CH 1–4 节点；
- 节点位置均为瑞士 Thalwil，网络为 Init7 / AS13030；
- 每个节点公开 IPv4 与 IPv6，各 1 个；
- 4 个节点合计 8 个地址；
- 当前性能记录约 99%–100%，但这是节点服务状态指标，不是我们独立测得的端到端出口性能。

**证据等级：** high_confidence_home_line_candidate（高可信度家宽线路候选），高于单纯 ASN/ISP 分类。Nym 官方明确记载该瑞士 home-hosted 方案，且当前目录节点名称、位置和 ASN 与该方案吻合。不过，官方文档没有逐条列出这 4 个节点对应的物理住宅安装证明；也没有通过本项目客户端逐一建立隧道核实最终出口。因此：
- 可作为首批优先验证对象；
- 不得自动升级为 residential_verified；
- 不在文档中重复公开具体家庭节点 IP/身份清单，避免扩大对运营者的暴露；地址仍以 Nym 官方目录为准；
- 若后续要建立隧道，必须使用官方允许的消费者流程并先确认费用/授权；不得绕过支付或直接对节点做批量探测。

参考：
- [Nym：Home-hosted Nym Nodes](https://nym.com/docs/operators/residential-ip/home)
- [Nym：Residential IPs](https://nym.com/docs/operators/residential-ip)
- [Nym：Partnership with a Small ISP](https://nym.com/docs/operators/residential-ip/isp)
- [Nym 节点状态目录](https://node-status.nym.com/nodes)
- [Nym residential gateway live view](https://load.nymte.ch/residential.html)

#### Lantern Unbounded：从优先研究降级为不适用来源

复核 Lantern Action Mode 官方 FAQ 后，确认志愿者设备只是安全桥接；Lantern 服务器处理后续互联网访问并作为最终出口。Unbounded 源码中的 peer/WebRTC 地址不是最终公网出口地址。

因此此前将 Unbounded 设为高优先级家宽 IP 来源是不准确的，现正式更正：它是志愿者桥接网络，不符合“家庭宽带公网出口 IP”采集目标。不枚举生产 peer、不采集 WebRTC 地址，也不继续为此开发采集器。

参考：
- [Lantern Action Mode FAQ](https://actionmode.lantern.io/en)
- [getlantern/unbounded](https://github.com/getlantern/unbounded)

#### Psiphon Conduit：不适用来源

Psiphon 官方 FAQ 明确说明 Conduit Station 只负责把加密流量转发给 Psiphon 服务器；Conduit Station 本身不是 exit point，最终互联网访问由 Psiphon 完成。故不能把 Conduit 志愿者的公网 IP 当作目标网站看到的住宅出口 IP。

参考：
- [Conduit FAQ](https://conduit.psiphon.ca/faq)
- [Psiphon Conduit Station deployment guide](https://github.com/Psiphon-Inc/conduit/blob/main/cli/GUIDE.md)

#### Tor Exit：有出口 IP，但排除家庭宽带采集

Tor Onionoo 提供公开 relay/exit 状态和实际 exit address 数据，技术上可以识别真实出口 IP。但 Tor 官方明确建议不要在家庭网络运行 Exit Relay，原因包括法律、隐私和运营风险。把这类地址转为家宽候选池会鼓励或放大不适合家庭用户承担的出口风险，因此本项目不接入、不导入 Tor Exit IP。

参考：
- [Tor Metrics Onionoo API](https://metrics.torproject.org/onionoo.html)
- [Tor：Why you should avoid running an exit relay from your home](https://support.torproject.org/relays/getting-started/run-exit-from-home/)

#### Mysterium：通过官方源码确认 API 边界

检查了 Mysterium 官方 discovery 与 node 源码：
- Discovery 的公开 proposal 结构包含 provider_id、location、contacts、quality，不包含顶层 provider exit IP 字段。
- 当前 nats/p2p/v1 ContactDefinition 的 broker_addresses 是 NATS rendezvous broker 地址，不是节点实际出口 IP。
- 因此国家统计和 proposal 数量不能转换成可连接的家庭出口 IP 清单。继续保持只统计，不把 broker 地址误导入候选池。

源码：
- [mysteriumnetwork/discovery proposal API](https://github.com/mysteriumnetwork/discovery/blob/master/proposal/api.go)
- [mysteriumnetwork/discovery proposal schema](https://github.com/mysteriumnetwork/discovery/blob/master/proposal/v3/proposal.go)
- [mysteriumnetwork/node P2P contact schema](https://github.com/mysteriumnetwork/node/blob/master/p2p/contact.go)

#### 本轮结论

本轮没有新增自动采集器，但找到了一组有明确官方 home-hosted 方案依据的瑞士 Init7 节点群：4 个节点、8 个公开地址（4 IPv4 + 4 IPv6）。这是目前最值得优先做合规、单节点、端到端出口验证的候选群。

其余方向：
- Unbounded、Conduit：志愿者是中继，不是最终出口；
- Tor Exit：有公开出口，但家庭运行风险高，排除；
- Mysterium：公开 API 暴露的是 broker 联系方式，不是节点出口地址；
- 纯商业住宅代理：继续只做许可和来源审查，不抓取动态 IP、不未经许可再分发。

**住宅正式订阅仍只允许人工审核并具有逐节点家庭线路证据、实际出口验证和明确使用授权的记录。**


### 2026-12-29 候选分层补充：避免把节点数误算成家庭数

#### Nym / Init7 瑞士组

当前快照有 4 个 Oceanus Switzerland CH 节点、8 个公开地址。4 个节点名称、城市和 ASN 相同，IPv4 地址集中在同一小段，IPv6 也属于同一前缀。它们很可能是同一运营者/同一站点下的多个节点，**不能计为 4 个独立家庭或 4 条独立家宽**。现阶段统计单位应是 1 个运营者/站点集群、4 个节点、8 个地址；只有运营者明确说明物理线路数量后，才调整家庭线路计数。

#### Sentinel / SentNodes ISP 交叉确认组

基于 2026-12-28 快照，Sentinel 31 个候选中有 13 个地址同时满足：
- SentNodes 标记为 Residential、Active、Healthy、非重复；
- OpenASN 对该地址给出 residential_isp；
- 链上 remote_addrs 中有对应的公开连接地址。

13 个地址对应 11 个 Sentinel node identity，分布在 8 个 ASN。可见网络包括 Distributel、Orange、Bouygues Telecom、Free、Telia Company、泰国 National Telecom，以及两个未能从当前 ASN enrichment 中取得组织名称的 ASN。法国 Free 的两个节点分别有 IPv4 与 IPv6 地址。

**判断边界：** 这是“公开 dVPN 节点端点 + ISP 分类交叉确认”，比只有第三方 Residential 标签更可信；但 Sentinel 官方允许节点运行在 VPS 或家中，公开数据没有说明每个节点的物理部署位置。11 个 node identity 也不等于 11 户家庭。未取得运营者确认、未建立获授权的隧道并核对实际出口前，全部保持 candidate_only / residential_status=unverified。

#### 下一阶段核验顺序

1. 第一优先：Nym Oceanus / Init7 瑞士集群。官方 Nym 文档明确记载 Init7 的真实 home-hosted 部署案例；先争取运营者授权，随后只验证一个节点，确认最终网站侧出口 IP 是否与公开地址一致。
2. 第二优先：Sentinel 13 个 ISP 交叉确认端点。优先从法国 Free、Orange、Bouygues，以及加拿大 Distributel 等明确固定/消费者接入 ISP 网络中选择少量代表节点；仅在官方消费者流程允许、且明确费用和授权后，做单节点低流量出口验证。
3. 不对这些节点做端口扫描、批量握手、免费绕过链上 session、凭据猜测或未经许可的持续测速。

本轮增加的是更可靠的核验优先级，而不是把 ISP 分类升级成家宽证明。正式 residential 订阅仍保持空值，直到逐节点证据和授权齐备。


### 2026-12-29 Nym 官方供应商研究复核：区分真实家庭线路、last-mile 回传与 ISP 分类机房

本次补充核对 Nym 官方《Mislabeled VPS Ranges》《Partnership with a Small ISP》《Home-hosted Nym Nodes》三份资料。它们把此前容易混淆的“住宅分类”拆成了不同物理部署模式，后续候选评估必须沿用这一层级。

#### Nym 文档给出的四种方法

| 方法 | 物理部署含义 | 是否可计为独立家庭线路 |
|---|---|---|
| Consumer ISP | 节点直接运行在真实消费者 FTTH/宽带订阅上 | 有运营者/线路证据时可以；不能仅凭 ASN 分类 |
| Real last-mile | 服务器通过真实家庭宽带线路回传/接入 | 需证明具体线路与出口对应；有证据后才可计 |
| Carrier ASN | 运营商同时提供 colo/transit，节点可能在商业机房 | 否；ISP/telecom ASN 分类不代表家庭部署 |
| Mislabeled / ISP-tier | 数据中心设备使用被标记为 ISP 的地址段 | 否；不能当作家庭线路，分类也可能变化 |

Nym 文档列出的 Consumer ISP 示例包括法国 Free（Freebox/FTTH）、瑞士 Init7 Fiber7、英国 Trooli FTTP；其中 Init7 明确支持住宅 Fiber7 上运行服务器，静态 IPv4/IPv6 和无端口封锁。文档另将 Cogent、Internet Multifeed（mfeed）、NeocomISP 归为 Carrier ASN，而不是消费者家庭线路。

Nym 还列出 AaITR 等 Real last-mile 商业线路产品作为研究对象，但页面将其放在“Researched, not yet trialled”一栏；这只能作为待联系/待核实的供应商线索，不是已经验证的家宽来源。价格、覆盖、IP 类型、线路是否独享和实际出口归属均须向供应商核实，不能按宣传文字直接入库。

#### 对现有候选的影响

1. **Oceanus / Init7：** 仍是当前最强的真实家庭线路候选。Nym 官方文档支持 Init7 Fiber7 的 home-hosted 部署模式，当前 Nym 目录的 Thalwil / AS13030 节点与之吻合。但 4 个节点可能属于同一运营者/站点集群；仍未逐节点证明物理安装位置，也未由本项目隧道核实最终出口。
2. **Sentinel ISP 交叉确认组：** 即使 ISP 分类和 SentNodes 标签相互吻合，也只能证明节点端点的网络分类较可信。Sentinel 节点可以运行在 VPS 或家庭设备上；没有物理线路证据时，仍不得计为家庭。
3. **Carrier ASN 节点：** 不应因为 ASN 类型是 ISP/telecom，就提升为 residential_verified。它们可能适合独立的“ISP-classified / carrier-hosted”研究，但必须与家庭线路池分开。
4. **ISP-tier / BYOIP：** 明确属于机房硬件或地址租赁模式，不是家宽。即使目标网站看到的 IP 被第三方标记为 residential，也不能满足本项目的“真实家庭宽带出口”目标。
5. **商业 real-last-mile 产品：** 只有在供应商能说明线路来自真实消费者/家庭接入、允许第三方低频验证、明确出口 IP 稳定性和再分发许可后，才进入单点试验；未获得用户明确购买授权前，不注册、不下单、不付款。

#### 后续执行顺序

- 第一：通过 Nym 官方节点资料中列出的运营者公开联系渠道，先询问 Oceanus 是否能授权一个 Init7 节点做单次、低流量出口核验；先取得书面许可和费用说明，不自动发送邮件或建立连接。
- 第二：核对 Nym 文档中的 Free、Trooli 等 Consumer ISP 线索是否仍有公开可联系的家庭节点/合作渠道；只找自愿参与的运营者，不扫描其 ISP 地址段。
- 第三：把 AaITR 等 Real last-mile 产品列为商业候选评估，不与志愿者家庭节点混为一类；任何购买动作都需用户明确授权。
- 第四：继续把 Sentinel 作为少量授权隧道验证候选，而不是批量采集 IP。

#### 参考资料

- [Nym：Mislabeled VPS Ranges / Provider research](https://nym.com/docs/operators/residential-ip/vps)（文档中的供应商研究表标注最后更新 2026-09-10；只作为研究线索）
- [Nym：Home-hosted Nym Nodes](https://nym.com/docs/operators/residential-ip/home)
- [Nym：Partnership with a Small ISP](https://nym.com/docs/operators/residential-ip/isp)
- [Nym：ISP list maintained by operators](https://nym.com/docs/operators/community-counsel/isp-list)
- [Nym residential node live directory](https://load.nymte.ch/residential.html)

**结论：** Nym 的 residential 标签实际上混合了消费者家庭线路、last-mile 回传、运营商机房和 ISP-tier 地址。只有前两类在取得线路证据后才可能进入真实家宽候选池；后两类即使被标记为 residential，也必须单独统计，不能算家庭数。本次仅补充研究分类与候选线索，没有新增 IP、自动采集器、正式订阅地址或付费操作。


### 2026-12-29 Oceanus 联系核验与候选边界

#### 已确认的公开信息

- Nym 官方 Home-hosted 文档称，瑞士家庭节点方案由 Oceanus 建立；Nym 将 Init7 Fiber7 作为可在住宅线路运行服务器的明确案例。该文档同时指出家庭节点受“一条线路对应一个地点/运营者”、家庭上行共享和出口节点法律责任等限制。参考：[Home-hosted Nym Nodes](https://nym.com/docs/operators/residential-ip/home)。
- Nym 官方 Swiss Setup 页面将其描述为 Oceanus 在瑞士建立的 home-hosted 设计。参考：[Swiss Setup](https://nym.com/docs/operators/residential-ip/home/swiss)。
- Nym 实时目录仍显示 Oceanus Switzerland CH 1–4 位于 Thalwil、ASN 为 Init7。目录也显示 Oceanus 运营其他国家/地区节点；例如 Nym Explorer 的 Oceanus France FR 2 页面列出法国 Gravelines。故 Oceanus 是运营者品牌，不是家庭线路属性；必须逐节点分类。参考：[Residential directory](https://load.nymte.ch/residential.html)、[Oceanus France FR 2 node](https://explorer.nym.spectredao.net/nodes/2PaT9tVboeBxS2BG3GXPJgJJ1ZoUGdafKuFyL5hmJot4)。
- 上述 Explorer 节点资料公开列出 Oceanus 网站和安全联系邮箱 `nym@oceanus.li`。该邮箱是公开联系线索，不代表对方已同意测试。

#### 对瑞士 4 节点组的当前判断

保留为 `high_confidence_home_line_candidate`，不升级为 `residential_verified`。当前公开证据支持“存在 Oceanus 建立的瑞士 home-hosted 方案”以及“4 个节点位于 Init7 网络”，但尚不能证明：
1. 这 4 个节点是否全部部署在真实住宅 Fiber7 用户线路；
2. 它们是 1 条家庭线路、多个住宅地点，还是包含托管/机房混合部署；
3. 节点公开 IP 是否就是获准测试时网站实际观察到的最终出口 IP；
4. 运营者是否允许第三方通过官方消费者流程进行低流量验证，以及是否允许将验证结果用于本项目的研究/订阅。

因此，统计仍按一个 Oceanus 运营者集群、4 个节点、8 个公开地址处理，不推断家庭户数或独立线路数。

#### 对 Oceanus 的授权询问清单（尚未发送）

公开联系线索：`nym@oceanus.li`（来自 Nym Explorer 节点资料）。先询问，不直接连接节点、不扫描端口、不请求私人住址。

1. 瑞士 CH 1–4 是否均运行在真实消费者 Fiber7 住宅订阅上？是否有节点位于机房、托管设施或其他网络？
2. 这 4 个节点分别对应多少条独立家庭宽带线路/物理地点？无需提供住址，只需线路数量及部署类型。
3. 对单个指定节点，是否允许我们通过 Nym 官方客户端/消费者流程建立一次短时、低流量会话，并访问自有 IP 回显端点验证最终出口？
4. 是否有 session 费用、最低消费、代币或账户要求？是否有速率/流量限制？
5. 是否允许保存节点标识、ASN、国家/城市级位置、验证时间和出口 IP 作为内部研究记录？是否允许公开展示或再分发出口 IP？默认不公开，除非取得明确许可。
6. 是否有任何可接受使用政策、法律/滥用处理要求或测试窗口？

#### 停止条件与通过条件

- 对方未明确授权、未解释费用或要求先付款：停止，不建立会话。
- 对方确认线路类型但不允许测试：只更新来源证据，不升级验证级别。
- 获得书面授权且费用/限制明确后：仅选一个节点；通过官方流程建立会话；记录隧道接口、默认路由未改变、两个独立 HTTPS 回显端点观察到的出口 IP；测试结束立即断开并清理临时配置。
- 只有同时具备逐节点住宅线路证据、获授权的实际出口验证、明确的数据使用许可和人工审核，才可评估 `residential_verified`。ASN 标签、Nym residential 目录标签或节点在线状态均不够。

#### 其他来源的阶段性结论

- **Free / Trooli：** Nym 将其列为真实消费者 FTTH/FTTP ISP，但这只是运营者自己申请消费宽带并部署节点的路线，不是公开免费家庭出口目录。后续只寻找公开招募/自愿合作渠道，不扫描其地址段。
- **AaITR：** 官方商店目前列出美国 AT&T 静态家宽名额已满、美国 Verizon 静态家宽、以及日本 KDDI 静态家宽名额已满；展示价格分别从 ¥149/月、¥149/月、¥299/月起。商家宣称来自真实当地家庭线路，但 Nym 的供应商研究表仍将其列为“researched, not yet trialled”。故只列作商业待核验来源，不作为免费/志愿者家庭节点，不购买、不注册。
- **Init7 联系渠道：** 若 Oceanus 无法说明具体线路，Init7 的公开网络/合作联系渠道可用于询问 Fiber7 对服务器及家庭节点部署的政策；不向 abuse 地址发送商业合作询问。参考：[Init7 network contacts](https://as13030.net/)、[RIPE member record](https://www.ripe.net/membership/member-support/list-of-members/ch/kuenzler/)。

**本次没有向任何运营者发送邮件，没有创建账户、支付费用或连接候选节点。住宅订阅与 Cloudflare 主扫描均未改变。**


### 2026-12-29 Sentinel 代表节点验证顺序与费用门槛

#### 对现有快照重新分层

复核仓库 `residential/data/sentinel-residential-candidates.json`（抓取时间 2026-12-28 09:58 UTC）：
- 31 个公开候选地址来自 SentNodes Residential 标签与 Sentinel 链上 `remote_addrs`；
- 13 个地址同时得到 OpenASN `residential_isp` 交叉分类，对应 11 个 node identity、8 个 ASN；
- 另外 18 个地址与 OpenASN 的 hosting 分类冲突，不能因 SentNodes 标签而继续保留为优先家宽候选；
- 13 个交叉确认地址仍然全部是 `candidate_only`，实际隧道出口均未验证，物理家庭部署也未证实。

交叉确认只说明网络标签彼此吻合，不等于 13 个真实家庭。地址数、节点身份数、家庭线路数必须分别统计。

#### 少量代表节点的优先级

若取得节点运营者授权并确认 session 费用后，优先从 13 个地址中选取每个已知消费者 ISP 的一个代表身份，而不是按 IP 数量批量验证：

1. 法国 Free（AS12322）：优先选一个双栈节点身份，单次会话同时观察 IPv4/IPv6 出口；另一个 Free 节点暂不重复测试。
2. 法国 Orange（AS3215）：一个 IPv4 代表节点。
3. 法国 Bouygues Telecom（AS5410）：一个 IPv4 代表节点。
4. 加拿大 Distributel（AS6407）：一个 IPv4 代表节点。
5. 瑞典 Telia Company（AS3301）：一个 IPv4 代表节点。
6. 泰国 National Telecom（AS9931）：一个 IPv4 代表节点。

两个 ASN enrichment 缺少组织名称的候选（其中一个 ASN 虽被分类为 ISP，但组织未知）暂列低优先级，不先花费 session 额度。相同 ASN 下多个节点也不能据此视为多个家庭。

#### Sentinel 官方客户端验证和付费限制（按候选链版本区分）

**重要版本边界：** 本仓库候选快照的 `chain_source` 是 `https://lcd.sentinel.co/sentinel/node/v3/nodes`，属于 Sentinel Hub Cosmos 主网 `sentinelhub-2`，不是新 Solana 客户端流程。Nym/Sentinel 候选中的链上 node address 为 `sentnode...`，应按 Cosmos 主网资料核对。

- 对当前候选所处的 Cosmos 主网，官方旧版 CLI 是 `sentinel-dvpncli`。只读查询可以查看 node、price、session 等链上信息；`tx session-start` 会创建付费会话，按 GB 或小时分配流量/时长，并可设 `--max-price`。官方 `sentinel-dvpncli inspect` 本身会建立一个临时 session 后再结束，因此**不能把 inspect 当作零成本纯探测**；除非先确认 max-price、代币余额和交易费用，否则不运行。
- `sentinel-dvpncli connect` 需要一个已存在的 active session；结束时还需显式取消 session。官方文档：[CLI commands](https://docs.sentinel.co/dvpn-cli/commands/list)、[session-start transaction](https://docs.sentinel.co/dvpn-cli/commands/transaction)。
- Sentinel 新版 Solana 文档明确说明其页面目前针对 devnet，且与旧的 Sentinel Hub (Cosmos) 流程不同。新版 `sentinel-dvpn` / `sentinel-dvpnd` 命令不能直接套用到本仓库当前 Cosmos 候选。参考：[Sentinel Solana docs network status](https://docs.sentinel.co/solana)。



#### 执行门槛

- 当前只做静态候选筛选；不对公开节点做端口扫描、批量探测或未经授权的握手。
- 只有节点运营者明确允许测试，且单次 session 的价格、付款方式、流量/时间上限已知后，才考虑一个代表节点。
- 未经用户明确批准，不购买 P2P、SOL 或应用内额度，不建立付费 session。
- 获准测试时使用自有 IP 回显端点，确认流量确实经过目标隧道、默认路由没有被意外改变、至少两个独立 HTTPS 回显服务观察到同一出口；完成后停止 session 并清理临时配置。
- 只有再取得物理住宅线路证据、实际出口证据和使用/公开许可，才允许人工审核升级；否则仍是 `candidate_only`。

**本次没有发起 Sentinel session、没有支付代币、没有探测候选端口，也没有改变住宅订阅。**


### 2026-12-29 免费来源路线复核：VPN Gate、OpenASN、公开镜像与 Strait

本轮按“零付费、公开数据、自愿参与、未经授权不连接”的约束复核现有实现。结论是：仓库已经具备 VPN Gate 官方目录采集和 OpenASN 离线交叉分类能力；本轮没有必要再造一套重复采集器。需要补充的是来源边界、镜像独立性和分类结果的解释。

#### VPN Gate：保留官方 API 为唯一上游

- 官方目录页面说明其公共 VPN Relay 由世界各地志愿者运营，并提供 CSV List 供客户端使用；页面同时提示展示列表只是可用服务器的一部分，且节点信息可能不准确。官方目录当前页面显示的服务器总数是实时变化值，不能与仓库某次采集快照直接比较。参考：[VPN Gate 官方目录](https://www.vpngate.net/en/)。
- 官方 CSV/API 地址仍为 [https://www.vpngate.net/api/iphone/](https://www.vpngate.net/api/iphone/)。本轮网页读取器无法直接解析该 API 响应，因此没有声称完成了 2026-12-29 的实时 API 拉取；仓库最近可核对快照仍是 2026-12-28 09:58 UTC。
- 当前仓库的 `residential/vpngate_collector.py` 只解析 CSV 元数据，保存 IP、国家、运营者、速度、Ping、在线时长和会话数；明确不保存 OpenVPN 配置、证书或密钥，也不自动连接。过滤规则只排除已知官方节点前缀和已知官方地址段，不能被解释为住宅识别。
- 当前快照有 78 个候选地址：韩国 38、日本 29、泰国 5，其余国家各 1。OpenASN 结果为 `residential_isp` 73、`business` 3、`hosting` 1、`vpn` 1。这里的 73 只是“所属网络没有命中已知基础设施信号”的网络分类，不是 73 户家庭，也不是 73 个已验证住宅出口。
- VPN Gate 官方目录页目前还会展示节点会话数、在线时长、吞吐、Ping 和运营者留言等信息；这些是上游目录数据，不是我们独立测量的性能保证。官方页面注明节点会记录日志（具体时长以节点声明为准），使用时应考虑隐私和运营者策略。参考：[VPN Gate 官方说明](https://www.vpngate.net/en/)。

#### OpenASN：免费离线分类数据，不是住宅证明服务

- OpenASN 提供免费的 SQLite、CSV、MMDB 和原生数据发布，适合在 GitHub Actions 中本地查询，不需要逐 IP 调用付费 API。参考：[OpenASN 数据仓库](https://github.com/openasn/openasn)。
- 必须沿用其自身的语义：`residential_isp` 表示 ISP 网络未命中已知基础设施信号；项目明确说明它不证明某个设备或连接来自家庭，也无法识别所有 residential proxy。分类结果必须与来源标签、运营者授权和真实隧道出口验证分开保存。
- OpenASN 的核心 Tier A 数据与单独运行时抓取的 Tier B VPN/Relay/Hosting 清单不同。当前仓库的 `openasn_enricher.py` 明确下载并校验核心 SQLite 导出（文件大小、SHA-256、schema、build_id），没有把 Tier B 的动态供应商名单误当作核心数据已包含。
- 数据版本必须随快照记录；OpenASN 的 `latest` 可能因上游构建门禁失败而暂时不是当天版本。不能仅凭文件 URL 含 `latest` 就声称数据是实时的。参考：[OpenASN 发布和版本说明](https://github.com/openasn/openasn)。

#### VPN Gate 镜像：便利分发，不是第二个来源

社区项目 [vpngate-list-mirror](https://github.com/GeorgeXie2333/vpngate-list-mirror) 声明其数据来自 VPN Gate 官方 CSV API，并提供 CSV/JSON 快照及哈希索引。它是官方数据的镜像/缓存，不是独立志愿者网络；不能把镜像记录与官方 API 记录相加，也不能把镜像抓取频率当成上游节点新增频率。当前仓库已直接读取官方 API，因此不增加该镜像作为第二个采集源，避免重复计数和引入不必要的中间信任层。

#### Strait：适合熟人之间共享，不是全球公共节点目录

[Strait](https://github.com/daniad6/strait) 的项目说明是两名用户在各自设备上运行软件，由一方主动分享自己的家庭网络，另一方通过设备间隧道使用其出口。它符合“明确自愿、无需租用 VPS”的共享模式，但没有证据表明存在公开全球节点目录、匿名节点发现 API 或可供本仓库批量读取的 IP 列表。它需要主机用户主动生成邀请并交给客户端。

处理决定：将 Strait 作为未来“志愿者主动报名/邀请式接入”的架构参考，不抓取邀请码、不扫描用户设备、不把其私有隧道地址列为公开候选。若未来有参与者明确授权，可由其在本机主动执行出口自检，再由验证流程复核。

#### People's Open Network：真实社区带宽共享，但出口是网络网关角色

[People's Open Network FAQ](https://peoplesopen.net/learn/faqs/) 说明该网络由社区运营，家庭和商户节点共享互联网连接；其构建文档明确区分 Home Nodes、Exit Nodes 和 Meshnode Database。故它能证明免费社区共享带宽模式真实存在，但不能把每个 Home Node 当成独立公网出口 IP。当前不导入节点地图或 mesh 地址；只保留为未来社区合作和志愿者招募的联系方向。

#### 本轮执行结论

1. 不新增 VPN Gate 镜像采集器；继续以官方 CSV/API 为唯一上游。
2. 不新增 OpenASN 在线 API 调用；继续使用校验过哈希的离线 SQLite 导出，且分类只作网络层交叉证据。
3. 不接入 Strait 私有邀请隧道，也不扫描任何社区 Mesh 节点。
4. 不启动自动 VPN 拨号，不对全量志愿者节点做端口扫描或批量握手。
5. 现有 78 条 VPN Gate 记录保持 `candidate_only` / `residential_status=unverified`；即使 OpenASN 为 `residential_isp`，也不升级为已验证家宽。
6. 以上来源发现与分类流程只服务于独立住宅研究模块，不进入 CF-IP Cloudflare 主扫描或正式订阅。

本轮是来源审计与规则澄清，没有新增候选 IP、没有建立任何节点会话、没有付费，也没有改变正式住宅订阅。
