from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from pathlib import Path

app = FastAPI(title="Modern Calculator API")

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CalcRequest(BaseModel):
    expression: str


class CalcResponse(BaseModel):
    result: float | None = None
    error: str | None = None


@app.post("/api/calc")
async def calculate(request: CalcRequest):
    """Calculate mathematical expression and return result as JSON."""
    try:
        # Safely evaluate the expression
        result = eval(request.expression, {"__builtins__": {}}, {})
        if isinstance(result, (int, float)):
            return CalcResponse(result=float(result))
        else:
            return CalcResponse(error="Result must be a number")
    except Exception as e:
        return CalcResponse(error=str(e))


# Mount static files AFTER defining API routes
static_dir = Path(__file__).parent / "static"
static_dir.mkdir(exist_ok=True)
app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
