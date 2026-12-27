"""Serve sample order data for a local connector demo."""

from fastapi import FastAPI, HTTPException

app = FastAPI(title="Reference order API")

ORDERS = {
    "buyer@example.com": {"order_id": "ORD-1001", "status": "shipped", "total": 42.50},
    "alex@example.com": {"order_id": "ORD-1002", "status": "processing", "total": 19.00},
}


@app.get("/orders")
def order_by_email(email: str):
    """Return a sample order for a known email."""
    order = ORDERS.get(email.lower())
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order
