from enum import Enum


class MessageStatus(Enum):
    SENT = "sent"
    SKIPPED = "skipped"


class ProfileState(str, Enum):
    DISCOVERED = "discovered"
    ENRICHED = "enriched"
    PENDING = "pending"
    CONNECTED = "connected"
    COMPLETED = "completed"
    FAILED = "failed"


class PostState(str, Enum):
    DISCOVERED = "discovered"
    LIKED = "liked"
    RESHARED = "reshared"
    COMPLETED = "completed"
    FAILED = "failed"


class PostAction(str, Enum):
    LIKE_ONLY = "like_only"
    LIKE_AND_RESHARE = "like_and_reshare"
