# 专属汉化迭代记录

## 2026-12-19 · C 版 Apple 登录恢复

原机确认使用 [C 版 Google 直连](https://xujk555444.github.io/limbus-story-112/?install=compat) 后，Apple 授权后点 START 不再要求反复登录。保持这份已验证模块，停用旧 A.1、V2.1 及其他同类重写。原账号等级、角色、重开留存及本轮游戏内排版没有单独反馈。现有结果不足以归因到某一个域名或运营商。

12 月 18 日 [22:01](https://github.com/xujk555444/limbus-story-112/actions/runs/50310732350)、次日 [03:01](https://github.com/xujk555444/limbus-story-112/actions/runs/50366780866) 和 [06:53](https://github.com/xujk555444/limbus-story-112/actions/runs/50405470474) 三轮定时检查通过。每轮执行 53 项测试和 90 个样本核对。03:01 跨日巡检首次回读即通过，8 个站点文件的大小和指纹、2,498 份资源与清单相符。三份稳定备份可用，未重复发布。

本地检查器获取 Google 地址清单时改用与服务端核验相同的 Google 根证书，遇到重定向或证书异常会提前停止。三个专项用例和当前网络的公开接口复验通过。未发送登录凭据，未更改站点与手机模块。

## 2026-12-18 · 基线与问题

本轮从本地 `b181842` 开始，线上源码核对基线为 `5d0e6f1`。手机模块继续用 V2.1，版本号与后台分开。保留原有深色、琥珀色界面和文字风格。以下日期采用北京时间。

### 真实资源

从[上游 iOS 正式版 v1.121.1-2026121701](https://github.com/ghcruise/LimbusCompany-IOS-Localization/releases/tag/v1.121.1)读取清单和压缩包，分别核对发布者给出的 SHA-256。线上五份文件均已读回，安装页来源标识为 `8dcf88c1305c7ff91f3c0fe8`。本地原逻辑重建的清单与 ZIP 和线上文件逐字节相同。

| 核对项 | 结果 |
|---|---|
| 资源文件 | 共 2,498 份，调整 1,037 份，其他 1,461 份原样保留 |
| 正文 | 71,578 条，含汉字 68,738 条，其中 67,465 条放大，字号覆盖率 98.15% |
| 放大比例 | 112% 共 57,148 条，108% 共 8,145 条，104% 共 2,172 条 |
| 保持原排版 | 超长 1,066 条、手动换行 71 条、注音 132 条、已有字号 4 条 |
| 与仓库首次快照相比 | 70 个文件中 94 条正文有变化。仅 `JP_P11018.json` 的 id 2 从 104% 回到原字号，宽度由 52 增至 57，超过 54 的上限 |

字号统计涵盖资源中的文本字段，不代表汉化完成度或游戏实际展示条数。`StoryData/JP_S1002A.json` 的 94 条中有 90 条含假名，上游与原快照均有这一现象。仅凭文件存在无法确定游戏会调用。保留原文，不从编号相似的章节搬用译文。

### 独立审查

- 使用体验：首装缺少 HTTPS 解密入口与路由选择，旧安装页提示已装用户更新，手动入口过深，历史 `#setup` 仍会生成过期的工作流。两张二维码目标及四份模块内容一致。
- 剧情保护：现有 90 个选项未改动，但在模拟的嵌套选项结构中，构建和审计会同时放行误改。含假名的成段文本也未提示。
- 持续更新：发现定时流程可能绕过测试、未确认的恢复可能被推送覆盖、单个受损备份阻塞其他恢复、未完成上传妨碍重试，以及限流后重复请求等情况。

### 第一轮 · 剧情与性能

- 选项文件整份按字节保护，嵌套字段会进入待复核列表。复现了重算清单后选项仍能被误改的情况，已补回归测试。
- 假名检测只忽略注音标签属性，保留尖括号中的对白。前一版试验误把 3 句当成标记，现已修正。全包只有 `JP_S1002A.json` 达到提示阈值，88/94 条各有至少 3 个假名。零协会 [2026121801 发行包](https://github.com/LocalizeLimbusCompany/LocalizeLimbusCompany/releases/tag/2026121801)未见对应同名中文稿。继续留意上游和真机证据，当前不替换。
- 短句免逐字符扫描，审计正则预编译，混排保留顺序加法。用同一上游全包对照 `b181842` 交替各测 3 次，构建中位数 1,903.6 → 1,856.0 ms，审计 1,498.0 → 1,396.6 ms。每次清单和 ZIP 均与线上一致。这组时间只代表本机处理，随后修正的假名计数也已用整包复核。

### 第二轮 · 安装与交付

- 已移除过期的工作流生成页。手动添加入口在 320 × 568 的首屏可见。复制被拒时选中全部地址，脚本关闭时仍可手动复制。增加首装步骤、路由选择、恢复和版本说明。发布页显示随该次构建写入的资源包版本，回退时随备份恢复。
- 配置步骤核对了[原作者说明](https://github.com/ghcruise/LimbusCompany-IOS-Localization#使用方法)、[小火箭路由说明](https://github.com/LOWERTOP/Shadowrocket#全局路由)与 Apple 的[描述文件](https://support.apple.com/zh-cn/102400)和[证书信任](https://support.apple.com/zh-cn/102390)说明。未在手机安装证书或改动解密范围。
- WebKit 及 Chromium 各测 6 种视口 × 2 档文字大小（100%、200%）。24 组均无横向溢出，主要触控目标高度至少 50 CSS 像素。模拟复制成功、拒绝、无脚本及旧入口访问均通过。浏览器模拟无法证明 iOS 原生唤起、游戏登录或字体实际渲染。
- 两个二维码按 100%、50%、25% 尺寸离线解码，分别指向安装页与小火箭直达链接。模块 SHA-256 为 `0a7a13ead7a7acb1f4cd3b0fee3c8f6476b4f06e53da5bb3e0d57b374da940e4`，两份仓库模块、交付模块、ZIP 内模块以及线上模块一致。已用新说明重新打包。

**复验安装页**　仅在本机使用。从仓库目录运行 `python -B -m http.server 18764 --bind 127.0.0.1`。另开终端，从仓库外的截图输出目录运行以下命令；按需将 webkit 改为 chrome。Playwright CLI 和相应内核只用于界面复验，构建与发布不依赖它们。检查结束后停止临时 HTTP 服务。

```shell
playwright-cli --session story-qa open http://127.0.0.1:18764/ --browser webkit --device "iPhone 13"
playwright-cli --session story-qa run-code --filename=../../github-pages/qa/installer.js
playwright-cli --session story-qa close
```

### 第三轮 · 发布与恢复

- [08:49 的定时任务](https://github.com/xujk555444/limbus-story-112/actions/runs/50195766401)因查询上游时遇到 HTTP 403 限流失败，未进入发布。现在只向固定的 GitHub 发行元数据接口附加工作流凭据，禁止重定向转发。403/429 本轮不重试，断流可重试。上游不可用时仍执行当天到期的独立巡检，避免重复查询。
- 定时流程先跑单版校验。用独立目录故意损坏模块，工作流命令以非零状态退出，未生成站点。换回原文件后，Python 3.14 通过 45 项测试与 90 份重建样本校验。工作流通过 actionlint 1.7.7。
- 回退待确认时，普通推送先复核或重发该恢复包。五个文件完全相同的普通推送仅在实际回读通过后跳过部署。手动 `sync` 保留强制重发能力。
- 备份的版本、上游来源、安装页指纹都要与归档内报告一致。一份缺失不影响其他编号恢复，轮换时优先保留可用的不同来源，空位保留暂时未列出的记录。对中断上传，只重试清理该次同名、零字节、状态为 `starter` 且未被引用的占位文件。
- 隔离演练以旧版 2,495 份资源和新版 2,498 份资源为输入，沿用真实构建、存档、解包和本机 HTTP 回读，云端写入全部模拟。新清单配旧 ZIP 被拦截，稳定记录未改变；纠正 ZIP 后复核成功。同版推送跳过部署。回退过程中插入普通推送仍能恢复并锁定，`sync` 后恢复新版且保留两份独立备份。候选站点与当时线上版本仅安装页不同。

### 第四轮 · 跨环境重建

用来源标识 `2f11d7618f51f8f93735f229` 对应的真实首发原包复现。Windows 下 Python 3.13.5 搭配 zlib 1.3.1 生成 7,038,730 字节，另一个 Python 3.14.0 环境搭配 zlib-ng 生成 7,057,108 字节。清单和 2,495 个解压文件完全相同，旧逻辑却拒绝第二个包。

现先校验原始 ZIP 的固定 SHA-256，只有首发版且逐文件比对成功才复用原档。两个环境最终都与验收包逐字节一致。即使清单的换行归一化哈希相同，挪动一个回车符也会被额外的 SHA-256 比较拦截。普通版本和线上回读规则不变。

### 线上复验与后续维护

[第 19 次运行](https://github.com/xujk555444/limbus-story-112/actions/runs/50209884019)在 10:30 部署 `c04e2ee`，45 项测试通过。云端 90 文件同样本的构建中位时间为 70.50 → 64.67 ms，审计为 68.76 → 60.34 ms，ZIP 仍为 301,805 字节。回读一次通过，三份备份均可用，未锁定，无待确认候选。本机独立核对首页、扫码地址及五个固定文件，全部匹配。

日志同时提示发布链中两个旧动作依赖 Node.js 20。已核对 [upload-pages-artifact v5](https://github.com/actions/upload-pages-artifact/releases/tag/v5.0.0) 和 [deploy-pages v5](https://github.com/actions/deploy-pages/releases/tag/v5.0.0) 的输入及运行时，更新这两个动作，保留原站点目录、权限、定时频率与校验规则。

- [14:16 推送](https://github.com/xujk555444/limbus-story-112/actions/runs/50238616210)的 `4988385` 通过 47 项测试，线上五份文件均匹配，跳过重复部署。
- [14:18 同版同步](https://github.com/xujk555444/limbus-story-112/actions/runs/50238734592)通过 47 项测试，两个 v5 动作实际执行成功，首次回读通过。三份稳定备份和状态均未变。Node.js 20 警告消失，部署组件仍有一条 `punycode` 弃用提示。
- [14:45 定时检查](https://github.com/xujk555444/limbus-story-112/actions/runs/50242523003)由 `schedule` 触发。47 项测试与 90 份重建样本通过，原版模块规则和上游版本均未变化，跳过发布。

### 第五轮 · 三份真实备份的恢复演练

只读下载三份云端归档，核对完整 SHA-256、五份文件、报告及各自原包。在临时目录用本机 HTTP 服务回读，云端写入由测试替身接管。按顺序恢复 `v1.121.1-2026121701`、`v1.121.1-20261217`、`v1.121.0-2026121101`，分别核对 2,498、2,498、2,495 份资源。锁定期间定时检查没有升级。最后模拟 `sync`，在 Python 3.13.5 和 zlib 1.3.1 下重现当前站点全部字节和当前备份指纹，解除锁定，保留三个不同上游版本。线上没有执行回退。

在 Windows 重新封装同一份报告和同一组文件时，三版整站 ZIP 的中央目录各有 6 个字节与原档不同。原因是每个条目记录的创建系统跟着主机变化。回归用例先复现失败，再固定为现有云端的 Unix 标识。三份归档在 Windows 实机和模拟 Linux 默认值下均重现原 SHA-256，解包时仍要求完整指纹一致。

Python 3.14.0 配套的 zlib-ng 也能原样重封三份备份。若从上游重新压缩本轮语言包，大小为 7,066,046 字节，云端为 7,047,580 字节，清单与 2,498 个解压文件逐字节相同。精确恢复用已验证整站原档，常规新版本独立构建并按该次发布的完整指纹回读。

手机验收优先核对一次从 Safari 跳转、重新应用配置、日语资源更新和长对白换行。没有真机证据前不调整字号阈值。

### 第六轮 · 小火箭 Apple 登录直连对照

[19:13 第 23 次运行](https://github.com/xujk555444/limbus-story-112/actions/runs/50283385103)已验证备份修复和补强用例。48 项测试、90 份样本和五份文件回读通过，保留三份稳定备份，跳过重复部署。

针对点 Apple 登录后返回登录界面的问题，复核了前两天的 V2.1 归档、当前线上两个别名和[原作者直连配置](https://github.com/ghcruise/LimbusCompany-IOS-Localization/blob/c54c95eb794bb32cab3375a3d1b053d1961e33b3/LimbusCompanyIOSLocalization-direct.module)。旧大字模块未变，登录转发和 IP 优选与原直连相同。其他网络组合能登录，尚不能锁定故障发生在哪一段。参照 [Apple 网络要求](https://support.apple.com/zh-cn/101555)，不对 Apple 认证请求解密或重写。

- [A 版](LimbusStory-Direct-Apple.module)让游戏接口和资源域名按当前配置解析，Apple 账户和游戏域名走直连，保留原版已有的两个 Google 域名映射和转发。
- [B 版](LimbusStory-Direct-Native.module)同样无节点直连，取消域名映射及登录转发，仅解密游戏 CDN。只在 A 版仍无法登录时单独对照。
- 两版只将游戏 CDN 路径中的清单和语言包重定向到现有大字版站点，保留原 V2.1 下载地址及五文件备份格式。两版各用独立的模块文件，禁止同时启用。见[切换与恢复步骤](installer/Apple登录直连说明.txt)。

本机仅验证了规则、下载物和部分公开域名的 TLS 连通性，未发起真实账户请求。电脑的域名连通性不能代表手机。后续在同一台手机、同一网络下对照，分别记录是否进入大厅、重启是否保留登录、剧情是否仍有大字。

[独立模块发布](https://github.com/xujk555444/limbus-story-112/actions/runs/50287245767)通过 49 项检查。两份二维码下载物与 ZIP 内模块及版本库逐字节相同。A 版的 Google 转发限定原有两个完整 HTTPS 主机，防止误匹配相似域名。

小火箭一键安装入口为 [A 版](https://xujk555444.github.io/limbus-story-112/?install=apple)、[B 版](https://xujk555444.github.io/limbus-story-112/?install=native) 和原有 [V2.1](https://xujk555444.github.io/limbus-story-112/?install=1)。在 WebKit 和 Chromium 预览中，仅将调用外部应用的最后一步替换为记录地址。三种入口的唤起地址、手动按钮、复制地址均与所选版本一致，未知参数不触发安装。iOS 是否允许跳转以真机为准。

### 第七轮 · 补齐应用认证域名直连

[一键安装页部署](https://github.com/xujk555444/limbus-story-112/actions/runs/50288272773)已通过 49 项测试和线上回读。原 A、原 B 和停用汉化时都出现 Apple 登录循环。真机的 Apple 账户主机命中直连，随后 `www.googleapis.com` 落到了主配置的 `DOMAIN-KEYWORD,google,PROXY`。这是确定存在的规则缺口。游客进入游戏无法证明原账号已恢复。

[Firebase iOS SDK 的默认主机](https://github.com/firebase/firebase-ios-sdk/blob/12a51c1063b069820d4b28942d4bf436aa642204/FirebaseAuth/Sources/Swift/Backend/IdentityToolkitRequest.swift)包括 `www.googleapis.com`，与独立的令牌刷新域名不同。A.1 和 B.1 增加这一精确域名的直连规则，保留原有安装链接和其他域名策略。检查两个身份服务域名都不会被解密或转发。后续以设备新记录的匹配结果、原账号进度及重开后的登录状态验收。

### 第八轮 · 小火箭下载超时与 TLS 错误

[认证分流修复](https://github.com/xujk555444/limbus-story-112/actions/runs/50293286297)通过 50 项测试。电脑能从 GitHub Raw 下载到两个新版本，手机导入时报告超时和 TLS 错误，不能认定新规则已经生效。

将 A.1 和 B.1 的下载地址改到 V2.1 已使用的 Pages 域名。保留一键安装参数，增加 Safari 直接保存的后备入口。新备份和线上校验从五份扩展到七份文件，旧包按原布局恢复。原有两个 V2.1 模块、清单和语言包不因本次更换入口而变更。恢复历史站点时，早于本轮的站点归档不含 A/B 文件。

### 第九轮 · Google 官方服务直连

[同站下载部署](https://github.com/xujk555444/limbus-story-112/actions/runs/50295795369)通过 52 项测试和 7 份文件回读。手机确认安装成功，Google 主机已命中 DIRECT，Apple 授权后点 START 仍需重新登录。直连规则不能证明认证服务可达。

对照[原作者历史规则](https://github.com/ghcruise/LimbusCompany-IOS-Localization/commit/f4007426b978dca0d1bf253ccdc924f3c4931250)，排除原先不属于 Google 的第三方 IP。当前 A.1 及原 V2.1 仍有第三方转发，建议停用。详见 [Firebase 刷新令牌接口](https://firebase.google.com/docs/reference/rest/auth)。

[C 版](https://xujk555444.github.io/limbus-story-112/?install=compat)沿用 B.1 的 CDN 解密范围。仅 www.googleapis.com 和 securetoken.googleapis.com 指定 Google 地址，保留主机名及 TLS 验证。参考[历史 Google API 域名解析](https://medium.com/google-cloud/stackdriver-resiliency-and-proxies-132602747801)后，按 [Google 发布的服务地址计算方法](https://docs.cloud.google.com/vpc/docs/configure-private-google-access)验证 74.125.140.95 属于 Google 公布的地址段且不属于云客户网段。只信任 Google Trust Services 根证书时，公开 OAuth 密钥和 Firebase 公钥接口返回有效 JSON，刷新域名通过 TLS 验证。未提交登录凭据。网络可达性有地区和时间差异，以原机登录、进度及重开留存为准。

安装页、二维码、复制地址和离线下载覆盖 C。整站扩展到八个文件。离线能逐字节还原五份及七份布局的历史原包。在线恢复沿用已验证的历史语言包与清单，重新搭配当前安装页和模块，避免把已淘汰的认证规则带回线上。

[C 版线上验收](https://github.com/xujk555444/limbus-story-112/actions/runs/50306231358)在 21:36 通过。53 项测试和 90 个样本通过，构建与审计中位耗时分别变化 +0.8% 和 +0.4%，样本体积不变。首次回读 8 份文件及语言包内 2,498 个文件全部一致，3 份备份可用。A.1、B.1 及两个 V2.1 文件仍为该轮之前的内容。WebKit 和 Chromium 预览均验证了 4 个安装入口及手动下载。

网络复验中发现，实时获取 Google 公开根证书的连接可能提前关闭，导致还未测试认证域名就中止。改为随离线测试保留 4 份 Google 公开根证书并核对 SHA-256 指纹，只在检查器内建立临时信任库，未变更操作系统。运行 `python -B -X utf8 check_direct.py` 可复查 Google 公布地址范围、两个域名的证书以及公开密钥接口响应。无需用户登录，不向游戏发送请求。
