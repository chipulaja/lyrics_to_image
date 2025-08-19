from enum import Enum
from pydantic import BaseModel, Field
from typing import List, Optional

class DimensionPreset(str, Enum):
    default = "default"
    ig_feed = "ig_feed_4_5"
    ig_story = "ig_story_9_16"
    square = "square_1_1"
    landscape = "landscape_16_9"

class GenerateRequest(BaseModel):
    lyrics: str
    dimension: DimensionPreset = DimensionPreset.default
    width: Optional[int] = None
    height: Optional[int] = None
    actor: Optional[str] = None
    concept: Optional[str] = None
    negative_prompt: Optional[str] = None
    seed: Optional[int] = None
    steps: Optional[int] = None
    cfg: Optional[float] = None
    sampler: Optional[str] = None

class JobStatus(str, Enum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"

class JobInfo(BaseModel):
    job_id: str
    status: JobStatus
    message: Optional[str] = None
    progress: float = 0.0
    prompts: List[str] = Field(default_factory=list)
    images: List[str] = Field(default_factory=list)
    created_at: float
    updated_at: float
