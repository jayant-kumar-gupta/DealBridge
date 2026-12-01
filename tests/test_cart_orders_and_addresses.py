from sqlmodel import select

from app.models.database import PartnerPrice


def _create_default_address(client, headers):
    res = client.post(
        "/api/v1/addresses/",
        headers=headers,
        json={
            "address_line1": "221B Baker Street",
            "city": "Delhi",
            "state": "DL",
            "pincode": 110001,
            "isdefault": True,
        },
    )
    assert res.status_code == 201
    return res.json()


def test_cart_quantity_validation_and_cheapest_partner_selection(
    client, user_headers, seeded_catalog
):
    p1 = seeded_catalog["products"][0]
    cheapest_partner = seeded_catalog["partners"][0]

    bad_qty = client.post(
        "/api/v1/carts/",
        headers=user_headers,
        json={"product_id": p1.id, "quantity": 0},
    )
    assert bad_qty.status_code == 422

    over_qty = client.post(
        "/api/v1/carts/",
        headers=user_headers,
        json={"product_id": p1.id, "quantity": 101},
    )
    assert over_qty.status_code == 422

    added = client.post(
        "/api/v1/carts/",
        headers=user_headers,
        json={"product_id": p1.id, "quantity": 2},
    )
    assert added.status_code == 200
    body = added.json()
    assert body["partner_id"] == cheapest_partner.id
    assert body["price"] == 19.99


def test_checkout_validates_amount_stock_and_restores_on_cancel(
    client, session, user_headers, second_user_headers, admin_headers, seeded_catalog
):
    p1 = seeded_catalog["products"][0]
    partner_fast = seeded_catalog["partners"][0]

    # Missing address rejected
    client.post(
        "/api/v1/carts/",
        headers=user_headers,
        json={"product_id": p1.id, "quantity": 3, "partner_id": partner_fast.id},
    )
    no_addr = client.post("/api/v1/orders/", headers=user_headers, json={"amount_paid": 59.97})
    assert no_addr.status_code == 400

    address = _create_default_address(client, user_headers)

    # Underpaid amount rejected (402)
    underpaid = client.post("/api/v1/orders/", headers=user_headers, json={"amount_paid": 10.00})
    assert underpaid.status_code == 402

    # Valid payment succeeds: 3 * 19.99 = 59.97, stock drops 5 -> 2
    order_res = client.post("/api/v1/orders/", headers=user_headers, json={"amount_paid": 59.97})
    assert order_res.status_code == 200
    order_data = order_res.json()
    order_id = order_data["order_detail"]["id"]
    assert order_data["order_detail"]["amount_paid"] == 59.97
    assert client.get("/api/v1/carts/", headers=user_headers).json() == []

    stock_row = session.get(PartnerPrice, (p1.id, partner_fast.id))
    assert stock_row.stock_count == 2

    # Attempting to order more than remaining stock (3 > 2) fails without negative stock
    _create_default_address(client, second_user_headers)
    client.post(
        "/api/v1/carts/",
        headers=second_user_headers,
        json={"product_id": p1.id, "quantity": 3, "partner_id": partner_fast.id},
    )
    out_of_stock = client.post(
        "/api/v1/orders/",
        headers=second_user_headers,
        json={"amount_paid": 59.97},
    )
    assert out_of_stock.status_code == 400
    session.refresh(stock_row)
    assert stock_row.stock_count == 2

    # Another user cannot read or cancel user's order
    assert client.get(f"/api/v1/orders/{order_id}", headers=second_user_headers).status_code == 404
    assert client.delete(f"/api/v1/orders/{order_id}", headers=second_user_headers).status_code == 404

    # Deleting address referenced by existing order returns 409 instead of 500
    addr_del = client.delete(f"/api/v1/addresses/{address['id']}", headers=user_headers)
    assert addr_del.status_code == 409

    # Cancelling order restores stock 2 -> 5
    cancel_res = client.delete(f"/api/v1/orders/{order_id}", headers=user_headers)
    assert cancel_res.status_code == 204
    session.refresh(stock_row)
    assert stock_row.stock_count == 5

    # Cancelled order cannot be reopened by admin
    reopen = client.put(
        f"/api/v1/orders/{order_id}/status",
        headers=admin_headers,
        json={"status": "Active"},
    )
    assert reopen.status_code == 400


def test_checkout_rejects_non_positive_partner_price(
    client, session, user_headers, seeded_catalog
):
    p1 = seeded_catalog["products"][0]
    partner_fast = seeded_catalog["partners"][0]
    _create_default_address(client, user_headers)

    client.post(
        "/api/v1/carts/",
        headers=user_headers,
        json={"product_id": p1.id, "quantity": 1, "partner_id": partner_fast.id},
    )

    offer = session.exec(
        select(PartnerPrice).where(
            PartnerPrice.product_id == p1.id,
            PartnerPrice.partner_id == partner_fast.id,
        )
    ).first()
    offer.partner_price = 0.0
    session.add(offer)
    session.commit()

    res = client.post("/api/v1/orders/", headers=user_headers, json={"amount_paid": 0.0})
    assert res.status_code == 400


def test_unlinked_address_can_be_deleted(client, user_headers):
    addr = _create_default_address(client, user_headers)
    res = client.delete(f"/api/v1/addresses/{addr['id']}", headers=user_headers)
    assert res.status_code == 204
