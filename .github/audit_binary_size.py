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

def archive_group(name):
    parts = name.replace("\\", "/").split("/")
    if len(parts) > 2 and parts[0] in ("lib", "DLLs", "lib-dynload") and parts[1].startswith("python"):
        return "stdlib"
    if not parts or not parts[0]:
        return "?"
    return parts[0].split(".")[0]


def parse_archive(path):
    """(name, uncompressed, compressed, typecode) per archive entry.

    Deliberately format-tolerant: viewer output differs across PyInstaller
    versions (tuple order, quoting, alignment). Per line, take the last
    quoted string as the entry name, a short quoted token before it as the
    typecode when present, and the last two integers as uncompressed and
    compressed sizes (last integer alone when only one is present).
    """
    entries = []
    if not path or not os.path.exists(path):
        return entries
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    print(f"[audit] dump `{path}`: {os.path.getsize(path)} bytes, {len(lines)} lines; first lines:")
    for line in lines[:12]:
        stripped = line.strip()
        if stripped:
            print(f"[audit-dump] {stripped[:160]}")
    for line in lines:
        quoted = [a or b for a, b in re.findall(r"'([^']*)'|\"([^\"]*)\"", line)]
        ints = [int(x) for x in re.findall(r"\d+", line)]
        if not quoted or not ints:
            continue
        name = quoted[-1]
        if not name or ("/" not in name and "." not in name and len(name) < 3):
            continue
        typecode = quoted[-2] if len(quoted) > 1 and len(quoted[-2]) <= 2 else ""
        if len(ints) >= 3:
            size, csize = ints[-2], ints[-1]
        elif len(ints) == 2:
            size, csize = ints
        else:
            size = csize = ints[0]
        entries.append((name, size, csize, typecode))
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
