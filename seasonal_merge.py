"""Merge seasonal catalogues without giving a practice question its topic's exam count."""
from collections import defaultdict
from hashlib import sha256
import re
import unicodedata


def identity(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Missing question or topic identity")
    if text.startswith("sha256:"):
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", text):
            raise ValueError("Malformed catalogue alias")
        return (text,)
    folded = unicodedata.normalize("NFKC", text).casefold()
    folded = re.sub(r"[^\w]+", " ", folded).strip()
    return ("text:" + folded, "sha256:" + sha256(text.encode("utf-8")).hexdigest())


def groups(rows):
    """Exact labels and reviewed aliases are transitive, independent of file order."""
    parents = list(range(len(rows)))
    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    seen = {}
    for i, row in enumerate(rows):
        for label in [row["text"], *row.get("aliases", [])]:
            for key in identity(label):
                if key in seen:
                    parents[root(i)] = root(seen[key])
                else:
                    seen[key] = i
    result = defaultdict(list)
    for i, row in enumerate(rows):
        result[root(i)].append(row)
    return result.values()


def distinct(rows):
    result = []
    for row in rows:
        if row not in result:
            result.append(row)
    return result


def base_rows(bank, part):
    section, title, items = ("part1", "topic", "questions") if part == 1 else ("cards", "prompt", "discussion")
    studio = {"source":bank["source"].get("name", "Speaking Studio"), "date":"2026-09–2026-12", "dateKind":"season",
              "region":"", "url":bank["source"].get("url", "")}
    result = []
    for item in bank[section]:
        evidence = item.get("evidence") or [studio]
        primary = evidence[0]
        # Legacy report files explicitly label their practice wording as adapted.
        # Only the source which supplies the wording belongs on this child row.
        provenance = ({**primary, "dateKind":"practice", "wording":"adapted"} if item.get("report") else studio)
        questions = [{"text":q, "evidence":[provenance], "baseline":True} for q in item[items]]
        result.append({"text":item[title], "original":item, "evidence":evidence, "questions":questions,
                       "pools":item.get("pools") or ["china" if item.get("report") else "studio"]})
    return result


def overlay_rows(overlays):
    rows = {1:[], 2:[]}
    for overlay in overlays:
        records = overlay["sources"]
        def evidence(keys, wording=None):
            if not isinstance(keys, list) or not keys:
                raise ValueError("Missing source for catalogue entry")
            return [{**records[key], **({"wording":wording} if wording else {}),
                     **({"dateKind":"practice"} if wording == "adapted" else {})} for key in keys]
        for entry in overlay["entries"]:
            part = entry["part"]
            children = [{"text":q["text"], "aliases":q.get("aliases", []),
                         "evidence":evidence(q["sources"], q.get("wording"))} for q in entry.get("questions", [])]
            rows[part].append({"text":entry["title"], "aliases":entry.get("aliases", []), "pools":["china"],
                               "supplemental":overlay.get("supplemental") is True,
                               "matchedCue":entry.get("matchedCue") is True,
                               "evidence":evidence(entry["sources"]), "questions":children,
                               "bullets":entry.get("bullets", []), "discussionThemes":entry.get("discussionThemes", [])})
    return rows


def audit_entry(audit, part, topic, text, variants, evidence):
    if audit is None:
        return
    prior = [row["text"] for row in variants if "original" in row or row.get("baseline")]
    external = [row for row in variants if "original" not in row and not row.get("baseline")]
    audit.append({"part":part, "topic":topic, "text":text, "baseline":prior, "evidence":evidence,
                  "touched":bool(external) or len(prior) > 1, "added":not prior,
                  "variants":distinct(row["text"] for row in variants)})


def merge_catalogues(bank, overlays, audit=None, source_links=(), *, include_card_aliases=False):
    additions = overlay_rows(overlays)
    links_by_topic = defaultdict(dict)
    for link in source_links:
        for name in link["topicNames"]:
            for key in identity(name):
                links_by_topic[key][link["sourceUrl"]] = link["url"]
    for part, section, title, items in ((1,"part1","topic","questions"), (2,"cards","prompt","discussion")):
        merged = []
        for group in groups(base_rows(bank, part) + additions[part]):
            links = {}
            for row in group:
                for name in [row["text"], *row.get("aliases", [])]:
                    for key in identity(name):
                        links.update(links_by_topic.get(key, {}))
            def linked(records):
                return distinct({**r, "url":links[r["url"]]} if r.get("url") in links else r for r in records)
            # Original rows arrive first, with Speaking Studio before local supplements.
            preferred = [row for row in group if not row.get("supplemental")] or group
            first = preferred[0]
            if part == 2 and "original" not in first:
                # A catalogue heading can have an actual cue and bullet points in the local import.
                first = next((row for row in preferred if row.get("bullets") or row.get("matchedCue")), first)
            item = dict(first.get("original", {}))
            item[title] = first["text"]
            if "original" not in first:
                item["catalogOnly"] = True
            if part == 2:
                if include_card_aliases:
                    old_headings = distinct(row["text"] for row in group if row["text"] != first["text"])
                    if old_headings:
                        item["practiceAliases"] = old_headings
                item.setdefault("title", first["text"])
                item.setdefault("bridge", "this topic")
                item["bullets"] = next((row.get("original", row).get("bullets") for row in group
                                        if row.get("original", row).get("bullets")), [])
                themes = distinct(t for row in group for t in row.get("discussionThemes", []))
                if themes:
                    item["discussionThemes"] = themes
            item["evidence"] = linked(e for row in group for e in row["evidence"])
            item["pools"] = distinct(pool for row in group for pool in row["pools"])
            audit_entry(audit, "Part 1 topic" if part == 1 else "Part 2", first["text"], first["text"],
                        group, item["evidence"])
            questions = {}
            for variants in groups([q for row in group for q in row["questions"]]):
                text = variants[0]["text"]
                questions[text] = linked(e for q in variants for e in q["evidence"])
                audit_entry(audit, "Part 1" if part == 1 else "Part 3", first["text"], text,
                            variants, questions[text])
            item[items] = list(questions)
            item["questionEvidence"] = questions
            merged.append(item)
        bank[section] = merged
    return bank
