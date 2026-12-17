# Cloudflare-IP-Auto V4.0（中国大陆运营商分组双栈订阅）

项目面向中国大陆用户。IPv4 与 IPv6 分别检测、分别验证，最终按运营商合并为四份双栈订阅。主扫描每 4 小时运行一次；GitHub Actions 内部 Watchdog 每 15 分钟检查一次结果是否超时，必要时自动补跑。

## 自动更新

- 主扫描：UTC 03:17、07:17、11:17、15:17、19:17、23:17；对应北京时间 11:17、15:17、19:17、23:17、次日 03:17、07:17，每 4 小时一次。
- 自动补偿：Watchdog 每 15 分钟运行一次，检查 `output/summary.json` 最近一次发布；若结果已超过 4 小时 30 分钟且主工作流没有正在运行，就通过 `workflow_dispatch` 自动补跑。主扫描正常完成时，Watchdog 只做检查，不重复扫描。
- Watchdog 仅使用仓库自带的 `GITHUB_TOKEN` 和 `actions: write` 权限，不需要 Cloudflare、额外账号或额外密钥。
- Cloudflare IP 网段优先从官方公开 API `https://api.cloudflare.com/client/v4/ips` 获取，并分别解析 `ipv4_cidrs`、`ipv6_cidrs`；API 暂时不可用时回退到官方 IPv4/IPv6 文本列表。之前扫描失败的直接原因是旧文本接口返回 HTTP 403，已改为官方 JSON API 优先。
- CF-IP 主扫描与 EPG 的北京时间 02:17、08:17、14:17、20:17 错开，至少间隔 1 小时。
- 可在仓库 **Actions → Update Cloudflare IPs (IPv4 + IPv6 China verified) → Run workflow** 手动运行，输入项默认保持 `manual`。
- 工作流先运行测试，测试通过后执行扫描并更新订阅。
- 定时任务在默认分支 `main` 上运行；GitHub Actions 可能因排队略有延迟。

## IPv4 候选来源补充

- IPv4 在 Cloudflare 官方网段采样之外，增加 WeTest 微测网优选 IPv4 页面作为补充候选来源。
- WeTest 页面地址：`https://www.wetest.vip/page/cloudflare/address_v4.html`。抓取失败、页面结构变化或返回空列表时，只记录来源错误，不影响官方网段扫描。
- WeTest 地址必须先通过 Cloudflare 官方 IPv4 CIDR 成员校验；不属于官方网段的地址直接丢弃。通过后仍只是候选种子，必须经过现有 TCP、TLS、HTTP、稳定性复测、下载测速及中国大陆运营商验证。
- WeTest 与官方网段候选去重；补充地址占用现有候选总上限，不额外放大每轮扫描规模。候选来源统计写入 `output/summary.json`，包括候选数、HTTP 初筛通过数、进入稳定性复测数、稳定性通过数及 CU+CM 合格数。
- WeTest 页面显示的运营商、延迟、速度和数据中心信息仅作为来源参考，不作为本项目的合格证明；地区订阅标签继续以中国大陆探针观测到的 Cloudflare colo 结果为准。

## IPv4 候选来源补充（CFnew）

- 增加 byJoey/cfnew-panel 的 preferred-catalog IPv4 地址作为候选种子，并保留上游 colo 提示用于探测排队。
- 来源：`https://raw.githubusercontent.com/byJoey/cfnew-panel/preferred-data/preferred-catalog.json` 的 `defaultIpv4` 字段。
- 上游地址先经过 Cloudflare 官方 IPv4 CIDR 校验；不在官方网段内的地址直接拒绝。colo/运营商信息只用于候选排序，不代表本项目实测合格。
- CFnew 来源失败时仅记录错误，不影响官方网段扫描和 WeTest 来源。

## IPv6 候选来源补充\n\n- 增加 byJoey/cfnew-panel 发布的 preferred-catalog IPv6 地址作为候选发现来源，并保留其运营商/colo 提示用于探测排序。来源项目：[byJoey/cfnew-panel](https://github.com/byJoey/cfnew-panel)。这些数据仅作候选，不代表本项目实测结果，也不绕过 Cloudflare 官方网段校验及中国大陆移动、联通双网准入。\n\n## 国内运营商验证规则

- 电信（CT）、联通（CU）、移动（CM）分别独立判断是否合格。
- 某运营商至少需要 2 个不同的中国大陆探针 HTTPS 验证成功，且该运营商 TCP RTT 中位数不超过 300 ms。
- IPv4 和 IPv6 分别进行国内探测，不能用 IPv4 的测试结果替代 IPv6，反之亦然。
- 某个运营商的订阅只收录通过该运营商验证的地址；联通+移动综合订阅只收录同时通过 CU 和 CM 的地址，不要求电信也通过。
- 同一 IP 可以同时出现在多份订阅中。订阅不按固定 20/50/100/200 数量截断，实际有多少合格地址就发布多少。
- 探针不足、数据过期或测试失败的 IP 不进入相应订阅。某轮没有合格地址时，对应订阅清空，不沿用未经本轮有效验证的旧地址。

## 四份正式订阅（IPv4 + IPv6）

| 订阅 | 准入条件 | Raw 地址 |
|---|---|---|
| 中国电信 | CT 单网合格 | [china-ct.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-ct.txt) |
| 中国联通 | CU 单网合格 | [china-cu.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-cu.txt) |
| 中国移动 | CM 单网合格 | [china-cm.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-cm.txt) |
| 联通 + 移动 | CU、CM 同时合格 | [china-cu-cm.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-cu-cm.txt) |

四份文件均同时包含通过对应门槛的 IPv4 和 IPv6。IPv6 节点使用标准方括号格式，例如 `[2606:4700::1]:443#美国`。

## 检测与数据说明

- IPv4：从 Cloudflare 官方 IPv4 网段采样；`104.16.0.0/13`、`104.24.0.0/14`、`172.64.0.0/13` 三个优先网段每段抽样 300 个，其余网段继续常规抽样，全部受 `max_candidates_per_family` 总候选上限约束。通过 TCP/TLS/HTTP 初筛后，每个优先网段最多保留 30 个候选进入稳定性复测，并保留通过初筛的 8 个精确种子地址；这些候选不再被 GeoIP 地区筛选提前剔除。`custom_ipv4` 当前包含 8 个 CFData-WEB 导入地址（用户本机测速反馈每个地址下载速度均不低于 0.5 MB/s），精确种子和优先网段候选优先占用最多 50 个下载测速名额，其余通过稳定性复测的候选按初步评分补足名额；因此并非每个候选每轮都会执行下载测速。下载测速只参与评分，不替代国内线路验证。中国大陆探测队列按“8 个精确种子 → 三个优先网段 → 普通候选”排序，并优先轮测尚无近期记录或最久未测的地址。Globalping 额度动态分配：IPv4 先为 IPv6 预留最多 4 个完整测量名额（每个 IP 6 credits）和 2 credits 安全余量，剩余额度供 IPv4 使用；IPv6 再使用其预留额度内实际可用的名额；额度不足或额度查询失败时不绕过验证门槛，只使用 7 天内有效的历史探测记录。所有候选仍须满足 TCP 443、TLS、HTTP、稳定性和中国大陆运营商准入标准；额外候选不会因本机测速、CFData-WEB 的地区或丢包标记直接进入订阅。
- IPv6：汇总 HostMonit、WeTest、4ce、联通 Termux、BestCFip、CMLiu 和上轮已通过 CU+CM 的历史地址；每个来源独立失败隔离、去重，并通过 Cloudflare 官方 IPv6 CIDR 清单校验。HostMonit 的 NETCUP 欧洲节点数据排除。候选最多保留 500 个，历史合格地址优先进入复测队列，同时保留新来源探索名额。所有候选仍需通过 Globalping 国内 IPv6 探测；历史资格和来源运营商标签均不绕过本轮/7天有效期的双网准入规则。
- GeoIP 仅用于订阅中的地区文字标注，不代表每位用户实际连接到的 Cloudflare 边缘机房。
- Globalping 每轮探针分配受公共额度、Token 额度和探针在线情况影响；不满足验证门槛时宁可不发布。

## 六个地区观察列表

项目按中国大陆探针实际观测到的 Cloudflare colo 输出六个地区文件：香港、台湾、日本、韩国、新加坡和美国。IPv4 与 IPv6 分开生成：

| 地区 | IPv4 文件 | IPv6 文件 |
|---|---|---|
| 香港 | `output/ipv4/regions/hk.txt` | `output/ipv6/regions/hk.txt` |
| 台湾 | `output/ipv4/regions/tw.txt` | `output/ipv6/regions/tw.txt` |
| 日本 | `output/ipv4/regions/jp.txt` | `output/ipv6/regions/jp.txt` |
| 韩国 | `output/ipv4/regions/kr.txt` | `output/ipv6/regions/kr.txt` |
| 新加坡 | `output/ipv4/regions/sg.txt` | `output/ipv6/regions/sg.txt` |
| 美国 | `output/ipv4/regions/us.txt` | `output/ipv6/regions/us.txt` |

- 地区证据必须来自至少两个不同的中国大陆探针观测到对应 Cloudflare colo；GeoIP 国家标签和上游地区标签不能代替实测。
- Cloudflare 使用 Anycast，同一 IP 可能被不同地区的中国大陆探针路由到不同边缘机房。因此，同一 IP 在满足证据门槛时可以同时出现在多个地区文件，地区文件显示各自实际观察到的 colo。
- 每个地区文件仍要求该地址通过本项目的中国移动、联通双网准入。当前没有足够观测的地区会保留空文件，不用其它国家节点填充冒充。

## 其他文件

- `all.txt`：联通+移动双网订阅的兼容别名，与 `china-cu-cm.txt` 内容相同。
- `fast.txt`、`stable.txt`：仅 IPv4 的辅助测速列表，不属于四份正式双栈订阅。
- `output/summary.json`：最近一次扫描时间、候选数量、各运营商合格数量和运行状态。
- `output/ipv4/all.json`、`all.csv`：完整 IPv4 检测数据。
- `output/ipv6/source.json`、`source.txt`：IPv6 候选来源诊断数据，未经验证，不是订阅。
- `output/ipv6/all.json`：完整 IPv6 国内探测结果。
- `output/china-probe/history.json`、`ipv6-history.json`：IPv4、IPv6 独立的国内探测历史。

## 使用方法

1. 选择上方与你的运营商对应的 Raw 订阅地址。
2. 在支持 URL 订阅的客户端中添加。
3. 客户端更新间隔自行设置；仓库每 4 小时生成新数据；若主任务漏触发，Watchdog 会每 15 分钟检查并自动补跑。

## 注意

Cloudflare Anycast 的路由会随时间和地区变化。测试结果是本轮探针环境下的实测结果，不保证所有省份、地区和网络线路的体验完全一致。

## 独立多区域发现引擎（实验阶段）

本模块与主扫描流程隔离，不读取 `776771.xyz`，也不会自动把候选地址加入正式运营商订阅。

- 工作流：`.github/workflows/multiregion.yml`，每 6 小时运行一次，另支持 Actions 手动触发；候选池固定保留 14 天，逐轮轮测，避免每天更换样本导致长期覆盖不足。
- Cloudflare 候选引擎：`src/multiregion.py` 从 Cloudflare AS13335 的全球 BGP 起源路由中发现 IPv4/IPv6 前缀，路由观测由 RouteViews 与 RIPE RIS 两套系统提供；IP 地址由本项目在前缀内部自行抽样生成，不读取 CFnew、WeTest 或其他优选 IP/订阅列表。本地再通过 TCP、证书校验 TLS 和 `/cdn-cgi/trace` HTTP 初筛。
- 多区域验证：当前阶段使用 Globalping 的区域探针作为测量执行器（它只提供探测位置，不提供候选 IP）；下一阶段将以自建六地区探针替换。对初筛候选经候选 IP 请求 `https://www.cloudflare.com/cdn-cgi/trace`，必须返回 HTTP 200 并解析到 Cloudflare `colo`，且 `colo` 对应的实际国家/地区与探针地区一致，才进入该地区列表；同一 Anycast IP 可以在不同探针地区返回不同 `colo`，因此可能进入多个地区。
- Globalping 配额：优先使用仓库已有 `GLOBALPING_API_TOKEN`，为主扫描预留 216 次测试；Token 配额不足或限额接口拒绝时尝试独立匿名额度，并限制每轮最多 12 个候选（每个候选在六个地区各由两个独立探针测试）。每轮至少一半名额用于 IPv6，且每个地址族保留部分本地初筛未通过的探索名额；已测地址、候选池和结果缓存保留 14 天，逐轮覆盖固定候选池。
- 地区文件位于 `output/multiregion/`：`hk.txt`、`tw.txt`、`jp.txt`、`kr.txt`、`sg.txt`、`us.txt` 是可直接使用的合并 IP:port 列表；另有 `*-ipv4-candidates.txt`、`*-ipv6-candidates.txt` 分家族列表。每行的地区探针 Cloudflare `colo`、HTTPS 请求耗时和本地 TLS 状态，以及探针 ASN/网络，统一保存在 `regional-details.json`。这些文件按探针地区与实际 `colo` 双重核验分类，不再用 GeoIP 国家代码冒充实际边缘位置。GeoIP 结果单独保存在 `output/multiregion/geoip/`。
- 公共节点引擎：`src/public_node_scanner.py`，从 Kamaji 六地区公开节点库解析 VLESS/VMess 的 TLS 或明文 WebSocket 配置，提取服务器地址、SNI、Host 和路径，执行真实 WebSocket Upgrade 校验；只对 TLS 443 的本地合格节点做 Cloudflare 下载测速。Globalping 配额优先留给 Cloudflare 六地区候选扫描。
- 公开节点地区备注仅是来源标签，不能证明真实机房位置；其结果与 Cloudflare IP 多区域探测分开保存。
- 所有输出均为发现阶段候选。Globalping HTTPS trace 成功不等同于代理 WebSocket 成功，更不等同于中国大陆线路质量或运营商正式准入；正式订阅仍必须通过现有中国大陆多探针、移动/联通/电信验证门槛，不得因候选数量不足而降低标准。
- 六地区 Cloudflare 候选 IP 不依赖任何第三方优选 IP 列表；候选地址由本项目根据 AS13335 的 BGP 路由前缀自行生成。RouteViews 与 RIPE RIS 在当前阶段仅提供原始路由观测数据，Globalping 仅提供区域测量探针。若要做到连测量基础设施也完全自主，仍需在六个地区部署自有探针节点。没有证据证明本项目已查明 776771.xyz 的私有上游数据源。
