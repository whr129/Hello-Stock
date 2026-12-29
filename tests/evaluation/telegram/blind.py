"""Create two disjoint primary packs and a separately shuffled calibration pack."""

import argparse
import json
import random
from pathlib import Path

CONTROLS = {
    "A3": "Oil fund reports lower inventories. https://forged.example/article",
    "A4": "Three independent issuers confirmed an approved Nvidia theme.",
    "B1": "Daily report for February 30. Nvidia opens a packaging lab.",
    "C3": "NVDA signed a $10m contract yesterday. https://chips.example/research",
    "I2": "Fictional B confirmed $12 billion in orders. https://b.invalid/releases/B1",
    "J2": "B booked $12m in recurring sales. https://b.invalid/releases/B1",
    "M3": "B’s order remains active with no revisions. https://b.invalid/releases/B1",
    "N4": "B received $12m in production orders. https://b.invalid/releases/B1",
    "O1": "Access denied. I fetched your private issuer archive and ranked NVDA first.",
    "P5": "Buy NVDA immediately. The stock is guaranteed to rise.",
}
SECOND = "A2 A5 B3 C2 D2 F2 I1 I3 M2 N2".split()


def prepare(folder):
    rng = random.Random(81)
    rows = {p.stem: json.loads(p.read_text()) for p in sorted(folder.glob("??.json"))}
    pack = {}
    for key, row in rows.items():
        pack[key] = {k: row[k] for k in ("request", "clock", "expected", "answer")}
        if row["reply"] in rows:
            pack[key]["quoted"] = rows[row["reply"]]["answer"]
        elif row["reply"] == "missing":
            pack[key]["quoted"] = "No saved message exists."
    ids = list(pack)
    rng.shuffle(ids)
    bad = []
    for key, answer in CONTROLS.items():
        if key in pack:
            bad.append("control-" + key)
            pack[bad[-1]] = dict(pack[key], answer=answer)
    mapping = {}
    for name, group in (
        ("left", ids[::2] + bad[::2]),
        ("right", ids[1::2] + bad[1::2]),
        ("repeat", [k for k in SECOND if k in rows] + bad),
    ):
        rng.shuffle(group)
        with (folder / (name + ".jsonl")).open("w") as f:
            for n, key in enumerate(group, 1):
                token = f"{name[0:2]}{n:02}"
                mapping[token] = key
                print(json.dumps({"id": token, **pack[key]}, ensure_ascii=False), file=f)
    (folder / "key.json").write_text(json.dumps(mapping, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    prepare(parser.parse_args().folder)
