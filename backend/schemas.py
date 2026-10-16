from pydantic import BaseModel, EmailStr, ConfigDict

class UserCreate(BaseModel):
    email:EmailStr
    password:str

# API එකට එන login data එක validate කරනවා.
class LoginRequest(BaseModel):
    email:EmailStr
    password:str

class UserResponse(BaseModel):
    id: int
    email:EmailStr

    modal_config = ConfigDict(from_attributes=True)

class TokenResponse(BaseModel):
    access_token:str
    token_type:str="bearer"