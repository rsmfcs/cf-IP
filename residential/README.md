# 全球志愿者出口候选采集（实验模块）

本目录与 `cf-IP` 的 Cloudflare IP 扫描、筛选和订阅完全隔离。当前仅实现 VPN Gate 公共 API 的元数据采集，不建立 VPN 隧道、不保存 OpenVPN 配置，也不把志愿者节点直接认定为家庭宽带。

## 数据源

- VPN Gate 官方 API：<https://www.vpngate.net/api/iphone/>
- 上游性质：全球志愿者运营的公共 VPN 中继。志愿者网络可能是家庭宽带，也可能是校园、企业、移动网络或数据中心。
- 当前明确排除规则：主机名以 `public-vpn-` 开头，以及 IPv4 `219.100.37.0/24`。这只是已知官方节点排除规则，不构成完整的住宅真实性识别。

## ASN 归属补充\n\n采集完成后，工作流会使用 Team Cymru 的 BGP 起源映射补充 ASN、公告前缀、注册机构和 ASN 名称。查询通过 Google Public DNS 的 HTTPS JSON 接口完成，不需要 API Token。参考：<https://www.team-cymru.com/ip-asn-mapping>、<https://dns.google/>。\n\n`network_type_hint` 只是基于 ASN 名称关键词的弱提示，可能为 `hosting_or_cloud_hint`、`mobile_or_wireless_hint`、`fixed_access_isp_hint` 或 `unknown`。它不是运营商官方业务分类，也不等于实际出口接入方式；`residential_status` 始终保持 `unverified`。查询失败会保留原始候选并标记 `asn_lookup_status=error`，不会让整批采集失败。\n\n## 运行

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
