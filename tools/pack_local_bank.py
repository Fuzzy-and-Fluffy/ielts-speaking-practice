"""Package a learner's authorized seasonal JSON files for local import in either edition."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bank_transfer import MAX_BYTES, portable_package


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bank-dir", type=Path, required=True)
    parser.add_argument("--catalog-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        packet, bank = portable_package(args.bank_dir, args.catalog_dir)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(f"Could not export the active bank. Check the bank folder and its seasonal catalogue ({error}).")
    encoded = json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode()
    if len(encoded) > MAX_BYTES:
        parser.error("This package exceeds the 4 MB local import limit.")
    with args.output.open("xb") as output:
        output.write(encoded)
    print(f"Packed {len(packet['files'])} materials and {len(packet['lines'])} matched lines, "
          f"{len(bank['part1'])} groups and {len(bank['cards'])} cards.")


if __name__ == "__main__":
    main()
