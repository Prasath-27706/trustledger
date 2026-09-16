# TrustLedger — Master AI Workflow & MCP Guide

This guide provides step-by-step instructions for connecting and using the **TrustLedger Context Engineering & MCP System** across **Codex, Claude Code (CLI), Claude Desktop, Cursor IDE, VS Code, and Web AI Tools (ChatGPT, Claude Web, Gemini)**.

---

## 1. Quick Overview

To avoid re-explaining the project or overloading AI context windows, TrustLedger provides **10 isolated subsystem modules**:

| Subsystem Module | What It Contains | MCP Tool Name |
| :--- | :--- | :--- |
| **1. ML Model & EDL** | Dirichlet EDL, Volatility Expansion ($\text{norm\_ratio} > 1.25$), $u = K/S$, PyTorch trainers. | `get_ml_model_context` |
| **2. Backend API & Bridge** | FastAPI REST & WebSockets, Broker Connectivity Layer (BCL), MT5/Dukascopy bridge. | `get_backend_context` |
| **3. Frontend Canvas Cockpit**| HTML5 Footprint Canvas, 60 FPS order flow engine, workspace manager. | `get_frontend_context` |
| **4. P-CRC Conformal Engine** | Layer 4 P-CRC, W3C-PROV Lineage Graph, BFS shortest path $d_{\text{prov}}$. | `get_pcrc_context` |
| **5. Execution Refusal Gate** | Layer 0 TCP Socket Interceptor, Layer 2 Guardian ($M_t$ hull). | `get_refusal_gate_context` |
| **6. Research Engine** | Quantitative Research Suite, Walk-Forward, Monte Carlo Simulator. | `get_backtest_context` |
| **7. Data & Storage** | Layer 1 Ingestion, Dukascopy/TwelveData, Binary Candle Storage ($0.007\text{s}$ query). | `get_data_storage_context` |
| **8. Multi-Account & Risk** | Layer 5 Account Aggregator, Layer 6 CCDRR Drawdown Reconciler. | `get_multi_account_context` |
| **9. Provenance Lineage DB** | Layer 7 W3C-PROV DB (`provenance_db.py`), PostgreSQL/SQLite schemas. | `get_provenance_db_context` |
| **10. Patent Strategy & Math** | USPTO §§ 101/102/103 defense, Theorem 1 proofs, Empirical Benchmark Suite. | `get_patent_benchmarks_context` |

---

## 2. How to Add the MCP Server Across AI Tools

### A. Codex App Integration

1. Open **Codex App**.
2. Click **Plugins** (or gear icon settings on top/left menu).
3. Select **MCPs** tab $\rightarrow$ Click **Add** $\rightarrow$ **Custom MCP**.
4. Fill in the fields:
   - **Name:** `TrustLedger`
   - **Type:** `STDIO`
   - **Command to launch:** `python3`
   - **Arguments:** `/home/prasath/trustledger_mcp.py`
   - **Working directory:** `/media/prasath/Local disk(E:)/Softwares/Obsidian/My Vault/MT Software`
5. Click **Save**.
6. **IMPORTANT:** Open a **New Chat** inside your **`Trustledger`** project in Codex.

---

### B. Claude Code (CLI) Integration

In your terminal, run the following single command:

```bash
claude mcp add trustledger python3 /home/prasath/trustledger_mcp.py
```

To verify it is connected:
```bash
claude mcp list
```

---

### C. Cursor IDE Integration

1. Open **Cursor Settings** (`Ctrl + ,` or `Cmd + ,`).
2. Go to **Features** $\rightarrow$ **MCP Servers**.
3. Click **+ Add New MCP Server**.
4. Fill in:
   - **Name:** `TrustLedger`
   - **Type:** `command`
   - **Command:** `python3 /home/prasath/trustledger_mcp.py`
5. Click **Save**.

---

### D. Claude Desktop Integration

Edit your `claude_desktop_config.json`:
- **Linux:** `~/.config/Claude/claude_desktop_config.json`
- **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`

Add:
```json
{
  "mcpServers": {
    "trustledger": {
      "command": "python3",
      "args": [
        "/home/prasath/trustledger_mcp.py"
      ]
    }
  }
}
```

---

## 3. How to Prompt the AI for Each Subsystem (Exact Prompts)

When working in Codex, Claude Code, Cursor, or Claude Desktop, use these exact prompts:

### Working on Machine Learning / EDL Model:
> *"AI, please call `get_ml_model_context` via the TrustLedger MCP tool. Let's work on our Dirichlet Evidential Deep Learning volatility model."*

### Working on Backend API & Broker Bridge:
> *"AI, please call `get_backend_context` via the TrustLedger MCP tool. Let's inspect our FastAPI WebSocket endpoints and MT5 bridge."*

### Working on Frontend HTML5 Canvas Cockpit:
> *"AI, please call `get_frontend_context` via the TrustLedger MCP tool. Let's refine our 60 FPS order flow footprint canvas renderer."*

### Working on P-CRC Conformal Recalibration:
> *"AI, please call `get_pcrc_context` via the TrustLedger MCP tool. Let's review the BFS graph distance non-conformity decay calculation."*

### Working on Execution Refusal Gate & Guardian:
> *"AI, please call `get_refusal_gate_context` via the TrustLedger MCP tool. Let's work on the TCP socket packet refusal gate and Mt convex hull."*

### Working on Quantitative Backtest & Stress Testing:
> *"AI, please call `get_backtest_context` via the TrustLedger MCP tool. Let's run Monte Carlo stress tests."*

### Working on Data Ingestion & Storage:
> *"AI, please call `get_data_storage_context` via the TrustLedger MCP tool. Let's check zero-gap resampling and binary candle storage."*

### Working on Multi-Account & Risk Reconciliation:
> *"AI, please call `get_multi_account_context` via the TrustLedger MCP tool. Let me check CCDRR portfolio drawdown limits."*

### Working on Lineage DB & W3C-PROV Journal:
> *"AI, please call `get_provenance_db_context` via the TrustLedger MCP tool. Let's review the provenance graph node/edge schema."*

### Working on Patent Strategy & Empirical Benchmarks:
> *"AI, please call `get_patent_benchmarks_context` via the TrustLedger MCP tool. Let's review Theorem 1 and USPTO §103 benchmark results."*

---

## 4. Pulling Source Code Files via Code2Prompt Tool

If you want the AI to load both the subsystem decision history AND the complete source code files with line numbers into memory, use `generate_subsystem_context`:

> *"AI, please call `generate_subsystem_context(preset="ml_model")` to load the complete EDL model code."*

Available presets for code generation:
- `ml_model` (Layer 3 EDL code)
- `backend` (FastAPI + BCL code)
- `frontend` (HTML5 Canvas code)
- `pcrc` (Conformal calibration code)
- `refusal_gate` (Socket gate + Guardian code)
- `backtest` (Research suite + Engine code)
- `data_storage` (Ingestion + Storage code)
- `multi_account` (Accounts + Risk code)
- `provenance_db` (Lineage DB code)
- `patent_benchmarks` (Empirical benchmark code)

---

## 5. Working with Web AI Tools (ChatGPT Web, Claude Web, Gemini Web)

If you are using a web browser tab where a local MCP server is not attached:

### Step 1: Run Context Generator in Terminal
Run 1 command to generate an isolated, token-counted file:

```bash
# For ML Model
python3 tools/code2prompt/scripts/generate_ai_context.py --preset ml_model --output-file ml_context.md

# For Backend API
python3 tools/code2prompt/scripts/generate_ai_context.py --preset backend --output-file backend_context.md

# For P-CRC Conformal Engine
python3 tools/code2prompt/scripts/generate_ai_context.py --preset pcrc --output-file pcrc_context.md
```

### Step 2: Upload to Web Chat
Drag and drop `ml_context.md` into ChatGPT / Claude / Gemini web chat, and prompt:
> *"Here is the isolated TrustLedger context package for the ML model. Let's work on Phase 7."*

---

## 6. Troubleshooting & Hot-Reloading

- **Issue: AI says "file not found" or old code result.**
  - **Fix:** MCP processes run continuously in background memory. In Codex/Cursor, go to Plugins/MCP settings, click **Save** (or toggle OFF and ON), then open a **New Chat**.
- **Issue: Command line path error with spaces.**
  - **Fix:** Always use the launcher script `/home/prasath/trustledger_mcp.py` as your argument!
