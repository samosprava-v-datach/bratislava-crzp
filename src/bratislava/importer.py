"""Import: download, check, build, publish."""

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import httpx

from bratislava import CITY_ICO, city, link, privacy, registers, store
from bratislava.topics import classify

# Raw files name private persons, so they are kept outside this public repository.
DATA = Path(os.environ.get("BRATISLAVA_DATA", "../bratislava-crzp-data"))


def _refresh(raw: Path, kind: str, fetch: Callable[[str], bytes], state: dict) -> bool:
    """Replace the stored data when the new ones pass the checks."""
    entry = state.setdefault(kind, {"rows": None, "finished": None, "error": None})
    try:
        body = fetch(kind)
        entry["rows"] = city.check(kind, body, entry["rows"])
    except (city.Rejected, httpx.HTTPError, OSError, ValueError) as error:
        entry["error"] = str(error) or repr(error)
        print(f"{kind}: kept last good data, {entry['error']}", file=sys.stderr)
        return False
    partial = raw / f"{kind}.tmp"
    partial.write_bytes(body)
    partial.replace(raw / f"{kind}.json")
    entry |= {"finished": datetime.now().isoformat(timespec="seconds"), "error": None}
    print(f"{kind}: {entry['rows']} rows")
    return True


def _save(path: Path, state: dict) -> None:
    path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def run(root: Path, fetch: Callable[[str], bytes] | None = city.download,
        sync_registers: Callable[[Path, set[str]], str | None] | None = None) -> list[str]:
    """Import everything and publish. Returns the sources that failed."""
    raw, state_file = root / "raw", root / "state.json"
    raw.mkdir(parents=True, exist_ok=True)
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
    failed = [kind for kind in city.DATASETS if fetch and not _refresh(raw, kind, fetch, state)]
    _save(state_file, state)

    missing = [kind for kind in city.DATASETS if not (raw / f"{kind}.json").exists()]
    if missing:
        raise SystemExit(f"no usable data yet for: {', '.join(missing)}. Nothing was published.")

    rows = {kind: city.parse(kind, (raw / f"{kind}.json").read_bytes()) for kind in city.DATASETS}
    contracts = link.prepare(rows["contracts"])

    if sync_registers:
        icos = {p.ico for c in contracts for p in c["parties"]}
        icos |= {r["party"].ico for r in (*rows["orders"], *rows["invoices"])}
        entry = state.setdefault("registers", {"finished": None, "error": None})
        entry["error"] = sync_registers(root / "registers", icos - {None, CITY_ICO})
        if entry["error"]:
            failed.append("registers")
        else:
            entry["finished"] = datetime.now().isoformat(timespec="seconds")
        _save(state_file, state)
    companies = registers.load(root / "registers")
    for row in rows["invoices"]:  # the topic needs the subject before it is hidden
        row["topic"] = classify(row["subject"], {row["party"].ico}).id
    unknown = Counter()
    held = privacy.protect(contracts, rows["orders"], rows["invoices"], companies, privacy.blocked(root), privacy.key(root), unknown,
                           privacy.overrides(root), privacy.decisions(root))
    (root / "held.txt").write_text("".join(f"{line}\n" for line in held), encoding="utf-8")
    (root / "unknown-words.txt").write_text("".join(f"{word} {n}\n" for word, n in unknown.most_common()), encoding="utf-8")
    imports = [
        {"source": kind, "finished": state.get(kind, {}).get("finished"), "rows": len(found), "error": state.get(kind, {}).get("error")}
        for kind, found in (*rows.items(), ("registers", companies))
    ]
    path = store.publish(root, lambda p: store.build(p, contracts, rows["orders"], rows["invoices"], imports))
    print(f"published {path.name}: {len(contracts)} contracts, {len(rows['orders'])} orders, {len(rows['invoices'])} invoices")
    return failed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--skip-city", action="store_true", help="use the stored data of the city")
    parser.add_argument("--skip-registers", action="store_true", help="use the stored legal forms")
    args = parser.parse_args()
    failed = run(
        args.data,
        fetch=None if args.skip_city else city.download,
        sync_registers=None if args.skip_registers else registers.sync,
    )
    if failed:
        sys.exit(f"failed sources: {', '.join(failed)}")


if __name__ == "__main__":
    main()
