from functools import partial

from fastapi import FastAPI

from speaky_agent.api.health import router as health_router
from speaky_agent.api.text import router as text_router
from speaky_agent.api.voice import router as voice_router
from speaky_agent.lifespan import lifespan
from speaky_agent.runtimes.text import Model
from speaky_agent.services.core import Core


def create_app(*, core: Core | None = None, model: Model | None = None) -> FastAPI:
    app = FastAPI(lifespan=partial(lifespan, core=core, model=model))
    app.include_router(text_router)
    app.include_router(voice_router)
    app.include_router(health_router)
    return app


app = create_app()
