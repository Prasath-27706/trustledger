# TrustLedger AI Context Workflow

Use this folder to generate focused context packages for ChatGPT, Claude, Gemini, Cursor, Codex, or any other AI tool without re-explaining TrustLedger every time.

## Install Code2Prompt

Code2Prompt is not vendored into this project. Install it once:

```bash
cargo install code2prompt
```

Alternative install options are listed in the upstream project: <https://github.com/mufeedvh/code2prompt>

## Generate Context

From the `MT Software` project root:

```bash
bash scripts/generate_ai_context.sh overview
bash scripts/generate_ai_context.sh patent
bash scripts/generate_ai_context.sh platform
bash scripts/generate_ai_context.sh bcl
bash scripts/generate_ai_context.sh research
bash scripts/generate_ai_context.sh frontend
bash scripts/generate_ai_context.sh changed
```

Generated files are written to `ai_context/output/`.

## Profiles

- `overview`: best first handoff for a new AI tool.
- `patent`: P-CRC, R-EECR, Guardian, provenance, execution gating, patent actions, and benchmarks.
- `platform`: platform engines, market data, charting, API, BCL, frontend, and tests.
- `bcl`: focused Broker Connectivity Layer handoff.
- `research`: EDL, volatility expansion, real-data validation, backtesting, and reports.
- `frontend`: chart UI, orderflow canvas, frontend engines, API, and related tests.
- `changed`: current Git diff from the implementation repo plus durable memory.

## Editing Rules

- Keep `PROJECT_MEMORY.md` short, current, and human-authored.
- Keep `.promptignore` stricter than `.gitignore`; context leakage is its own risk.
- Add a new profile to `scripts/generate_ai_context.sh` when a repeated workflow appears.
