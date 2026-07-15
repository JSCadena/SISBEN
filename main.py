import fastapi
from fastapi.middleware.cors import CORSMiddleware

import service

import sys
import asyncio

app = fastapi.FastAPI()


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Permite solicitudes desde cualquier origen
    allow_credentials=True,
    allow_methods=["*"], # Esto permite que OPTIONS, POST, GET, etc. funcionen sin problemas
    allow_headers=["*"],
)

app.include_router(service.app)

@app.get("/")
async def root():
    return {"message": "Hello Sebas y Camilo"}

