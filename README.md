<img src="docs/banner.svg" width="100%" alt="插件管理：装坏了，自己退回去">

# 插件管理

简体中文 | [English](README.en.md)

[![版本](https://img.shields.io/github/v/release/eavekit/eavekit-plugin-manager?label=%E7%89%88%E6%9C%AC)](https://github.com/eavekit/eavekit-plugin-manager/releases/latest)
[![测试](https://img.shields.io/github/actions/workflow/status/eavekit/eavekit-plugin-manager/check.yml?event=pull_request&label=%E6%B5%8B%E8%AF%95)](https://github.com/eavekit/eavekit-plugin-manager/actions/workflows/check.yml)
[![框架](https://img.shields.io/badge/dynamic/regex?url=https%3A%2F%2Fraw.githubusercontent.com%2Feavekit%2Feavekit-plugin-manager%2Fmain%2Fpyproject.toml&search=eavekit%3E%3D%28%5B0-9.%5D%2B%29&replace=%E2%89%A5%20$1&label=%E6%A1%86%E6%9E%B6&color=blue)](https://github.com/eavekit/eavekit/releases)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Feavekit%2Feavekit-plugin-manager%2Fmain%2Fpyproject.toml&label=Python)](https://www.python.org/downloads/)
[![许可证](https://img.shields.io/github/license/eavekit/eavekit-plugin-manager?label=%E8%AE%B8%E5%8F%AF%E8%AF%81)](LICENSE)

安装、更新、停用和卸载插件，失败时自动回退。

## 做什么

- 查看已安装的插件、版本、启用状态和被哪些插件使用。
- 启用和停用立即生效，无需重启，数据保留。停用被其他插件依赖的插件时，先列出这些插件，确认后一起停用。
- 安装、更新和卸载：用通行密钥确认，自动备份，后台只中断几秒，弹窗显示当前步骤。
- 安装后无法启动或数据库升级失败时自动回退，修改过数据表的连同数据库一起恢复。
- 更新前列出跨过的每个版本的更新内容。
- 依赖的插件列在同一张单子上，确认一次，整组一起成功或一起回退。
- 跳过出错的插件，其他插件照常运行，页面显示未启动的插件和原因。
- 插件市场：查看简介、标签、截图、更新内容、使用的能力和依赖，支持按标签、界面语言、来源筛选，支持中文和英文搜索。
- 内置官方来源，默认启用，无需填写地址和公钥，可以停用或更换。
- 在后台添加、停用和移除来源，也可以粘贴安装命令或链接安装。首次安装其他作者的插件前，核对公钥指纹并信任作者，可以随时取消。
- 显示每个插件的作者和源码地址，官方来源收录的插件标注“已审核”。
- 从镜像下载 GitHub 上的文件，默认自动选择最快的线路，也可以手动指定。
- 更新屋檐框架和插件管理自身，更新前列出会停用的插件。

不支持：更换数据库和操作系统组件、不重启就更换代码、为插件安装其他 Python 包、管理站点清单中插件的版本。

## 安装和开关

```bash
pip install vendor/*.whl
```

### 只使用启用和停用

将 `Kit` 换成 `LiveKit`，并在清单中加入插件管理：

```python
kit = LiveKit(Site(), [Manager(), Notes()])
```

### 在后台安装插件

插件安装后可以在服务器上运行代码并读取全部数据，因此默认不提供，多人使用的站点不建议启用。

1. 站点编写一个模块，提供下面五个函数。可运行的例子见 [examples/mysite.py](examples/mysite.py)。

   | 函数 | 做什么 |
   |---|---|
   | `make_kit(plugins, folder)` | 返回 `LiveKit(Site(), [Manager(folder, fixed=("login",)), 内置的其他插件, *plugins])`。`fixed` 是停用后无法进入后台的插件，不能停用和卸载；写成 `{"login": "缺少它将无法登录后台"}` 时页面显示原因。其他内置插件都可以在后台卸载 |
   | `make_app(kit)` | 返回 ASGI 应用，启动和关闭时照常调用 `kit.start()`、`kit.stop()` |
   | `owner_engine()` | 有权修改表结构的数据库账号，只由安装进程调用 |
   | `backup()` | 备份整个数据库，返回一个编号。PostgreSQL 的写法见 [examples/postgres.py](examples/postgres.py) |
   | `restore(编号)` | 恢复到该备份，之后新增的表也要删除 |

   以下三项可选：

   - `forget(kit, 名字)`：卸载时选择“同时删除数据”后，插件的表、升级记录和开关由插件管理删除，文件和设置的位置只有站点知道，由 `forget` 删除。
   - `live_backup = True`：表示 `backup()` 可在服务运行时使用，例如 `pg_dump`。设置后，只新增表和列的更新先备份、升级再切换，服务只在切换时中断。
   - `run_child(what, number)`：试装配和升级数据库需要引用插件的代码，提供后由它运行，例如放进不联网、无法读取备份的容器。其中运行 `python .../eavekit_manager/boot.py what 站点模块 文件夹 number`，返回值与 `subprocess.run` 相同。插件存放文件的目录也要挂载并可写，试装配时会写入一个文件再删除。

2. 需要使用其他来源时，编写配置文件。只使用内置的官方来源时可以跳过，启动时不写 `--config`。只有安装进程读取该文件。后台可以停用其中的来源，不能修改或移除：

   ```toml
   official = true               # 使用内置的官方来源，默认为 true，写 false 完全不使用
   lines = "https://www.example.com/dl/lines.json"   # 线路清单，列出可用的 GitHub 镜像。可选，默认使用内置清单

   [[source]]
   name = "ours"                 # 内部名称，确定后不要修改。写 main 时代替内置的官方来源
   title = "自建来源"             # 页面显示的名称，可选
   url = "file:///srv/plugins"   # 或以 https:// 开头的网址
   key = "来源的公钥"
   ```

3. 用下面一种方式启动，代替原来的 `uvicorn`：

   ```bash
   # 单台机器单个容器：安装和服务在同一个容器中，服务也能读取有权修改表结构的账号
   python -m eavekit_manager run 文件夹 站点模块 --config sources.toml --port 8000

   # 分成两个容器，更安全
   python -m eavekit_manager install 文件夹 站点模块 --config sources.toml
   python -m eavekit_manager serve   文件夹 站点模块 --host 0.0.0.0 --port 8000
   ```

分成两个容器时，`文件夹` 放在共用的卷上，与数据库一起备份。运行 `serve` 的容器只读挂载，仅其中的 `ask/` 可写。两边使用同一个镜像，都设置为停止后自动重启。

在后台添加的来源和作者保存在 `文件夹/sources.json`，只有安装进程可写。框架和插件管理自身只从内置的官方来源和配置文件中的来源更新。

每小时最多实际操作 30 次，超出后拒绝并提示何时可以重试，在配置文件中写 `an_hour = 60` 可修改。每次操作都有一份备份，请留意磁盘空间。确认后 5 分钟内未执行的操作自动作废，需要重新确认。

停用：从清单中移除，将 `LiveKit` 换回 `Kit`。在后台安装的插件不再加载，数据保留；需要继续使用的，写入站点的清单。

### 安全边界

官方来源由 GitHub 上的自动流程签名。能够修改 `eavekit/awesome-eavekit` 或官方插件仓库的人，可以让新版本出现在这里，但不能代替管理员安装。不希望依赖它的站点，写 `official = false`，并使用自己签名的来源。

通行密钥由网页程序验证。网页程序被攻破后，攻击者无需通行密钥也能提交操作：安装、降级或卸载来源中已签名的插件，或添加新的来源、信任新的作者，再安装由其签名的插件。没有签名的插件无法安装。每次登记都写入操作记录，但网页程序被攻破后也可能不写。使用 `run` 时安装和服务在一起，攻击者还能直接修改插件代码、来源配置和数据库的表。需要降低风险时，请分成两个容器。

## 依赖

- 必须：站点提供 `step_up`，在安装、更新和卸载前重新验证身份。
- 提供给其他插件：在 `menu.badge` 中显示未启动的插件数量，在 `monitor.checks` 中报告最近一天安装失败并回退的操作。
- Python 包：用 cryptography 核对签名，用 packaging 比较版本，用 uvicorn 启动服务。
- 外部服务：安装进程连接已添加的来源，无法连接时后台照常使用，只是看不到新版本。后台自身不连接外部。
- 前端页面从 `/manager/files/` 加载，登录需要使用 Cookie，浏览器加载模块时无法携带其他凭据。

## 设置

没有。

## 权限

| 键 | 能做什么 | 建议给谁 |
|---|---|---|
| `manager:use` | 查看、启用和停用插件 | 管理员 |
| `manager:install` | 安装、更新和卸载插件，另外要有 `manager:use` | 只给站长 |

## 接口

| 接口 | 谁能调 | 做什么 |
|---|---|---|
| `GET /manager/menu` | 登录 | 返回已启用的插件和页面的加载地址 |
| `GET /manager` | `manager:use` | 返回已安装的插件、未启动的插件及原因、使用者，以及上一次安装的结果 |
| `GET /manager/available` | `manager:use` | 返回各来源中的插件和能否安装、能力的名称、来源和受信任作者的状态、GitHub 使用的线路，以及 `credits`，即已安装插件的作者和源码地址 |
| `GET /manager/shots/{name}` | `manager:use` | 市场中的截图，可长期缓存 |
| `POST /manager/refresh` | `manager:use` | 立即刷新来源 |
| `POST /manager/plan` | 两个权限都要 | 计算安装单，提交 `name`、`version`、`source`；强制安装时加 `force`；一起安装的其他插件写在 `more` 中，每个也是这三项，合计最多 20 个。只计算不安装，返回 `id`。作者未受信任时结果为 `refused`，`author` 中为插件自己填写的作者和源码地址，以及公钥和指纹 |
| `GET /manager/plan` | 两个权限都要 | 最近计算的安装单，`id` 与自己提交的一致才有效。`state` 为 `ready` 或 `refused` |
| `POST /manager/install` | 两个权限都要 | 按安装单安装，提交 `plan`，即安装单的 `id`。未重新验证身份时返回 428，前面还有未完成的操作或安装单不是最新时返回 409。返回 `id`，完成后 `GET /manager` 的 `last.id` 与其相同 |
| `POST /manager/link` | 两个权限都要 | `url` 为安装命令或 `https://` 开头的链接，找到要安装的版本并核对签名，再与 `POST /manager/plan` 一样计算安装单。安装单中另有签名者 `by` 和使用的能力 `able`，通过命令安装的还有依赖插件 `depends`。来源尚未添加时，`author` 中另有 `plugin`、要添加的来源 `shop`、要先移除的旧来源 `drop`、以前信任的公钥指纹 `was`，以及作者是否已受信任 `known` |
| `POST /manager/sources` | 两个权限都要 | 添加来源，提交 `name`、`url`、`key`，不会同时信任作者。本接口和下面两类接口都要重新验证身份，返回值与安装相同，服务不中断 |
| `POST /manager/sources/{name}/{turn}` | 两个权限都要 | `turn` 为 `on` 启用、`off` 停用、`remove` 移除。写在配置文件中的不能移除 |
| `POST /manager/authors` | 两个权限都要 | 信任作者，提交 `name`、`key` |
| `POST /manager/authors/{mark}/remove` | 两个权限都要 | 取消信任作者，`mark` 为公钥的指纹。已安装的插件继续运行，但不能再安装和更新 |
| `POST /manager/line` | 两个权限都要 | 选择 GitHub 线路，提交 `mirror`：`auto` 自动、`direct` 直连，或镜像的代号。无需验证身份，返回值与安装相同 |
| `POST /manager/line/test` | 两个权限都要 | 从服务器测试每条线路，无需验证身份 |
| `POST /manager/{name}/remove` | 两个权限都要 | 卸载，保留数据，需要重新验证身份。内置插件也可以卸载，`fixed` 中和标记为 `essential` 的除外。`also` 为一起清理的插件，只能是当初作为依赖安装、现在无人使用的。`purge` 表示同时删除数据，无法恢复 |
| `POST /manager/{name}/bring` | 两个权限都要 | 重新安装已卸载的内置插件，它必须依赖的内置插件一起恢复，需要重新验证身份 |
| `POST /manager/{name}/on` | `manager:use` | 启用 |
| `POST /manager/{name}/off` | `manager:use` | 停用，需要重新验证身份。有其他插件必须依赖它时，`also` 中写明一起停用的插件，须与 `GET /manager` 中该插件的 `along` 一致，不一致时返回 409，不做任何更改。写在 `fixed` 中，或后台必需的插件依赖它时返回 422 |
| `GET /manager/files/{name}/{folder}/{path:path}` | 登录 | 插件的前端文件，可长期缓存 |

`last.state` 的取值：`working` 进行中；`done` 已完成；`refused` 未执行，`why` 为原因；`failed` 失败，`back` 表示是否已回退，`restored` 表示数据库是否已恢复。

## 数据表

| 表 | 存什么 | 有没有个人信息 |
|---|---|---|
| `manager_switches` | 已停用的插件 | 没有 |

已安装的插件和版本保存在 `文件夹` 中，不在数据库中。

## 停用和移除

不能在页面上停用自身。从清单中移除后数据表保留，重新安装后，原来停用的插件仍为停用。不再使用时，先备份，再删除 `manager_switches` 表和 `文件夹`。

## 前端

现成的页面在 `page.js` 和 `page.css` 中，颜色跟随站点。页面自动加载 `page.css`，站点无需另外引入，已引入的可以保留。用法见 [examples/shell.js](examples/shell.js)：

```js
import { checkPlugin, createKit } from 'eavekit-web'
import { loadPlugins, managerPlugin } from 'eavekit-manager-web'
import { createPage } from 'eavekit-manager-web/page.js'

const page = createPage(host, { base: '/api', changed: reload })   // host.verify(操作) 请用户验证身份，成功时返回真
const { plugins, failed } = await loadPlugins(host, { base: '/api', check: checkPlugin })
const kit = createKit({ host, plugins: [managerPlugin({ blocks: [{ id: 'all', path: '/plugins', title: '插件', label: () => host.lang === 'en' ? 'Plugins' : '插件', component: page, fits: ['page'] }] }), ...plugins] })
```

- 站点需要用 import map 提供 `vue`、`eavekit-web` 和 `eavekit-web/i18n.js` 的地址，内容安全策略用哈希放行，无需允许内联脚本。
- 界面支持简体中文和英文，跟随 `host.lang`。站点开启英文时，在 `Host.languages` 中写上 `en`，并让前端的每个请求带上 `Accept-Language`。不设置时显示中文。切换语言后页面自动重新读取。插件的更新内容只有中文。
- `base` 是站点给接口加的前缀，没有则不写，两处要相同。
- 截图放在其他位置时，给 `createPage` 传入 `shot: 名字 => 地址`。
- 站点有插件设置表单时，传入 `settable: 名字 => 真假`（是否有可查看的设置，每次渲染页面都会调用）和 `settings: 名字 => {}`（打开表单），两项都传入才显示“设置”按钮。安装和卸载后先调用 `changed`，在其中重新获取设置。

## 安装单、依赖和强制安装

点击安装后，安装进程先计算一张安装单：缺少的依赖一起安装，版本过低的一起更新，按顺序排列并写明原因。通行密钥确认的就是这张安装单。执行前重新计算，与确认的不一致时停止。

- 依赖只按项目名识别，不按能力查找。多个来源提供同一项目时，在配置文件中指定来源：

  ```toml
  [prefer]
  "eavekit/eavekit-plugin-mail" = "main"
  ```

- 站点用 `Kit(..., replace=...)` 指定了替代项目时，按替代项目安装，且替代项目必须提供原项目的能力。
- 不会为了安装一个插件而降级其他插件，也不会改动站点清单中的插件。会影响其他插件时停止，并指出是哪个插件。
- 可选依赖只提示，不自动安装。
- 强制安装只忽略协议、框架和插件自身依赖的版本范围，不忽略缺少的包、无效的签名和对其他插件的影响。安装后页面持续标注，插件或框架更换版本后失效，需要重新确认。

由插件管理启动的服务会跳过无法启动的插件，其他插件照常运行。刚安装的一组中有插件未启动，或原本正常的插件受到影响时，不开放服务，整组回退。标记 `essential = True` 的插件及其必须依赖的插件不能跳过：先回退，无法回退时只显示“后台暂时不可用”，修复方法写在日志中。

## 来源和链接

- **官方来源**：内部名称为 `main`，来自 `eavekit/awesome-eavekit`，收录公开的官方插件、框架和插件管理。插件发布新版本后自动更新，清单到期前自动重新签名。地址和公钥写在 `eavekit_manager/official.py` 中，公钥为空时没有官方来源。
  - 更换为其他地址：在配置文件中写名为 `main` 的来源。已经从 `main` 安装的插件改从新地址更新。
  - 与配置文件中的其他来源都提供同一个插件时，以配置文件中的为准；需要使用官方来源时，在 `[prefer]` 中写 `"main"`。
  - 主地址为 GitHub Pages，无法连接时改用仓库中的同一份文件，此时使用下面的线路。两处的签名相同。
  - 两处都较慢或无法连接时，使用官网上的镜像，见下面的线路。
  - 公钥依次写两把，后一把备用。收到用后一把签名的清单后，前一把失效，并记录在 `文件夹/official.json`。
- **添加来源**：需要名称、`https://` 地址和作者提供的公钥，也可以粘贴作者或官网给出的一段来源信息，自动填写三项。清单和插件包都核对签名，不符的不显示、不安装。添加后可以看到其中的插件，但不表示信任作者。
- **停用和移除**：已安装的插件不受影响，只是不再显示新版本。公钥泄露时仅停用来源还不够，由该公钥签名的链接仍可安装：在后台添加的，取消信任作者；写在配置文件中的，从配置文件中删除。
- **安装命令**：在“市场”下方粘贴，只按格式识别，不会作为系统命令运行。不分大小写，可以省略 `eavekit install`，末尾可以加 `@版本`，不写时安装最新版。确认时始终显示完整的仓库名。

  | 命令 | 安装什么 |
  |---|---|
  | `eavekit install drive` | 官方插件。`eavekit/drive`、`eavekit/eavekit-plugin-drive` 和完整的 GitHub 地址相同 |
  | `eavekit install 作者名/仓库名` | 其他作者的插件。没有这个仓库时，再查找 `作者名/eavekit-plugin-仓库名` |

  - 官方插件只在官方来源和配置文件中的来源查找，没有时提示错误，不读取 GitHub 仓库。
  - 其他作者的插件，读取仓库默认分支根目录的 `eavekit-plugin.json`，其中写明来源的地址和公钥，格式见[投稿说明](https://github.com/eavekit/awesome-eavekit/blob/main/docs/submit.md)。没有写来源的不能安装。
  - 这个文件没有签名，所以只从 GitHub 官方地址直接读取，不使用镜像。无法连接时，请在“来源”中手动添加。
  - 首次安装时显示插件、版本、作者、仓库和公钥指纹，确认并验证身份后添加来源、信任作者，再进入安装确认。公钥与以前信任的不同时会明确提示；已经安装的需要先卸载，才能换用新公钥签名的版本。
- **公钥指纹**：公钥的 base64 文字按 UTF-8 计算 SHA-256，取十六进制的前 16 位，每 4 位用 `-` 隔开。
- **粘贴链接**：可以是 `.eave` 文件的地址，同一位置需要有同名加 `.sig` 的签名；也可以是 GitHub 仓库或发布页，其中需要恰好有一个 `.eave` 和对应的 `.sig`。仓库必须公开。
- **信任作者**：首次安装某位作者的插件时，页面显示作者的 GitHub 用户名、来源和公钥指纹。与作者本人核对指纹后，用通行密钥确认信任，再继续安装。没有签名的一律不安装，无法跳过。
  - 信任的是公钥，不是用户名。同一公钥签名的其他插件和更新不再询问，但每次安装仍需确认；公钥变更后需要重新信任。
  - 一个来源只有一把签名公钥。内置的官方来源和配置文件中的来源默认受信任。
  - 在“来源”中可以查看和取消信任。取消后不能再安装和更新该作者的插件，已安装的继续运行，页面会提示，由管理员决定是否停用。
- **作者和源码**：在插件列表、市场和安装单中显示，只提供链接，不连接 GitHub。官方来源中的插件以签名清单为准；其他插件由插件自己填写，页面会注明，没有填写的显示“未注明”。
- **已审核**：只标注由官方来源的公钥签名的插件，插件和其他来源不能自行标注。表示收录时检查过，不担保没有问题。其他插件不加标签，首次安装时提示插件可以读取和修改网站的全部数据，并要求先信任作者。
- **后续更新**：从 GitHub 安装的，检查同一仓库的最新发布，名称和签名者都不变才视为新版本。通过文件地址安装的，更新时需要重新粘贴。
- **签名者变更**：通过链接和后台添加的来源安装的插件，更新时只接受原签名者。需要更换签名者时，先卸载。
- 多个来源提供同一项目且没有写 `[prefer]` 时，先停用其中一个来源再安装。

### 线路

来源是文件的原始位置，镜像只负责转发。只有 GitHub 有镜像，其他来源都是直连。

- 可用的镜像写在线路清单中。配置文件中写了 `lines` 时每六小时获取一次，获取失败时使用上次的清单或内置清单。清单不包含安装内容，被篡改时最多导致下载失败。
- 自动选择时，每条线路先下载一小段，选择最快的，结果保留一天。无法连接、内容错误或持续低于每秒 20 KB 时，切换到下一条。
- 手动选择时只使用该线路，无法连接时直接提示，不自动切换。
- 镜像由第三方运营，无需信任：文件大小和 SHA-256 直接从 GitHub 获取，一致后再核对签名。早期发布没有 SHA-256，只使用直连。
- 官网镜像 `https://www.muyangplus.top/eavekit/source` 只提供官方来源的文件，与 GitHub 上的相同，核对同样的签名和 SHA-256。下载顺序为：GitHub Pages、速度合格的 GitHub 线路、官网镜像、较慢或刚出过错的线路。清单只在 GitHub Pages 无法连接时才询问它。无法使用时自动跳过，一小时内不再优先尝试，不影响检查更新和安装。
- 镜像能看到服务器的 IP 和下载的文件，看不到其他内容。不希望暴露时，请选择直连。
- 后台添加的来源，地址在 GitHub 上时，插件包和截图也使用这里的线路。清单优先直连，因为镜像可能返回签名有效的旧清单；直连失败时才询问多个镜像，使用其中最新的一份，此时可能较晚看到新版本。写在配置文件中的来源不使用镜像。

在后台填写的地址只使用 `https` 的 443 端口。解析结果中有任何内网地址时不连接，最多跳转三次，每次重新检查，文件有大小上限，每次最多一分钟。

## 更新框架

来源中有新版框架时，“屋檐框架”一行显示更新。安装单中写明：

- 尚不支持新框架的插件，更新后停用。数据不变，等插件发布支持的版本后更新即可恢复。
- 有配套新版本的插件一起更新。
- 没有写明是否支持的插件单独列出。更新后有一个无法启动时，整组回退，框架不更换，页面显示是哪个插件。始终无法启动的，先卸载再更新框架。
- 登录、安全防护等不能停用的插件或内置插件不支持新框架时，不允许更新，并指出是哪个插件。

镜像内置一份框架，后台更新的框架放在 `文件夹` 中。只有对外服务使用更新后的框架，守护进程和安装进程始终使用内置的，因此更新失败时仍能回退。两份框架只能在最后一位版本号上不同，例如内置 `0.1.12` 时，可在后台更新到更高的 `0.1.x`，不能更新到 `0.2`，后者需要更换镜像。镜像中的框架更新后，自动停用后台更新的那一份。

### 换回旧镜像

0.3 以前的插件管理不识别后台更新的框架，直接换回旧镜像会导致后台无法打开。先停止服务，用当前镜像运行一次，再更换：

```bash
python -m eavekit_manager built-in 文件夹
```

该命令只移除后台更新的框架和插件管理，改用镜像内置的版本，不影响其他插件和数据。没有更新过时不做任何操作，因此可以写进回退脚本。退出码为 0 时可以继续更换；不为 0 时按提示处理：安装进程仍在运行，或上次更换版本没有完成。需要用对 `文件夹` 有写入权限的账号运行。更换后，只支持新框架的插件会停用。

启动时无法装配，且使用了后台更新的框架或插件管理时，自动改用内置版本重试，例如硬盘部分损坏时。

插件管理自身的更新方式相同。现成页面 `page.js` 随站点构建，后台更新不会更换它，同一个小版本内新旧版本可以配合使用。

## 发布插件

在自己的电脑上操作，不要在服务器上操作：

```bash
python -m eavekit_manager new-key ~/.config/eave.key                                    # 只做一次
python -m eavekit_manager pack 插件的.whl plugins/ --web 插件的前端.tgz --notes CHANGELOG.md   # 发版时打好的两个包，和仓库里的更新日志
python -m eavekit_manager pack 框架的.whl plugins/ --notes 框架的CHANGELOG.md              # 加入框架后，后台可以更新框架
python -m eavekit_manager publish plugins/ ~/.config/eave.key                           # 生成清单并签名
```

再将整个 `plugins/` 上传到来源的地址。清单 90 天过期，到期前重新签名。已发布的版本内容不能修改。

后台显示的更新内容取自 `CHANGELOG.md` 中对应的版本。更新内容写在 `README.md`“升级记录”中的插件，可以不加 `--notes`。

### 一次完成

编写一个清单文件，每行一个仓库，例如 [examples/shelf.txt](examples/shelf.txt)。下面的命令用 `gh` 获取每个仓库最新的发布和更新日志，然后打包、生成清单并签名。私有仓库需要先运行 `gh auth login`。

```bash
python -m eavekit_manager shelf shelf.txt plugins/ ~/.config/eave.key
```

插件包声明的项目与仓库不符，或占用其他插件的名称时，整批停止。签名前列出尚未签名的每个插件，包括名称、版本、仓库和 SHA-256，核对后输入 `yes` 才签名。任何一步失败时，来源保持不变。私钥只保存在自己的电脑上，不要放进 GitHub 的自动流程。

### 作者

在插件类中写 `authors = ("GitHub用户名",)`，可以写多个。生成清单时写入对应的行，页面注明“由插件自己填写”。不写时显示“未注明”。源码地址取自 `project`。

### 截图

放在插件包的 `eavekit_名字/shots/` 中，依次命名为 `1.webp`、`2.webp`，最多 4 张，每张不超过 400 KB，支持 webp、png 和 jpg，推荐 16:10 的横图。`pyproject.toml` 的 `package-data` 需要包含 `shots/*`。没有截图时，市场显示放大的图标。

### 目录格式

`plugins/` 全部是静态文件，可以放在任何网站上，网站也可以据此生成页面。

| 文件 | 内容 |
|---|---|
| `index.json` | `format` 为 1，`serial` 为清单序号，`until` 为过期时间，`plugins` 中每个插件的每个版本一行。行中的 `languages` 是界面支持的语言，例如 `["zh-CN", "en"]`，从插件包自动得出，无法确定时不写 |
| `index.sig` | 上述文件的签名 |
| `名字-版本.eave` | 插件包，指纹为对应行的 `sha256` |
| `shots/指纹.webp` | 截图，文件名写在对应行的 `shots` 中 |

## 故障处理

| 情况 | 处理方式 |
|---|---|
| 安装过程中断电 | 下次启动时自动处理：新版本已开放服务的继续完成，新数据不丢失；未开放服务的回退，修改过数据表的连同数据库一起恢复 |
| 更新时有用户正在写入 | 旧版本兼容的更新，回退时不改动数据库，写入的内容保留；不兼容的先停止服务再备份，期间无法写入 |
| 新版本修改过数据表并开放过服务，之后无法启动 | 不回退，避免旧备份覆盖新数据。不接受新操作，每分钟重试启动，页面提示需要人工处理：修复插件，或自行从备份恢复 |
| 服务无法停止，或数据库恢复失败 | 不改动数据库，不接受新操作，每分钟重试，页面提示需要人工处理 |
| 站点升级后，在后台安装的插件不兼容 | 服务无法启动，日志中写明是哪个插件。先回退站点，更新插件，再升级站点 |
| 使用几天后需要换回旧版本 | 只新增过表和列的可直接安装旧版本；修改或删除过的无法安装，需要从当时的备份恢复，会丢失之后的数据 |

未测试：多台服务器共用一个数据库，一个站点运行多个服务进程。

## 升级记录

### 0.9.8

各版本的更新内容、升级方法和能否回退，见 [CHANGELOG.md](CHANGELOG.md)。

## 开发

`eavekit_manager/lines.py`、`lines.json` 和 `tests/lines_cases.json` 复制自“软件下载”插件的 `tools/`，请勿在这里修改。`known.json` 是官方插件和标签的英文，内容取自 awesome-eavekit 的 `words.toml` 和 `tags.toml`，没有连接官方来源时使用。awesome-eavekit 增加插件或修改用词后，要同步修改 `known.json`，发版前核对一遍。发版前将 `lines.json` 更新为最新版本：`python eavekit_manager/lines.py --from 线路清单的网址 eavekit_manager/lines.json`。

```bash
pip install vendor/*.whl
pip install --find-links vendor -e '.[dev]'
pytest && (cd web && node --test)
python examples/try.py                       # 启动示例站点
```

[测试方法](https://github.com/eavekit/eavekit/blob/main/docs/test-a-plugin.md) · [发版方法](https://github.com/eavekit/eavekit/blob/main/docs/release.md)

## 许可证

[Apache-2.0](LICENSE)
