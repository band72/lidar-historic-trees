"""Build simulation/index.html, one file that also works offline by double-click.

python simulation/build.py            # write index.html
python simulation/build.py --check    # exit 1 if index.html is out of date
"""

import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
SRC = HERE / "src"


def module(name: str) -> str:
    """A source module without its import and export keywords (all share one scope)."""
    text = (SRC / name).read_text(encoding="utf-8")
    text = re.sub(r"^import .*?;\n", "", text, flags=re.M)
    return re.sub(r"^export (?=(const|function))", "", text, flags=re.M)


def three() -> str:
    text = (HERE / "vendor" / "three.module.min.js").read_text(encoding="utf-8")
    start = text.rindex("export{")
    names = text[start + 7 : text.rindex("}")].split(",")
    pairs = ",".join("{1}:{0}".format(*(n.split(" as ") if " as " in n else (n, n))) for n in names)
    orbit = (HERE / "vendor" / "OrbitControls.js").read_text(encoding="utf-8")
    orbit = re.sub(r"import \{(.*?)\} from 'three';", r"const {\1} = THREE;", orbit, flags=re.S)
    orbit = orbit.replace("export { OrbitControls };", "return OrbitControls;")
    return (
        f"const THREE = (() => {{ {text[:start]}\nreturn {{{pairs}}}; }})();\n"
        f"const OrbitControls = (() => {{ {orbit} }})();\n"
    )


def build() -> str:
    page = (SRC / "template.html").read_text(encoding="utf-8")
    # trees.js, world.js and main.js each get their own scope; only exports are shared
    trees, world = module("trees.js"), module("world.js")
    t_names = re.findall(
        r"^export (?:const|function) (\w+)", (SRC / "trees.js").read_text(encoding="utf-8"), re.M
    )
    w_names = re.findall(
        r"^export (?:const|function) (\w+)", (SRC / "world.js").read_text(encoding="utf-8"), re.M
    )
    bundle = (
        three()
        + f"const {{{', '.join(t_names)}}} = (() => {{\n{trees}\nreturn {{{', '.join(t_names)}}}; }})();\n"
        + f"const {{{', '.join(w_names)}}} = (() => {{\n{world}\nreturn {{{', '.join(w_names)}}}; }})();\n"
        + f"{{\n{module('main.js')}\n}}"
    )
    parts = {
        "/*STYLE*/": (SRC / "style.css").read_text(encoding="utf-8"),
        "/*DETECTOR*/": (SRC / "detector.js").read_text(encoding="utf-8"),
        "/*LIDAR*/": (SRC / "lidar.js").read_text(encoding="utf-8"),
        "/*BUNDLE*/": bundle,
    }
    for mark, text in parts.items():
        assert "</script" not in text, mark
        page = page.replace(mark, text)
    return page


if __name__ == "__main__":
    out, page = HERE / "index.html", build()
    if "--check" in sys.argv:
        if not out.exists() or out.read_text(encoding="utf-8") != page:
            sys.exit("simulation/index.html is out of date: run python simulation/build.py")
    else:
        out.write_text(page, encoding="utf-8")
        print(f"{out} ({len(page) / 1e6:.2f} MB)")
