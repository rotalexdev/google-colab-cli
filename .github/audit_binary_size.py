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
    if parts and (parts[0].startswith("libarrow") or parts[0].startswith("libparquet")):
        return "pyarrow-libs"
    if len(parts) > 2 and parts[0] in ("lib", "DLLs", "lib-dynload") and parts[1].startswith("python"):
        return "stdlib"
    if not parts or not parts[0]:
        return "?"
    return parts[0].split(".")[0]


def parse_archive(path):
    """(name, uncompressed, compressed, typecode) per archive entry.

    `pyi-archive_viewer -l` prints the header `position, length,
    uncompressed_length, is_compressed, typecode, name` followed by one
    such line per entry, where `length` is the compressed size contributed
    to the onefile. Non-matching lines fall back to a format-tolerant parse
    (last quoted string = name, last two integers = sizes) so a PyInstaller
    format change degrades the ranking instead of zeroing it.
    """
    entries = []
    if not path or not os.path.exists(path):
        return entries
    exact = re.compile(r"^\s*(\d+),\s*(\d+),\s*(\d+),\s*(\d+),\s*'([^']*)',\s*'([^']*)'")
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = exact.match(line)
            if m:
                _pos, length, uncomp, _iscomp, typecode, name = m.groups()
                entries.append((name, int(uncomp), int(length), typecode))
                continue
            quoted = [a or b for a, b in re.findall(r"'([^']*)'|\"([^\"]*)\"", line)]
            ints = [int(x) for x in re.findall(r"\d+", line)]
            if not quoted or len(ints) < 2:
                continue
            name = quoted[-1]
            if not name or ("/" not in name and "." not in name and len(name) < 3):
                continue
            typecode = quoted[-2] if len(quoted) > 1 and len(quoted[-2]) <= 2 else ""
            entries.append((name, ints[-2], ints[-1], typecode))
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
