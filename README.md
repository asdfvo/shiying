# 拾影 · ShiYing

> 拾起每一段值得收藏的画面 —— 一个界面精致、开箱即用的 **B 站 / 抖音** 视频下载器（本地 Web 图形界面 + 命令行双模式）。

![界面预览](docs/screenshot-ui.png)

## 特性

- **东方雅致界面** —— 宣纸底、松烟墨、朱砂印的视觉设计，单文件前端零依赖；本地服务 + Chrome 独立窗口，没有地址栏，像原生应用。
- **B 站单 P / 多 P 全支持** —— 自动列出分 P 标题与时长，支持单选、多选（`1,3`）、区间（`2-5`）或全部。
- **抖音无水印 1080P** —— 支持整段粘贴 App 分享文案、`v.douyin.com` 短链、`douyin.com/video/<ID>`；解析移动端分享页，免登录、免 Cookie 直接拿无水印原片。
- **片段下载** —— 在结果卡片里用独立的 时 / 分 / 秒 下拉框选择开始与结束时间，只拉取并保存这一段，不用下完整视频再裁剪；下拉范围随视频时长与所选时/分联动（如视频 1:30:00，小时列到 01，选到最后一小时分钟只到 30，选到最后一分钟秒只到 00），B 站与抖音均支持，文件名自动追加 `[片段 1h15m00s-1h20m00s]`。
- **视频转 MP3（链接直转）** —— 解析结果卡片里点「转为 MP3」，只下载音频流并转码为高品质 MP3（约 200~260kbps VBR），不拉视频画面；同样支持按片段起止时间只转某一段；B 站与抖音均支持。
- **已下载视频快捷转 MP3** —— 队列里下载完成的视频卡片右侧有「转 MP3」按钮，直接复用已下载到本地的原视频抽取音轨，不用重新下载，也不用去文件夹里找文件拖进来；原视频保留不删。
- **本地视频转 MP3** —— 左侧「本地视频转 MP3」面板支持把本机视频拖进去或点击选择，自动上传到本机服务抽取音轨转成 MP3，保存到下载目录，完成后自动清理临时文件。
- **可切换下载目录** —— 右上角「切换下载目录」或底栏「更改目录」打开弹窗：可以手动输入路径，也可以点「浏览…」弹系统文件夹选择框；切换后自动创建目录并校验可写，设置写入 `config.json`，下次启动继续生效。
- **实时下载进度** —— 百分比、速度、剩余时间一目了然；任务状态涵盖排队中、下载中、合并中、已完成、已跳过、失败。转 MP3 任务会显示「转换中」以及当前阶段（下载音频 / 转换为 MP3）。
- **防重复下载** —— 同名文件已存在会自动跳过，不重复占用空间。
- **画质可控** —— B 站默认取 1080P H.264（兼容性最好）；放入登录 Cookie 后可解锁「最高画质」选项（能否取到 4K / 高帧率取决于账号权限与平台策略）。抖音免登录最高 1080P。
- **双模式** —— 图形界面之外，保留完整的命令行版 `bili_dl.py`。
- **定制应用图标** —— 松烟墨底 + 朱砂取景框 + 纸白拾取箭头图标，多尺寸自适应（24px 及以下自动切换粗箭头紧凑版），附带可复现的生成脚本。

## 环境要求

| 依赖 | 说明 |
| --- | --- |
| Windows 10 / 11 | 随附的 `.bat` 启动脚本为 Windows 编写；核心代码跨平台，可手动运行 `python server.py` |
| Python 3.10+ | 开发与测试环境为 3.14 |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | 通过 `pip install -r requirements.txt` 安装 |
| ffmpeg | 合并音视频流必需，安装方式见下 |

### 安装 ffmpeg（任选其一）

1. 使用包管理器：`winget install Gyan.FFmpeg`（或 `scoop install ffmpeg` / `choco install ffmpeg`）
2. 下载官方构建，解压后把 `ffmpeg.exe` 所在目录加入 `PATH`
3. 把 `ffmpeg.exe` 放进项目下的 `ffmpeg\` 目录
4. 设置环境变量 `BILI_FFMPEG_DIR` 指向 ffmpeg 所在目录

程序会按「`BILI_FFMPEG_DIR` → `PATH` → 项目 `ffmpeg\` 目录 → Python 解释器同级 `ffmpeg\` 目录」的顺序自动探测，找不到时交由 yt-dlp 自行从 `PATH` 查找。

## 快速开始

```bash
git clone https://github.com/asdfvo/shiying.git
cd shiying
pip install -r requirements.txt
```

**图形界面**：双击 `bili-gui.bat`，或执行 `python server.py`，然后访问 <http://127.0.0.1:8737>。启动器会自动挑选一个装了 `yt-dlp` 的 Python 解释器，也可以用环境变量 `BILI_PYTHON` 手动指定 `pythonw.exe` 的完整路径。

## 使用说明

1. 粘贴 **B 站链接** 或 **抖音链接 / 整段分享文案**，回车或点击「解析」；
2. B 站多 P 视频会列出分 P 清单，点击卡片选择需要的分 P；抖音单条作品直接展示标题、作者与时长；
3. 需要裁剪片段时，在「片段下载（可选）」里用 时 / 分 / 秒 下拉框选择开始与结束时间（默认 `00:00:00` – 视频结尾即完整视频；不足 1 小时的小时只有 `00`，分钟同理；选到视频最后一分钟时，秒只列到视频结束的秒数；结束早于开始会自动调整到合法值）；
4. B 站可选画质（`1080P · 标准` / `最高画质 · 需登录`）；抖音固定无水印 1080P，不显示画质选项；
5. 点击「开始下载」（按当前片段选择下载，默认完整视频）或「下载完整视频」（忽略片段选择，直接下完整视频），右侧队列实时显示进度、速度与剩余时间；完成后卡片右侧可直接「打开目录」（定位到该文件）或点「转 MP3」快捷转成音频；
6. 想要音频不想下视频：点「转为 MP3」，按当前片段选择只提取音频转成 MP3（默认整段）；已经下载好的视频也可以在队列卡片上点「转 MP3」直接转；还可以把本机视频拖到左下「本地视频转 MP3」区域（或点击选择文件）。转换后的 MP3 都保存在当前下载目录；
7. 文件名规则：`标题.mp3`（选了片段时为 `标题 [片段 1h15m00s-1h20m00s].mp3`）；同名 MP3 已存在会自动跳过；
8. 要换保存位置：点右上角「切换下载目录」（或底栏「更改目录」），输入完整路径或点「浏览…」选择文件夹，点「确定切换」即可；有任务正在进行时会提示等队列跑完再切，避免同一个任务写到两个目录。


> 抖音支持的链接形态：`https://v.douyin.com/xxxx/` 短链、`https://www.douyin.com/video/<ID>`、`https://www.iesdouyin.com/share/video/<ID>/`，也可以直接把 App 里「复制链接」得到的整段分享文案粘进来。

| 任务状态 | 含义 |
| --- | --- |
| 排队中 | 等待前面的任务完成（下载队列串行执行） |
| 下载中 | 正在拉取视频 / 音频流，显示百分比、速度、剩余时间 |
| 合并中 | 使用 ffmpeg 合并音视频流 |
| 已完成 | 下载成功，可查看文件名与体积 |
| 已跳过 | 同名文件已存在，未重复下载 |
| 失败 | 显示具体错误原因（如 404、网络错误等） |

## 命令行版

```bash
python bili_dl.py "https://www.bilibili.com/video/BVxxxxxxxxxx"
python bili_dl.py --dir "D:\Videos" --cookies cookies.txt "https://www.bilibili.com/video/BVxxxxxxxxxx"
python bili_dl.py "4.66 06/01 ... https://v.douyin.com/xxxx/ 复制此链接，打开Dou音搜索..."
python bili_dl.py --section 1:15:00-1:20:00 "https://www.bilibili.com/video/BVxxxxxxxxxx"
python bili_dl.py --section 0:10-0:30 --dir "D:\Videos" "https://www.douyin.com/video/1234567890"
```

| 选项 | 说明 |
| --- | --- |
| `--section A-B` | 只下载指定片段，例如 `--section 1:15:00-1:20:00`（B 站与抖音均支持） |
| `--4k` | 尝试获取最高画质（4K / 高帧率），需要有效的会员 Cookies（仅 B 站） |
| `--dir <目录>` | 指定下载目录（默认系统桌面） |
| `--cookies <文件>` | 指定 Cookies 文件（默认自动查找项目根目录的 `cookies.txt`，仅 B 站） |
| `--proxy <地址>` | 走指定代理，例如 `http://127.0.0.1:7890`（默认直连，忽略系统代理环境变量） |

Windows 下也可直接双击 `bili-dl.bat`，随后粘贴链接交互使用。

## 关于 Cookies 与画质

- **B 站**：匿名请求通常只能拿到 1080P H.264 档位；更高档位（4K、高帧率、HDR 等）受平台会员策略限制。
- 将浏览器导出的 **Netscape 格式** Cookies 保存为项目根目录的 `cookies.txt`，程序会自动识别并启用「最高画质」选项。
- 能否获取某个档位取决于账号本身权限与平台策略，本项目不做任何绕过或破解。
- **抖音**：不需要 Cookie，不需要登录。通过移动端分享页 `iesdouyin.com/share/video/<ID>/` 解析 `_ROUTER_DATA`，把带水印的 `playwm` 地址替换成 `play` 得到无水印直链；免登录最高 1080P（部分 4K 源片需要登录才能取到 4K 档，本工具会回落到 1080P）。
- `cookies.txt` 已列入 `.gitignore`，不会被提交到仓库。

## 自定义图标

图标源码位于 `icon_src/`（`build_icon.py` 负责 SVG 造型与配色，`build_final.py` 负责渲染与打包），修改配色或线宽后执行：

```bash
pip install pillow
python icon_src/build_final.py
```

脚本会通过无头 Chrome 将 SVG 渲染为多尺寸 PNG 并组装为 `app.ico`，同时更新 `web/icon.svg`、`web/favicon.ico` 与 `docs/icon-preview.png`。如 Chrome 不在默认路径，可设置环境变量 `CHROME_PATH`。

![图标设计](docs/icon-preview.png)

## 项目结构

```
.
├── server.py            # 本地 Web 服务：静态页面 + JSON API + 下载任务队列
├── pick_dir.py          # 系统「选择文件夹」对话框辅助脚本（独立子进程跑 tkinter）
├── bili_dl.py           # 核心模块：yt-dlp 封装、解析、分 P 选择、命名、桌面路径（CLI 版）
├── douyin_dl.py         # 抖音模块：短链解析、分享页 _ROUTER_DATA 解析、无水印流式下载
├── mp3_convert.py       # 视频转 MP3：ffmpeg 抽音轨编码 MP3 + 实时进度解析
├── op-live/             # 桌面操作直播小窗（状态可视化 / F9 暂停 / 对话直连主窗口）
├── bili-gui.bat         # 图形界面启动器（自动探测 Python，GBK + CRLF）
├── bili-dl.bat          # 命令行版启动器
├── app.ico              # 多尺寸应用图标（9 档）
├── web/
│   ├── index.html       # 单文件前端（零第三方依赖）
│   ├── icon.svg         # 矢量图标
│   └── favicon.ico      # 浏览器标签页图标
├── icon_src/            # 图标生成脚本（SVG → PNG → ICO）
├── docs/                # README 展示图
├── requirements.txt     # Python 依赖
├── .gitignore
└── LICENSE
```

## 接口一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 图形界面页面 |
| GET | `/api/state` | 所有任务状态、下载目录、Cookies 状态 |
| POST | `/api/parse` | 解析视频信息（B 站：标题、UP 主、分 P 列表；抖音：标题、作者、时长） |
| POST | `/api/jobs` | 创建任务：`kind: "video"`（默认）下载视频，`kind: "mp3"` 提取音频转 MP3 |
| POST | `/api/mp3-local` | 上传本地视频文件（请求体为文件字节，文件名放 `X-File-Name` 头）并转 MP3 |
| POST | `/api/mp3-from-job` | 把队列里已下载完成的视频（传任务 `id`）加入转 MP3 队列，无需重新下载或上传 |
| POST | `/api/dir/set` | 切换下载目录：`{"dir": "D:\\Videos"}`，校验可写后保存到 `config.json` |
| POST | `/api/dir/pick` | 弹出系统文件夹选择框，返回选中的路径（取消返回 `cancelled`） |
| POST | `/api/open` | 在资源管理器中打开下载目录；传 `{"path": ...}` 则定位打开指定文件 / 文件夹 |
| POST | `/api/clear` | 清除已完成 / 已跳过 / 失败的任务卡片 |
| POST | `/api/exit` | 退出后台服务 |
| GET | `/icon.svg`、`/favicon.ico` | 图标资源 |

服务只监听 `127.0.0.1:8737`，不对外网开放。

## 实现要点

- **零重依赖**：服务端仅使用 Python 标准库（`http.server`、`threading`、`queue`、`urllib`），唯一第三方依赖是 `yt-dlp`（仅 B 站需要）。
- **进度解析**：B 站通过 yt-dlp 的 `--progress-template` 输出带自定义前缀的进度行；抖音在流式读取响应时按已下载字节 / `Content-Length` 计算百分比与速度。
- **串行任务队列**：单工作线程依次执行下载任务，避免并发写入同一目录互相干扰。
- **抖音免登录解析**：不走 yt-dlp 的抖音提取器（需要签名 Cookie），而是跟随短链拿到视频 ID → 请求移动端分享页 `iesdouyin.com/share/video/<ID>/` → 解析页面里的 `window._ROUTER_DATA` → 取 `video.play_addr` 并把 `playwm` 换成 `play` 得到无水印直链。
- **片段下载实现**：B 站通过 yt-dlp 的 `--download-sections "*开始-结束"`，由 ffmpeg 按区间拉取 DASH 流，不会先下完整视频；抖音则由 ffmpeg 对直链做 `-ss 开始 -t 时长` 输入定位，只读取目标区间的字节，并重编码（libx264 veryfast + AAC）保证起止时间精确到帧。
- **转 MP3 三条实现路径**：B 站用 yt-dlp `-f bestaudio/best -x --audio-format mp3 --audio-quality 0` 只下音频并直接转码（片段模式配合 `--download-sections`）；抖音先把视频（或片段）下到临时目录，再用 ffmpeg `-vn -map 0:a:0 -c:a libmp3lame -q:a 2` 抽音轨后清理临时文件；本地视频由前端用 XHR 上传（可看到上传进度）到本机服务临时目录后同样走 ffmpeg 转换，转完即删。
- **转码进度**：ffmpeg 使用 `-progress pipe:1 -nostats` 输出机器可读进度（`out_time_us` / `speed`），与日志里的 `Duration` 相除得到百分比，节流后写回任务状态；先写 `.part` 再原子改名为 `.mp3`，中途失败不会留下半截文件。
- **断点安全写入**：抖音下载先写临时 `.part` 文件，全部写完再原子改名；中途失败会清理半截文件并自动尝试备选直链。
- **下载目录记忆**：切换目录时服务端先 `makedirs` 再写一个探测文件验证可写，通过后原子写 `config.json`（已在 `.gitignore` 中）；启动时按「环境变量 `BILI_OUTDIR` → `config.json` → 桌面」决定目录。任务完成时会记录文件的绝对路径，所以切换过目录后旧任务仍能「打开目录」定位到它，也能继续快捷转 MP3。
- **文件夹选择框**：弹窗由独立子进程 `pick_dir.py` 跑 tkinter 的 `askdirectory`（置顶），输出 UTF-8 路径到 stdout；不阻塞 HTTP 线程，用户取消也不会留下残留窗口。
- **单实例保护**：Windows 下关闭 `SO_REUSEADDR` 并启用 `SO_EXCLUSIVEADDRUSE` 独占端口，重复启动只会打开新窗口，不会起第二个服务。
- **防闪烁前端**：页面每 600ms 轮询状态，按任务 id 复用 DOM 节点，进度条平滑更新不闪跳。
- **可迁移路径**：不硬编码任何本机路径；Python 解释器、ffmpeg 与图标资源均由脚本自动探测或环境变量覆盖。

## 已知限制

- 仅随附 Windows 启动脚本；其他平台可手动运行 `python server.py`。
- B 站播放列表、番剧等复杂形态未做专门适配，行为取决于 yt-dlp 本身。
- 抖音图文 / 图集作品（没有视频流）暂不支持下载。
- 转 MP3 依赖 ffmpeg：没有 ffmpeg 时本地/抖音转换会直接提示「未找到 ffmpeg」，B 站转 MP3 也无法完成音频格式转换。
- 抖音转 MP3 需要先把视频（或片段）下载到临时目录再抽取音轨；转换过程中会短暂占用临时磁盘空间，结束（无论成功失败）都会自动清理。
- 抖音片段下载需要 ffmpeg 并会重新编码片段（画质略有重编码损耗，换来精确到帧的起止时间）；B 站片段由平台流的分片决定，起止可能有不到 1 秒的偏差。
- 片段开始时间超出视频时长时，抖音会报裁剪失败；B 站可能生成空片段或报错，取决于 yt-dlp / ffmpeg 的行为。
- 抖音免登录最高 1080P；部分源片标注 4K，但未登录时接口返回的仍是 1080P 档位。
- 平台接口变动可能导致解析失败：B 站先尝试 `pip install -U yt-dlp`；抖音需等待 `douyin_dl.py` 适配页面结构变化。

## 免责声明

- 本项目仅用于个人学习、技术研究与备份你本人有权保存的内容。
- 请遵守哔哩哔哩、抖音的用户协议、相关法律法规及著作权规定，切勿下载、传播侵权内容或用于商业用途。
- 本项目不提供任何服务器，不绕过平台付费墙或 DRM，也不内置任何账号凭据；画质与访问权限完全取决于账号自身权限与平台规则。
- 本项目与哔哩哔哩（bilibili）、抖音（douyin）官方均无关。

## License

[MIT](LICENSE) © 2026 asdfvo
