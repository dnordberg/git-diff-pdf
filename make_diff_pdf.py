#!/usr/bin/env python3
"""Generate a structured PDF report from a git diff.

Two-pass workflow when AI summaries are wanted:

  1. ``--emit-manifest manifest.json``: dumps a JSON description of the diff
     (per-file diffs, stats, repo metadata) and exits without rendering.
  2. The caller (Claude in the SKILL.md) reads the manifest, generates
     summaries, and writes ``summaries.json``.
  3. Re-run with ``--summaries summaries.json`` to render the final PDF.

Single-pass also works (no summaries → PDF still renders, just without the
narrative sections).
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


STATUS_MAP = {
    "M": "Modified",
    "A": "Added",
    "D": "Deleted",
    "R": "Renamed",
    "C": "Copied",
    "T": "Type changed",
    "U": "Unmerged",
}

SKILL_DIR = Path(__file__).resolve().parent
DEFAULT_CSS = SKILL_DIR / "style.css"


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def md_escape(s: str) -> str:
    return s.replace("|", "\\|")


def resolve_diff_args(range_: str | None, staged: bool, unstaged: bool) -> tuple[list[str], str]:
    if staged:
        return ["--staged"], "Staged changes (vs HEAD)"
    if unstaged:
        return [], "Unstaged changes (working tree vs index)"
    if range_:
        return [range_], f"Diff range: `{range_}`"
    return ["HEAD"], "All changes vs HEAD (staged + unstaged)"


def build_manifest(diff_args: list[str], scope: str) -> dict:
    repo_root = run(["git", "rev-parse", "--show-toplevel"]).stdout.strip()
    if not repo_root:
        print("error: not inside a git repository", file=sys.stderr)
        sys.exit(2)
    branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip() or "(detached)"
    head_sha = run(["git", "rev-parse", "--short", "HEAD"]).stdout.strip()
    repo_name = Path(repo_root).name

    files = [
        f for f in run(["git", "diff", "--name-only", *diff_args]).stdout.splitlines() if f
    ]
    stat = run(["git", "diff", "--stat", *diff_args]).stdout.rstrip()
    name_status_raw = run(["git", "diff", "--name-status", *diff_args]).stdout.rstrip()

    name_status: list[dict] = []
    for line in name_status_raw.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            code = parts[0]
            name_status.append({
                "code": code,
                "label": STATUS_MAP.get(code[0], code),
                "path": " → ".join(parts[1:]),
            })

    file_entries: list[dict] = []
    status_by_path = {ns["path"].split(" → ")[-1]: ns["label"] for ns in name_status}
    for f in files:
        diff_text = run(["git", "diff", *diff_args, "--", f]).stdout.rstrip()
        file_entries.append({
            "path": f,
            "status": status_by_path.get(f, "Modified"),
            "diff": diff_text,
        })

    return {
        "repo_name": repo_name,
        "repo_root": repo_root,
        "branch": branch,
        "head_sha": head_sha,
        "scope": scope,
        "stat": stat,
        "name_status": name_status,
        "files": file_entries,
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def fenced_div(class_name: str, body: str) -> list[str]:
    """Render a pandoc fenced div: `::: {.cls}` ... `:::`."""
    out = [f"::: {{.{class_name}}}", "", body.rstrip(), "", ":::", ""]
    return out


def build_markdown(manifest: dict, summaries: dict | None) -> str:
    summaries = summaries or {}
    file_summaries = summaries.get("files", {}) or {}

    lines: list[str] = []
    lines.append(f"% Git Diff Report — {manifest['repo_name']}")
    lines.append(f"% Branch: {manifest['branch']} @ {manifest['head_sha']}")
    lines.append(f"% {manifest['generated_at']}")
    lines.append("")

    # --- Executive summary (top, briefest) ---
    if summaries.get("executive"):
        lines.extend(fenced_div("executive", summaries["executive"].strip()))

    # --- Overview ---
    lines.append("# Overview")
    lines.append("")
    lines.append(f"- **Repository:** `{manifest['repo_name']}`")
    lines.append(f"- **Path:** `{manifest['repo_root']}`")
    lines.append(f"- **Branch:** `{manifest['branch']}` (HEAD `{manifest['head_sha']}`)")
    lines.append(f"- **Scope:** {manifest['scope']}")
    lines.append(f"- **Files changed:** {len(manifest['files'])}")
    lines.append(f"- **Generated:** {manifest['generated_at']}")
    lines.append("")

    # --- Change summary (mid-level narrative) ---
    if summaries.get("change_summary"):
        lines.append("## Change summary")
        lines.append("")
        lines.extend(fenced_div("change-summary", summaries["change_summary"].strip()))

    # --- Summary stats ---
    lines.append("## Summary stats")
    lines.append("")
    lines.append("```text")
    lines.append(manifest["stat"] or "(no diffstat)")
    lines.append("```")
    lines.append("")

    # --- File status table ---
    lines.append("## File status")
    lines.append("")
    lines.append("| Status | File |")
    lines.append("|--------|------|")
    for ns in manifest["name_status"]:
        lines.append(f"| {ns['label']} | `{md_escape(ns['path'])}` |")
    lines.append("")

    # --- Per-file changes ---
    lines.append("# Per-file changes")
    lines.append("")
    for entry in manifest["files"]:
        path = entry["path"]
        lines.append(f"## `{path}`")
        lines.append("")
        lines.append(f"*{entry['status']}*")
        lines.append("")
        if path in file_summaries and file_summaries[path].strip():
            lines.extend(fenced_div("file-summary", file_summaries[path].strip()))
        if not entry["diff"]:
            lines.append("_(no textual diff — likely binary or mode-only change)_")
            lines.append("")
            continue
        lines.append("```diff")
        lines.append(entry["diff"])
        lines.append("```")
        lines.append("")

    # --- Final summary (most detailed) ---
    if summaries.get("summary"):
        lines.append("# Summary")
        lines.append("")
        lines.extend(fenced_div("summary-section", summaries["summary"].strip()))

    return "\n".join(lines)


def render_pdf(md_path: Path, pdf_path: Path, css_path: Path | None) -> None:
    base_cmd = [
        "pandoc",
        str(md_path),
        "-o",
        str(pdf_path),
        "--from",
        "markdown",
        "--standalone",
        "--highlight-style",
        "tango",
        "--toc",
        "--toc-depth=2",
    ]

    weasy = ["--pdf-engine=weasyprint"]
    if css_path and css_path.exists():
        weasy += ["--css", str(css_path)]

    attempts: list[list[str]] = []
    if shutil.which("weasyprint"):
        attempts.append(weasy)
    if shutil.which("wkhtmltopdf"):
        attempts.append(["--pdf-engine=wkhtmltopdf"])
    if shutil.which("xelatex"):
        attempts.append([
            "--pdf-engine=xelatex",
            "-V", "geometry:margin=0.8in",
            "-V", "fontsize=10pt",
            "-V", "colorlinks=true",
        ])
    attempts.append([])  # pandoc default fallback

    last_err = ""
    for extra in attempts:
        cmd = base_cmd + extra
        r = run(cmd)
        if r.returncode == 0:
            return
        last_err = r.stderr or r.stdout
    print("pandoc failed to produce PDF:\n" + last_err, file=sys.stderr)
    sys.exit(1)


def default_pdf_path(manifest: dict) -> Path:
    safe_branch = re.sub(r"[^A-Za-z0-9._-]+", "-", manifest["branch"]).strip("-") or "detached"
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    return Path(f"/tmp/git-diff-{manifest['repo_name']}-{safe_branch}-{ts}.pdf")


def cmd_emit_manifest(args) -> None:
    diff_args, scope = resolve_diff_args(args.range, args.staged, args.unstaged)
    manifest = build_manifest(diff_args, scope)
    out = Path(args.emit_manifest).expanduser().resolve()
    out.write_text(json.dumps(manifest, indent=2))
    print(f"manifest: {out}")
    print(f"files: {len(manifest['files'])}")


def cmd_render(args) -> None:
    if args.from_manifest:
        manifest = json.loads(Path(args.from_manifest).expanduser().read_text())
    else:
        diff_args, scope = resolve_diff_args(args.range, args.staged, args.unstaged)
        manifest = build_manifest(diff_args, scope)

    if not manifest["files"]:
        print("No changes to diff for the given scope.")
        sys.exit(0)

    summaries = None
    if args.summaries:
        summaries = json.loads(Path(args.summaries).expanduser().read_text())

    md = build_markdown(manifest, summaries)

    pdf_path = (
        Path(args.out).expanduser().resolve() if args.out else default_pdf_path(manifest)
    )
    md_path = pdf_path.with_suffix(".md")
    md_path.write_text(md)

    css_path = Path(args.css).expanduser().resolve() if args.css else DEFAULT_CSS
    render_pdf(md_path, pdf_path, css_path)

    if not args.keep_md:
        try:
            md_path.unlink()
        except OSError:
            pass

    print(f"PDF: {pdf_path}")
    print(f"Files: {len(manifest['files'])}")
    if summaries:
        print(f"Summaries: executive={'y' if summaries.get('executive') else 'n'}"
              f", change={'y' if summaries.get('change_summary') else 'n'}"
              f", per-file={len(summaries.get('files', {}) or {})}"
              f", final={'y' if summaries.get('summary') else 'n'}")

    if not args.no_open and sys.platform == "darwin":
        subprocess.run(["open", str(pdf_path)], check=False)


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Render a git diff to a structured PDF (optionally with AI summaries).",
        epilog=(
            "Single-pass:\n"
            "  make_diff_pdf.py                       # all changes vs HEAD\n"
            "  make_diff_pdf.py --staged              # staged only\n"
            "  make_diff_pdf.py main..HEAD            # branch vs main\n"
            "\n"
            "Two-pass with AI summaries (run by skill):\n"
            "  make_diff_pdf.py --emit-manifest m.json [range]\n"
            "  # ... generate summaries.json ...\n"
            "  make_diff_pdf.py --from-manifest m.json --summaries summaries.json\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("range", nargs="?", default=None,
                    help="git diff range (e.g. main..HEAD, HEAD~3, <sha>)")
    ap.add_argument("--staged", "--cached", dest="staged", action="store_true",
                    help="diff staged changes only (vs HEAD)")
    ap.add_argument("--unstaged", action="store_true",
                    help="diff unstaged changes only (working tree vs index)")
    ap.add_argument("--out", default=None, help="output PDF path")
    ap.add_argument("--no-open", action="store_true", help="do not auto-open the PDF")
    ap.add_argument("--keep-md", action="store_true", help="keep the intermediate .md file")
    ap.add_argument("--css", default=None, help="path to a custom CSS (default: bundled style.css)")
    ap.add_argument("--emit-manifest", default=None, metavar="PATH",
                    help="dump diff data as JSON and exit without rendering")
    ap.add_argument("--from-manifest", default=None, metavar="PATH",
                    help="render from a previously emitted manifest (skip git)")
    ap.add_argument("--summaries", default=None, metavar="PATH",
                    help="JSON file with AI-generated summaries (executive, "
                         "change_summary, files{}, summary)")
    args = ap.parse_args()

    if args.staged and args.unstaged:
        ap.error("--staged and --unstaged are mutually exclusive")
    if (args.staged or args.unstaged) and args.range:
        ap.error("cannot combine a range argument with --staged/--unstaged")

    if args.emit_manifest:
        cmd_emit_manifest(args)
    else:
        cmd_render(args)


if __name__ == "__main__":
    main()
