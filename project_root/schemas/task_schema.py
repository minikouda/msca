from pydantic import BaseModel

class TaskRequest(BaseModel):
    prompt: str

class TaskResponse(BaseModel):
    session_id: str
    status: str
    message: str
