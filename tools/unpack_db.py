#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
unpack_db.py —— 把贡献者云数据库（contributors.db）解包成 JSON

它是 build_contributors_db.py 的逆操作：
    build : contributors.json  --写-->  contributors.db
    unpack: contributors.db    --读-->  contributors.json

解包后的 JSON 保留 metadata 表的全部列（含 id / filter / w / h），
既方便核对库内容，也能直接作为 build 脚本 -i 的输入，
info 表与 android_metadata.locale 一并导出到顶层 info 对象。

三种用法：
    # 默认：脚本同目录 contributors.db -> contributors_unpacked.json
    python3 tools/unpack_db.py

    # 指定输入输出
    python3 tools/unpack_db.py -i app/src/main/assets/contributors.db -o out.json

    # 打到标准输出 / 只看摘要
    python3 tools/unpack_db.py --stdout
    python3 tools/unpack_db.py --summary

目录约定（与 build_contributors_db.py 一致）：
    tools/contributors.db              库，唯一真相源
    tools/contributors_unpacked.json   默认解包产物（刻意不覆盖 contributors.json）
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys

NOTE = [
    "由 unpack_db.py 从 .db 解包生成；contributors 字段与 metadata 表逐列对应",
    "x/y 是基线点，w/h 是旋转后的包围盒尺寸，r: 0 横排 / -1 逆时针 / 1 顺时针",
    "info 里 orig_size 是画布边长，date 是生成时间(ms)，locale 来自 android_metadata",
]

# 期望的 metadata 列（用于校验，实际按表里的列动态读取）
METADATA_COLUMNS = (
    "id", "name", "username", "filter", "commits",
    "x", "y", "w", "h", "r", "fs",
)


def say(msg: str) -> None:
    """进度写 stderr 并立即刷新：管道/重定向下也能看到"""
    print(f"[i] {msg}", file=sys.stderr, flush=True)


def table_columns(db: sqlite3.Connection, table: str) -> list[str] | None:
    """返回表列名；表不存在返回 None"""
    exists = db.execute(
        "select 1 from sqlite_master where type='table' and name=?", (table,)
    ).fetchone()
    if not exists:
        return None
    return [row[1] for row in db.execute(f'PRAGMA table_info("{table}")')]


def read_table(db: sqlite3.Connection, table: str,
               columns: list[str] | None = None,
               order_by: str = "") -> list[dict]:
    if columns is None:
        columns = table_columns(db, table)
    if not columns:
        return []
    cols = ", ".join(f'"{c}"' for c in columns)
    cur = db.execute(f'SELECT {cols} FROM "{table}"{order_by}')
    return [dict(zip(columns, row)) for row in cur]


def unpack(db_path: str) -> dict:
    """把 db 读成可序列化的 dict。以只读方式打开，绝不改动源库。"""
    if not os.path.isfile(db_path):
        raise FileNotFoundError(f"数据库不存在：{db_path}")

    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        meta_cols = table_columns(db, "metadata")
        if not meta_cols:
            raise ValueError(f"{db_path} 里没有 metadata 表，可能不是贡献者数据库")

        missing = [c for c in METADATA_COLUMNS if c not in meta_cols]
        if missing:
            say(f"！metadata 缺少字段：{', '.join(missing)}（按实际列解包）")

        order = ' ORDER BY "id"' if "id" in meta_cols else ""
        rows = read_table(db, "metadata", meta_cols, order)

        info: dict = {}
        for r in read_table(db, "info"):
            if "key" in r:
                info[r["key"]] = r.get("value")

        locale_rows = read_table(db, "android_metadata")
        if locale_rows and "locale" in locale_rows[0]:
            info["locale"] = locale_rows[0]["locale"]

        return {"_note": NOTE, "info": info, "contributors": rows}
    finally:
        db.close()


def show_summary(db_path: str, data: dict) -> None:
    people = [r for r in data["contributors"] if r.get("name")]
    info = data["info"]
    print(f"文件：{db_path}")
    print(f"总行数：{len(data['contributors'])}（其中贡献者 {len(people)} 人）")
    print(f"orig_size：{info.get('orig_size')}，date：{info.get('date')}，"
          f"locale：{info.get('locale')}")
    print("提交数前 10：")
    for r in sorted(people, key=lambda r: r.get("commits") or 0, reverse=True)[:10]:
        print(f"  {r.get('commits') or 0:>6}  {r['name']}  @{r.get('username') or '-'}")


def main() -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(description="把 contributors.db 解包成 JSON")
    parser.add_argument("-i", "--input", help="输入 db（默认脚本同目录 contributors.db）")
    parser.add_argument("-o", "--out",
                        help="输出 json（默认脚本同目录 contributors_unpacked.json）")
    parser.add_argument("--stdout", action="store_true",
                        help="把 JSON 写到标准输出而不是文件")
    parser.add_argument("--summary", action="store_true", help="只打印摘要，不写文件")
    parser.add_argument("--compact", action="store_true", help="紧凑格式（不缩进）")
    args = parser.parse_args()

    db_path = args.input or os.path.join(here, "contributors.db")
    out_path = args.out or os.path.join(here, "contributors_unpacked.json")

    say(f"读取数据库：{db_path}")
    data = unpack(db_path)
    people = [r for r in data["contributors"] if r.get("name")]
    say(f"解出 {len(data['contributors'])} 行（贡献者 {len(people)} 人）")

    if args.summary:
        show_summary(db_path, data)
        return 0

    text = json.dumps(
        data,
        ensure_ascii=False,
        indent=None if args.compact else 2,
    )

    if args.stdout:
        sys.stdout.write(text + "\n")
        return 0

    parent = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(parent, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    say(f"已解包：{out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
