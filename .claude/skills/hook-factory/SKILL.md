---
name: hook-factory
description: Generate Claude Code hooks (settings.json automation) for THIS repo's dev workflow — e.g. auto-run eslint after editing .tsx, block committing secrets, remind to build the frontend via PowerShell not Bash. Triggers on "اعمل hook", "automate my dev workflow", "auto-run X after editing". Dev tooling — NOT a SaaS product feature. Python 3.7+ stdlib only, no deps.
---

# Hook Factory (dev-workflow automation for this repo)

Adapted from alirezarezvani/claude-code-skill-factory (MIT). This is **developer tooling**, not a customer-facing SaaS feature — it makes Claude Code safer/faster *on this codebase*.

## Why it's useful HERE
This repo has hard-won, easy-to-forget rules (from memory). Hooks enforce them automatically instead of relying on me remembering:
- **Auto-eslint after .tsx edits** — Next 16's `next build` does NOT run ESLint, so hook violations slip through. See [timeline-editor]. A `PostToolUse` hook running `npx eslint` on the edited file catches them.
- **Guard the frontend build** — warn if a `next build` is invoked from Bash (MSYS2 mangles `/api/v1`). See [login-network-error-rootcause].
- **Block secret commits** — pre-commit scan so leaked keys never reach git. Ties into the pending key-rotation task.

## 3 modes
1. **Interactive** — 7-question guided flow with smart defaults + optional auto-install.
2. **Natural language** — "auto-format Python files after editing" → hook JSON.
3. **Template** — pick from prebuilt configs.

## 10 templates across 7 event types
Formatting/quality · testing/validation · session management · user-interaction · security scanning. Languages: Python, JS, TS, Rust, Go.

## 4-layer validation (v2)
Structure verification · safety checks · matcher validation · event-specific rules. Plus 20+ secret-detection patterns, command validation, macOS/Linux checks. (On Windows here, prefer PowerShell-compatible hook commands.)

## How to apply
Hooks live in `.claude/settings.json` (or `settings.local.json`). To configure them properly, prefer the built-in **update-config** skill — the harness executes hooks, so they must be valid settings.json entries. Always show the generated hook and confirm before installing; back up settings first.

## Guardrails
- Never install a hook that could delete/overwrite without confirmation.
- Windows: hook commands run in the configured shell — keep them PowerShell/Bash-portable.
- Keep hooks fast (they run on every matching tool call).
