"""Report what PyInstaller bundled, grouped by top-level package.

Parses every *.toc under build/ (Analysis, PYZ, PKG), deduplicates source
paths, and sums on-disk sizes per top-level package and per TOC entry type.
Also prints the onefile size and the installed site-packages ranking for
contrast. Writes the tables to GITHUB_STEP_SUMMARY when available.

Always exits 0: an audit must never fail the build it measures.
"""

import ast
import glob
import os
import sys
from collections import defaultdict


def top_package(path):
    parts = path.replace("\\", "/").split("/")
    if "site-packages" in parts:
        i = parts.index("site-packages")
        if i + 1 < len(parts):
            top = parts[i + 1]
            if top.endswith(".py"):
                top = top[:-3]
            return top.split(".")[0]
    return parts[-2] if len(parts) > 1 else "?"


def collect_bundled():
    """Map source path -> (size, typecode) across every TOC, deduplicated."""
    bundled = {}
    for toc in sorted(glob.glob(os.path.join("build", "**", "*.toc"), recursive=True)):
        try:
            with open(toc, encoding="utf-8", errors="replace") as f:
                entries = ast.literal_eval(f.read())
        except Exception as exc:  # a TOC that is not a plain literal: skip it
            print(f"[audit] skipped {toc}: {exc}")
            continue
        if not isinstance(entries, (list, tuple)):
            continue
        for entry in entries:
            if not (isinstance(entry, (list, tuple)) and len(entry) >= 3):
                continue
            _name, path, typecode = entry[0], entry[1], entry[2]
            if isinstance(path, str) and path not in bundled:
                try:
                    bundled[path] = (os.path.getsize(path), str(typecode))
                except OSError:
                    pass
    return bundled


def installed_ranking(limit=20):
    totals = defaultdict(int)
    for site in glob.glob(os.path.join(".venv", "lib", "python*", "site-packages")):
        for root, _dirs, files in os.walk(site):
            rel = os.path.relpath(root, site)
            top = "." if rel == "." else rel.split(os.sep)[0]
            for name in files:
                try:
                    size = os.path.getsize(os.path.join(root, name))
                except OSError:
                    continue
                totals[top] += size
                if top == ".":
                    totals[name.split(".")[0]] += 0  # keep flat files visible below
    return sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:limit]


def fmt_table(title, rows):
    lines = [f"### {title}", "", "| Package | MiB |", "|---|---:|"]
    lines += [f"| {name} | {size / 1048576:.1f} |" for name, size in rows]
    return "\n".join(lines) + "\n"


def main():
    binary = sys.argv[1] if len(sys.argv) > 1 else None
    bundled = collect_bundled()
    by_package = defaultdict(int)
    by_type = defaultdict(int)
    for path, (size, typecode) in bundled.items():
        by_package[top_package(path)] += size
        by_type[typecode] += size

    summary = []
    if binary and os.path.exists(binary):
        mib = os.path.getsize(binary) / 1048576
        summary.append(f"onefile `{binary}`: {mib:.1f} MiB\n")
    total = sum(by_package.values())
    summary.append(f"bundled source total (deduplicated): {total / 1048576:.1f} MiB\n")

    top20 = sorted(by_package.items(), key=lambda kv: kv[1], reverse=True)[:20]
    summary.append(fmt_table("Bundled MiB by top-level package (top 20)", top20))
    summary.append(fmt_table("Bundled MiB by entry type", sorted(by_type.items(), key=lambda kv: kv[1], reverse=True)))
    summary.append(fmt_table("Installed site-packages MiB (top 20, for contrast)", installed_ranking()))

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
