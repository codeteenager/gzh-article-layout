#!/usr/bin/env python3
"""Build a self-contained WorkBuddy ZIP from an explicit runtime allowlist.

Read marketplace fields from SKILL.md and copy all runtime files verbatim.
No content injection or resource-reference rewriting during packaging.
No network, YAML dependency, generated articles or source design assets.
"""

import argparse
import os
from pathlib import Path
import re
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent.parent
RUNTIME_FILES = (
    "references/common-components.md",
    "references/format-normalize.md",
    "references/theme-generator.md",
    "references/theme-index.md",
    "scripts/component_lint.py",
    "scripts/extract_docx.py",
    "scripts/render_stitch_article.py",
    "scripts/stitch_themes.py",
    "scripts/validate_gzh_html.py",
    "scripts/wrap_preview.py",
    "assets/preview-template.html",
    "LICENSE",
)


def skill_name(text):
    """Read the ZIP root name without transforming the entrypoint."""
    match = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    if not match:
        raise ValueError("SKILL.md 缺少 YAML frontmatter")
    header = match[1]
    name = re.search(r"^name: ([a-z0-9]+(?:-[a-z0-9]+)*)$", header, re.M)
    if not name or len(name[1]) > 64:
        raise ValueError("无效技能标识")
    keys = re.findall(r"^([a-z_]+):", header, re.M)
    if len(keys) != len(set(keys)):
        raise ValueError("市场 frontmatter 存在重复字段")
    return name[1]


def versioned_output(root, output):
    """Add the source version to the filename, leaving ZIP contents unchanged."""
    text = (Path(root) / "SKILL.md").read_text(encoding="utf-8")
    skill_name(text)
    header = text.split("---\n", 2)[1]
    version = re.search(r'^version: ("?)(\d+\.\d+\.\d+)\1$', header, re.M)
    if not version:
        raise ValueError("SKILL.md 须提供有效版本号，如 version: \"1.0.1\"")
    output = Path(output)
    if output.suffix.lower() != ".zip":
        raise ValueError("输出文件须为 .zip")
    stem = re.sub(r"-v\d+\.\d+\.\d+$", "", output.stem)
    return output.with_name(stem + "-v" + version[2] + ".zip")


def package_files(root):
    """Collect registered libraries without imposing the renderer's schema."""
    root = Path(root).resolve()
    entrypoint = (root / "SKILL.md").read_bytes()
    name = skill_name(entrypoint.decode("utf-8"))
    selected = list(RUNTIME_FILES)
    index = (root / "references/theme-index.md").read_text(encoding="utf-8")
    themes = []
    for line in index.splitlines():
        if not line.startswith("|") or "references/theme-" not in line:
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 5 or not re.fullmatch(
                r"`references/theme-[a-z0-9]+(?:-[a-z0-9]+)*\.md`", cells[3]):
            raise ValueError("无效主题登记行：" + line)
        path = cells[3].strip("`")
        if path in themes or path in RUNTIME_FILES:
            raise ValueError("重复或保留主题路径：" + path)
        themes.append(path)
    if not themes:
        raise ValueError("主题索引为空")
    selected.extend(themes)
    files = {"SKILL.md": entrypoint}
    for relative in selected:
        path = root / relative
        try:
            path.resolve().relative_to(root)
        except ValueError:
            raise ValueError("资源路径指向仓库之外：" + relative) from None
        files[relative] = path.read_bytes()
    # SVG markup is embedded in theme libraries; retain attribution, not the
    # unused source directory or standalone icon files.
    notice = (root / "assets/stitch/icons/NOTICE.md").read_bytes()
    license_text = (root / "assets/stitch/icons/LICENSE").read_bytes()
    files["THIRD-PARTY-LICENSES.txt"] = (
        b"Third-party icon attribution and license\n\n" + notice + b"\n\n" + license_text)
    return name, files


def build_archive(root, output, overwrite=False):
    root = Path(root).resolve()
    output = Path(output).resolve()
    if output.suffix.lower() != ".zip":
        raise ValueError("输出文件须为 .zip")
    if output == root or root in output.parents:
        raise ValueError("ZIP 请写入仓库之外，避免混入源码或覆盖源文件")
    if output.exists() and not overwrite:
        raise FileExistsError("输出已存在；明确覆盖时使用 --force：" + str(output))
    name, files = package_files(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".skill-package-", suffix=".zip",
                                     dir=output.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=9) as archive:
            for relative, data in sorted(files.items()):
                info = zipfile.ZipInfo(name + "/" + relative)
                source = root / relative
                info.external_attr = (source.stat().st_mode if source.is_file()
                                      else 0o100644) << 16
                archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED,
                                 compresslevel=9)
        with zipfile.ZipFile(temporary) as archive:
            if archive.testzip() is not None:
                raise ValueError("ZIP 完整性校验失败")
        os.replace(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return len(files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True,
                        help="仓库之外的 ZIP 输出路径；文件名自动添加 SKILL.md 版本号")
    parser.add_argument("--force", action="store_true", help="明确允许覆盖既有 ZIP")
    args = parser.parse_args()
    try:
        output = versioned_output(ROOT, args.output)
        count = build_archive(ROOT, output, overwrite=args.force)
    except (ValueError, OSError) as error:
        parser.exit(1, str(error) + "\n")
    print("已生成 WorkBuddy 精简包：%s（%d 个文件）" % (output.resolve(), count))


if __name__ == "__main__":
    main()
