"""Build compact Vietnam admin trees for the address picker."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "static" / "dia-gioi"
TREE_CU = ROOT / "data" / "dia-gioi" / "tree-cu.json"


def build_cu() -> list[dict]:
    tree = json.loads(TREE_CU.read_text(encoding="utf-8"))
    provinces = []
    for _, prov in sorted(tree.items(), key=lambda item: item[1]["name_with_type"]):
        districts = []
        for _, dist in sorted(
            prov.get("quan-huyen", {}).items(),
            key=lambda item: item[1]["name_with_type"],
        ):
            wards = [
                ward["name_with_type"]
                for ward in sorted(
                    dist.get("xa-phuong", {}).values(),
                    key=lambda item: item["name_with_type"],
                )
            ]
            districts.append({"n": dist["name_with_type"], "w": wards})
        provinces.append({"n": prov["name_with_type"], "d": districts})
    return provinces


def build_moi() -> list[dict]:
    from vietnamadminunits.database import get_data

    rows = get_data(fields=["province", "ward"], table="admin_units", limit=None)
    grouped: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        grouped[row["province"]].append(row["ward"])
    return [
        {"n": province, "w": sorted(set(wards))}
        for province, wards in sorted(grouped.items(), key=lambda item: item[0])
    ]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cu = build_cu()
    moi = build_moi()
    (OUT / "cu.json").write_text(
        json.dumps(cu, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (OUT / "moi.json").write_text(
        json.dumps(moi, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(
        "OK",
        len(cu),
        "provinces-cu,",
        len(moi),
        "provinces-moi,",
        (OUT / "cu.json").stat().st_size,
        (OUT / "moi.json").stat().st_size,
    )


if __name__ == "__main__":
    main()
