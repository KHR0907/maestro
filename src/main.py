"""Maestro — main entry point.

Runs FastAPI server with tracker API, dashboard API, and orchestrator background task.
"""

from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.config import MaestroConfig, load_config
from src.dashboard.api import router as dashboard_router
from src.orchestrator.core import Orchestrator
from src.orchestrator.workflow import WorkflowLoader
from src.tracker.api import router as tracker_router
from src.tracker.models import init_db

# Load .env file
load_dotenv()

# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
    stream=sys.stdout,
)
logger = logging.getLogger("maestro")

# Global orchestrator reference (set during lifespan)
_orchestrator: Orchestrator | None = None


def get_orchestrator() -> Orchestrator | None:
    return _orchestrator


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _orchestrator

    # Initialize database
    await init_db()
    logger.info("Database initialized")

    # Load config
    config_path = Path("maestro.yaml")
    if config_path.exists():
        config = load_config(config_path)
        logger.info("Config loaded from maestro.yaml")

        # Load workflow
        workflow_path = Path("WORKFLOW.md")
        if workflow_path.exists():
            workflow_loader = WorkflowLoader(workflow_path)

            # Create and start orchestrator
            _orchestrator = Orchestrator(config, workflow_loader)
            await _orchestrator.start()
            logger.info("Orchestrator started")
        else:
            logger.warning("WORKFLOW.md not found, orchestrator not started")
    else:
        logger.warning("maestro.yaml not found, orchestrator not started")

    yield

    # Shutdown
    if _orchestrator:
        await _orchestrator.stop()
        logger.info("Orchestrator stopped")


app = FastAPI(
    title="Maestro",
    description="Multi-Agent Engineering System for Task & Repository Orchestration",
    version="0.1.0",
    lifespan=lifespan,
)

# Mount routers
app.include_router(tracker_router)
app.include_router(dashboard_router)


# Serve dashboard UI
_frontend_dir = Path(__file__).parent / "dashboard" / "frontend"


@app.get("/")
async def dashboard_ui():
    return FileResponse(_frontend_dir / "index.html")


@app.get("/health")
async def health():
    return {"status": "ok"}
