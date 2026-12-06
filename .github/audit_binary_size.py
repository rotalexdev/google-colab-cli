"""Report what is inside the onefile, grouped by top-level name.

PyInstaller deletes its build/ workpath after a successful build, so the
TOC files are gone by the time this runs. Instead the workflow step dumps
the archive table with `pyi-archive_viewer -l` into a text file, and this
script parses it: columns are offset, uncompressed size, compressed size,
typecode, and entry name. Compressed sizes are what each entry contributes
to the onefile size on disk.

Also prints the installed site-packages ranking for contrast (installed is
not the same as bundled). Writes the tables to GITHUB_STEP_SUMMARY when
available. Always exits 0: an audit must never fail the build it measures.
"""

import glob
import os
import re
import sys
from collections import defaultdict

LINE_RE = re.compile(
    r"^\s*(\d+),\s*(\d+),\s*(\d+),\s*(?:'([^']+)'|\"([^\"]+)\")\s*,\s*(?:'([^']*)'|\"([^\"]*)\")"
)


def archive_group(name):
    parts = name.replace("\\", "/").split("/")
    if len(parts) > 2 and parts[0] in ("lib", "DLLs", "lib-dynload") and parts[1].startswith("python"):
        return "stdlib"
    if not parts or not parts[0]:
        return "?"
    return parts[0].split(".")[0]


def parse_archive(path):
    """(name, uncompressed, compressed, typecode) per archive entry."""
    entries = []
    if not path or not os.path.exists(path):
        return entries
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = LINE_RE.match(line)
            if not m:
                continue
            _off, size, csize, t1, t2, n1, n2 = m.groups()
            entries.append((n1 or n2 or "", int(size), int(csize), t1 or t2 or ""))
    return entries


def installed_ranking(limit=20):
    totals = defaultdict(int)
    for site in glob.glob(os.path.join(".venv", "lib", "python*", "site-packages")):
        for root, _dirs, files in os.walk(site):
            rel = os.path.relpath(root, site)
            for name in files:
                try:
                    size = os.path.getsize(os.path.join(root, name))
                except OSError:
                    continue
                top = name.split(".")[0] if rel == "." else rel.split(os.sep)[0]
                totals[top] += size
    return sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:limit]


def mib(n):
    return f"{n / 1048576:.1f}"


def table(title, header, rows):
    lines = [f"### {title}", "", f"| {header} | MiB |", "|---|---:|"]
    lines += [f"| {name} | {mib(size)} |" for name, size in rows]
    return "\n".join(lines) + "\n"


def main():
    binary = sys.argv[1] if len(sys.argv) > 1 else None
    dump = sys.argv[2] if len(sys.argv) > 2 else None
    entries = parse_archive(dump)

    summary = []
    if binary and os.path.exists(binary):
        summary.append(f"onefile `{binary}`: {mib(os.path.getsize(binary))} MiB\n")
    if entries:
        by_group = defaultdict(int)
        by_type = defaultdict(int)
        for name, _size, csize, typecode in entries:
            by_group[archive_group(name)] += csize
            by_type[typecode or "?"] += csize
        summary.append(f"archive entries parsed: {len(entries)}\n")
        summary.append(table(
            "Bundled compressed MiB by top-level name",
            "Name",
            sorted(by_group.items(), key=lambda kv: kv[1], reverse=True)[:20],
        ))
        summary.append(table(
            "Bundled compressed MiB by entry type",
            "Type",
            sorted(by_type.items(), key=lambda kv: kv[1], reverse=True),
        ))
        summary.append(table(
            "Largest single archive entries (compressed MiB)",
            "Entry",
            [(name, csize) for name, _s, csize, _t in sorted(entries, key=lambda e: e[2], reverse=True)[:25]],
        ))
    else:
        summary.append(f"WARNING: no archive entries parsed from dump `{dump}`; "
                     "bundled ranking unavailable, installed ranking only.\n")

    summary.append(table(
        "Installed site-packages MiB (top 20, for contrast)",
        "Package",
        installed_ranking(),
    ))

    text = "\n".join(summary)
    print("[audit] binary-size report")
    print(text)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as f:
            f.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
