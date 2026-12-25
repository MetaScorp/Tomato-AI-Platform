from fastapi import FastAPI

from tomato import gateway

app = FastAPI(title="Tomato Gateway")
app.include_router(gateway.router)
