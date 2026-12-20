from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Engagement:
    like_count: int
    comment_count: int
    adopter_count: int
    liked: bool


@dataclass(frozen=True, slots=True)
class Comment:
    id: UUID
    author_id: UUID
    body: str
    created_at: datetime
