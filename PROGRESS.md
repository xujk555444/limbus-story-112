# 专属汉化迭代记录

**只发布 [C 版 Google 直连](https://xujk555444.github.io/limbus-story-112/?install=compat)。** 已经可以登录就保留当前配置。首次使用见[安装说明](installer/安装说明.txt)，维护与回退见[工程规则](AGENTS.md)。以下时间均为北京时间。

## V2.2C 稳定版

2026 年 12 月 19 日定版。Git 标签 `module-v2.2c-stable` 和原机验收标签 `module-v2.2c-verified` 指向同一个发布提交 [`a77d4a4`](https://github.com/xujk555444/limbus-story-112/commit/a77d4a4e76692bae61cbcf27fe48164287b0552e)。[C 模块](LimbusStory-Direct-Compat.module)的 SHA-256 为 `bc42b58a09d40d63a99068d699d5b09fd67fbd2376b7656b5b0ac52b57dd326a`。本地安装包、整站归档与该提交中的模块逐字节一致。

稳定标签用于找回手机模块。后台继续在 `main` 维护，资源跟随通过检查的 iOS 正式包更新。日常保留手机配置，主地址、安装入口和二维码不变。通用备用仍单独验收。

## 2026-12-19 · 单一通用备用与故障演练

**日常只启用 C 版。** 两份模块可同时保留。Wi-Fi 和手机流量都开「剧情大字（Google 直连）」，关「剧情大字（通用备用）」。两者为同一组域名指定不同地址，每次只开一份。巡检只报告线路状态，不会切换手机配置。主地址、安装页、标准安装 ZIP 和两张通用二维码均保持不变。

旧候选在本机两次完整复测都连续三轮超时。新候选 `216.239.36.174` 来自 `logging.googleapis.com` 的 DNS 应答。使用 [Google 官方方法](https://docs.cloud.google.com/vpc/docs/configure-private-google-access)核对地址范围后，仍以两个原域名验证证书，在 `www.googleapis.com` 上检查公开接口。19:00 至 19:02 本机三轮均通过，耗时分别为 1.925、1.754、3.008 秒。[云端巡检](https://github.com/xujk555444/limbus-story-112/actions/runs/50480370383)也通过。

**原机反馈 11 项通过、2 项待测。** 19:43 确认导入。两种网络下的原账号登录、等级和角色、游玩、完全退出重开留存、切回 C 均通过，保持备用从 Wi-Fi 切到手机流量后也可继续游玩。原机的代理详情只显示域名、端口和直连规则等信息，无法确认两种网络的新连接是否实际使用备用 IP。主地址失效时能否通过备用恢复仍待验证。

本地记录 `../output/通用备用验收/原机验收.json` 中的地址和 SHA-256 标识受检模块。两项「新连接命中备用地址」均为 `null`，校验程序只列出这两项。备用模块 SHA-256 为 `664daf2c03a556b5e384d9ce876ac2e4e123e9a79218b5f4d53554c8870a2493`。

19:14 已核实 GitHub 站内收到[失败提醒演练](https://github.com/xujk555444/limbus-story-112/actions/runs/50480444513)对应的通知，[随后正常巡检](https://github.com/xujk555444/limbus-story-112/actions/runs/50480636237)通过。邮件和手机推送未单独核实。

对照 `275bd29`，本机离线检查通过 81 项测试，90 份样本均逐字节还原。三轮中位数为构建 98.12 → 93.40 毫秒、审计 82.14 → 82.93 毫秒，样本包维持 301,805 字节。Chrome 与 WebKit 各验证 18 组验收表布局、复制与受限回退、导出及读回。表格测试使用临时模拟记录，不计入原机验收。

### 维护与复测

- `python -B -X utf8 standby.py compare IP [IP ...]` 只对人工核对过来源的 1 至 4 个地址做单轮公开检查，不选址、不写文件。若确需更换候选，核实来源、实际网络及变更差异后手动更新 `check_direct.py`，再核对云端和本机结果。
- `python -B -X utf8 standby.py trial` 只在现用 C 文件指纹正确、主备均通过本机检查后生成一份独立的本地测试模块和双网验收表，目录为 `../output/通用备用验收/`。如已有目录则停止，避免覆盖原记录。更换文件前先核实并保留旧依据。
- 同一份备用文件和地址只需补两项。分别核对 Wi-Fi 和手机流量下 `www.googleapis.com`、`securetoken.googleapis.com` 的新连接是否都实际连到备用 IP。只看到 `DIRECT`、`443` 或 DNS 结果时，地址保持待测。
- 更换文件或地址后须重新验收两种网络。测试时停用 C，只开备用，重新使用配置并重连。分别确认连接目标、实际登录、等级和角色、游玩、退出重开及切回 C。沿用旧会话时，重新登录保持待测。另测保持备用从 Wi-Fi 切到手机流量。结束后只启用 C，重新使用配置并重连。
- `python -B -X utf8 standby.py verify [记录路径]` 默认读取模块旁的 `原机验收.json`。空白验收表不加载旧结果，新导出记录可另存并指定路径。校验程序核对模块字节、双网指纹与地址，所有人工项目通过后才单独复查备用。主线故障不会妨碍复核已验收的备用。
- [直连巡检](https://github.com/xujk555444/limbus-story-112/actions/workflows/direct.yml)的手动输入 `notification_test` 默认关闭。开启后只在主分支执行标有「演练」的通知测试，预期生成一条失败记录。作业不检出工程、无仓库权限，不参与日常定时任务。另行核对 GitHub 收件箱或邮件中的对应提醒，不能把工作流失败直接算作送达。

## 2026-12-19 · C 版直连巡检

原机已确认登录、游玩正常，保留 `a77d4a4` 的模块。固定地址失效时，重装同版或回退语言包都不会改变线路。

[C direct health](https://github.com/xujk555444/limbus-story-112/actions/workflows/direct.yml) 计划每天 09:47 运行，也支持手动复核和相关文件推送触发。它仅有读取权限，不使用发布凭据、账号和令牌，不部署站点。主地址取自受检模块，备用候选仅在 [check_direct.py](check_direct.py) 中维护。候选来自 Google APIs 域名解析，使用前按[官方地址清单](https://docs.cloud.google.com/vpc/docs/configure-private-google-access)核对，不能直接把解析结果用于手机。

- 清单和目标地址的网络错误分别最多尝试三轮，第二、三轮前分别等待 30 秒和 90 秒。已通过的地址不再复测。清单无法核实时不探测线路，避免把数据源故障误报为线路故障。
- 两个域名都使用原域名和 Google 根证书验证 TLS。在 `www.googleapis.com` 上同时核对 OAuth 和 [Firebase 公开密钥](https://firebase.google.com/docs/auth/admin/verify-id-tokens)。对 `securetoken.googleapis.com` 仅做 TLS 握手，不发送刷新请求。身份或归属异常时立即停止对应探测。
- 主地址、候选或数据源任一项最终未通过，独立工作流会失败。先看 Summary 中失败的对象。备用异常不表示当前模块失效。GitHub 是否发站内或邮件提醒取决于[账号设置](https://docs.github.com/en/subscriptions-and-notifications/how-tos/managing-github-actions-notifications)。[定时任务可能延迟或被停用](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)，请以实际运行记录为准。
- 本地运行 `python -B -X utf8 check_direct.py --monitor` 可复核同样的检查。云端可达性不能代替中国大陆实际网络和手机验收。巡检绝不自动替换 IP。发生故障时先分清清单、证书、网络与登录问题。

## 2026-12-19 · 只保留 C 版

| 项目 | 已核实的结果 |
| --- | --- |
| 真机 | 原 iPhone 使用 C 后，Apple 授权再点 START 不再循环登录，已确认可以正常游玩。08:09 的 C 版发布验收未单独核对原等级和角色、完全退出后的登录留存及游戏内排版。现有证据不能确定故障发生在哪个域名或网络环节。 |
| 发布 | [08:09 部署与回读](https://github.com/xujk555444/limbus-story-112/actions/runs/50415795982)对应 `a77d4a4`。站点只含安装页、`LimbusStory-Direct-Compat.module`、清单和语言包。资源为 `v1.121.1-2026121701`。4 个文件首次回读通过，包内 2,498 份文件与清单逐项匹配。 |
| 安装 | 原机验证过的 C、清单和语言包与 `162d0aa` 逐字节一致。四个旧模块在 Pages 与 GitHub Raw 主分支的地址均返回 HTTP 404。已知旧书签只唤起 C，手机上先前导入的副本需在小火箭中管理。 |
| 本地交付 | [安装资料](installer/)含一份说明和两张二维码。安装 ZIP 只含 C 与说明。两张码均在原尺寸、50% 和 25% 下解码核对。 |
| 恢复 | 发布时可用备份 3/3，无锁定、无待确认发布。五份历史归档覆盖 5、7、8 文件布局，原档指纹全部复现。线上恢复只取历史清单和语言包，重新配上当前安装页与 C，核验成功后锁定。 |

本机和云端各通过 63 项测试。每组在同机交替测量新旧版本各 3 轮，取中位数。90 个样本逐项还原一致，样本包均为 301,805 字节。数据只描述后台处理。

| 环境 | 比较基线 → 发布提交 | 构建（毫秒） | 独立审计（毫秒） |
| --- | --- | ---: | ---: |
| 本机 | `2fa210e` → `a77d4a4` | 89.50 → 88.98 | 77.75 → 77.34 |
| GitHub Actions | `162d0aa` → `a77d4a4` | 70.91 → 69.97 | 70.69 → 69.40 |

### 维护时如何核对

- 更新安装资料后，在仓库目录运行 `python -B -X utf8 package_installer.py ..`。根目录的模块、安装 ZIP 内模块和发布文件必须一致。旧名称仅用于识别旧书签、验证历史归档和移除旧模块。
- [原作者规则检查](check_module.py)仅比对上游，不能证明手机登录可用。修改 C 或网络异常时，在仓库运行 `python -B -X utf8 check_direct.py`。该检查使用公开数据核对 Google 地址范围、证书和公开密钥接口，不使用账号。
- [恢复流程](pipeline.py)会拦截已过期的待确认安装页或模块。手动 `check` 不部署，但能确认已匹配的候选并更新锁定。候选已过期时等定时任务用当前安装入口重新打包。需要恢复自动跟进时才用 `sync`。
- 下一版继续核对上游同篇译文和手机长句换行。关于 `JP_S1002A.json`，保留原文，等同篇译文或实际调用证据。

### 安装页复验

[复验脚本](qa/installer.js)在 WebKit 和 Chromium 各测 6 种视口、2 档文字大小。发布前 24 组布局均通过。当前入口、旧书签、手动复制、无脚本回退只指向 C，10 种异常参数不自动唤起。浏览器模拟记录目标地址，不会安装模块或登录账号。

仅在本地预览。准备 Playwright CLI 和对应浏览器，将仓库中的 `index.html`、`qa/installer.js` 复制到同一个空的临时目录。两个终端都从该目录启动，避免覆盖已验收的截图。

第一个终端运行 `python -B -m http.server 18764 --bind 127.0.0.1`。第二个终端运行以下命令。若 CLI 不在 PATH 中，用实际可执行文件路径替换 `playwright-cli`。

```shell
playwright-cli -s=story-docs-qa open http://127.0.0.1:18764/ --browser chrome
playwright-cli -s=story-docs-qa run-code --filename=installer.js
playwright-cli -s=story-docs-qa close
```

复验 WebKit 时，把第一条命令中的 `--browser chrome` 换成 `--browser webkit --device "iPhone 13"`，再依次执行三条命令。核对每个内核返回的 `cases=12`、`handoffs=4`、`rejected=10` 及空的 `errors`。结束后停止 HTTP 服务，按需留存截图并清除临时目录。

<details>
<summary>12 月 19 日 · 发布前巡检与安全修复</summary>

12 月 18 日 [22:01](https://github.com/xujk555444/limbus-story-112/actions/runs/50310732350)、次日 [03:01](https://github.com/xujk555444/limbus-story-112/actions/runs/50366780866) 和 [06:53](https://github.com/xujk555444/limbus-story-112/actions/runs/50405470474) 三轮定时检查通过。每轮执行 53 项测试和 90 个样本核对。03:01 跨日巡检首次回读即通过，8 个站点文件的大小和指纹、2,498 份资源与清单相符。三份稳定备份可用，未重复发布。

本地检查器获取 Google 地址清单时改用与服务端核验相同的 Google 根证书，遇到重定向或证书异常会提前停止。三个专项用例和当前网络的公开接口复验通过。未发送登录凭据，未更改站点与手机模块。`09eed30` 对照 `09dce7a` 通过 56 项测试，90 份样本的构建和审计中位耗时变化为 −0.6% 和 −0.3%，体积不变。

`6186a7d` 曾在本地验证过移除旧模块认证转发的过渡方案。恢复演练覆盖三种历史布局，并验证过期候选不会直接晋升。该过渡版本没有对外部署。随后 `2fa210e` 把通用安装码改为 C，`a77d4a4` 删除了其他模块、重复二维码及旧说明。

独立审查发现 Python 3.13.5 在构造跨站的 301、302 和 303 跳转请求时会沿用普通认证头。用虚构凭据在内存中复现，无实际外发或线上泄露证据。备份上传改为只在原请求发送工作流凭据，拒绝 301、302、303、307 和 308 跳转。回归测试要求只发出一次请求，失败后不能登记备份。该变更不影响手机模块或汉化资源。

</details>

<details>
<summary>2026-12-18 · 历史版本、真实资源与登录问题排查</summary>

12 月 18 日的工作从本地 `b181842` 开始，线上源码核对基线为 `5d0e6f1`。当时的手机模块为 V2.1，版本号与后台分开。

### 12 月 18 日的资源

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

- 已移除过期的工作流生成页。手动添加入口在 320 × 568 的首屏可见。复制被拒时选中全部地址，脚本关闭时仍可手动复制。增加首装步骤、路由选择、恢复和版本说明。发布页显示随该次构建写入的资源包版本，回退时显示恢复的资源版本。
- 配置步骤核对了[原作者说明](https://github.com/ghcruise/LimbusCompany-IOS-Localization#使用方法)、[小火箭路由说明](https://github.com/LOWERTOP/Shadowrocket#全局路由)与 Apple 的[描述文件](https://support.apple.com/zh-cn/102400)和[证书信任](https://support.apple.com/zh-cn/102390)说明。未在手机安装证书或改动解密范围。
- WebKit 及 Chromium 各测 6 种视口 × 2 档文字大小（100%、200%）。24 组均无横向溢出，主要触控目标高度至少 50 CSS 像素。模拟复制成功、拒绝、无脚本及旧入口访问均通过。浏览器模拟无法证明 iOS 原生唤起、游戏登录或字体实际渲染。
- 两个二维码按 100%、50%、25% 尺寸离线解码，分别指向安装页与小火箭直达链接。当时的旧模块 SHA-256 为 `0a7a13ead7a7acb1f4cd3b0fee3c8f6476b4f06e53da5bb3e0d57b374da940e4`，两份仓库模块、交付模块、ZIP 内模块以及线上模块一致。已用新说明重新打包。

### 第三轮 · 发布与恢复

- [08:49 的定时任务](https://github.com/xujk555444/limbus-story-112/actions/runs/50195766401)因查询上游时遇到 HTTP 403 限流失败，未进入发布。现在只向固定的 GitHub 发行元数据接口附加工作流凭据，禁止重定向转发。403/429 本轮不重试，断流可重试。上游不可用时仍执行当天到期的独立巡检，避免重复查询。
- 定时流程先跑单版校验。用独立目录故意损坏模块，工作流命令以非零状态退出，未生成站点。换回原文件后，Python 3.14 通过 45 项测试与 90 份重建样本校验。工作流通过 actionlint 1.7.7。
- 回退待确认时，普通推送先复核或重发该恢复包。当时五个文件完全相同的普通推送仅在实际回读通过后跳过部署。手动 `sync` 保留强制重发能力。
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

只读下载三份云端归档，核对完整 SHA-256、五份文件、报告及各自原包。在临时目录用本机 HTTP 服务回读，云端写入由测试替身接管。按顺序恢复 `v1.121.1-2026121701`、`v1.121.1-20261217`、`v1.121.0-2026121101`，分别核对 2,498、2,498、2,495 份资源。锁定期间定时检查没有升级。最后模拟 `sync`，在 Python 3.13.5 和 zlib 1.3.1 下重现当时站点全部字节和备份指纹，解除锁定，保留三个不同上游版本。线上没有执行回退。

在 Windows 重新封装同一份报告和同一组文件时，三版整站 ZIP 的中央目录各有 6 个字节与原档不同。原因是每个条目记录的创建系统跟着主机变化。回归用例先复现失败，再固定为现有云端的 Unix 标识。三份归档在 Windows 实机和模拟 Linux 默认值下均重现原 SHA-256，解包时仍要求完整指纹一致。

Python 3.14.0 配套的 zlib-ng 也能原样重封三份备份。若从上游重新压缩本轮语言包，大小为 7,066,046 字节，云端为 7,047,580 字节，清单与 2,498 个解压文件逐字节相同。精确恢复用已验证整站原档，常规新版本独立构建并按该次发布的完整指纹回读。

### 第六至九轮 · 从登录循环到 C 首发

[19:13 的归档修复](https://github.com/xujk555444/limbus-story-112/actions/runs/50283385103)通过 48 项测试与五文件回读，未重复部署。当时 V2.1 和[上游直连配置](https://github.com/ghcruise/LimbusCompany-IOS-Localization/blob/c54c95eb794bb32cab3375a3d1b053d1961e33b3/LimbusCompanyIOSLocalization-direct.module)沿用了相同的登录转发和 IP 优选。参照 [Apple 网络要求](https://support.apple.com/zh-cn/101555)，排查过程中未对 Apple 认证请求解密或重写。

| 事件 | 结论 |
| --- | --- |
| [19:37 对照模块](https://github.com/xujk555444/limbus-story-112/actions/runs/50287245767)和 [19:45 一键入口](https://github.com/xujk555444/limbus-story-112/actions/runs/50288272773) | 两轮各通过 49 项测试，分别对照保留域名转发和取消转发的方案。两种方案及停用汉化时都出现循环，游客进入游戏未能证明原账号登录成功。 |
| [20:16 补全认证分流](https://github.com/xujk555444/limbus-story-112/actions/runs/50293286297) | 50 项测试通过。手机记录显示 `www.googleapis.com` 命中主配置的代理规则。两份对照模块都补了此域名的 DIRECT，但其中一份仍会解密和转发 `securetoken.googleapis.com` 的刷新请求。命中 DIRECT 不能证明请求未被改写。 |
| [20:32 同站下载](https://github.com/xujk555444/limbus-story-112/actions/runs/50295795369) | 52 项测试与 7 份站点文件回读通过。GitHub Raw 在手机上下载超时或报 TLS 错误，改用安装页同域下载后导入成功，点 START 仍回登录页。 |
| [21:36 首次发布 C](https://github.com/xujk555444/limbus-story-112/actions/runs/50306231358) | 53 项测试和 90 个样本通过。构建及审计中位耗时分别变化 +0.8%、+0.4%，样本包大小不变。当时 8 份站点文件和包内 2,498 份资源首次回读通过，3 份备份可用。次日原机反馈登录恢复。 |

可从 [Firebase iOS SDK 主机配置](https://github.com/firebase/firebase-ios-sdk/blob/12a51c1063b069820d4b28942d4bf436aa642204/FirebaseAuth/Sources/Swift/Backend/IdentityToolkitRequest.swift)和[刷新令牌接口](https://firebase.google.com/docs/reference/rest/auth)区分两类连接。对照[上游历史规则](https://github.com/ghcruise/LimbusCompany-IOS-Localization/commit/f4007426b978dca0d1bf253ccdc924f3c4931250)后，排除了第三方地址。参考[历史域名解析记录](https://medium.com/google-cloud/stackdriver-resiliency-and-proxies-132602747801)，按 [Google 官方方法](https://docs.cloud.google.com/vpc/docs/configure-private-google-access)核验了 `74.125.140.95`。C 只为 `www.googleapis.com` 和 `securetoken.googleapis.com` 指定 Google 服务地址，保留原域名和 TLS 校验。两个域名都通过证书验证，公开密钥接口返回有效数据，未发送登录凭据。

实时获取 Google 根证书时曾遇到连接提前关闭。改用随检查器保存的四份公开根证书并核对 SHA-256，只在检查进程中临时使用。

</details>
