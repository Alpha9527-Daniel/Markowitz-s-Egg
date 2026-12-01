"""新建一篇随想：生成带 front matter 的 Markdown 骨架。

用法：
    python scripts/new_thought.py --title "为什么我不预测点位" --tags 认知,风险
    python scripts/new_thought.py --title "读《穷查理宝典》" --tags 读书 --slug poor-charlie
"""
from __future__ import annotations

import argparse
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
THOUGHTS_DIR = ROOT / "content" / "thoughts"


def make_slug(title: str, given: str | None) -> str:
    if given:
        return given.strip().strip("/")
    ascii_words = re.findall(r"[a-zA-Z0-9]+", title)
    if ascii_words:
        return "-".join(w.lower() for w in ascii_words)[:60]
    return f"note-{datetime.now():%Y%m%d%H%M}"


def main() -> None:
    parser = argparse.ArgumentParser(description="新建一篇随想")
    parser.add_argument("--title", required=True, help="文章标题")
    parser.add_argument("--tags", default="", help="标签，逗号分隔，例如 认知,复盘")
    parser.add_argument("--summary", default="", help="摘要，留空则用正文首段")
    parser.add_argument("--slug", default=None, help="文件名（不含扩展名），默认从标题生成")
    parser.add_argument("--draft", action="store_true", help="标记为草稿，不参与构建")
    args = parser.parse_args()

    THOUGHTS_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    slug = make_slug(args.title, args.slug)
    path = THOUGHTS_DIR / f"{now:%Y-%m-%d}-{slug}.md"
    if path.exists():
        raise SystemExit(f"文件已存在：{path}")

    tags = [t.strip() for t in re.split(r"[,，]", args.tags) if t.strip()]
    tag_block = "\n".join(f"  - {t}" for t in tags) if tags else "  []"

    front = (
        "---\n"
        f'title: "{args.title}"\n'
        f"date: {now:%Y-%m-%dT%H:%M:%S}+08:00\n"
        f"draft: {'true' if args.draft else 'false'}\n"
        "type: \"thought\"\n"
    )
    if tags:
        front += f"tags:\n{tag_block}\n"
    else:
        front += "tags: []\n"
    front += f'summary: "{args.summary}"\n'
    front += "---\n\n"

    body = "## 起因\n\n\n## 想法\n\n\n## 结论\n\n"
    path.write_text(front + body, encoding="utf-8")

    print(f"已创建：{path}")
    print(f"标签：{'、'.join(tags) if tags else '（无）'}")
    print("接着写正文，Hugo 会自动热更新；标签会出现在文章卡片和 /tags/ 页。")


if __name__ == "__main__":
    main()
