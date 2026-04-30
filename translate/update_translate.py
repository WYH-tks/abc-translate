from __future__ import annotations

import argparse
import concurrent.futures
import fcntl
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path


BASE_URL = "https://atcoder.jp"
JST = timezone(timedelta(hours=9))
CN_TZ = timezone(timedelta(hours=8))
ROOT = Path("/home/ubuntu/oi/abc/translate")
CONTESTS_ROOT = ROOT / "contests"
LOCK_FILE = ROOT / "update_translate.lock"
COOKIE_FILE = Path.home() / ".config" / "atcoder_recent_abc_cookie.txt"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0 Safari/537.36"
TASKS = ["A", "B", "C", "D", "E", "F", "G"]
DEFAULT_TRANSLATE_WORKERS = 3


class ContestRowParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self._in_tr = False
        self._in_td = False
        self._cells = []
        self._cell_text = []
        self._contest_id = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "tr":
            self._in_tr = True
            self._in_td = False
            self._cells = []
            self._contest_id = None
        elif self._in_tr and tag == "td":
            self._in_td = True
            self._cell_text = []
        elif self._in_td and tag == "a":
            match = re.fullmatch(r"/contests/(abc\d+)", attrs.get("href", ""))
            if match:
                self._contest_id = match.group(1)

    def handle_data(self, data):
        if self._in_td:
            self._cell_text.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self._in_td:
            self._cells.append(" ".join("".join(self._cell_text).split()))
            self._in_td = False
        elif tag == "tr" and self._in_tr:
            self._in_tr = False
            if self._contest_id and len(self._cells) >= 3:
                self.rows.append(
                    {
                        "contest_id": self._contest_id,
                        "start_text": self._cells[0],
                        "title_text": self._cells[1],
                        "duration_text": self._cells[2],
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
        self._href = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "tr":
            self._in_tr = True
            self._cells = []
            self._href = None
        elif self._in_tr and tag == "td":
            self._in_td = True
            self._cell_text = []
        elif self._in_td and tag == "a" and not self._href:
            href = attrs.get("href", "")
            if re.fullmatch(rf"/contests/{re.escape(self.contest_id)}/tasks/{re.escape(self.contest_id)}_[a-z]", href):
                self._href = href

    def handle_data(self, data):
        if self._in_td:
            self._cell_text.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self._in_td:
            self._cells.append(" ".join("".join(self._cell_text).split()))
            self._in_td = False
        elif tag == "tr" and self._in_tr:
            self._in_tr = False
            if self._href and len(self._cells) >= 2:
                self.tasks.append(
                    {
                        "label": self._cells[0],
                        "title": self._cells[1],
                        "task_url": f"{BASE_URL}{self._href}",
                    }
                )


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag == "pre":
            self.parts.append("\n```text\n")

    def handle_endtag(self, tag):
        if tag == "pre":
            self.parts.append("\n```\n")
        elif tag in {"p", "div", "section", "ul", "ol", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)

    def text(self):
        text = html.unescape("".join(self.parts)).replace("\r", "")
        text = re.sub(r"\n{3,}", "\n\n", text)
        return "\n".join(line.rstrip() for line in text.splitlines()).strip()


def fetch_text(url: str, retries: int = 3) -> str:
    request = urllib.request.Request(url, headers=build_headers())
    last_exc = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code in {403, 404, 429} and attempt + 1 < retries:
                time.sleep(2 + attempt * 2)
                continue
            raise
    raise last_exc or RuntimeError(f"failed to fetch {url}")


def read_cookie() -> str | None:
    if not COOKIE_FILE.exists():
        return None
    value = COOKIE_FILE.read_text(encoding="utf-8").strip()
    return value or None


def build_headers() -> dict[str, str]:
    headers = {"User-Agent": USER_AGENT}
    cookie = read_cookie()
    if cookie:
        headers["Cookie"] = f"REVEL_SESSION={cookie}"
    return headers


def parse_jst(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S%z")


def clean_title(text: str) -> str:
    text = " ".join(text.split())
    return re.sub(r"^[^A-Za-z0-9\u4e00-\u9fffＡ-Ｚａ-ｚ０-９]+", "", text)


def fetch_contests() -> list[dict]:
    html_text = fetch_text(f"{BASE_URL}/contests/?lang=en")
    parser = ContestRowParser()
    parser.feed(html_text)
    contests = []
    for row in parser.rows:
        start_dt = parse_jst(row["start_text"])
        contests.append(
            {
                "contest_id": row["contest_id"],
                "contest_number": int(row["contest_id"][3:]),
                "contest_title": clean_title(row["title_text"]),
                "official_url": f"{BASE_URL}/contests/{row['contest_id']}",
                "start_time": start_dt.isoformat(),
                "start_display": start_dt.astimezone(CN_TZ).strftime("%Y-%m-%d %H:%M"),
            }
        )
    contests.sort(key=lambda x: x["contest_number"], reverse=True)
    return contests


def latest_started_contest(force_id: str | None = None) -> dict | None:
    contests = fetch_contests()
    now = datetime.now(JST)
    for contest in contests:
        if force_id and contest["contest_id"] != force_id:
            continue
        start_dt = datetime.fromisoformat(contest["start_time"])
        if force_id or now >= start_dt + timedelta(seconds=30):
            return contest
    return None


def fetch_tasks(contest_id: str) -> list[dict]:
    html_text = fetch_text(f"{BASE_URL}/contests/{contest_id}/tasks?lang=en")
    parser = TaskParser(contest_id)
    parser.feed(html_text)
    return parser.tasks


def fragment_text(fragment: str) -> str:
    parser = TextExtractor()
    parser.feed(fragment)
    return parser.text()


def extract_task(task_url: str) -> dict:
    html_text = fetch_text(f"{task_url}?lang=en")
    title_match = re.search(r"<title>(.*?)</title>", html_text, re.S)
    block_match = re.search(r'<span class="lang-en">(.*?)</span>\s*</span>', html_text, re.S)
    if not block_match:
        raise RuntimeError(f"failed to parse statement: {task_url}")
    block = block_match.group(1)
    score_match = re.search(r"<p>Score\s*:\s*(.*?)</p>", block, re.S)
    sections = []
    for heading_html, body_html in re.findall(r'<div class="part">\s*<section>\s*<h3>(.*?)</h3>(.*?)</section>\s*</div>', block, re.S):
        sections.append({"heading": fragment_text(heading_html), "body": fragment_text(body_html)})
    title = html.unescape(title_match.group(1)).replace(" - AtCoder", "").strip() if title_match else task_url.rsplit("/", 1)[-1]
    return {"title": title, "score": fragment_text(score_match.group(1)) if score_match else "", "sections": sections}


def siliconflow_chat(prompt: str) -> str:
    api_key = os.getenv("SILICONFLOW_API_KEY")
    if not api_key:
        raise RuntimeError("SILICONFLOW_API_KEY is not set")
    base_url = os.getenv("SILICONFLOW_BASE_URL", "https://api.siliconflow.cn/v1").rstrip("/")
    model = os.getenv("SILICONFLOW_MODEL", "deepseek-ai/DeepSeek-V3.2")
    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是算法竞赛题面翻译助手。请输出规范中文 Markdown。"
                        "保留变量名、代码块、样例输入输出、Yes/No、方向字符和 AtCoder 专有名词。"
                        "数学表达必须用 $...$ 包裹，约束条件使用 LaTeX。不要解释题解。"
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=payload,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        data = json.loads(response.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"].strip()


def render_task_md(label: str, source: dict) -> str:
    prompt = (
        "请把下面 AtCoder 题面翻译成中文 Markdown，并严格使用以下结构：\n"
        "# {label} - 中文题名\n\n"
        "英文标题：`原英文标题`\n\n"
        "分值：`分值`\n\n"
        "## 问题陈述\n## 约束条件\n## 输入\n## 输出\n## 样例 1 ...\n\n"
        f"题目标号：{label}\n英文标题：{source['title']}\n分值：{source['score']}\n\n"
        "英文题面分段如下：\n"
        + "\n\n".join(f"## {section['heading']}\n{section['body']}" for section in source["sections"])
    )
    return siliconflow_chat(prompt).strip() + "\n"


def translate_task(contest_id: str, task: dict) -> tuple[str, str]:
    source = extract_task(task["task_url"])
    return task["label"], render_task_md(task["label"], source)


def translate_tasks_parallel(contest_id: str, tasks: list[dict]) -> list[tuple[str, str]]:
    selected = [task for task in tasks if task["label"] in TASKS]
    if not selected:
        return []
    worker_count = max(1, int(os.getenv("ABC_TRANSLATE_WORKERS", str(DEFAULT_TRANSLATE_WORKERS))))
    worker_count = min(worker_count, len(selected))
    results: dict[str, str] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as executor:
        future_map = {executor.submit(translate_task, contest_id, task): task["label"] for task in selected}
        for future in concurrent.futures.as_completed(future_map):
            label, md_text = future.result()
            results[label] = md_text
    return [(label, results[label]) for label in TASKS if label in results]


def write_contest(contest: dict, force: bool = False) -> bool:
    contest_dir = CONTESTS_ROOT / contest["contest_id"]
    done_marker = contest_dir / "meta.json"
    if done_marker.exists() and not force:
        return False
    contest_dir.mkdir(parents=True, exist_ok=True)
    tasks = fetch_tasks(contest["contest_id"])
    if not tasks:
        raise RuntimeError(f"no tasks found for {contest['contest_id']}")
    for label, md_text in translate_tasks_parallel(contest["contest_id"], tasks):
        (contest_dir / f"{label}.md").write_text(md_text, encoding="utf-8")
    (contest_dir / "meta.json").write_text(json.dumps(contest, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run([sys.executable, str(ROOT / "build_pages.py"), contest["contest_id"]], check=True)
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--contest", help="force a contest id, for example abc454")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    ROOT.mkdir(parents=True, exist_ok=True)
    with LOCK_FILE.open("a", encoding="utf-8") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        contest = latest_started_contest(args.contest)
        if not contest:
            print("no started contest ready")
            return
        contest_dir = CONTESTS_ROOT / contest["contest_id"]
        if not (contest_dir / "meta.json").exists() and not os.getenv("SILICONFLOW_API_KEY"):
            print("SILICONFLOW_API_KEY is not set; skip translation generation")
            return
        changed = write_contest(contest, force=args.force)
        print(f"{contest['contest_id']}: {'generated' if changed else 'already exists'}")


if __name__ == "__main__":
    main()
