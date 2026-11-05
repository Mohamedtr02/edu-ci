from pydantic import BaseModel, ConfigDict


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    role: str
    level: str | None = None
    serie: str | None = None
    subject_id: int | None = None
    email_verified: bool = False
