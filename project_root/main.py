import logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

from fastapi import FastAPI
from fastapi.responses import FileResponse
from project_root.api.task_router import router as task_router
from project_root.db.database import init_db
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize DB on startup
    await init_db()
    yield
    # Cleanup on shutdown (if needed)

app = FastAPI(
    title="Claude Computer Use Production Backend",
    description="A non-blocking, multi-session agent orchestration backend.",
    lifespan=lifespan
)

app.include_router(task_router, prefix="/api/v1")

@app.get("/")
async def serve_frontend():
    return FileResponse("/app/index.html")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("project_root.main:app", host="0.0.0.0", port=8000, reload=True)
