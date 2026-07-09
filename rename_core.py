from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

IMAGE_SUFFIXES = {
    ".webp", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".avif", ".heic", ".heif", ".ico",
}


@dataclass(frozen=True)
class ReplacePlan:
    original: Path
    new_image: Path
    final_path: Path


class RenameError(Exception):
    pass


def is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_SUFFIXES


def build_replace_plan(
    original: Path,
    new_image: Path,
    *,
    keep_new_ext: bool = False,
) -> ReplacePlan:
    original = original.resolve()
    new_image = new_image.resolve()

    if not original.is_file():
        raise RenameError(f"原图片不存在: {original}")
    if not new_image.is_file():
        raise RenameError(f"新图片不存在: {new_image}")
    if original == new_image:
        raise RenameError("原图片与新图片是同一个文件")

    if keep_new_ext:
        final_name = original.stem + new_image.suffix
    else:
        final_name = original.name

    final_path = original.parent / final_name

    if final_path.exists() and final_path not in (original, new_image):
        raise RenameError(f"目标路径已被其他文件占用: {final_path.name}")

    return ReplacePlan(original, new_image, final_path)


MAX_BATCH_SIZE = 200


@dataclass(frozen=True)
class BatchReplaceResult:
    succeeded: list[Path]
    failures: list[tuple[int, str, str]]


def build_batch_replace_plans(
    originals: list[Path],
    new_images: list[Path],
    *,
    keep_new_ext: bool = False,
) -> list[ReplacePlan]:
    if not originals:
        raise RenameError("请先选择原图片")
    if not new_images:
        raise RenameError("请先选择新图片")
    if len(originals) != len(new_images):
        raise RenameError(
            f"原图 {len(originals)} 张，新图 {len(new_images)} 张，数量需一致"
        )
    if len(originals) > MAX_BATCH_SIZE:
        raise RenameError(f"单次最多支持 {MAX_BATCH_SIZE} 对图片")

    return [
        build_replace_plan(original, new_image, keep_new_ext=keep_new_ext)
        for original, new_image in zip(originals, new_images)
    ]


def apply_batch_replace(plans: list[ReplacePlan]) -> BatchReplaceResult:
    succeeded: list[Path] = []
    failures: list[tuple[int, str, str]] = []
    for index, plan in enumerate(plans, start=1):
        try:
            succeeded.append(apply_replace(plan))
        except RenameError as exc:
            failures.append((index, plan.original.name, str(exc)))
    return BatchReplaceResult(succeeded, failures)


def apply_replace(plan: ReplacePlan) -> Path:
    try:
        shutil.copy2(plan.new_image, plan.final_path)
    except OSError as exc:
        raise RenameError(f"替换失败: {exc}") from exc
    return plan.final_path
