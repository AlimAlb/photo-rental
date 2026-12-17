from fastapi import FastAPI
from pydantic import BaseModel


class CatalogItem(BaseModel):
    id: int
    name: str
    description: str


PUBLIC_CATALOG = (
    CatalogItem(
        id=1,
        name="Камера Fujifilm X-T30 II",
        description="Беззеркальная камера для фото и видео.",
    ),
    CatalogItem(
        id=2,
        name="Объектив Fujinon XF 35 mm f/2",
        description="Фикс-объектив для камер Fujifilm X.",
    ),
    CatalogItem(
        id=3,
        name="Свет Aputure Amaran 60d",
        description="Постоянный свет для предметной и портретной съёмки.",
    ),
)

app = FastAPI(title="Фотопрокат", version="0.1.0")


@app.get("/catalog", response_model=list[CatalogItem], summary="Просмотреть каталог")
def get_catalog() -> tuple[CatalogItem, ...]:
    return PUBLIC_CATALOG
