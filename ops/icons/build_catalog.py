from pathlib import Path
import argparse, json, hashlib, xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(
        description="Build offline concept-card icon geometry from public Tabler sources"
    )
    parser.add_argument("--tabler", type=Path, required=True)
    tabler_dir = parser.parse_args().tabler
    icons = json.loads((tabler_dir / "icons.json").read_text())
    # 素材進入產品前只接收靜態 SVG 幾何，不允許外部 URL、script 或事件屬性。
    allowed = {
        "path": {"d"},
        "circle": {"cx", "cy", "r"},
        "rect": {"x", "y", "width", "height", "rx", "ry"},
        "line": {"x1", "x2", "y1", "y2"},
        "polyline": {"points"},
        "polygon": {"points"},
        "ellipse": {"cx", "cy", "rx", "ry"},
    }
    shapes = {}
    for name in icons:
        root = ET.parse(tabler_dir / "icons/outline" / f"{name}.svg").getroot()
        nodes = []
        for node in root:
            tag = node.tag.rsplit("}", 1)[-1]
            if node.attrib.get("stroke") == "none":
                continue
            if (
                tag not in allowed
                or set(node.attrib) - allowed[tag] - {"fill", "opacity"}
                or node.attrib.get("fill", "none") not in {"none", "currentColor"}
                or node.attrib.get("opacity", "1") not in {"1", ".5"}
            ):
                raise ValueError((name, tag, node.attrib))
            nodes.append([tag, node.attrib])
        shapes[name] = nodes
    output = ROOT / "frontend/src/features/concept-cards/icons"
    output.mkdir(parents=True, exist_ok=True)

    def write(name, data):
        (output / name).write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        )

    write("shapes.json", shapes)
    write(
        "sources.json",
        {
            "tabler_version": json.loads((tabler_dir / "package.json").read_text())[
                "version"
            ],
            "tabler_metadata_sha256": hashlib.sha256(
                (tabler_dir / "icons.json").read_bytes()
            ).hexdigest(),
            "icons": len(icons),
            "licenses": {
                "geometry": "MIT (Tabler Icons)",
            },
        },
    )
    (ROOT / "frontend/public/licenses/tabler-icons.txt").write_bytes(
        (tabler_dir / "LICENSE").read_bytes()
    )
    print(f"Generated {len(icons)} icons")


if __name__ == "__main__":
    main()
