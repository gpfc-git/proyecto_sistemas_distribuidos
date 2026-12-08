from pydantic import BaseModel, Field


class ValidTokenRequest(BaseModel):
    texto: str = ""
    username: str
    password: str
    idempotency_key: str


class AccessTokenRequest(BaseModel):
    token: str
    texto: str = ""
    idempotency_key: str