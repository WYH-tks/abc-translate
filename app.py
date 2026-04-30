import concurrent.futures
import fcntl
import html
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

from flask import Flask, abort, render_template_string, request


BASE_URL = "https://atcoder.jp"
JST = timezone(timedelta(hours=9))
CN_TZ = timezone(timedelta(hours=8))
APP_ROOT = os.path.dirname(os.path.abspath(__file__))
CACHE_FILE = os.path.join(APP_ROOT, "abc_cache.json")
STUDENTS_FILE = os.path.join(APP_ROOT, "students.json")
COOKIE_FILE = os.path.expanduser("~/.config/atcoder_recent_abc_cookie.txt")
CONTEST_START_NUMBER = 451
LIST_REFRESH_SECONDS = 3600
LIVE_REFRESH_SECONDS = 60
POST_REFRESH_SECONDS = 300
UPCOMING_REFRESH_SECONDS = 3600
TRANSLATE_REFRESH_SECONDS = 1800
MAX_WORKERS = 2
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0 Safari/537.36"


app = Flask(__name__)
cache_lock = threading.Lock()
request_lock = threading.Lock()
refresh_lock = threading.Lock()
translation_refresh_lock = threading.Lock()
next_request_at = 0.0
refreshing_contests = set()
refreshing_translations = set()
cache_state = {"contest_list": [], "contest_list_fetched_at": 0, "contests": {}}
CACHE_LOCK_FILE = f"{CACHE_FILE}.lock"


HTML_HOME = """
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>ABC比赛情况收集</title>
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Fira+Code:wght@400;500&family=Inter:wght@300;400;600&display=swap');
        :root {
            --success: #10b981;
            --warning: #f59e0b;
            --bg: #0b0f1a;
            --card-bg: rgba(30, 41, 59, 0.7);
            --border: rgba(255, 255, 255, 0.1);
            --text: #f1f5f9;
            --muted: #94a3b8;
        }
        * { box-sizing: border-box; }
        body {
            margin: 0;
            min-height: 100vh;
            font-family: 'Inter', sans-serif;
            color: var(--text);
            background:
                radial-gradient(circle at 20% 20%, rgba(99, 102, 241, 0.15), transparent 25%),
                radial-gradient(circle at 80% 80%, rgba(16, 185, 129, 0.1), transparent 25%),
                linear-gradient(135deg, #0b0f1a, #101827 52%, #111827);
        }
        .shell { max-width: 1100px; margin: 0 auto; padding: 40px 20px 56px; }
        .title { margin: 0 0 24px; font-size: clamp(2.3rem, 5vw, 3.8rem); font-weight: 600; letter-spacing: -0.05em; }
        .board-head {
            display: grid;
            grid-template-columns: 1.9fr 220px 140px;
            gap: 16px;
            align-items: center;
            padding: 0 8px 12px;
            color: var(--muted);
            font-size: 0.84rem;
            text-transform: uppercase;
            letter-spacing: 0.14em;
        }
        .card-list {
            display: grid;
            gap: 14px;
        }
        .contest-row {
            display: grid;
            grid-template-columns: 1.9fr 220px 140px;
            gap: 16px;
            align-items: center;
            padding: 20px 22px;
            text-decoration: none;
            color: inherit;
            background: var(--card-bg);
            border: 1px solid var(--border);
            border-radius: 22px;
            backdrop-filter: blur(12px);
            transition: transform 0.24s ease, border-color 0.24s ease, box-shadow 0.24s ease, background 0.24s ease;
        }
        .contest-row:hover {
            transform: translateY(-6px);
            border-color: rgba(99, 102, 241, 0.35);
            box-shadow: 0 18px 36px rgba(0,0,0,0.28);
            background: rgba(30, 41, 59, 0.88);
        }
        .contest-title strong { display: block; font-size: 1rem; font-weight: 600; }
        .time { font-family: 'Fira Code', monospace; font-size: 0.9rem; color: var(--muted); }
        .pill {
            display: inline-flex;
            align-items: center;
            padding: 7px 12px;
            border-radius: 999px;
            font-size: 0.84rem;
            font-weight: 600;
            width: fit-content;
        }
        .pill.future { color: #93c5fd; background: rgba(59, 130, 246, 0.14); }
        .pill.live { color: #fbbf24; background: rgba(245, 158, 11, 0.14); }
        .pill.done { color: #6ee7b7; background: rgba(16, 185, 129, 0.14); }
        .empty { padding: 32px 24px; color: var(--muted); }
        .footer {
            margin-top: 22px;
            text-align: center;
            font-size: 0.84rem;
            color: var(--muted);
        }
        .footer a {
            color: var(--muted);
            text-decoration: none;
        }
        .footer a:hover { color: var(--text); }
        @media (max-width: 860px) {
            .board-head { display: none; }
            .contest-row { grid-template-columns: 1fr; gap: 10px; align-items: start; }
        }
    </style>
</head>
<body>
    <main class="shell">
        <h1 class="title">ABC比赛情况收集</h1>
        <section class="board">
            <div class="board-head">
                <div>Contest</div>
                <div>Start</div>
                <div>Status</div>
            </div>
            <div class="card-list">
            {% if contests %}
                {% for contest in contests %}
                <a class="contest-row" href="/abc/{{ contest.number }}">
                    <div class="contest-title">
                        <strong>{{ contest.title }}</strong>
                    </div>
                    <div class="time">{{ contest.start_display }}</div>
                    <div><span class="pill {{ contest.status_class }}">{{ contest.status_label }}</span></div>
                </a>
                {% endfor %}
            {% else %}
                <div class="empty">暂无可显示比赛。</div>
            {% endif %}
            </div>
        </section>
        <div class="footer"><a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">赣ICP备2026000833号-1</a></div>
    </main>
</body>
</html>
"""


HTML_DETAIL = """
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    {% if auto_refresh_seconds %}
    <meta http-equiv="refresh" content="{{ auto_refresh_seconds }}">
    {% endif %}
    <title>ABC{{ contest.number }} Tracker</title>
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;700&family=IBM+Plex+Sans+JP:wght@400;500;700&family=Fira+Code:wght@400;500&display=swap');
        :root {
            --bg: #10141d;
            --bg-soft: #171d28;
            --card: rgba(18, 24, 34, 0.82);
            --line: rgba(255,255,255,0.09);
            --text: #eef2f7;
            --muted: #97a3b7;
            --accent: #ff8640;
            --accent-soft: rgba(255, 134, 64, 0.12);
            --good: #5fd89b;
            --after: #9ec5ff;
            --link: #ffc978;
        }
        * { box-sizing: border-box; }
        body {
            margin: 0;
            min-height: 100vh;
            color: var(--text);
            font-family: 'IBM Plex Sans JP', sans-serif;
            background:
                radial-gradient(circle at top left, rgba(255, 134, 64, 0.16), transparent 28%),
                radial-gradient(circle at 85% 15%, rgba(95, 216, 155, 0.14), transparent 24%),
                linear-gradient(160deg, #0e131a, #131927 40%, #0c1118);
        }
        a { color: inherit; }
        .shell { max-width: 1100px; margin: 0 auto; padding: 28px 16px 40px; }
        .toolbar {
            display: flex;
            justify-content: space-between;
            gap: 18px;
            align-items: flex-start;
            margin-bottom: 16px;
        }
        .title-wrap { max-width: 760px; }
        .title-line {
            display: flex;
            align-items: center;
            gap: 12px;
            flex-wrap: wrap;
            margin-bottom: 6px;
        }
        .back { text-decoration: none; color: var(--muted); font-size: 0.92rem; }
        h1 {
            margin: 0;
            font-family: 'Space Grotesk', sans-serif;
            font-size: clamp(1.9rem, 3vw, 3rem);
            letter-spacing: -0.06em;
            line-height: 0.92;
        }
        .contest-meta, .status-line {
            color: var(--muted);
            display: flex;
            flex-wrap: wrap;
            gap: 12px;
            font-size: 0.9rem;
        }
        .action-col {
            display: grid;
            gap: 12px;
            justify-items: end;
        }
        .legend {
            display: flex;
            flex-wrap: wrap;
            gap: 10px 14px;
            justify-content: flex-end;
            color: var(--muted);
            font-size: 0.86rem;
        }
        .legend-item {
            display: inline-flex;
            align-items: center;
            gap: 6px;
        }
        .enter-btn, .sort-btn {
            text-decoration: none;
            border-radius: 999px;
            transition: transform 0.15s ease, background 0.15s ease;
        }
        .action-buttons {
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            justify-content: flex-end;
        }
        .enter-btn {
            display: inline-flex;
            align-items: center;
            gap: 10px;
            padding: 12px 18px;
            background: linear-gradient(135deg, #ff8640, #ffba63);
            color: #23170d;
            font-weight: 700;
        }
        .enter-btn:hover { transform: translateY(-1px); }
        .translate-btn {
            background: linear-gradient(135deg, #5fd89b, #9ec5ff);
        }
        .sort-bar {
            display: flex;
            gap: 10px;
            flex-wrap: wrap;
        }
        .sort-btn {
            padding: 10px 14px;
            background: rgba(255,255,255,0.06);
            border: 1px solid var(--line);
            color: var(--muted);
            font-weight: 600;
        }
        .sort-btn.active {
            background: var(--accent-soft);
            color: var(--text);
            border-color: rgba(255, 134, 64, 0.35);
        }
        .panel {
            background: var(--card);
            border: 1px solid var(--line);
            border-radius: 20px;
            box-shadow: 0 20px 60px rgba(0,0,0,0.22);
            overflow: hidden;
            backdrop-filter: blur(18px);
        }
        .error-box {
            margin-bottom: 14px;
            padding: 12px 14px;
            border-radius: 16px;
            background: rgba(181, 73, 73, 0.14);
            border: 1px solid rgba(181, 73, 73, 0.28);
            color: #ffc7c7;
        }
        .table-wrap { overflow-x: auto; }
        table {
            width: 100%;
            border-collapse: collapse;
            min-width: 760px;
        }
        th, td {
            border-bottom: 1px solid var(--line);
            text-align: center;
            padding: 10px 8px;
        }
        th {
            background: rgba(255,255,255,0.04);
            position: sticky;
            top: 0;
            z-index: 1;
            font-size: 0.88rem;
            color: var(--muted);
            text-transform: uppercase;
            letter-spacing: 0.12em;
        }
        tbody tr:hover { background: rgba(255,255,255,0.03); }
        tbody tr:last-child td { border-bottom: none; }
        .student-col {
            text-align: left;
            width: 118px;
            min-width: 118px;
        }
        .student-id {
            display: block;
            font-size: 0.98rem;
            font-weight: 700;
            text-decoration: none;
            line-height: 1.25;
            overflow-wrap: anywhere;
        }
        .grade-middle2 { color: #60a5fa; }
        .grade-middle3 { color: #34d399; }
        .grade-high1 { color: #fbbf24; }
        .grade-high2 { color: #fbbf24; }
        .grade-high3 { color: #fbbf24; }
        .grade-unknown { color: var(--muted); }
        .task-head a {
            color: var(--link);
            text-decoration: none;
            font-family: 'Fira Code', monospace;
            font-size: 0.9rem;
        }
        .status-cell a {
            text-decoration: none;
            font-size: 1.08rem;
        }
        .contest-ok { color: var(--good); }
        .after-ok { color: var(--after); }
        .empty-state {
            padding: 32px 20px;
            color: var(--muted);
        }
        .footer {
            margin-top: 18px;
            text-align: center;
            color: var(--muted);
            font-size: 0.84rem;
        }
        .footer a {
            color: var(--muted);
            text-decoration: none;
        }
        .footer a:hover { color: var(--text); }
        @media (max-width: 860px) {
            .toolbar { flex-direction: column; }
            .action-col { justify-items: start; }
            .action-buttons { justify-content: flex-start; }
            .legend { justify-content: flex-start; }
        }
    </style>
</head>
<body>
    <main class="shell">
        {% if error %}
        <div class="error-box">{{ error }}</div>
        {% endif %}
        <section class="toolbar">
            <div class="title-wrap">
                <a class="back" href="/abc/">← 返回</a>
                <div class="title-line">
                    <h1>AtCoder Beginner Contest {{ contest.number }}</h1>
                </div>
                <div class="contest-meta">
                    <span>{{ contest.start_display }}</span>
                </div>
            </div>
            <div class="action-col">
                <div class="action-buttons">
                    <a class="enter-btn" href="{{ contest.official_url }}" target="_blank" rel="noopener noreferrer">进入比赛</a>
                    <a class="enter-btn translate-btn" href="/abc/{{ contest.contest_id }}/translate">查看翻译</a>
                </div>
                <div class="sort-bar">
                    <a class="sort-btn {% if sort_mode == 'contest' %}active{% endif %}" href="/abc/{{ contest.number }}?sort=contest">按赛时排序</a>
                    <a class="sort-btn {% if sort_mode == 'complete' %}active{% endif %}" href="/abc/{{ contest.number }}?sort=complete">按完成排序</a>
                </div>
                <div class="legend">
                    <span class="legend-item"><span class="contest-ok">✅</span> 赛时通过</span>
                    <span class="legend-item"><span class="after-ok">👌</span> 赛后补题通过</span>
                </div>
            </div>
        </section>

        <section class="panel">
            {% if not tasks %}
            <div class="empty-state">{% if loading %}数据后台加载中，请稍后刷新。{% else %}比赛尚未开始或题目列表暂不可见。{% endif %}</div>
            {% else %}
            <div class="table-wrap">
                <table>
                    <thead>
                        <tr>
                            <th class="student-col">ID</th>
                            <th>年级</th>
                            {% for task in tasks %}
                            <th class="task-head">
                                <a href="{{ task.task_url }}" target="_blank" rel="noopener noreferrer">{{ task.label }}</a>
                            </th>
                            {% endfor %}
                        </tr>
                    </thead>
                    <tbody>
                        {% if not rows and loading %}
                        <tr>
                            <td colspan="{{ 2 + tasks|length }}" class="empty-state">数据后台加载中，请稍后刷新。</td>
                        </tr>
                        {% endif %}
                        {% for student in rows %}
                        <tr>
                            <td class="student-col">
                                <span class="student-id {{ student.grade_class }}">{{ student.display_name }}</span>
                            </td>
                            <td><span class="{{ student.grade_class }}">{{ student.grade }}</span></td>
                            {% for task in tasks %}
                            {% set status = student.task_results.get(task.task_id) %}
                            <td class="status-cell">
                                {% if status and status.kind == 'contest' %}
                                    <a class="contest-ok" href="{{ status.submissions_url }}" target="_blank" rel="noopener noreferrer" title="查看赛时提交记录">✅</a>
                                {% elif status and status.kind == 'practice' %}
                                    <a class="after-ok" href="{{ status.submissions_url }}" target="_blank" rel="noopener noreferrer" title="查看赛后提交记录">👌</a>
                                {% endif %}
                            </td>
                            {% endfor %}
                        </tr>
                        {% endfor %}
                    </tbody>
                </table>
            </div>
            {% endif %}
        </section>
        <div class="footer"><a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">赣ICP备2026000833号-1</a></div>
    </main>
</body>
</html>
"""


class ContestRowParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self._in_tr = False
        self._in_td = False
        self._current_cells = []
        self._cell_text = []
        self._current_contest_id = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "tr":
            self._in_tr = True
            self._current_cells = []
            self._current_contest_id = None
        elif self._in_tr and tag == "td":
            self._in_td = True
            self._cell_text = []
        elif self._in_td and tag == "a":
            href = attrs.get("href", "")
            match = re.fullmatch(r"/contests/(abc\d+)", href)
            if match:
                self._current_contest_id = match.group(1)

    def handle_data(self, data):
        if self._in_td:
            self._cell_text.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self._in_td:
            cell = " ".join("".join(self._cell_text).split())
            self._current_cells.append(cell)
            self._in_td = False
            self._cell_text = []
        elif tag == "tr" and self._in_tr:
            self._in_tr = False
            if self._current_contest_id and len(self._current_cells) >= 3:
                self.rows.append(
                    {
                        "contest_id": self._current_contest_id,
                        "start_text": self._current_cells[0],
                        "title_text": self._current_cells[1],
                        "duration_text": self._current_cells[2],
                    }
                )


class TaskParser(HTMLParser):
    def __init__(self, contest_id):
        super().__init__()
        self.contest_id = contest_id
        self.tasks = []
        self._in_tr = False
        self._in_td = False
        self._cells = []
        self._cell_text = []
        self._first_href = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "tr":
            self._in_tr = True
            self._cells = []
            self._first_href = None
        elif self._in_tr and tag == "td":
            self._in_td = True
            self._cell_text = []
        elif self._in_td and tag == "a" and not self._first_href:
            href = attrs.get("href", "")
            match = re.fullmatch(rf"/contests/{re.escape(self.contest_id)}/tasks/({re.escape(self.contest_id)}_[a-z])", href)
            if match:
                self._first_href = href

    def handle_data(self, data):
        if self._in_td:
            self._cell_text.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self._in_td:
            cell = " ".join("".join(self._cell_text).split())
            self._cells.append(cell)
            self._in_td = False
            self._cell_text = []
        elif tag == "tr" and self._in_tr:
            self._in_tr = False
            if self._first_href and len(self._cells) >= 2:
                self.tasks.append(
                    {
                        "label": self._cells[0],
                        "task_id": self._first_href.rsplit("/", 1)[-1],
                        "title": self._cells[1],
                        "task_url": f"{BASE_URL}{self._first_href}",
                    }
                )


def load_students():
    with open(STUDENTS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


STUDENTS = load_students()


def load_cache():
    global cache_state
    if not os.path.exists(CACHE_FILE):
        return
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cache_state = data
    except Exception:
        cache_state = {"contest_list": [], "contest_list_fetched_at": 0, "contests": {}}


def save_cache():
    os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)
    tmp_path = f"{CACHE_FILE}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(CACHE_LOCK_FILE, "a", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(cache_state, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, CACHE_FILE)
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def read_cookie():
    if not os.path.exists(COOKIE_FILE):
        return None
    with open(COOKIE_FILE, "r", encoding="utf-8") as f:
        value = f.read().strip()
    return value or None


def build_opener():
    opener = urllib.request.build_opener()
    headers = [("User-Agent", USER_AGENT)]
    cookie = read_cookie()
    if cookie:
        headers.append(("Cookie", f"REVEL_SESSION={cookie}"))
    opener.addheaders = headers
    return opener


def throttle_request():
    global next_request_at
    with request_lock:
        now = time.time()
        if now < next_request_at:
            time.sleep(next_request_at - now)
        next_request_at = time.time() + 0.45


def fetch_text(url, retries=3):
    opener = build_opener()
    last_exc = None
    for attempt in range(retries):
        throttle_request()
        try:
            with opener.open(url, timeout=20) as response:
                return response.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code == 429 and attempt + 1 < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
    if last_exc:
        raise last_exc
    raise RuntimeError(f"failed to fetch {url}")


def fetch_json(url, retries=3):
    return json.loads(fetch_text(url, retries=retries))


def parse_jst(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S%z")


def parse_duration_minutes(text):
    hours, minutes = text.split(":")
    return int(hours) * 60 + int(minutes)


def clean_title(text):
    text = " ".join(text.split())
    text = re.sub(r"^[^A-Za-z0-9\u4e00-\u9fffＡ-Ｚａ-ｚ０-９]+", "", text)
    return text


def contest_status(start_dt, end_dt):
    now = datetime.now(JST)
    if now < start_dt:
        return "upcoming"
    if start_dt <= now < end_dt:
        return "ongoing"
    return "finished"


def contest_status_label(status):
    return {
        "upcoming": "即将开始",
        "ongoing": "比赛进行中",
        "finished": "已结束",
    }[status]


def contest_status_class(status):
    return {
        "upcoming": "future",
        "ongoing": "live",
        "finished": "done",
    }[status]


def format_home_time(dt):
    return dt.astimezone(CN_TZ).strftime("%Y-%m-%d %H:%M")


def format_detail_time(dt):
    return dt.astimezone(CN_TZ).strftime("%Y-%m-%d %H:%M:%S")


def list_refresh_interval():
    return LIST_REFRESH_SECONDS


def contest_refresh_interval(status):
    if status == "ongoing":
        return LIVE_REFRESH_SECONDS
    if status == "finished":
        return POST_REFRESH_SECONDS
    return UPCOMING_REFRESH_SECONDS


def fetch_contest_rows(url):
    html = fetch_text(url)
    parser = ContestRowParser()
    parser.feed(html)
    return parser.rows


def build_contest_list():
    contests = {}
    for row in fetch_contest_rows(f"{BASE_URL}/contests/?lang=en"):
        number = int(row["contest_id"][3:])
        if number < CONTEST_START_NUMBER:
            continue
        contests[row["contest_id"]] = row

    page = 1
    while True:
        rows = fetch_contest_rows(f"{BASE_URL}/contests/archive?lang=en&page={page}")
        if not rows:
            break
        min_number = None
        for row in rows:
            number = int(row["contest_id"][3:])
            min_number = number if min_number is None else min(min_number, number)
            if number < CONTEST_START_NUMBER:
                continue
            contests[row["contest_id"]] = row
        if min_number is not None and min_number < CONTEST_START_NUMBER:
            break
        page += 1

    result = []
    for contest_id, row in contests.items():
        number = int(contest_id[3:])
        start_dt = parse_jst(row["start_text"])
        duration_minutes = parse_duration_minutes(row["duration_text"])
        end_dt = start_dt + timedelta(minutes=duration_minutes)
        status = contest_status(start_dt, end_dt)
        title = clean_title(row["title_text"])
        result.append(
            {
                "contest_id": contest_id,
                "number": number,
                "title": title,
                "subtitle": f"{contest_status_label(status)} · {row['duration_text']}",
                "official_url": f"{BASE_URL}/contests/{contest_id}",
                "start_time": start_dt.isoformat(),
                "end_time": end_dt.isoformat(),
                "duration_minutes": duration_minutes,
                "duration_display": row["duration_text"],
                "start_display": format_home_time(start_dt),
                "status": status,
                "status_label": contest_status_label(status),
                "status_class": contest_status_class(status),
            }
        )

    result.sort(
        key=lambda item: (
            0 if item["status"] == "upcoming" else 1,
            item["start_time"] if item["status"] == "upcoming" else "",
            "" if item["status"] == "upcoming" else item["start_time"],
        ),
        reverse=False,
    )
    upcoming = [item for item in result if item["status"] == "upcoming"]
    rest = [item for item in result if item["status"] != "upcoming"]
    rest.sort(key=lambda item: item["start_time"], reverse=True)
    return upcoming + rest


def with_live_status(contest):
    start_dt = datetime.fromisoformat(contest["start_time"])
    end_dt = datetime.fromisoformat(contest["end_time"])
    status = contest_status(start_dt, end_dt)
    updated = dict(contest)
    updated["status"] = status
    updated["status_label"] = contest_status_label(status)
    updated["status_class"] = contest_status_class(status)
    updated["subtitle"] = f"{updated['status_label']} · {updated['duration_display']}"
    return updated


def get_contest_list():
    with cache_lock:
        stale = (time.time() - cache_state.get("contest_list_fetched_at", 0)) > list_refresh_interval()
        cached = [with_live_status(contest) for contest in cache_state.get("contest_list", [])]
        if cached and cached != cache_state.get("contest_list", []):
            cache_state["contest_list"] = cached
            save_cache()
    if cached and not stale:
        return cached

    contests = build_contest_list()
    with cache_lock:
        cache_state["contest_list"] = contests
        cache_state["contest_list_fetched_at"] = time.time()
        save_cache()
    return contests


def find_contest(contest_number):
    contests = get_contest_list()
    for contest in contests:
        if contest["number"] == contest_number:
            return contest
    return None


def fetch_tasks(contest_id):
    try:
        html = fetch_text(f"{BASE_URL}/contests/{contest_id}/tasks?lang=en")
    except urllib.error.HTTPError:
        return []
    parser = TaskParser(contest_id)
    parser.feed(html)
    return parser.tasks


def fetch_standings_json(contest_id):
    try:
        data = fetch_json(f"{BASE_URL}/contests/{contest_id}/standings/json")
    except urllib.error.HTTPError:
        return None
    if not isinstance(data, dict):
        return None
    return data


def tasks_from_standings(contest_id, standings):
    tasks = []
    for item in standings.get("TaskInfo", []):
        label = item.get("Assignment")
        task_screen_name = item.get("TaskScreenName")
        if not (label and task_screen_name):
            continue
        title = (item.get("TaskName") or "").strip()
        tasks.append(
            {
                "label": label,
                "task_id": task_screen_name,
                "title": title or label,
                "task_url": f"{BASE_URL}/contests/{contest_id}/tasks/{task_screen_name}",
            }
        )
    return tasks


def parse_submission_rows(html):
    tbody_match = re.search(r"<tbody>(.*?)</tbody>", html, re.S)
    if not tbody_match:
        return []
    rows = []
    for raw_row in re.findall(r"<tr>(.*?)</tr>", tbody_match.group(1), re.S):
        time_match = re.search(r"<time[^>]*>([^<]+)</time>", raw_row)
        task_match = re.search(r'/contests/[^/]+/tasks/([a-z0-9_]+)">([A-Z])(?:\s*-\s*([^<]+))?</a>', raw_row)
        status_match = re.search(r'title="([^"]+)">([A-Z]+)</span>', raw_row)
        detail_match = re.search(r'<a href="(/contests/[^"]+/submissions/\d+)" class="submission-details-link">', raw_row)
        if not (time_match and task_match and status_match):
            continue
        rows.append(
            {
                "time": time_match.group(1),
                "task_id": task_match.group(1),
                "label": task_match.group(2),
                "title": task_match.group(3) or "",
                "status_text": status_match.group(2),
                "status_title": status_match.group(1),
                "detail_url": f"{BASE_URL}{detail_match.group(1)}" if detail_match else None,
            }
        )
    return rows


def fetch_user_submissions(contest_id, user_id):
    submissions = []
    page = 1
    while True:
        params = {"f.User": user_id, "lang": "en"}
        if page > 1:
            params["page"] = page
        url = f"{BASE_URL}/contests/{contest_id}/submissions?{urllib.parse.urlencode(params)}"
        html = fetch_text(url)
        if "<title>Sign In - AtCoder</title>" in html:
            raise RuntimeError("AtCoder submission pages require a valid REVEL_SESSION cookie.")
        rows = parse_submission_rows(html)
        if not rows:
            break
        submissions.extend(rows)
        if len(rows) < 20:
            break
        page += 1
    return submissions


def build_task_result(contest_id, user_id, task_id, accepted_at, in_contest):
    params = urllib.parse.urlencode({"f.Task": task_id, "f.User": user_id, "lang": "en"})
    return {
        "kind": "contest" if in_contest else "practice",
        "accepted_at": accepted_at.isoformat(),
        "submissions_url": f"{BASE_URL}/contests/{contest_id}/submissions?{params}",
    }


def build_student_row(student, contest, tasks, submissions):
    end_dt = datetime.fromisoformat(contest["end_time"])
    task_results = {}
    for task in tasks:
        accepted = []
        for row in submissions:
            if row["task_id"] == task["task_id"] and row["status_text"] == "AC":
                accepted.append(parse_jst(row["time"]))
        if not accepted:
            continue
        first_ac = min(accepted)
        task_results[task["task_id"]] = build_task_result(
            contest["contest_id"],
            student["user_id"],
            task["task_id"],
            first_ac,
            first_ac <= end_dt,
        )

    contest_count = sum(1 for result in task_results.values() if result["kind"] == "contest")
    practice_count = sum(1 for result in task_results.values() if result["kind"] == "practice")
    grade_key = grade_class(student.get("grade", "未知"))
    return {
        "user_id": student["user_id"],
        "display_name": student.get("display_name", student["user_id"]),
        "grade": student.get("grade", "未知"),
        "grade_class": grade_key,
        "contest_count": contest_count,
        "practice_count": practice_count,
        "task_results": task_results,
    }


def build_student_row_from_standings(student, contest, tasks, standing_row):
    start_dt = datetime.fromisoformat(contest["start_time"])
    task_results = {}
    standing_results = standing_row.get("TaskResults", {})
    for task in tasks:
        result = standing_results.get(task["task_id"]) or {}
        if result.get("Score", 0) <= 0:
            continue
        elapsed_ns = max(0, int(result.get("Elapsed", 0) or 0))
        accepted_at = start_dt + timedelta(microseconds=elapsed_ns // 1000)
        task_results[task["task_id"]] = build_task_result(
            contest["contest_id"],
            student["user_id"],
            task["task_id"],
            accepted_at,
            True,
        )

    contest_count = len(task_results)
    grade_key = grade_class(student.get("grade", "未知"))
    return {
        "user_id": student["user_id"],
        "display_name": student.get("display_name", student["user_id"]),
        "grade": student.get("grade", "未知"),
        "grade_class": grade_key,
        "contest_count": contest_count,
        "practice_count": 0,
        "task_results": task_results,
    }


def refresh_ongoing_contest_data(contest):
    standings = fetch_standings_json(contest["contest_id"])
    if not standings:
        return None

    tasks = tasks_from_standings(contest["contest_id"], standings)
    if not tasks:
        return None

    standings_map = {row.get("UserScreenName"): row for row in standings.get("StandingsData", [])}
    student_rows = []
    for student in STUDENTS:
        row = standings_map.get(student["user_id"])
        if row:
            student_rows.append(build_student_row_from_standings(student, contest, tasks, row))
        else:
            student_rows.append(build_student_row(student, contest, tasks, []))

    student_rows.sort(key=lambda row: row["user_id"].lower())
    return {
        "contest_id": contest["contest_id"],
        "fetched_at": time.time(),
        "tasks": tasks,
        "students": student_rows,
        "error": None,
        "loading": False,
    }


def grade_class(grade):
    grade = str(grade)
    if grade in {"初二"}:
        return "grade-middle2"
    if grade in {"初三"}:
        return "grade-middle3"
    if grade in {"初一", "初中"}:
        return "grade-middle2"
    if grade in {"高一"}:
        return "grade-high1"
    if grade in {"高二"}:
        return "grade-high2"
    if grade in {"高三"}:
        return "grade-high3"
    return "grade-unknown"


def refresh_contest_data(contest):
    if contest["status"] == "ongoing":
        live_data = refresh_ongoing_contest_data(contest)
        if live_data:
            return live_data

    tasks = fetch_tasks(contest["contest_id"])
    data = {
        "contest_id": contest["contest_id"],
        "fetched_at": time.time(),
        "tasks": tasks,
        "students": [],
        "error": None,
        "loading": False,
    }
    if not tasks:
        return data

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_map = {
                executor.submit(fetch_user_submissions, contest["contest_id"], student["user_id"]): student
                for student in STUDENTS
            }
            student_rows = []
            for future in concurrent.futures.as_completed(future_map):
                student = future_map[future]
                submissions = future.result()
                student_rows.append(build_student_row(student, contest, tasks, submissions))
    except Exception as exc:
        data["error"] = str(exc)
        return data

    student_rows.sort(key=lambda row: row["user_id"].lower())
    data["students"] = student_rows
    return data


def contest_data_stale(contest, cached):
    if not cached:
        return True
    refresh_seconds = contest_refresh_interval(contest["status"])
    return (time.time() - cached.get("fetched_at", 0)) > refresh_seconds


def set_cached_contest_data(contest_id, data):
    with cache_lock:
        cache_state.setdefault("contests", {})[contest_id] = data
        save_cache()


def build_placeholder_data(contest):
    return {
        "contest_id": contest["contest_id"],
        "fetched_at": 0,
        "tasks": fetch_tasks(contest["contest_id"]),
        "students": [],
        "error": None,
        "loading": True,
    }


def refresh_contest_data_job(contest):
    try:
        fresh = refresh_contest_data(contest)
        set_cached_contest_data(contest["contest_id"], fresh)
    finally:
        with refresh_lock:
            refreshing_contests.discard(contest["contest_id"])


def queue_contest_refresh(contest):
    with refresh_lock:
        if contest["contest_id"] in refreshing_contests:
            return False
        refreshing_contests.add(contest["contest_id"])
    thread = threading.Thread(target=refresh_contest_data_job, args=(contest,), daemon=True)
    thread.start()
    return True


def get_cached_contest_data(contest):
    contest_id = contest["contest_id"]
    with cache_lock:
        cached = cache_state.get("contests", {}).get(contest_id)
    if cached and not contest_data_stale(contest, cached):
        return cached
    if cached:
        queue_contest_refresh(contest)
        return cached

    placeholder = build_placeholder_data(contest)
    set_cached_contest_data(contest_id, placeholder)
    queue_contest_refresh(contest)
    return placeholder


def sorted_rows(rows, mode):
    if mode == "complete":
        return sorted(
            rows,
            key=lambda row: (-(row["contest_count"] + row["practice_count"]), -row["contest_count"], row["user_id"].lower()),
        )
    return sorted(
        rows,
        key=lambda row: (-row["contest_count"], -row["practice_count"], row["user_id"].lower()),
    )


def background_refresh_loop():
    while True:
        try:
            contests = get_contest_list()
            visible = []
            for contest in contests:
                if contest["status"] in {"ongoing", "upcoming"}:
                    visible.append(contest)
            finished = [contest for contest in contests if contest["status"] == "finished"][:2]
            visible.extend(finished)
            for contest in visible:
                with cache_lock:
                    cached = cache_state.get("contests", {}).get(contest["contest_id"])
                if contest_data_stale(contest, cached):
                    queue_contest_refresh(contest)
        except Exception:
            pass
        time.sleep(60)


@app.route("/abc/")
def abc_home():
    now = datetime.now(JST)
    contests = []
    for contest in get_contest_list():
        start_dt = datetime.fromisoformat(contest["start_time"])
        if contest["status"] == "upcoming" and (start_dt - now).total_seconds() > 24 * 3600:
            continue
        contests.append(contest)
    updated_at = datetime.fromtimestamp(cache_state.get("contest_list_fetched_at", 0), JST).strftime("%Y-%m-%d %H:%M:%S JST")
    return render_template_string(HTML_HOME, contests=contests, updated_at=updated_at)


@app.route("/abc/<int:contest_number>")
def abc_detail(contest_number):
    sort_mode = request.args.get("sort", "contest")
    if sort_mode == "practice":
        sort_mode = "complete"
    if sort_mode not in {"contest", "complete"}:
        sort_mode = "contest"

    contest = find_contest(contest_number)
    if not contest:
        abort(404)

    data = get_cached_contest_data(contest)
    tasks = data.get("tasks", [])
    rows = sorted_rows(data.get("students", []), sort_mode)
    update_time = datetime.fromtimestamp(data.get("fetched_at", 0), JST).strftime("%Y-%m-%d %H:%M:%S JST")
    auto_refresh_seconds = LIVE_REFRESH_SECONDS if contest["status"] == "ongoing" else None

    return render_template_string(
        HTML_DETAIL,
        contest=contest,
        tasks=tasks,
        rows=rows,
        sort_mode=sort_mode,
        sort_label="赛时优先" if sort_mode == "contest" else "完成优先",
        update_time=update_time,
        auto_refresh_seconds=auto_refresh_seconds,
        error=data.get("error"),
        loading=data.get("loading", False),
    )


HTML_TRANSLATE = """
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{{ contest.title }} 题面翻译</title>
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@500;700&family=Noto+Sans+SC:wght@400;500;700&family=IBM+Plex+Mono:wght@400;500&display=swap');
        :root {
            --bg: #f6efe5;
            --paper: rgba(255,255,255,0.78);
            --paper-strong: rgba(255,255,255,0.92);
            --text: #1d1a17;
            --muted: #6d645c;
            --line: rgba(29, 26, 23, 0.1);
            --shadow: 0 24px 60px rgba(82, 61, 40, 0.12);
        }
        * { box-sizing: border-box; }
        body {
            margin: 0;
            color: var(--text);
            font-family: 'Noto Sans SC', sans-serif;
            background:
                radial-gradient(circle at top left, rgba(240, 113, 103, 0.18), transparent 28%),
                radial-gradient(circle at 85% 10%, rgba(88, 163, 255, 0.16), transparent 24%),
                radial-gradient(circle at 50% 100%, rgba(247, 181, 56, 0.14), transparent 30%),
                linear-gradient(180deg, #f7efe5, #f2e6d7 55%, #efe2d0);
        }
        .shell { max-width: 1300px; margin: 0 auto; padding: 28px 18px 56px; }
        .hero {
            padding: 28px;
            border-radius: 28px;
            background: linear-gradient(135deg, rgba(255,255,255,0.72), rgba(255,255,255,0.5));
            border: 1px solid rgba(255,255,255,0.6);
            backdrop-filter: blur(12px);
            box-shadow: var(--shadow);
        }
        .hero-top {
            display: flex;
            justify-content: space-between;
            gap: 16px;
            align-items: flex-start;
        }
        .back {
            color: var(--muted);
            text-decoration: none;
            font-size: 0.92rem;
        }
        h1 {
            margin: 10px 0 8px;
            font-family: 'Space Grotesk', sans-serif;
            font-size: clamp(2rem, 5vw, 4.2rem);
            letter-spacing: -0.07em;
            line-height: 0.92;
        }
        .hero p {
            margin: 0;
            max-width: 900px;
            color: var(--muted);
            line-height: 1.7;
        }
        .meta {
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            margin-top: 16px;
        }
        .meta span {
            display: inline-flex;
            align-items: center;
            padding: 8px 12px;
            border-radius: 999px;
            background: rgba(255,255,255,0.7);
            border: 1px solid rgba(29, 26, 23, 0.08);
            font-size: 0.88rem;
            color: var(--muted);
        }
        .grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
            gap: 18px;
            margin-top: 22px;
        }
        .task-card {
            position: relative;
            overflow: hidden;
            border-radius: 26px;
            background: var(--paper);
            border: 1px solid rgba(255,255,255,0.6);
            box-shadow: var(--shadow);
            backdrop-filter: blur(16px);
        }
        .task-card::before {
            content: "";
            position: absolute;
            inset: 0 auto auto 0;
            width: 100%;
            height: 8px;
            background: linear-gradient(90deg, var(--accent), color-mix(in srgb, var(--accent), white 40%));
        }
        .task-head {
            padding: 22px 22px 16px;
        }
        .task-tag {
            display: inline-flex;
            padding: 6px 10px;
            border-radius: 999px;
            background: color-mix(in srgb, var(--accent), white 86%);
            color: #2d241c;
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.82rem;
            font-weight: 500;
        }
        .task-title {
            margin: 12px 0 6px;
            font-size: 1.34rem;
            line-height: 1.2;
        }
        .task-subtitle {
            margin: 0;
            color: var(--muted);
            font-size: 0.92rem;
        }
        .score {
            margin-top: 12px;
            color: var(--muted);
            font-size: 0.88rem;
        }
        .section-list {
            display: grid;
            gap: 14px;
            padding: 0 22px 22px;
        }
        .section {
            padding: 14px 14px 15px;
            border-radius: 18px;
            background: var(--paper-strong);
            border: 1px solid var(--line);
        }
        .section h3 {
            margin: 0 0 10px;
            font-size: 0.96rem;
            letter-spacing: -0.02em;
        }
        .translated {
            white-space: pre-wrap;
            line-height: 1.72;
            font-size: 0.94rem;
        }
        .original {
            margin-top: 12px;
            padding-top: 12px;
            border-top: 1px dashed var(--line);
            color: var(--muted);
            white-space: pre-wrap;
            line-height: 1.6;
            font-size: 0.84rem;
        }
        .footer {
            margin-top: 18px;
            text-align: center;
            color: var(--muted);
            font-size: 0.84rem;
        }
        .footer a {
            color: inherit;
            text-decoration: none;
        }
        .error-box {
            margin-top: 18px;
            padding: 14px 16px;
            border-radius: 18px;
            background: rgba(190, 70, 70, 0.1);
            border: 1px solid rgba(190, 70, 70, 0.18);
            color: #8d2b2b;
        }
        @media (max-width: 720px) {
            .hero { padding: 22px 18px; }
            .task-head, .section-list { padding-left: 16px; padding-right: 16px; }
            .hero-top { flex-direction: column; }
        }
    </style>
</head>
<body>
    <main class="shell">
        <section class="hero">
            <div class="hero-top">
                <a class="back" href="/abc/">← 返回 ABC 比赛页</a>
                <a class="back" href="{{ contest.official_url }}" target="_blank" rel="noopener noreferrer">打开 AtCoder 原题页</a>
            </div>
            <h1>{{ contest.title }} 题面翻译</h1>
            <p>这里展示当前 ABC 的题目卡片版中文翻译。每张卡片保留了原题标题、核心题意、输入输出与样例说明，方便快速扫题。</p>
            <div class="meta">
                <span>比赛状态：{{ contest.status_label }}</span>
                <span>开始时间：{{ contest.start_display }}</span>
                <span>题目数量：{{ tasks|length }}</span>
                <span>更新时间：{{ update_time }}</span>
            </div>
            {% if loading %}
            <div class="error-box">翻译卡片正在后台生成中，稍后刷新这个页面就会看到完整内容。</div>
            {% elif error %}
            <div class="error-box">{{ error }}</div>
            {% endif %}
        </section>

        {% if tasks %}
        <section class="grid">
            {% for task in tasks %}
            <article class="task-card" style="--accent: {{ task.accent }};">
                <div class="task-head">
                    <span class="task-tag">{{ task.label }}</span>
                    <h2 class="task-title">{{ task.title_zh }}</h2>
                    <p class="task-subtitle">{{ task.title_en }}</p>
                    <div class="score">{{ task.score }}</div>
                </div>
                <div class="section-list">
                    {% for section in task.sections %}
                    <section class="section">
                        <h3>{{ section.heading_zh }}</h3>
                        <div class="translated">{{ section.body_zh }}</div>
                        <div class="original">{{ section.heading_en }}\n{{ section.body_en }}</div>
                    </section>
                    {% endfor %}
                </div>
            </article>
            {% endfor %}
        </section>
        {% endif %}

        <div class="footer"><a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">赣ICP备2026000833号-1</a></div>
    </main>
</body>
</html>
"""


class HtmlTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.in_pre = False

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag == "pre":
            self.in_pre = True
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"p", "div", "section", "ul", "ol", "h3"}:
            self.parts.append("\n")
        elif tag == "pre":
            self.in_pre = False
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)

    def text(self):
        text = html.unescape("".join(self.parts))
        text = text.replace("\r", "")
        text = re.sub(r"\n{3,}", "\n\n", text)
        lines = [line.rstrip() for line in text.splitlines()]
        return "\n".join(lines).strip()


def html_fragment_to_text(fragment):
    parser = HtmlTextExtractor()
    parser.feed(fragment)
    return parser.text()


def compact_text(text, limit=2600):
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def translate_text(text, source_lang="en", target_lang="zh-CN"):
    text = text.strip()
    if not text:
        return ""
    url = (
        "https://translate.googleapis.com/translate_a/single?"
        + urllib.parse.urlencode(
            {
                "client": "gtx",
                "sl": source_lang,
                "tl": target_lang,
                "dt": "t",
                "q": compact_text(text),
            }
        )
    )
    request_obj = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request_obj, timeout=20) as response:
        payload = response.read().decode("utf-8", "ignore")
    data = json.loads(payload)
    return "".join(part[0] for part in data[0] if part and part[0]).strip()


def extract_task_statement(task_url):
    html_text = fetch_text(f"{task_url}?lang=en")
    title_match = re.search(r"<title>(.*?)</title>", html_text, re.S)
    block_match = re.search(r'<span class="lang-en">(.*?)</span>\s*</span>', html_text, re.S)
    if not block_match:
        raise RuntimeError(f"failed to parse statement from {task_url}")
    block = block_match.group(1)
    score_match = re.search(r"<p>Score\s*:\s*(.*?)</p>", block, re.S)
    sections = []
    for heading_html, body_html in re.findall(r"<div class=\"part\">\s*<section>\s*<h3>(.*?)</h3>(.*?)</section>\s*</div>", block, re.S):
        heading = html_fragment_to_text(heading_html)
        body = html_fragment_to_text(body_html)
        if heading and body:
            sections.append({"heading_en": heading, "body_en": body})
    title = html.unescape(title_match.group(1)).replace(" - AtCoder", "").strip() if title_match else task_url.rsplit("/", 1)[-1]
    score = html_fragment_to_text(score_match.group(1)).strip() if score_match else ""
    return {"title_en": title, "score_en": score, "sections": sections}


def accent_for_label(label):
    palette = {
        "A": "#ff7b72",
        "B": "#f59f00",
        "C": "#12b886",
        "D": "#339af0",
        "E": "#845ef7",
        "F": "#e64980",
        "G": "#7950f2",
    }
    return palette.get(label, "#5c7cfa")


def choose_translate_contest():
    contests = get_contest_list()
    for contest in contests:
        if contest["status"] == "ongoing":
            return contest
    return contests[0] if contests else None


def translation_data_stale(contest, cached):
    if not cached:
        return True
    if cached.get("contest_id") != contest["contest_id"]:
        return True
    refresh_seconds = TRANSLATE_REFRESH_SECONDS if contest["status"] == "ongoing" else 24 * 3600
    return (time.time() - cached.get("fetched_at", 0)) > refresh_seconds


def build_translated_tasks(contest):
    data = get_cached_contest_data(contest)
    tasks = list(data.get("tasks", []))
    if not tasks and contest["status"] == "ongoing":
        live_data = refresh_ongoing_contest_data(contest)
        tasks = list(live_data.get("tasks", [])) if live_data else []
    if not tasks:
        tasks = fetch_tasks(contest["contest_id"])
    translated_tasks = []
    for task in tasks:
        source = extract_task_statement(task["task_url"])
        translated_tasks.append(
            {
                "label": task["label"],
                "accent": accent_for_label(task["label"]),
                "title_en": source["title_en"],
                "title_zh": translate_text(source["title_en"]),
                "score": translate_text(source["score_en"]) if source["score_en"] else "",
                "sections": [
                    {
                        "heading_en": section["heading_en"],
                        "heading_zh": translate_text(section["heading_en"]),
                        "body_en": section["body_en"],
                        "body_zh": translate_text(section["body_en"]),
                    }
                    for section in source["sections"]
                ],
            }
        )
    return {
        "contest_id": contest["contest_id"],
        "fetched_at": time.time(),
        "tasks": translated_tasks,
        "error": None,
        "loading": False,
    }


def build_translation_placeholder(contest):
    return {
        "contest_id": contest["contest_id"],
        "fetched_at": 0,
        "tasks": [],
        "error": None,
        "loading": True,
    }


def set_cached_translation(contest_id, data):
    with cache_lock:
        cache_state.setdefault("translations", {})[contest_id] = data
        save_cache()


def refresh_translation_job(contest):
    try:
        fresh = build_translated_tasks(contest)
    except Exception as exc:
        fresh = {
            "contest_id": contest["contest_id"],
            "fetched_at": time.time(),
            "tasks": [],
            "error": str(exc),
            "loading": False,
        }
    set_cached_translation(contest["contest_id"], fresh)
    with translation_refresh_lock:
        refreshing_translations.discard(contest["contest_id"])


def queue_translation_refresh(contest):
    with translation_refresh_lock:
        if contest["contest_id"] in refreshing_translations:
            return False
        refreshing_translations.add(contest["contest_id"])
    thread = threading.Thread(target=refresh_translation_job, args=(contest,), daemon=True)
    thread.start()
    return True


def get_translated_tasks(contest):
    with cache_lock:
        cached = cache_state.setdefault("translations", {}).get(contest["contest_id"])
    if cached and not translation_data_stale(contest, cached):
        return cached
    if cached:
        queue_translation_refresh(contest)
        return cached
    placeholder = build_translation_placeholder(contest)
    set_cached_translation(contest["contest_id"], placeholder)
    queue_translation_refresh(contest)
    return placeholder


@app.route("/translate/")
def abc_translate():
    contest = choose_translate_contest()
    if not contest:
        abort(404)
    translated = get_translated_tasks(contest)
    update_time = datetime.fromtimestamp(translated.get("fetched_at", 0), JST).strftime("%Y-%m-%d %H:%M:%S JST")
    return render_template_string(
        HTML_TRANSLATE,
        contest=contest,
        tasks=translated.get("tasks", []),
        update_time=update_time,
        error=translated.get("error"),
        loading=translated.get("loading", False),
    )


load_cache()
threading.Thread(target=background_refresh_loop, daemon=True).start()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5006, debug=True)
