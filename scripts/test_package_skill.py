"""Validate the actual standalone marketplace archive, not just its wording."""
from pathlib import Path
import json
import re
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile

from package_skill import ROOT, build_archive, package_files, skill_name, versioned_output
from stitch_themes import read_components


class SkillPackageTests(unittest.TestCase):
    def test_cli_filename_uses_source_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entrypoint = root / "SKILL.md"
            entrypoint.write_text('---\nname: example\nversion: "1.2.3"\n---\n',
                                  encoding="utf-8")
            expected = root / "skill-v1.2.3.zip"
            for filename in ("skill.zip", "skill-v1.2.3.zip", "skill-v1.0.0.zip"):
                self.assertEqual(versioned_output(root, root / filename), expected)
            entrypoint.write_text('---\nname: example\nversion: "../bad"\n---\n',
                                  encoding="utf-8")
            with self.assertRaises(ValueError):
                versioned_output(root, root / "skill.zip")
            output = root / "package.zip"
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts/package_skill.py"),
                 "--output", str(output)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            packed = versioned_output(ROOT, output)
            self.assertTrue(packed.is_file())
            self.assertFalse(output.exists())
            with zipfile.ZipFile(packed) as archive:
                self.assertEqual(archive.read("gzh-article-layout/SKILL.md"),
                                 (ROOT / "SKILL.md").read_bytes())

    def test_market_metadata_and_invalid_input(self):
        original = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(skill_name(original), "gzh-article-layout")
        header = original.split("---\n", 2)[1]
        required = ("name", "description", "display_name", "display_name_en",
                    "description_zh", "description_en", "version", "author")
        for key in required:
            self.assertRegex(header, r"(?m)^" + key + r": \S")
        for key in required[2:]:
            value = re.search(r"(?m)^" + key + r": (.+)$", header)[1]
            self.assertTrue(json.loads(value))
        self.assertRegex(header, r'(?m)^version: "\d+\.\d+\.\d+"$')
        self.assertNotIn("\nmetadata:", header)
        for language in ("zh", "en"):
            examples = re.search(r"(?m)^examples_" + language +
                                 r":\n((?:  .*\n?)+)", header)
            if examples is not None:  # Optional marketplace fields.
                for line in examples[1].splitlines():
                    self.assertTrue(json.loads(line.strip().removeprefix("- ")))
        for invalid in (
            original.replace("name: gzh-article-layout", "name: ../bad"),
            original.replace("name: gzh-article-layout", "missing_name: gzh-article-layout"),
            original.replace("name: gzh-article-layout", "name: gzh-article-layout\nversion: 1.0.0"),
            original.removeprefix("---\n"),
        ):
            with self.subTest(invalid=invalid[:100]), self.assertRaises(ValueError):
                skill_name(invalid)

    def test_source_is_the_only_content_authority(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "source"
            _, files = package_files(ROOT)
            for relative, data in files.items():
                if relative == "THIRD-PARTY-LICENSES.txt":
                    continue
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            for relative in ("assets/stitch/icons/LICENSE", "assets/stitch/icons/NOTICE.md"):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((ROOT / relative).read_bytes())
            entrypoint = root / "SKILL.md"
            text = entrypoint.read_text(encoding="utf-8")
            text = text.replace('author: "Jacob"', 'author: "Source Author"')
            text += "\n只由源码提供的测试标记。\n"
            entrypoint.write_text(text, encoding="utf-8")
            output = Path(directory) / "skill.zip"
            build_archive(root, output)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.read("gzh-article-layout/SKILL.md"),
                                 entrypoint.read_bytes())

    def test_standalone_archive_and_runtime_from_unrelated_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            output = work / "skill.zip"
            build_archive(ROOT, output)
            with zipfile.ZipFile(output) as archive:
                self.assertIsNone(archive.testzip())
                names = archive.namelist()
                self.assertTrue(all(n.startswith("gzh-article-layout/") for n in names))
                self.assertFalse(any("/assets/stitch/" in n or "/templates/" in n or "/docs/" in n or
                                     "/test_" in n or "__pycache__" in n or
                                     "/package_skill.py" in n for n in names))
                self.assertEqual(
                    [n for n in names if "/assets/" in n],
                    ["gzh-article-layout/assets/preview-template.html"])
                self.assertEqual(
                    archive.read("gzh-article-layout/assets/preview-template.html"),
                    (ROOT / "assets/preview-template.html").read_bytes())
                self.assertIn("gzh-article-layout/LICENSE", names)
                self.assertIn("gzh-article-layout/THIRD-PARTY-LICENSES.txt", names)
                for name in names:
                    relative = name.removeprefix("gzh-article-layout/")
                    if relative != "THIRD-PARTY-LICENSES.txt":
                        self.assertEqual(archive.read(name), (ROOT / relative).read_bytes())
                        self.assertEqual(
                            stat.S_IMODE(archive.getinfo(name).external_attr >> 16),
                            stat.S_IMODE((ROOT / relative).stat().st_mode))
                packed_skill = archive.read("gzh-article-layout/SKILL.md").decode("utf-8")
                self.assertEqual(packed_skill, (ROOT / "SKILL.md").read_text(encoding="utf-8"))
                for target in ("references/theme-index.md", "references/format-normalize.md",
                               "references/common-components.md", "references/theme-generator.md"):
                    self.assertIn("@" + target, packed_skill)
                archive.extractall(work / "extracted")
            root = work / "extracted/gzh-article-layout"
            for library in sorted((root / "references").glob("theme-*.md")):
                if library.name in {"theme-index.md", "theme-generator.md"}:
                    continue
                self.assertEqual(
                    read_components(library.read_text(encoding="utf-8")),
                    read_components((ROOT / "references" / library.name).read_text(encoding="utf-8")))
            for source in [root / "SKILL.md", *list((root / "references").glob("*.md"))]:
                text = source.read_text(encoding="utf-8")
                links = re.findall(r"\]\(([^)\s]+\.md)\)", text)
                links += re.findall(r"@((?:references|assets)/[\w./-]+\.(?:md|html))", text)
                for target in links:
                    # Keep the original body verbatim, including its optional
                    # engineering references. Those documents are not runtime
                    # resources and are intentionally excluded from the ZIP.
                    if target in {"docs/product-guide.md", "references/stitch-design-system.md",
                                  "references/eval-cases.md", "stitch-design-system.md"}:
                        continue
                    self.assertTrue((source.parent / target).is_file() or
                                    (root / target).is_file(), (source.name, target))
            # Input and output include spaces; no repository cwd or source designs.
            article = work / "input article.md"
            article.write_text("# 测试文章\n\n## 章节\n\n保留内容与++关键词++。\n", encoding="utf-8")
            body = work / "output article.html"
            for command in (
                ["render_stitch_article.py", str(article), "--output", str(body)],
                ["validate_gzh_html.py", str(body)],
                ["wrap_preview.py", str(body)],
            ):
                result = subprocess.run(
                    [sys.executable, str(root / "scripts" / command[0]), *command[1:]],
                    cwd=work, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            preview = (work / "output article_预览.html").read_text(encoding="utf-8")
            self.assertIn(body.read_text(encoding="utf-8").strip(), preview)
            self.assertIn("text/html", preview)
            self.assertIn("text/plain", preview)

    def test_repeatable_output_and_overwrite_protection(self):
        with tempfile.TemporaryDirectory() as directory:
            first, second = [Path(directory) / n for n in ("first.zip", "second.zip")]
            build_archive(ROOT, first)
            build_archive(ROOT, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            before = first.read_bytes()
            with self.assertRaises(FileExistsError):
                build_archive(ROOT, first)
            self.assertEqual(first.read_bytes(), before)
            build_archive(ROOT, first, overwrite=True)
            self.assertEqual(first.read_bytes(), before)
            with self.assertRaises(ValueError):
                build_archive(ROOT, ROOT / "forbidden.zip")
            with self.assertRaises(ValueError):
                build_archive(ROOT, Path(directory) / "SKILL.md")


if __name__ == "__main__":
    unittest.main()
