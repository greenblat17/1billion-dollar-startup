from fastapi import FastAPI

from api.text import register
from runtimes.livekit.adapter import Model
from runtimes.text import TextRuntime
from sdk import Session


def create_app(session: Session, completed: dict[str, str]):
    app = FastAPI()
    register(app, TextRuntime(Model(session), completed))
    return app
