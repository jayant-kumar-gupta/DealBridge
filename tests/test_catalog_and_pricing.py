def test_category_and_product_crud_updates_counts(client, admin_headers, user_headers):
    forbidden = client.post(
        "/api/v1/categories/",
        headers=user_headers,
        json={"name": "Books"},
    )
    assert forbidden.status_code == 403

    cat_res = client.post(
        "/api/v1/categories/",
        headers=admin_headers,
        json={"name": "Books", "description": "Reading"},
    )
    assert cat_res.status_code == 201
    cat_id = cat_res.json()["id"]

    prod_res = client.post(
        "/api/v1/products/",
        headers=admin_headers,
        json={"name": "Clean Architecture", "brand": "Prentice", "category_id": cat_id},
    )
    assert prod_res.status_code == 201
    prod_id = prod_res.json()["id"]

    cat_after = client.get(f"/api/v1/categories/{cat_id}").json()
    assert cat_after["product_count"] == 1

    del_res = client.delete(f"/api/v1/products/{prod_id}", headers=admin_headers)
    assert del_res.status_code == 204
    cat_after_del = client.get(f"/api/v1/categories/{cat_id}").json()
    assert cat_after_del["product_count"] == 0


def test_product_pagination_and_filtering(client, seeded_catalog):
    page1 = client.get("/api/v1/products/?limit=1&offset=0")
    page2 = client.get("/api/v1/products/?limit=1&offset=1")
    assert page1.status_code == 200
    assert page1.headers.get("x-total-count") == "2"
    id1 = page1.json()[0]["id"]
    id2 = page2.json()[0]["id"]
    assert id1 != id2
    assert id1 < id2

    search = client.get("/api/v1/products/?q=mouse&min_price=10&max_price=25&deals_only=true")
    assert search.status_code == 200
    assert len(search.json()) == 1
    assert search.json()[0]["name"] == "Wireless Mouse"


def test_partner_price_syncs_our_deal_and_price_history(client, admin_headers, seeded_catalog):
    p1 = seeded_catalog["products"][0]
    partner_alt = seeded_catalog["partners"][1]

    # Lowering MegaMart price below PrimeDeals (19.99) updates product.our_deal to 14.50
    update_res = client.put(
        f"/api/v1/partner-prices/{p1.id}-{partner_alt.id}",
        headers=admin_headers,
        json={
            "product_id": p1.id,
            "partner_id": partner_alt.id,
            "partner_price": 14.50,
            "marked_price": 29.99,
            "stock_count": 8,
        },
    )
    assert update_res.status_code == 200

    detail = client.get(f"/api/v1/products/{p1.id}").json()
    assert detail["product_info"]["our_deal"] == 14.50
    assert len(detail["price_history"]) == 1
    assert detail["price_history"][0]["price"] == 14.50

    history_res = client.get(f"/api/v1/price-history/{p1.id}")
    assert history_res.status_code == 200
    assert len(history_res.json()) == 1


def test_product_specs_and_tags_crud(client, admin_headers, seeded_catalog):
    p1 = seeded_catalog["products"][0]

    spec_res = client.post(
        "/api/v1/product-specs/",
        headers=admin_headers,
        json={"product_id": p1.id, "label": "DPI", "value": "1600"},
    )
    assert spec_res.status_code == 201
    assert client.get(f"/api/v1/product-specs/{p1.id}").json()[0]["value"] == "1600"

    tag_res = client.post("/api/v1/tags/", headers=admin_headers, json={"name": "Bestseller"})
    assert tag_res.status_code == 201
    tag_id = tag_res.json()["id"]

    assign = client.post(
        "/api/v1/product-tags/",
        headers=admin_headers,
        json={"product_id": p1.id, "tag_id": tag_id},
    )
    assert assign.status_code == 201
    assert client.get(f"/api/v1/product-tags/{p1.id}").json()[0]["name"] == "bestseller"
