"""Build simulation/index.html, one file that also works offline by double-click.

python simulation/build.py            # write index.html
python simulation/build.py --check    # exit 1 if index.html is out of date
python simulation/build.py --export-cloud park.npy --area park
    # scan an area without a browser (needs Node.js): park.npy or park.laz, and park_truth.csv
    # with the true x, y and dbh (m), for `fip inventory` and `fip calibrate`
"""

import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
import tempfile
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


def world_modules() -> str:
    # trees.js, world.js and main.js each get their own scope; only exports are shared
    trees, world = module("trees.js"), module("world.js")
    t_names = re.findall(
        r"^export (?:const|function) (\w+)", (SRC / "trees.js").read_text(encoding="utf-8"), re.M
    )
    w_names = re.findall(
        r"^export (?:const|function) (\w+)", (SRC / "world.js").read_text(encoding="utf-8"), re.M
    )
    return (
        three()
        + f"const {{{', '.join(t_names)}}} = (() => {{\n{trees}\nreturn {{{', '.join(t_names)}}}; }})();\n"
        + f"const {{{', '.join(w_names)}}} = (() => {{\n{world}\nreturn {{{', '.join(w_names)}}}; }})();\n"
    )


def build() -> str:
    page = (SRC / "template.html").read_text(encoding="utf-8")
    bundle = world_modules() + f"{{\n{module('main.js')}\n}}"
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


def export_cloud(target: Path, area: str, settings: dict) -> tuple[Path, int, int]:
    """
    Scan ``area`` with the page's own world and scanner under Node.js. Writes the points (m) to
    ``target`` (.npy, .las or .laz) and the true trunks to ``<name>_truth.csv`` beside it.

    :param settings: the page's scene and scanner settings to change, by their names in main.js.
    :return: (truth file, points, trees)
    """
    import numpy as np

    node = shutil.which("node")
    if node is None:
        sys.exit("--export-cloud needs Node.js (https://nodejs.org)")
    if target.suffix.lower() not in (".npy", ".las", ".laz"):
        sys.exit(f"{target.name}: use .npy, .las or .laz")
    lidar = (SRC / "lidar.js").read_text(encoding="utf-8")
    lidar = f"const LIDAR = (() => {{ const module = {{}};\n{lidar}\nreturn module.exports; }})();\n"
    code = world_modules() + lidar + (HERE / "export_cloud.js").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        script, out = Path(tmp) / "scan.js", Path(tmp) / "cloud"
        script.write_text(code, encoding="utf-8")
        options = json.dumps({"area": area, "settings": settings})
        cmd = [node, str(script), str(SRC / "main.js"), options, str(out)]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode:
            error = [x for x in res.stderr.splitlines() if "Error:" in x]
            sys.exit(f"the simulated scan failed: {(error or [res.stderr[-500:]])[0]}")
        points = np.fromfile(f"{out}.f32", dtype=np.float32).reshape(-1, 3)
        truth = json.loads(Path(f"{out}.json").read_text(encoding="utf-8"))["truth"]
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.suffix.lower() == ".npy":
        np.save(target, points)
    else:
        import laspy

        las = laspy.create(point_format=6, file_version="1.4")
        las.header.scales = [0.0001] * 3
        las.x, las.y, las.z = points.astype(float).T
        las.write(str(target))
    table = target.with_name(target.stem + "_truth.csv")
    with table.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["x", "y", "dbh", "ground_z", "species"])
        for t in truth:
            w.writerow([f"{t['x']:.4f}", f"{t['y']:.4f}", f"{t['dbh']:.4f}", f"{t['z']:.4f}", t["kind"]])
    return table, len(points), len(truth)


def _setting(text: str) -> tuple[str, object]:
    name, sep, value = text.partition("=")
    if not sep:
        raise argparse.ArgumentTypeError("write it as name=value, for example trees=40")
    try:
        return name, json.loads(value)
    except ValueError:
        return name, value


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--check", action="store_true", help="exit 1 if index.html is out of date")
    ap.add_argument("--export-cloud", type=Path, metavar="FILE", help="write a simulated scan")
    ap.add_argument("--area", choices=("forest", "park", "city"), default="forest")
    ap.add_argument("--set", type=_setting, action="append", default=[], metavar="NAME=VALUE",
                    help="change a scene or scanner setting, e.g. trees=40, rate=60, seed=3")
    args = ap.parse_args()
    if args.export_cloud:
        table, points, trees = export_cloud(args.export_cloud, args.area, dict(args.set))
        print(f"{args.export_cloud} ({points:,} points), {table} ({trees} trees)")
        return
    out, page = HERE / "index.html", build()
    if args.check:
        if not out.exists() or out.read_text(encoding="utf-8") != page:
            sys.exit("simulation/index.html is out of date: run python simulation/build.py")
    else:
        out.write_text(page, encoding="utf-8")
        print(f"{out} ({len(page) / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
