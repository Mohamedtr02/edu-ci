from pydantic import BaseModel, ConfigDict


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str | None = None
    username: str | None = None
    full_name: str
    role: str
    level: str | None = None
    serie: str | None = None
    subject_id: int | None = None
    email_verified: bool = False
    mfa_enabled: bool = False
