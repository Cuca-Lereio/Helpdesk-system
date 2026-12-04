"""Request validation."""
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, StringConstraints
from typing import Annotated

Role = Literal["admin", "technician", "employee"]
Status = Literal["open", "in_progress", "resolved", "closed"]
Priority = Literal["low", "medium", "high", "urgent"]
Category = Literal["software", "hardware", "network", "access", "other"]
Username = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")]
Password = Annotated[str, Field(min_length=12, max_length=128)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Payload):
    username: Username
    password: Annotated[str, Field(min_length=1, max_length=128)]


class UserCreate(Payload):
    username: Username
    password: Password
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
    department: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
    role: Role = "employee"


class UserUpdate(UserCreate):
    password: Password | None = None


class TicketCreate(Payload):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=4000)]
    category: Category
    priority: Priority = "medium"


class Assignment(Payload):
    technician_id: int | None = Field(default=None, gt=0)


class AssignmentChange(Payload):
    technician_id: int | None = Field(gt=0)


class StatusChange(Payload):
    status: Status
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)] | None = None
    expected_status: Status | None = None


class Comment(Payload):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
