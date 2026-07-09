#!/usr/bin/env python3
"""用新图片替换原图片：新图内容覆盖原图，新图文件保留在原位置。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rename_core import RenameError, apply_replace, build_replace_plan


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "用「新图片」替换「原图片」："
            "新图内容覆盖原图，新图文件保留在原位置。"
        ),
        epilog=(
            "示例:\n"
            "  python rename_from_image.py old.webp new.webp\n"
            "  结果: old.webp 内容被 new.webp 覆盖，new.webp 仍保留原位置\n\n"
            "  python rename_gui.py   # 图形界面 / exe"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("original", type=Path, help="原图片（被替换）")
    parser.add_argument("new_image", type=Path, help="新图片（替换用）")
    parser.add_argument(
        "-y", "--yes",
        action="store_true",
        help="跳过确认，直接替换",
    )
    parser.add_argument(
        "--keep-new-ext",
        action="store_true",
        help="保留新图片的扩展名（默认使用原图片的完整文件名）",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    try:
        plan = build_replace_plan(
            args.original,
            args.new_image,
            keep_new_ext=args.keep_new_ext,
        )
    except RenameError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1

    print("即将执行:")
    print(f"  原图片: {plan.original.name}  内容将被新图覆盖")
    print(f"  新图片: {plan.new_image.name}  保留在原位置")

    if not args.yes:
        answer = input("确认替换? [Y/n]: ").strip().lower()
        if answer not in ("", "y", "yes"):
            print("已取消")
            return 0

    try:
        final_path = apply_replace(plan)
    except RenameError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1

    print("\n完成!")
    print(f"  原图片已更新: {final_path}")
    print(f"  新图片仍保留在: {plan.new_image}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
