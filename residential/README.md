# 家宽出口候选研究（独立模块）

本模块目前只保留 VPN Gate 公益志愿者中继作为候选来源，并与 CF-IP Cloudflare IP 主订阅完全隔离。

## 当前能力与限制

- 自动采集 VPN Gate 官方目录中的候选 IP、地址族、国家和公开性能元数据。
- 使用 ASN / OpenASN 交叉核验网络类型；这些分类只能作为线索，不能证明设备位于家庭。
- 定时执行 OpenVPN 隧道连接测试，记录真实出口 IP、连接状态和质量指标。
- 只有明确授权、隧道真实出口核验通过的测试才可写入验证账本。
- 质量报告与家宽身份验证分开；目前没有证据足以把候选标记为已验证家宽。

## 与 V2rayN 的兼容性

VPN Gate 提供的是 OpenVPN 配置。V2rayN 不能把 `.ovpn` 配置或单独的 IP:端口直接当作 VLESS、VMess、Trojan 或 SOCKS 节点导入。

要转换为 V2rayN 可用节点，需要一台长期在线且支持 `/dev/net/tun` 的 Linux 主机，在其上运行 OpenVPN 隧道，再通过 SOCKS5 出口和 Xray 入站生成标准 V2rayN 节点。当前仓库没有这套服务端运行组件，也没有可供部署的 VPS，因此**当前不会生成或发布所谓的 V2rayN 家宽订阅**。

`residential/output/` 和 GitHub Actions artifact 只保存候选、隧道验证及质量报告，不是可导入订阅。

## 已移除的不可用来源/输出

- Sentinel / SentNodes：依赖未确认免费的 dVPN 会话，且公开 `remote_addrs` 不是最终隧道出口；已从自动流程移除。
- Nym：节点探测使用 Nym 自身 WireGuard/dVPN 机制，不是 V2rayN 原生节点配置；没有可独立导入 V2rayN 的配置链路，已从自动流程移除。
- Mysterium：公开接口只提供服务提案统计，不提供可用的实际出口 IP；已移除。
- OpenVPN trial subscription：生成的是 `.ovpn` 配置，不兼容 V2rayN 的常规代理订阅格式；已移除。

## 工作流

- `.github/workflows/residential-candidates.yml`：每日收集 VPN Gate 候选并补充 ASN/OpenASN 信息。
- `.github/workflows/vpngate-tunnel-probe.yml`：批量执行一次性 OpenVPN 隧道测试并保存结果。
- `.github/workflows/residential-quality.yml`：只评估已有授权隧道测试质量，不会把质量合格自动升级为家宽。
- `.github/workflows/residential-publish.yml`：构建独立研究 artifact，不生成 V2rayN 订阅。

## 重要边界

VPN Gate 志愿者中继可能来自家庭、校园、企业、移动网络或机房。ASN 分类、主机名和单次隧道成功都不能单独证明家庭宽带。任何后续订阅都必须先具备可运行的服务端桥接、标准客户端配置、实际出口一致性验证和独立住宅证据；否则不发布。
