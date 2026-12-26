from fastapi import FastAPI

from tomato import agent

app = FastAPI(title="Tomato Refund Agent")
app.include_router(agent.router)
