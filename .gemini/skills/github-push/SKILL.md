---
name: github-push
description: Create a feature branch, verify no secrets are staged, split changes into multiple structured conventional commits, and push to all configured GitHub remotes. Use when the user asks to push code to GitHub or invokes /github-push.
---

# `/github-push` — Structured Branch & Multi-Remote Push Workflow

Follow these steps in order whenever pushing changes to GitHub. Commands are written for **Windows PowerShell**.

## 1. Pre-flight Safety Checks
1. Inspect remotes, current branch, and working tree:
   ```powershell
   git remote -v; git branch --show-current; git status -s
   ```
2. **Never commit secrets**: verify `.env`, `.env.local`, `*.pem`, `*.key`, or credential JSON files are NOT tracked or staged. If any secret file appears in `git status -s`, unstage/ignore it before continuing.
3. Ensure relevant tests/builds pass before committing.

## 2. Create a Feature Branch
- Never commit large feature work directly onto `main` when a feature branch is requested.
- Pick a descriptive branch name based on the primary work:
  - `feat/<short-kebab-topic>` for new features
  - `fix/<short-kebab-topic>` for bug fixes
  - `refactor/<short-kebab-topic>` for refactors
- Create and switch to the branch:
  ```powershell
  git checkout -b feat/<short-kebab-topic>
  ```

## 3. Split Changes into Multiple Structured Commits
Do **not** lump unrelated changes into a single commit. Group files logically into atomic commits using Conventional Commits (`feat`, `fix`, `refactor`, `test`, `docs`, `chore`):
1. **Database migrations & pool/queue infrastructure** (`backend/migrations/`, `backend/tools/db_pool.py`, `backend/tools/database/jobs.py`, `backend/tools/database/inbound_events.py`, `backend/worker.py`)
2. **Core pipeline, retrieval & safety guardrails** (`backend/graph/`, `backend/utils/safety.py`, `backend/utils/get_embeddings.py`, `backend/config/`)
3. **Channel adapters & API routes** (`backend/integrations/`, `backend/api/`)
4. **Evals & test suites** (`backend/evals/`, `backend/tests/`)
5. **Frontend design system, shell, dashboard & marketing** (`frontend/`)
6. **Skills & repo config** (`.gemini/skills/`, `.gitignore`)

For each group:
```powershell
git add <files-for-this-group>
git commit -m "<type>(<scope>): <concise summary>"
```

Verify `git status -s` is clean (or only intentionally untracked/ignored files remain) before pushing.

## 4. Push to All Remotes
Push the feature branch to **every** configured remote and set upstream tracking:
```powershell
$branch = git branch --show-current
git remote | ForEach-Object { git push -u $_ $branch }
```

## 5. Final Report
Report:
- Branch name created
- List of commits (`git log -n <count> --oneline`)
- Each remote pushed to and its status
