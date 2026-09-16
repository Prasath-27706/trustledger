#!/usr/bin/env python3
"""TrustLedger Code2Prompt presets — context engineering for Phase 10H."""
import argparse
from code2prompt_rs import Code2Prompt

PRESETS = {
    "backtest": {
        "include_patterns": ["backtest/**/*.py","state/**/*.py","reports/PHASE10*.md"],
        "exclude_patterns": ["__pycache__/*","*.pyc","data/*","models/*"],
        "desc": "Phase 10A-G backtest core + Phase 10H study"
    },
    "stress": {
        "include_patterns": ["backtest/optimization_engine.py","backtest/stress_testing.py","backtest/visualization_engine.py","tests/test_optimization*.py","tests/test_stress*.py","tests/test_visualization*.py"],
        "desc": "Optimization/Stress/Visualization only"
    },
    "validation": {
        "include_patterns": ["backtest/data_engine.py","backtest/bar_series.py","scripts/validate_lse_data.py","reports/data_validation*.md"],
        "desc": "LSE validation + DataEngine"
    },
    "strategy": {
        "include_patterns": ["backtest/strategy.py","backtest/top_bottom_strategy.py","backtest/trustledger_integration.py"],
        "desc": "Strategy + TrustLedger integration"
    },
    "full": {
        "include_patterns": None,
        "exclude_patterns": ["data/validation/*","models/*","__pycache__/*","*.pyc",".git/*","node_modules/*"],
        "desc": "Full trustledger/ (gitignore-aware)"
    },
}

def main():
    ap = argparse.ArgumentParser(description="TrustLedger Code2Prompt")
    ap.add_argument("--preset", choices=PRESETS.keys(), default="backtest", help="Context preset")
    ap.add_argument("--output-file", default=None, help="Write prompt to file")
    args = ap.parse_args()

    cfg = PRESETS[args.preset]
    print(f"Preset: {args.preset} — {cfg['desc']}")
    c2p = Code2Prompt(
        path="trustledger_repo_skeleton/trustledger",
        include_patterns=cfg.get("include_patterns"),
        exclude_patterns=cfg.get("exclude_patterns"),
        line_numbers=True,
        full_directory_tree=True,
    )
    r = c2p.generate()
    print(f"Tokens (cl100k): {r.token_count}  Chars: {len(r.prompt)}")
    if args.output_file:
        open(args.output_file, "w", encoding="utf-8").write(r.prompt)
        print(f"Wrote to {args.output_file}")
    else:
        print(r.prompt[:9000])
        if len(r.prompt) > 9000:
            print(f"\n... truncated {len(r.prompt)-9000} chars (use --output-file)")

if __name__ == "__main__":
    main()
