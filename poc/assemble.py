"""PoC: vite.poc.export.config.ts の出力を一時のプレビューのフォルダに配置し、builder.py の assemble_export_html で配る書き出しを作る。"""

import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "plugins/mindstella/skills/mindmap/scripts"))

import builder  # noqa: E402

PREVIEW_COPY = Path("/tmp/mindstella-poc/preview")
BUILD_OUT = Path("/tmp/mindstella-poc/export-build")
ASSEMBLED = Path("/tmp/mindstella-poc/assembled.html")


def main() -> None:
    """プレビューのフォルダを複製し、書き出し用のビルドを export/ に配置して組み立てる。"""
    mdmark_ref = sys.argv[1]
    shutil.rmtree(PREVIEW_COPY, ignore_errors=True)
    shutil.copytree(REPO / "plugins/mindstella/skills/mindmap/preview", PREVIEW_COPY)
    shutil.copyfile(BUILD_OUT / "poc.html", PREVIEW_COPY / "export/index.html")
    shutil.copyfile(BUILD_OUT / "licenses.md", PREVIEW_COPY / "export/licenses.md")
    data = {"built_at": "2026-12-18T00:00:00+00:00", "mdmark_ref": mdmark_ref}
    html = builder.assemble_export_html(data, preview_dir=PREVIEW_COPY, mdmark_ref=mdmark_ref)
    ASSEMBLED.write_text(html, encoding="utf-8")
    print(f"{ASSEMBLED} {len(html)}")


if __name__ == "__main__":
    main()
