"""
API — FastAPI backend serving the dashboard
SRS refs: Section 2.2 (Dashboard <-> Backend is the one real network boundary)

REST for on-demand queries, WebSocket for live push (trust scores, regime,
ledger updates). Everything else in the system talks in-process (Section
2.2) — this file is where that stops being true, deliberately.
"""
from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="TrustLedger API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # TODO: restrict before any live deployment (SRS NFR-7)
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/v1/trust-scores")
def get_trust_scores():
    # TODO: wire to CalibrationEngine instance
    return {"trust_scores": []}


@app.get("/api/v1/exposure")
def get_exposure():
    # TODO: wire to Layer 5 AccountAgents — aggregate current_state() across all
    return {"accounts": []}


@app.get("/api/v1/ledger")
def get_ledger(limit: int = 50):
    # TODO: wire to CCDRREngine.ledger
    return {"entries": []}


@app.websocket("/ws/live")
async def live_updates(websocket: WebSocket):
    await websocket.accept()
    # TODO: push regime changes, new trust scores, and new ledger entries
    # as they happen, rather than requiring the dashboard to poll.
    await websocket.close()
