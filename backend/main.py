from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(
    title="Attendance System",
    description="Simple attendance",
    version="1.0.0"
)

@app.get("/")
def read_root():
    return {"message":"Welcome to attendance"}