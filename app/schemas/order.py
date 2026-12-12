from datetime import datetime

from pydantic import BaseModel, Field


class OrderItemCreate(BaseModel):
    product_id: str = Field(min_length=1, max_length=100)
    quantity: int = Field(gt=0, le=99)


class OrderCreate(BaseModel):
    items: list[OrderItemCreate] = Field(min_length=1)


class OrderItemResponse(BaseModel):
    id: int
    product_id: str
    product_name: str
    unit_price: int
    quantity: int
    line_total: int

    class Config:
        from_attributes = True


class OrderResponse(BaseModel):
    id: int
    status: str
    total_price: int
    created_at: datetime
    items: list[OrderItemResponse]

    class Config:
        from_attributes = True
