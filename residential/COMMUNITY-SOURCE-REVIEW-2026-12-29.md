# 新增社区家宽共享来源审计（2026-12-29）

本文补充调查公开的志愿者家庭网络共享项目。目标是发现**真实家庭宽带最终出口**，不是收集普通 VPN、VPS、Mesh 中继或代理产品。这里只记录公开资料能支持的结论；没有节点所有者授权，不连接、不扫描、不枚举私有节点。

## 本轮结论

| 项目 | 已核实的共享方式 | 是否有公开全球出口 IP 目录 | 当前决定 |
|---|---|---:|---|
| [TunnelBuddy](https://www.tunnelbuddy.net/) | 用户在家中设备运行 host，朋友通过短期配对码连接；官方称 WebRTC 直连，无法直连时失败而不回退第三方 relay | 否 | 邀请式、熟人间共享；不是公共节点池。列为架构参考 |
| [Mass Mesh](https://massmesh.github.io/) | 社区招募志愿者作为 Wi-Fi 接入点主机，共享家庭互联网给邻居；项目采用社区 Mesh 网络 | 否 | 有真实的本地自愿共享，但地理范围局部，未见逐户公网出口目录。列为社区合作线索 |
| [Spora](https://github.com/Spora-VPN/spora) | P2P VPN，设备可作为 exit node，为另一端转发互联网流量 | 否 | 软件支持家庭设备自愿充当出口，但未发现公开运营中的全球志愿者目录。仅作协议/架构研究 |
| [Anywherelan (awl)](https://github.com/anywherelan/awl) | 连接用户自己的设备或小型可信群体；支持通过远端设备的 SOCKS5 或 full-tunnel gateway 出口 | 否 | 私有设备网/可信群体，不是开放公共共享池。列为自有设备验证架构参考 |
| [People's Open Network](https://peoplesopen.net/learn/faqs/) | 社区 Mesh 由家庭和商户节点共同提供连接，另设 Exit Node 作为互联网网关 | 否 | 已在主调查中记录；再次确认不能把每个 Home Node 当成公网出口 |
| [SouthCoast Mesh](https://southcoastmesh.com/) | 公开页面描述的是 Meshtastic 无线消息/低带宽离网通信网络 | 否 | 不是普通宽带互联网出口来源，排除 |
| [P2P ISP](https://p2pisp.com/) / MeshCore | 页面重点介绍 MeshCore LoRa 社区通信网络，明确不是高速互联网接入 | 否 | 名称中的 ISP 不代表存在家庭公网出口池，排除作为 IP 来源 |
| [NYC Mesh](https://getuncabled.com/networks) | 社区运营的屋顶 Wi-Fi / 点对点 Mesh，可由成员 uplink 接入互联网 | 未发现可供本项目使用的逐户授权出口 IP API | 网络节点/建筑数量不能等同出口 IP 数量；只作社区网络参考 |

## 关键边界

### TunnelBuddy：真实家庭出口，但必须由熟人主动配对

官方介绍明确定位为“借用朋友的家庭互联网”，由 host 设备作为出口；官方 FAQ 说明 WebRTC 点对点传输，若 NAT 条件不允许直连则不连接，而不是悄悄改用第三方中继。它符合“真实家庭线路 + 主动授权”的技术模式，但配对码是短期私有邀请，不是公开目录。

**决定：** 不采集配对码、不尝试发现用户节点、不连接陌生 host。未来若有明确报名的志愿者，可让其在本机主动运行出口自检并提交可撤销授权。

参考：[产品说明](https://www.tunnelbuddy.net/)、[FAQ](https://www.tunnelbuddy.net/faq/)。

### Mass Mesh：社区带宽共享真实存在，但不是全球可采集的出口池

Mass Mesh 官网明确招募志愿者作为 access point host，分享互联网连接给邻居；其模式是社区拥有和运营的本地无线 Mesh。公开页面提供的是志愿者参与方式和社区介绍，没有面向第三方的节点公网 IP 目录，也没有逐户出口授权 API。

**决定：** 作为真实社区共享模式记录，不抓取地图/节点地址，也不把 Mesh 路由节点当作家庭出口。只有在运营社区明确同意并提供独立出口测试方式后，才考虑合作验证。

参考：[Mass Mesh 官方页面](https://massmesh.github.io/)。

### Spora：软件具备出口节点角色，但不代表已经存在公共志愿者网络

Spora 的 README 描述 client/exit 拓扑，任意运行设备可以充当 exit node，包括 NAT/防火墙后的设备。但项目代码支持 P2P 出口，并不能证明当前有公开运营的节点池、节点所有者允许第三方使用，或存在公开 IP 目录。项目自身还明确提醒其设计优先考虑连通性而非隐私/安全，包含自定义协议和较多连接日志。

**决定：** 仅作为技术设计参考，不运行陌生节点、不导入节点地址、不建立匿名共享网络。

参考：[Spora 源码与安全提示](https://github.com/Spora-VPN/spora)。

### Anywherelan：可作为自有家宽出口工具，不是陌生人公共网络

Anywherelan 支持用户将自己的设备加入 P2P mesh，并可通过远端设备提供 SOCKS5 或 full-tunnel gateway。项目说明其目标是个人设备、小型朋友群体，强调无需账户或中心控制面；这不意味着存在公开可用的全球志愿者节点目录。

**决定：** 不把 DHT 对等设备发现视为公开授权目录，不扫描或探测陌生 peer。仅保留其“由出口所有者主动加入、可随时撤销”的架构思路。

参考：[Anywherelan GitHub](https://github.com/anywherelan/awl)、[F-Droid 版本说明](https://fdroid.gitlab.io/jekyll-fdroid/en/packages/com.anywherelan.awl/)。

## 对仓库的影响

1. **不新增自动采集器。** 本轮没有发现新的、同时具备公开授权目录、真实家庭出口 IP、可重复读取接口的免费全球来源。
2. **不增加候选数量。** 不从私有配对码、DHT、Mesh 拓扑、地图或志愿者设备反推出 IP。
3. **保持现有准入等级。** 软件支持 full-tunnel、节点标记为 volunteer、网络被标记为 residential，都不能单独升级为 `residential_verified`。
4. **保持免费与授权边界。** 不购买流量、不建立付费会话、不联系运营方或志愿者，除非用户另行明确授权。
5. **后续优先级。** 继续寻找有明确 opt-in 机制、公开可核验的志愿者登记目录，并优先评估是否允许低频自动化验证；邀请式项目则只接受志愿者主动报名。

本轮是公开资料审计和文档归档：没有连接任何第三方节点，没有扫描地址，没有新增候选 IP，没有改变住宅订阅或 CF-IP 主流程。
