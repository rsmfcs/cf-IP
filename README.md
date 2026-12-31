# CF-IP

面向中国大陆网络的 Cloudflare IPv4 / IPv6 优选订阅。以中国移动网络为主要验证方向，并分别检测中国联通、中国电信。订阅只收录经过本项目实际检测的合格地址。

## 订阅地址

以下订阅均包含 IPv4 和 IPv6：

| 运营商 | 收录条件 | 订阅 |
|---|---|---|
| 中国移动 | 移动线路检测合格 | [china-cm.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-cm.txt) |
| 中国联通 | 联通线路检测合格 | [china-cu.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-cu.txt) |
| 中国电信 | 电信线路检测合格 | [china-ct.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-ct.txt) |
| 移动 + 联通 | 两家运营商均检测合格 | [china-cu-cm.txt](https://raw.githubusercontent.com/rsmfcs/cf-IP/main/china-cu-cm.txt) |

`all.txt` 是中国移动主订阅的兼容别名。订阅数量按实际检测结果生成，不为凑数放宽标准。

## 检测规则

- **本地移动样本优先：** 用户提供的本地 IPv4 / IPv6 测速数据来自中国移动网络，可提高候选优先级，但不会自动入选，也不能代替联通或电信的检测。
- **IPv4、IPv6 分开检测：** 两种地址族分别验证连接质量和稳定性。
- **运营商证据独立：** 移动、联通、电信分别判断；一个运营商通过，不代表其他运营商也通过。
- **香港单独核验：** 香港候选必须由对应大陆运营商实际观测到 Cloudflare HKG 节点，才能进入该运营商的香港列表。其他地区 POP 或香港探针结果不能替代大陆线路证据。
- **不合格不发布：** 探针不足、证据过期或质量不达标时，不进入对应订阅。

Cloudflare 使用 Anycast，同一 IP 在不同运营商、地区和时间可能连接到不同 POP。检测结果不代表全国所有地区和用户的实际体验。

## 自动更新

- 正式扫描每 4 小时触发一次；另有 20 分钟后的备用触发。
- Watchdog 每 15 分钟检查结果是否过期；超过 4 小时 15 分钟且没有其他扫描运行时，才会尝试补跑。
- 正式扫描包含候选发现、IPv4 / IPv6 检测、运营商验证和订阅发布。
- 扫描任务有重复运行保护；已有任务排队或运行时，不会再启动第二轮。
- 结果发布后会记录完成状态，供 Watchdog 判断下一轮是否需要补跑。

手动运行：进入 GitHub 仓库 **Actions**，选择 **Update Cloudflare IPs (IPv4 + IPv6 China verified)**，点击 **Run workflow**。只有在确认没有扫描任务运行时，才建议使用 `force` 强制触发。

## 结果查看

- `output/summary.json`：最近一轮扫描摘要。
- `output/scan-state.json`：最近一次正式扫描完成时间及运行标识。
- `output/ipv4/`、`output/ipv6/`：分地址族检测结果。
- `output/china-probe/`：大陆运营商探测记录。
- `output/multiregion/`：多地区候选发现和探测记录。

判断扫描是否真正完成，应同时检查 Actions 正式扫描任务、`scan-state.json` 的完成时间和结果提交。Watchdog 检查成功或扫描任务被重复保护跳过，都不代表产生了新一轮结果。

## 使用说明

将上方对应运营商的 Raw 订阅地址添加到支持 URL 订阅的客户端，并按需设置客户端更新频率。

候选来源和外部探针只用于发现、测量，不代表可用结论。结果会受到探针位置、运营商路由、Globalping 可用探针和 Cloudflare Anycast 调度影响；项目不保证所有地区、时段和网络都获得相同表现。
