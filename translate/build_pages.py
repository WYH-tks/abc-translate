from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path


ROOT = Path("/home/ubuntu/oi/abc/translate")
CONTESTS_ROOT = ROOT / "contests"
TASKS = ["A", "B", "C", "D", "E", "F", "G"]
ASSET_VERSION = "20260421-math-format"


def is_math_format_block(lines: list[str]) -> bool:
    text = "\n".join(lines)
    return bool(
        re.search(r"\\[A-Za-z]+|[A-Za-z]+_\{?[A-Za-z0-9]+", text)
        and not re.fullmatch(r"[\s\d.+\-*/%]+", text)
    )


def math_format_line(text: str) -> str:
    text = text.strip()
    text = re.sub(r"\{\\rm\s+([^{}]+)\}", r"\\mathrm{\1}", text)
    text = re.sub(r"\s*([_^])\s*", r"\1", text)
    text = re.sub(r",\s+", ",", text)
    return r"\quad ".join(part for part in re.split(r"\s+", text) if part)


def render_code_block(lines: list[str]) -> str:
    if is_math_format_block(lines):
        rendered_lines = []
        for line in lines:
            if line.strip():
                rendered_lines.append(f'<div class="math-format-line">\\({html.escape(math_format_line(line))}\\)</div>')
            else:
                rendered_lines.append('<div class="math-format-line">&nbsp;</div>')
        return '<div class="math-format">' + "\n".join(rendered_lines) + "</div>"
    return "<pre><code>\n" + html.escape("\n".join(lines)) + "\n</code></pre>"


def inline(text: str) -> str:
    parts: list[str] = []
    i = 0
    while i < len(text):
        if text[i] == "`":
            j = text.find("`", i + 1)
            if j != -1:
                parts.append(f"<code>{html.escape(text[i + 1:j])}</code>")
                i = j + 1
                continue
        parts.append(html.escape(text[i]))
        i += 1
    return "".join(parts)


def md_to_html(md: str) -> str:
    lines = md.splitlines()
    out: list[str] = []
    paragraph: list[str] = []
    in_code = False
    code_lines: list[str] = []
    in_list = False

    def flush_paragraph() -> None:
        nonlocal paragraph
        if paragraph:
            out.append(f"<p>{'<br>'.join(inline(x) for x in paragraph)}</p>")
            paragraph = []

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()
        if stripped.startswith("```"):
            flush_paragraph()
            close_list()
            if in_code:
                out.append(render_code_block(code_lines))
                code_lines = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_lines.append(raw)
            continue
        if not stripped:
            flush_paragraph()
            close_list()
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if m:
            flush_paragraph()
            close_list()
            level = len(m.group(1))
            out.append(f"<h{level}>{inline(m.group(2))}</h{level}>")
            continue
        if stripped.startswith("- "):
            flush_paragraph()
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{inline(stripped[2:])}</li>")
            continue
        close_list()
        paragraph.append(line)

    flush_paragraph()
    close_list()
    return "\n".join(out)


def task_title(md: str) -> str:
    first = md.splitlines()[0].strip()
    return first.lstrip("#").strip()


def read_meta(contest_dir: Path) -> dict:
    meta_path = contest_dir / "meta.json"
    if meta_path.exists():
        return json.loads(meta_path.read_text(encoding="utf-8"))
    contest_id = contest_dir.name
    number = contest_id[3:] if contest_id.startswith("abc") else contest_id
    return {
        "contest_id": contest_id,
        "contest_number": number,
        "contest_title": f"AtCoder Beginner Contest {number}",
    }


def task_href(contest_id: str, label: str) -> str:
    return f"/abc/{contest_id}/translate/{label}.html"


def stylesheet_href() -> str:
    return f"/abc/translate/styles.css?v={ASSET_VERSION}"


def render_task_page(contest: dict, active_label: str, cards: list[tuple[str, str]], body_html: str) -> str:
    contest_id = contest["contest_id"]
    contest_title = contest["contest_title"]
    nav = "\n".join(
        f'<a class="task-tab {"active" if label == active_label else ""}" href="{html.escape(task_href(contest_id, label))}">'
        f'<span>{html.escape(label)}</span><strong>{html.escape(title)}</strong></a>'
        for label, title in cards
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(active_label)} | {html.escape(contest_title)} 题面翻译</title>
  <link rel="stylesheet" href="{stylesheet_href()}">
  <script>
    window.MathJax = {{
      tex: {{ inlineMath: [['$', '$'], ['\\\\(', '\\\\)']] }},
      svg: {{ fontCache: 'global' }}
    }};
  </script>
  <script defer src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-svg.js"></script>
</head>
<body>
  <main class="translate-layout">
    <aside class="task-sidebar">
      <a class="back-link" href="/abc/translate/">最新翻译</a>
      <a class="back-link" href="/abc/{html.escape(contest_id)}/translate">本场首页</a>
      <h1>{html.escape(contest_title)}</h1>
      <nav>{nav}</nav>
    </aside>
    <article class="article">
      {body_html}
    </article>
  </main>
</body>
</html>
"""


def render_reader_page(contest: dict, cards: list[tuple[str, str]]) -> str:
    contest_id = contest["contest_id"]
    contest_title = contest["contest_title"]
    contest_number = contest.get("contest_number", contest_id[3:] if contest_id.startswith("abc") else contest_id)
    card_html = "\n".join(
        f'<button class="task-switch {"active" if index == 0 else ""}" type="button" data-task="{html.escape(label)}" aria-controls="task-panel-{html.escape(label)}" aria-selected="{"true" if index == 0 else "false"}">'
        f'<span class="switch-letter">{html.escape(label)}</span><span class="switch-title">{html.escape(title)}</span></button>'
        for index, (label, title) in enumerate(cards)
    )
    articles = []
    for index, (label, _title) in enumerate(cards):
        md_text = (CONTESTS_ROOT / contest_id / f"{label}.md").read_text(encoding="utf-8")
        articles.append(
            f'<section class="task-panel {"active" if index == 0 else ""}" id="task-panel-{html.escape(label)}" data-task-panel="{html.escape(label)}">{md_to_html(md_text)}</section>'
        )
    article_html = "\n".join(articles)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(contest_title)} 题面翻译</title>
  <link rel="stylesheet" href="{stylesheet_href()}">
  <style>.task-panel{{display:none}}.task-panel.active{{display:block}}</style>
  <script>
    window.MathJax = {{
      tex: {{ inlineMath: [['$', '$'], ['\\\\(', '\\\\)']] }},
      svg: {{ fontCache: 'global' }}
    }};
  </script>
  <script defer src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-svg.js"></script>
  <script>
    (() => {{
    const bindTranslateReader = () => {{
      const tabs = Array.from(document.querySelectorAll('[data-task]'));
      const panels = Array.from(document.querySelectorAll('[data-task-panel]'));
      const current = document.querySelector('[data-current-task]');
      function showTask(label) {{
        tabs.forEach(tab => {{
          const isActive = tab.dataset.task === label;
          tab.classList.toggle('active', isActive);
          tab.setAttribute('aria-selected', isActive ? 'true' : 'false');
        }});
        panels.forEach(panel => panel.classList.toggle('active', panel.dataset.taskPanel === label));
        if (current) current.textContent = label;
        if (window.MathJax?.typesetPromise) {{
          window.MathJax.typesetPromise();
        }}
      }}
      tabs.forEach(tab => tab.addEventListener('click', () => showTask(tab.dataset.task)));
    }};
    if (document.readyState === 'loading') {{
      document.addEventListener('DOMContentLoaded', bindTranslateReader);
    }} else {{
      bindTranslateReader();
    }}
    }})();
  </script>
</head>
<body>
  <main class="reader-shell">
    <header class="reader-head">
      <div>
        <a class="back-link" href="/abc/translate/">最新翻译</a>
        <p class="reader-kicker">ABC {html.escape(str(contest_number))} 题面翻译</p>
        <h1>{html.escape(contest_title)}</h1>
      </div>
      <div class="current-pill">当前题目 <strong data-current-task>{html.escape(cards[0][0] if cards else "")}</strong></div>
    </header>
    <div class="reader-grid">
      <aside class="task-rail">
        <nav aria-label="题目切换">{card_html}</nav>
      </aside>
      <article class="reader-card">
        {article_html}
      </article>
    </div>
  </main>
</body>
</html>
"""


def build_contest(contest_dir: Path) -> dict:
    contest = read_meta(contest_dir)
    cards: list[tuple[str, str]] = []
    for label in TASKS:
        md_path = contest_dir / f"{label}.md"
        if not md_path.exists():
            continue
        md_text = md_path.read_text(encoding="utf-8")
        cards.append((label, task_title(md_text)))

    for label, _title in cards:
        md_text = (contest_dir / f"{label}.md").read_text(encoding="utf-8")
        html_text = render_task_page(contest, label, cards, md_to_html(md_text))
        (contest_dir / f"{label}.html").write_text(html_text, encoding="utf-8")

    (contest_dir / "index.html").write_text(render_reader_page(contest, cards), encoding="utf-8")
    return contest


def latest_contest_dir() -> Path | None:
    contests = []
    for path in CONTESTS_ROOT.iterdir() if CONTESTS_ROOT.exists() else []:
        if path.is_dir() and re.fullmatch(r"abc\d+", path.name):
            contests.append(path)
    if not contests:
        return None
    return max(contests, key=lambda p: int(p.name[3:]))


def publish_latest(contest_dir: Path) -> None:
    contest = read_meta(contest_dir)
    cards = []
    for label in TASKS:
        md_path = contest_dir / f"{label}.md"
        if md_path.exists():
            cards.append((label, task_title(md_path.read_text(encoding="utf-8"))))
    (ROOT / "index.html").write_text(render_reader_page(contest, cards), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("contest_id", nargs="?", help="contest id, for example abc454")
    args = parser.parse_args()

    CONTESTS_ROOT.mkdir(parents=True, exist_ok=True)
    targets = [CONTESTS_ROOT / args.contest_id] if args.contest_id else [p for p in CONTESTS_ROOT.iterdir() if p.is_dir()]
    for contest_dir in targets:
        build_contest(contest_dir)

    latest = latest_contest_dir()
    if latest:
        publish_latest(latest)


if __name__ == "__main__":
    main()
