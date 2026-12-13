from fastapi import FastAPI, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ItemDB

app = FastAPI(title="Items API")


class ItemIn(BaseModel):
    name: str
    description: str | None = None


class Item(ItemIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/items", response_model=list[Item])
def list_items(db: Session = Depends(get_db)):
    return db.query(ItemDB).order_by(ItemDB.id).all()


@app.get("/api/items/{item_id}", response_model=Item)
def get_item(item_id: int, db: Session = Depends(get_db)):
    item = db.get(ItemDB, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


@app.post("/api/items", response_model=Item, status_code=status.HTTP_201_CREATED)
def create_item(data: ItemIn, db: Session = Depends(get_db)):
    item = ItemDB(**data.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


@app.put("/api/items/{item_id}", response_model=Item)
def update_item(item_id: int, data: ItemIn, db: Session = Depends(get_db)):
    item = db.get(ItemDB, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    item.name = data.name
    item.description = data.description
    db.commit()
    db.refresh(item)
    return item


@app.delete("/api/items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_item(item_id: int, db: Session = Depends(get_db)):
    item = db.get(ItemDB, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    db.delete(item)
    db.commit()
