# Code2Prompt — TrustLedger Context Engineering

Installed: https://github.com/mufeedvh/code2prompt (cloned to `tools/code2prompt`)
SDK: `code2prompt-rs 3.2.1` (pip, Rust core, respects .gitignore)

## Quick Use — TrustLedger

From `trustledger/` root:

```bash
# 1. Python SDK — generate prompt for Phase 10 backtest only
python3 -c "
from code2prompt_rs import Code2Prompt
c2p = Code2Prompt(
  path='.',
  include_patterns=['backtest/**/*.py','tests/test_phase10*.py','tests/test_optimization*.py','tests/test_visualization*.py','tests/test_stress*.py','state/**/*.py','reports/*.md'],
  exclude_patterns=['data/*','models/*','__pycache__/*','*.pyc','.git/*'],
  line_numbers=True
)
prompt = c2p.generate()
print(prompt[:8000])
print('tokens', c2p.token_count('cl100k'))
"

# 2. TrustLedger-specific preset — backtest + stress + viz
python3 tools/code2prompt/scripts/trustledger_c2p.py --preset backtest

# 3. Save to file for LLM paste
python3 -c "
from code2prompt_rs import Code2Prompt
c2p = Code2Prompt(path='.', include_patterns=['backtest/**/*.py','tests/**/*.py'], line_numbers=True)
open('prompt.txt','w').write(c2p.generate())
print('wrote prompt.txt', c2p.token_count('cl100k'), 'tokens')
"

# 4. Rust CLI (if cargo installed)
# cargo install code2prompt
# code2prompt . --include "backtest/**/*.py" --output-file prompt.txt
```

## TrustLedger Presets

See `tools/code2prompt/scripts/trustledger_c2p.py`:
- `backtest` — Phase 10A-G: backtest/, state/, reports/PHASE10*.md
- `stress` — stress_testing.py + optimization_engine.py + visualization_engine.py
- `validation` — DataEngine, LSE validation scripts/reports
- `full` — entire trustledger/ (respects .gitignore, skips data/validation cache)

## Why Here

TrustLedger Phase 10H study needs controlled context windows (Markov, Kronos, OpenAlgo) without bloating LLM. Code2Prompt provides:
- `.gitignore` aware traversal (skips `data/validation/*.json`, `models/*.npz`, `__pycache__`)
- Token counting (`cl100k` for GPT-4) to stay within limits
- Handlebars templating for custom TrustLedger prompt headers
- TUI: `code2prompt .` for interactive pattern selection

Docs: https://code2prompt.dev/docs/welcome/
