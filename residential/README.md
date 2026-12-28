# 全球志愿者出口候选采集（实验模块）

本目录与 `cf-IP` 的 Cloudflare IP 扫描、筛选和订阅完全隔离。当前仅实现 VPN Gate 公共 API 的元数据采集，不建立 VPN 隧道、不保存 OpenVPN 配置，也不把志愿者节点直接认定为家庭宽带。

## 数据源

- VPN Gate 官方 API：<https://www.vpngate.net/api/iphone/>
- 上游性质：全球志愿者运营的公共 VPN 中继。志愿者网络可能是家庭宽带，也可能是校园、企业、移动网络或数据中心。
- 当前明确排除规则：主机名以 `public-vpn-` 开头，以及 IPv4 `219.100.37.0/24`。这只是已知官方节点排除规则，不构成完整的住宅真实性识别。

## ASN 归属补充\n\n采集完成后，工作流会使用 Team Cymru 的 BGP 起源映射补充 ASN、公告前缀、注册机构和 ASN 名称。查询通过 Google Public DNS 的 HTTPS JSON 接口完成，不需要 API Token。参考：<https://www.team-cymru.com/ip-asn-mapping>、<https://dns.google/>。\n\n`network_type_hint` 只是基于 ASN 名称关键词的弱提示，可能为 `hosting_or_cloud_hint`、`mobile_or_wireless_hint`、`fixed_access_isp_hint` 或 `unknown`。它不是运营商官方业务分类，也不等于实际出口接入方式；`residential_status` 始终保持 `unverified`。查询失败会保留原始候选并标记 `asn_lookup_status=error`，不会让整批采集失败。\n\n## Mysterium 来源审计（仅统计，不导出 IP）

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

PSM 的另一个值得借鉴的点是：必须区分“VPNGate 公共中继节点 IP”和“中继隧道实际出口 IP”。本仓库目前只采集公开目录中的中继元数据，没有建立隧道，因此**尚未验证实际出口 IP**，不能把候选 IP 当成已确认的家宽出口地址。

### Nym residential 节点

Nym 官方住宅 IP 文档引用了一个第三方脚本，用于列出当前被标记为 residential 的 Nym exit nodes：<https://nym.com/docs/operators/residential-ip>。Nym Node Status API 也公开提供 gateway 节点信息，包含节点角色、运行状态和主机信息：<https://nym.com/docs/apis/ns-api>。

但目前脚本原文尚未完成独立审查，Nym 的 residential 分类也主要基于 IP 注册组织和 ASN 归属，而非设备物理位置。因此暂不执行该脚本、不直接导入其结果，也不把 Nym 全量 gateway 列表当作住宅 IP 清单。只有在确认脚本的数据端点、字段含义、许可和更新机制后，才考虑做只读元数据采集。

### 当前来源分级

| 来源 | 是否直接提供 IP | 是否独立于 VPN Gate | 当前处理 |
|---|---:|---:|---|
| VPN Gate 官方志愿者目录 | 是 | 是（基准来源） | 已接入，只保存候选元数据 |
| PSM residential exit | 底层仍是 VPN Gate | 否 | 仅参考筛选和实际出口验证流程 |
| Mysterium Discovery | 否，仅国家/类型计数 | 是 | 已接入统计审计，不生成 IP 清单 |
| Nym residential 节点 | 第三方脚本声称可列出 | 是 | 待审查脚本和 API，不执行、不导入 |
| Nym 全量 Node Status API | 是，公开节点主机信息 | 是 | 不等同住宅清单，不作为住宅来源 |

**验收原则：** 一个来源必须能说明 IP 是什么角色（目录入口还是实际出口）、谁主动公开了它、国家/ASN 如何确定、是否有住宅分类证据、数据是否可重复更新。无法满足这些条件时，只登记为研究来源，不进入候选 IP 池。
