"""Attach topic-level provenance to the local practice bank without storing Studio text."""
from hashlib import sha256


def attach_evidence(bank, supplement, overlap):
    fields = ("source", "region", "date", "dateKind", "url")
    sources = {
        key: {
            "source": report.get("source", report["kind"]),
            "region": report["region"], "url": report["url"],
            "date": report.get("date", report["period"]),
            "dateKind": report.get("dateKind", ""),
        }
        for key, report in supplement["reports"].items()
    }
    for key, report in overlap["sources"].items():
        source = {field: report[field] for field in fields}
        if key in sources and sources[key] != source:
            raise ValueError(f"Conflicting dates or attribution for source {key}")
        sources[key] = source
    studio = {
        "source": bank["source"].get("name", "Speaking Studio"), "region": "", "date": "2026-09–2026-12",
        "dateKind": "season", "url": bank["source"].get("url", ""),
    }
    remaining = set(overlap["topics"])
    for section, name in (("part1", "topic"), ("cards", "prompt")):
        for item in bank[section]:
            key = "sha256:" + sha256(item[name].encode("utf-8")).hexdigest()
            remaining.discard(key)
            primary = item.get("report")
            item["pools"] = [supplement["reports"][primary].get("pool", "china") if primary else "studio"]
            evidence = [sources[primary] if primary else studio]
            for source_id in overlap["topics"].get(key, []):
                source = sources[source_id]
                if source not in evidence:
                    evidence.append(source)
            item["evidence"] = evidence
    if remaining:
        raise ValueError(f"{len(remaining)} overlap entries did not match a topic in the local bank")
