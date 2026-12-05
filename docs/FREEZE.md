# Release Freeze Checklist (Do Not Execute Until Ready)

Use this exact sequence when freezing before the **Sunday 3:00 PM IST** target (hard deadline **Sunday 5:00 PM IST**):

1. **Final documentation & code clean check:**
   ```bash
   git status -s
   uv lock --check
   uv run ruff check src tests scripts
   uv run mypy --strict src
   uv run python scripts/check_pins.py
   uv run python scripts/wordcount.py SUBMISSION.md
   ```
2. **Confirm CI Workflows Are Green (`ci.yml` & `evaluator.yml`):**
   - Wait for both workflows on `https://github.com/nikhil-agarwal9829/yubi-challenge/actions` to report **Success** with `evaluator-run <= 100 s`.
3. **Record the Final Code Commit SHA:**
   ```bash
   CODE_SHA=$(git rev-parse HEAD)
   echo "CODE_SHA=$CODE_SHA"
   ```
4. **Fill Target Commit Hash in `SUBMISSION.md` (doc-only commit):**
   - Replace `<TO BE FILLED AT FREEZE>` in `SUBMISSION.md` with `$CODE_SHA` (or the doc-only freeze commit immediately after if verified cleanly):
     - Commit message: `Docs: record target commit hash for submission freeze`
     - Verify `python scripts/wordcount.py SUBMISSION.md` remains `<= 800` words.
5. **Push & Tag `submission` Before 3:00 PM IST:**
   ```bash
   git push origin main
   git tag submission
   git push origin submission
   ```
   - Make **no further commits or pushes** after tagging unless explicitly instructed in emergency recovery.
6. **Send Coordinator Confirmation Message:**

```text
Candidate Full Name: Nikhil Agarwal
Roll Number: 23BCE1596
Problem: Problem 1 – High-Precision Bond Pricing Engine
Repository: https://github.com/nikhil-agarwal9829/yubi-challenge
Frozen Commit SHA: <FILL_FINAL_SHA_HERE>
Tag: submission
```
