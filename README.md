# ABC Tracker

一个面向 AtCoder Beginner Contest 的小型站点，部署在 `/abc/` 路径下，提供两类能力：

- 比赛追踪：抓取 ABC 比赛、题目、排行榜和指定学生账号的提交情况，并用 Flask 页面展示。
- 题面翻译：抓取英文题面，调用硅基流动 API 生成中文 Markdown，再构建为静态 HTML 页面。

当前项目更适合部署在一台长期在线的 Linux 主机上，由 `gunicorn + systemd + nginx` 提供服务。

## 功能概览

### 1. 比赛追踪

- 展示最近的 ABC 比赛列表。
- 展示单场比赛的题目完成情况。
- 区分赛时通过和赛后补题。
- 支持按不同排序方式查看学生表现。
- 通过本地缓存减少对 AtCoder 的重复请求。

### 2. 题面翻译

- 自动抓取某场 ABC 的 A-G 英文题面。
- 调用硅基流动 Chat Completions API 翻译为中文 Markdown。
- 生成每题单页和整场比赛阅读页。
- 自动发布“最新翻译”首页。

## 目录结构

```text
/home/ubuntu/oi/abc
├── app.py
├── README.md
├── requirements.txt
├── students.json
├── abc_cache.json
├── abc_cache.json.lock
├── abc.inc
├── abc.service
├── abc-translate-update.service
├── abc-translate-friday.timer
├── abc-translate-live.timer
└── translate/
    ├── build_pages.py
    ├── update_translate.py
    ├── styles.css
    ├── index.html
    ├── siliconflow.env.example
    ├── siliconflow.env
    ├── update_translate.lock
    └── contests/
        └── abcXXX/
            ├── A.md / A.html
            ├── B.md / B.html
            ├── ...
            ├── index.html
            └── meta.json
```

## 技术栈

- Python 3
- Flask
- gunicorn
- nginx
- systemd
- 原生 `urllib`/`html.parser` 抓取与解析页面

依赖很少，当前 [requirements.txt](/home/ubuntu/oi/abc/requirements.txt:1) 只有：

```text
Flask==3.1.2
gunicorn==25.0.1
```

## 页面与路由

项目线上由 nginx 分流：

- `/abc/`：比赛列表页，反代到 Flask
- `/abc/<number>`：比赛详情页，反代到 Flask
- `/abc/translate/`：最新翻译页，直接读取静态文件
- `/abc/abc451/translate/`：某场比赛的翻译首页
- `/abc/abc451/translate/A.html`：某道题的翻译页面

对应 nginx 配置片段见 [abc.inc](/home/ubuntu/oi/abc/abc.inc:1)。

## 核心文件说明

### `app.py`

主应用文件，负责：

- 加载 `students.json`
- 维护 `abc_cache.json`
- 抓取比赛列表和比赛详情
- 获取排行榜或提交记录
- 启动后台刷新线程
- 提供 Flask 路由

主要页面：

- `/abc/`
- `/abc/<contest_number>`

代码里还保留了一套较早的动态翻译逻辑和 `/translate/` 路由，但当前线上主路径已经切到 `translate/` 目录下的静态页面。

### `translate/update_translate.py`

翻译脚本，负责：

1. 找到最新已开始的 ABC，或使用 `--contest abcXXX` 指定比赛。
2. 抓取该比赛的英文题面。
3. 调用硅基流动 API 翻译。
4. 写入 `translate/contests/abcXXX/*.md`。
5. 写入 `meta.json`。
6. 调用 `build_pages.py` 构建静态页。

### `translate/build_pages.py`

静态构建器，负责：

- 将 Markdown 转换为 HTML
- 为 A-G 单题页生成侧边导航
- 生成整场比赛阅读页 `index.html`
- 将最新一场比赛发布为顶层 `translate/index.html`

### `students.json`

需要追踪的 AtCoder 账号列表。每项通常包含：

```json
{
  "user_id": "example_user",
  "display_name": "example_user",
  "grade": "初二"
}
```

### `abc_cache.json`

运行时缓存文件，当前会保存：

- `contest_list`
- `contest_list_fetched_at`
- `contests`
- `translations`

这是运行产物，内容会随抓取与刷新频繁变化。

## 数据来源与刷新策略

### 比赛列表

项目会抓取：

- `https://atcoder.jp/contests/?lang=en`
- `https://atcoder.jp/contests/archive?lang=en&page=N`

只保留 `CONTEST_START_NUMBER` 之后的比赛，当前代码中起始编号为 `451`。

### 比赛详情

根据比赛状态使用不同数据源：

- 赛中优先读 standings JSON
- 赛后回退到用户 submissions 页面

这样可以在比赛进行时更快获得结果，也能在赛后统计补题情况。

### 刷新间隔

[app.py](/home/ubuntu/oi/abc/app.py:1) 顶部定义了主要刷新常量：

- `LIST_REFRESH_SECONDS = 3600`
- `LIVE_REFRESH_SECONDS = 60`
- `POST_REFRESH_SECONDS = 300`
- `UPCOMING_REFRESH_SECONDS = 3600`
- `TRANSLATE_REFRESH_SECONDS = 1800`

后台线程会每 60 秒检查一次可见比赛是否需要异步刷新。

## 运行要求

### 1. Python 环境

建议使用项目内虚拟环境：

```bash
cd /home/ubuntu/oi/abc
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### 2. AtCoder 登录态

主站和翻译脚本都会读取：

```text
~/.config/atcoder_recent_abc_cookie.txt
```

文件内容应为 `REVEL_SESSION` 的值本身，不需要写 `REVEL_SESSION=` 前缀。

说明：

- 主站在抓取 submissions 和部分 standings 数据时会使用这个 cookie。
- 翻译脚本在抓取进行中比赛的 `tasks` 页面时也会使用这个 cookie。
- 如果没有有效 cookie，比赛刚开始时可能出现题面翻译失败，或提交记录/榜单信息不完整。

### 3. 翻译 API 配置

真实配置文件：

```text
/home/ubuntu/oi/abc/translate/siliconflow.env
```

建议权限：

```bash
chmod 600 /home/ubuntu/oi/abc/translate/siliconflow.env
```

示例：

```env
SILICONFLOW_API_KEY=your-api-key
SILICONFLOW_BASE_URL=https://api.siliconflow.cn/v1
SILICONFLOW_MODEL=deepseek-ai/DeepSeek-V3
ABC_TRANSLATE_WORKERS=7
```

说明：

- `SILICONFLOW_API_KEY`：必填。
- `SILICONFLOW_BASE_URL`：默认 `https://api.siliconflow.cn/v1`。
- `SILICONFLOW_MODEL`：当前建议使用 `deepseek-ai/DeepSeek-V3`。
- `ABC_TRANSLATE_WORKERS`：控制并发翻译数，遇到限流时可调低到 `3` 或 `4`。

## 本地运行

### 启动 Flask

```bash
cd /home/ubuntu/oi/abc
.venv/bin/python app.py
```

默认监听：

```text
127.0.0.1:5006
```

### 或使用 gunicorn

```bash
cd /home/ubuntu/oi/abc
.venv/bin/gunicorn --workers 2 --bind 127.0.0.1:5006 app:app
```

## 翻译流程

翻译任务由 [translate/update_translate.py](/home/ubuntu/oi/abc/translate/update_translate.py:1) 驱动，完整流程如下：

1. 获取最新已开始的 ABC。
2. 抓取任务列表。
3. 抓取各题英文题面。
4. 并发调用硅基流动生成中文 Markdown。
5. 写入 `translate/contests/abcXXX/{A..G}.md`。
6. 生成 `meta.json`。
7. 调用 `build_pages.py` 产出静态 HTML。
8. 更新顶层 `translate/index.html`。

注意：

- 进行中的比赛页面当前通常需要有效的 AtCoder 登录态。
- 如果 `~/.config/atcoder_recent_abc_cookie.txt` 失效，翻译任务可能在抓取题面时直接失败。
- 推荐在比赛开始前提前确认 cookie 仍然可用。

脚本使用文件锁：

```text
translate/update_translate.lock
```

因此定时任务与手动执行不会并发写同一批文件。

## 常用命令

### 手动翻译指定比赛

```bash
set -a
. /home/ubuntu/oi/abc/translate/siliconflow.env
set +a
/home/ubuntu/oi/abc/.venv/bin/python /home/ubuntu/oi/abc/translate/update_translate.py --contest abc451 --force
```

### 只重建已有翻译页面

```bash
/home/ubuntu/oi/abc/.venv/bin/python /home/ubuntu/oi/abc/translate/build_pages.py abc451
```

### 语法检查

```bash
/home/ubuntu/oi/abc/.venv/bin/python -m py_compile app.py translate/update_translate.py translate/build_pages.py
```

### 查看主服务日志

```bash
journalctl -u abc.service -n 100 --no-pager
```

### 查看翻译服务日志

```bash
journalctl -u abc-translate-update.service -n 100 --no-pager
```

### 查看翻译定时器

```bash
systemctl list-timers --all 'abc-translate*' --no-pager
systemctl status abc-translate-friday.timer
```

## systemd 部署

### 主站服务

[abc.service](/home/ubuntu/oi/abc/abc.service:1) 使用 gunicorn 启动 Flask：

```text
WorkingDirectory=/home/ubuntu/oi/abc
ExecStart=/home/ubuntu/oi/abc/.venv/bin/gunicorn --workers 2 --bind 127.0.0.1:5006 app:app
```

### 翻译任务

[abc-translate-update.service](/home/ubuntu/oi/abc/abc-translate-update.service:1) 为一次性任务：

- 读取 `translate/siliconflow.env`
- 执行 `translate/update_translate.py`

### 定时器

[abc-translate-friday.timer](/home/ubuntu/oi/abc/abc-translate-friday.timer:1) 当前配置为：

```text
OnCalendar=Sat *-*-* 20:01:00
```

即每周六 20:01 检查并生成最新翻译，适配北京时间 20:00 开始的 ABC。

## nginx 部署

nginx 需要 `include` [abc.inc](/home/ubuntu/oi/abc/abc.inc:1)，由它完成：

- `/abc/translate/` 静态文件映射
- `/abc/<contest>/translate/` 静态文件映射
- `/abc/` 到 Flask 的反向代理

更新配置后执行：

```bash
sudo nginx -t
sudo systemctl reload nginx
```

## 服务更新步骤

修改仓库内的服务文件后，通常需要同步到 `/etc/systemd/system/`：

```bash
sudo cp abc.service /etc/systemd/system/abc.service
sudo cp abc-translate-update.service /etc/systemd/system/abc-translate-update.service
sudo cp abc-translate-friday.timer /etc/systemd/system/abc-translate-friday.timer
sudo systemctl daemon-reload
sudo systemctl restart abc.service
sudo systemctl disable --now abc-translate-live.timer
sudo systemctl enable --now abc-translate-friday.timer
```

## Markdown 与页面渲染规则

[translate/build_pages.py](/home/ubuntu/oi/abc/translate/build_pages.py:1) 做了一些针对竞赛题面的特殊处理：

- 普通段落里的 `$...$` 和 `\(...\)` 由 MathJax 渲染。
- 样例输入输出保留为 `<pre><code>`。
- 像输入格式这种“更像数学排版”的代码块，会转成 `.math-format`。
- 代码块中的空格会规范成 `\quad` 形式，便于公式显示。
- 下标和逗号空格会做轻微清洗，例如 `P _ 1` 会变成 `P_1`。

这些规则在构建阶段统一生效，因此重新运行 `build_pages.py` 即可批量更新页面表现。

## 注意事项

- 不要提交 `translate/siliconflow.env`，其中包含 API Key。
- `abc_cache.json` 是运行缓存，不适合作为“人工维护的数据源”。
- `--force` 会覆盖指定比赛已有的 Markdown 翻译。
- 如果只改样式或 Markdown 渲染逻辑，通常不需要重新调用翻译 API。
- AtCoder 页面结构变化后，抓取和解析逻辑可能需要同步调整。
- 如果 AtCoder 的登录态过期，主站榜单和进行中比赛翻译都可能受影响。

## 快速排障

### 比赛页为空

优先检查：

- Flask 服务是否在运行
- `abc_cache.json` 是否可写
- 目标主机能否访问 `atcoder.jp`

### 看不到翻译页

优先检查：

- `translate/contests/abcXXX/` 是否生成了 `index.html`
- nginx 的 `alias` 是否正确
- `build_pages.py` 是否执行成功

### 翻译任务没生成内容

优先检查：

- `translate/siliconflow.env` 是否存在
- `SILICONFLOW_API_KEY` 是否生效
- `~/.config/atcoder_recent_abc_cookie.txt` 是否存在且仍然有效
- API 是否限流
- AtCoder 题面页是否需要登录后才能访问
- `journalctl -u abc-translate-update.service` 日志输出
