from fastapi import FastAPI

app = FastAPI(title="InduGestor HMI Lite", version="0.1.0")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"service": "indugestor-hmi-lite", "status": "ok"}
