from fastapi import FastAPI

from app.api import health, orders

app = FastAPI(title="PartFlow", version="0.1.0")
app.include_router(health.router)
app.include_router(orders.router)
