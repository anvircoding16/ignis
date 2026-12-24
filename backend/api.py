import json
import uuid
import redis
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="Ignis Execution Engine")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

r = redis.Redis(host="127.0.0.1", port=6379, db=0, decode_responses=True)

class CodeSubmission(BaseModel):
    code: str
    language: str = "python"

@app.post("/submit")
def submit_code(submission: CodeSubmission):
    if not submission.code.strip():
        raise HTTPException(status_code=400, detail="Code cannot be empty")
    if submission.language not in {"python", "javascript", "cpp"}:
        raise HTTPException(status_code=400, detail="Unsupported language")
    
    job_id = str(uuid.uuid4())
    job_payload = {
        "job_id": job_id,
        "code": submission.code,
        "language": submission.language,
    }
    
    r.setex(f"job:{job_id}", 3600, json.dumps({"status": "queued"}))
    r.lpush("ignis:queue", json.dumps(job_payload))
    
    return {"job_id": job_id, "status": "queued"}

@app.get("/status/{job_id}")
def get_status(job_id: str):
    data = r.get(f"job:{job_id}")
    if not data:
        raise HTTPException(status_code=404, detail="Job not found")
    return json.loads(data)
