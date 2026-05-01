from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Any
import uvicorn
from agent import AgentExecutionError, run_agent
import logging
import asyncio
import sys


# This fixes Playwright on Windows
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())


# Now I will set up my logging 
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


# Next I will create my app 
app = FastAPI()

# Now I will define the request body shape 
class ApplyRequest(BaseModel):
    job_url: str
    applicant_name: str
    applicant_middle_name: str | None = None
    applicant_email: str
    applicant_phone: str
    resume_path: str
    applicant_markdown: str | None = None
    applicant_details: dict[str, Any] | None = None
    wait_before_close_seconds: int = 30

# This is the endpoint I will be hitting
@app.post("/apply")
async def apply_to_job(request: ApplyRequest):
    logger.info(f"Received application request for: {request.job_url}")
    
    try:
        result = await run_agent(
            job_url=request.job_url,
            name=request.applicant_name,
            middle_name=request.applicant_middle_name,
            email=request.applicant_email,
            phone=request.applicant_phone,
            resume_path=request.resume_path,
            applicant_markdown=request.applicant_markdown,
            applicant_details=request.applicant_details,
            wait_before_close_seconds=request.wait_before_close_seconds,
        )
        return JSONResponse(
            status_code=200,
            content={"status": "success", "result": result},
        )
    
    except AgentExecutionError as e:
        logger.error(f"Application failed with controlled error: {e.code} - {e.message}")
        raise HTTPException(
            status_code=e.http_status,
            detail={
                "status": "error",
                "error_code": e.code,
                "message": e.message,
            },
        )
    except Exception as e:
        logger.exception("Unexpected application failure")
        raise HTTPException(
            status_code=500,
            detail={
                "status": "error",
                "error_code": "unexpected_failure",
                "message": str(e),
            },
        )

# This runs the server when you do: python main.py
if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8080, reload=True)


