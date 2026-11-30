"""Package a learner's authorized seasonal JSON files for local import in either edition."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bank_transfer import BASE, FORMAT, INDEXES, MAX_BYTES, assemble, loose_files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bank-dir", type=Path, required=True)
    parser.add_argument("--catalog-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    files = loose_files(args.bank_dir, args.catalog_dir)
    if not {BASE, *INDEXES} <= files.keys():
        parser.error("Use the complete bank folder and its corresponding catalogue folder.")
    bank = assemble(files)
    encoded = json.dumps({"format": FORMAT, "files": files}, ensure_ascii=False, separators=(",", ":")).encode()
    if len(encoded) > MAX_BYTES:
        parser.error("This package exceeds the 4 MB local import limit.")
    with args.output.open("xb") as output:
        output.write(encoded)
    print(f"Packed {len(files)} materials, {len(bank['part1'])} groups and {len(bank['cards'])} cards.")


if __name__ == "__main__":
    main()
