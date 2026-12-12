from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth import get_current_user_id
from app.database.chat_db import get_db
from app.models.order import Order, OrderItem
from app.schemas.order import OrderCreate, OrderResponse

router = APIRouter(prefix="/orders", tags=["Orders"])

PRODUCT_CATALOG = {
    "motichoor-laddu": ("Motichoor Laddu", 320),
    "kaju-katli": ("Kaju Katli", 480),
    "rose-pistachio-cake": ("Rose Pistachio Cake", 650),
    "dark-chocolate-bites": ("Dark Chocolate Bites", 290),
    "badam-halwa": ("Badam Halwa", 390),
    "strawberry-cupcakes": ("Strawberry Cupcakes", 360),
    "assorted-truffles": ("Assorted Truffles", 420),
    "ghee-mysore-pak": ("Ghee Mysore Pak", 350),
    "gulab-jamun": ("Gulab Jamun", 280),
    "hot-chips": ("Potato Chips", 150),
    "chekodi": ("Chekodi", 40),
}


@router.post("/", response_model=OrderResponse)
async def create_order(
    data: OrderCreate,
    db: AsyncSession = Depends(get_db),
    current_user_id: int = Depends(get_current_user_id),
):
    quantities: dict[str, int] = {}
    for item in data.items:
        if item.product_id not in PRODUCT_CATALOG:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unknown product: {item.product_id}",
            )
        quantities[item.product_id] = (
            quantities.get(item.product_id, 0) + item.quantity
        )

    order = Order(user_id=current_user_id, status="pending", total_price=0)
    total_price = 0

    for product_id, quantity in quantities.items():
        product_name, unit_price = PRODUCT_CATALOG[product_id]
        line_total = unit_price * quantity
        total_price += line_total
        order.items.append(
            OrderItem(
                product_id=product_id,
                product_name=product_name,
                unit_price=unit_price,
                quantity=quantity,
                line_total=line_total,
            )
        )

    order.total_price = total_price
    db.add(order)
    await db.commit()

    result = await db.execute(
        select(Order)
        .where(Order.id == order.id)
        .options(selectinload(Order.items))
    )
    return result.scalar_one()


@router.get("/", response_model=list[OrderResponse])
async def get_my_orders(
    db: AsyncSession = Depends(get_db),
    current_user_id: int = Depends(get_current_user_id),
):
    result = await db.execute(
        select(Order)
        .where(Order.user_id == current_user_id)
        .options(selectinload(Order.items))
        .order_by(Order.created_at.desc())
    )
    return result.scalars().all()
