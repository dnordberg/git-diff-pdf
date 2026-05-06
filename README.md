# git-diff-pdf

A [Claude Code](https://claude.com/claude-code) skill that turns a `git diff`
into a polished, AI-annotated PDF with an executive summary, per-file change
descriptions, color-coded diffs, and a final detailed summary.

When you run `/git-diff-pdf` in Claude Code, the skill:

1. Collects the requested diff (working tree, staged, a branch range, etc.).
2. Asks Claude to produce four levels of narrative context — a one-sentence
   executive summary, a short change summary, per-file blurbs, and a final
   themed write-up.
3. Renders everything to a PDF via `pandoc` + `weasyprint` with a custom
   stylesheet, then opens it in your default PDF viewer.

## Output structure

| Section            | What it contains                                         |
|--------------------|----------------------------------------------------------|
| Title block        | repo, branch, HEAD sha, generation timestamp             |
| Executive Summary  | one sentence — what's basically going on                 |
| Overview           | repo path, scope, file count, generated-at               |
| Change summary     | short paragraph (scope, change type, motivation)         |
| Summary stats      | `git diff --stat` output                                 |
| File status        | Added / Modified / Deleted / Renamed table               |
| Per-file changes   | one section per file: per-file blurb + colored diff      |
| Summary            | comprehensive themed breakdown at the end                |

The diff blocks are color-coded: `+` lines green, `-` lines red, `@@` hunk
headers purple, file metadata gray.

## Installation

### Requirements

- Claude Code (the CLI) — this is a Claude Code skill.
- `pandoc` — `brew install pandoc`
- `weasyprint` (recommended for the styled output) — `brew install weasyprint`
- `python3` (3.9+)

`wkhtmltopdf` and `xelatex` work as fallback PDF engines, but only weasyprint
applies the bundled stylesheet, so the colorized diff and callout boxes only
render with weasyprint installed.

### Install the skill

Clone this repo somewhere convenient and symlink it into Claude Code's user
skills directory:

```bash
git clone git@github.com:dnordberg/git-diff-pdf.git ~/code/claude-skills/git-diff-pdf
ln -s ~/code/claude-skills/git-diff-pdf ~/.claude/skills/git-diff-pdf
```

Restart Claude Code (or start a new session). The skill should now appear in
the available skills list as `git-diff-pdf`.

If you'd rather not symlink, you can also clone (or just copy the folder)
directly into `~/.claude/skills/git-diff-pdf`.

## Usage

Invoke the skill from Claude Code with `/git-diff-pdf`. Run it from inside
the git repository whose diff you want to capture.

```
/git-diff-pdf                       # all changes vs HEAD (staged + unstaged)
/git-diff-pdf --staged              # staged only
/git-diff-pdf --unstaged            # unstaged only
/git-diff-pdf main..HEAD            # current branch vs main
/git-diff-pdf HEAD~3                # last 3 commits
/git-diff-pdf <sha>..<sha>          # arbitrary range
/git-diff-pdf --out ~/Desktop/x.pdf # custom output path
/git-diff-pdf --no-open             # don't auto-open the PDF
/git-diff-pdf --no-ai               # skip AI summaries (fast)
```

By default the PDF is written to
`/tmp/git-diff-<repo>-<branch>-<timestamp>.pdf` and opened in your default
viewer (Preview on macOS).

## How it works

The skill is two-pass when AI summaries are wanted:

1. `make_diff_pdf.py --emit-manifest manifest.json` dumps a JSON description
   of the diff (per-file diffs, stats, repo metadata) and exits.
2. Claude reads the manifest, generates summaries, writes `summaries.json`.
3. `make_diff_pdf.py --from-manifest manifest.json --summaries summaries.json`
   renders the final PDF.

`SKILL.md` orchestrates the dance. You can also call `make_diff_pdf.py`
directly as a plain CLI tool — without `--summaries` it produces a structural
PDF with no narrative sections.

## Files

- `SKILL.md` — Claude Code skill definition (frontmatter + workflow).
- `make_diff_pdf.py` — diff collector + manifest emitter + markdown/PDF
  renderer. Has a normal CLI for direct use too.
- `style.css` — print stylesheet applied via weasyprint. Controls the
  callout boxes, fonts, and diff coloring.

## License

[MIT](./LICENSE)
