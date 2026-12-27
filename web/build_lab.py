"""把资料测试台、核验样例和本地 PDF.js 资源打包为可离线打开的单个 HTML 文件。"""

import argparse
import base64
import json
import re
from pathlib import Path


STATIC = Path(__file__).resolve().parent / "static"
LIBS = STATIC / "lab-libs"
EXAMPLES = STATIC.parents[1] / "examples" / "claims"
MARKER = "<!-- LAB_DATA -->"
STYLE = '<link rel="stylesheet" href="/static/lab.css">'
SCRIPT = re.compile(r'<script src="/static/([\w.-]+\.js)"></script>')


def js_data(value):
    # 数据中的 HTML 结束标签、注释起始符均不能改变脚本边界。
    return json.dumps(value, separators=(",", ":")).replace("<", r"\u003c")


def inline(tag, name):
    source = (STATIC / name).read_text(encoding="utf-8")
    if re.search(rf"</{tag}|<!--", source, re.IGNORECASE):
        raise ValueError(f"{name} 含有无法安全内嵌的 HTML 标记")
    return f"<{tag}>\n{source}\n</{tag}>"


def module_url(name):
    encoded = base64.b64encode((LIBS / name).read_bytes()).decode("ascii")
    return "data:text/javascript;base64," + encoded


def render():
    html = (STATIC / "lab.html").read_text(encoding="utf-8")
    if html.count(MARKER) != 1 or html.count(STYLE) != 1 or not SCRIPT.search(html):
        raise ValueError("请检查 lab.html 的 LAB_DATA 占位符、样式与脚本引用")
    examples = {
        name: (EXAMPLES / f"{name}.json").read_text(encoding="utf-8")
        for name in ("room", "partial", "conflict", "bundles", "amount")
    }
    pdf = {
        "module": module_url("pdf.min.mjs"),
        "worker": module_url("pdf.worker.min.mjs"),
        "cmaps": json.loads((LIBS / "cmaps.json").read_text(encoding="utf-8")),
    }
    license_text = (LIBS / "LICENSE").read_text(encoding="utf-8")
    data = (
        f"<script>\nglobalThis.LAB_EXAMPLES={js_data(examples)};\n"
        f"globalThis.SEMWAVE_PDFJS={js_data(pdf)};\n"
        f"globalThis.PDF_LICENSE={js_data(license_text)};\n</script>\n"
        + inline("script", "lab-offline.js")
    )
    html = SCRIPT.sub(lambda m: inline("script", m[1]), html)
    return html.replace(STYLE, inline("style", "lab.css")).replace(MARKER, data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", metavar="OUTPUT_FILE", type=Path)
    target = parser.parse_args().output
    if target.resolve() == STATIC / "lab.html":
        parser.error("请指定其他输出路径，避免覆盖在线模板")
    try:
        page = render()
    except FileNotFoundError as exc:
        parser.error(f"缺少 {exc.filename}。如缺少 PDF.js 资源，请先运行 python web/build_lab_libs.py")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(page, encoding="utf-8")
    print(f"离线测试台已生成至 {target}")
