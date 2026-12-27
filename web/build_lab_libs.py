"""安装本地 PDF.js 模块与中日韩字符映射。仅构建阶段访问 npm 官方仓库。"""

import argparse
import base64
import hashlib
import io
import json
import tarfile
import urllib.request
from pathlib import Path


VERSION = "6.5.438"
URL = f"https://registry.npmjs.org/pdfjs-dist/-/pdfjs-dist-{VERSION}.tgz"
SHA512 = "vg8Pw1x+AFKy4AMDvhuWl5cOYV8d698UoEANoFFhc79hqXDnZQqnOXoxw3HG907WHOg1JYOvLhP756boddFxpA=="
DEFAULT = Path(__file__).resolve().parent / "static" / "lab-libs"


def build(target: Path) -> None:
    with urllib.request.urlopen(URL, timeout=60) as response:
        data = response.read(16 * 1024 * 1024)
    if hashlib.sha512(data).digest() != base64.b64decode(SHA512):
        raise ValueError("PDF.js 压缩包校验失败")

    modules = ("pdf.min.mjs", "pdf.worker.min.mjs")
    wanted = {"package/build/" + name for name in modules}
    wanted.update({"package/LICENSE", "package/cmaps/LICENSE"})
    files, maps = {}, {}
    # 仅使用已验证的数据。存档中的文件名不作为磁盘路径。
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as bundle:
        for member in bundle:
            name = member.name
            if not member.isfile():
                continue
            if name in wanted:
                files[name] = bundle.extractfile(member).read()
            elif name.startswith("package/cmaps/") and name.endswith(".bcmap"):
                maps[Path(name).name] = base64.b64encode(bundle.extractfile(member).read()).decode("ascii")

    target.mkdir(parents=True, exist_ok=True)
    for name in modules:
        (target / name).write_bytes(files["package/build/" + name])
    (target / "cmaps.json").write_text(json.dumps(maps, sort_keys=True), encoding="utf-8")
    (target / "LICENSE").write_bytes(
        f"PDF.js {VERSION} (pdfjs-dist) — Copyright 2024 Mozilla Foundation\n{URL}\n".encode()
        + files["package/LICENSE"] + b"\n\nAdobe CMaps\n" + files["package/cmaps/LICENSE"]
    )
    print(f"PDF.js {VERSION} 与 {len(maps)} 份字符映射已保存至 {target}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?", type=Path, default=DEFAULT)
    build(parser.parse_args().target)
