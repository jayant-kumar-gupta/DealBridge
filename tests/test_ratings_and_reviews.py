def test_ratings_sync_product_average_and_count(
    client, user_headers, second_user_headers, seeded_catalog
):
    p1 = seeded_catalog["products"][0]

    r1 = client.post(
        "/api/v1/ratings/",
        headers=user_headers,
        json={"product_id": p1.id, "rating": 5},
    )
    assert r1.status_code == 201

    dup = client.post(
        "/api/v1/ratings/",
        headers=user_headers,
        json={"product_id": p1.id, "rating": 4},
    )
    assert dup.status_code == 409

    r2 = client.post(
        "/api/v1/ratings/",
        headers=second_user_headers,
        json={"product_id": p1.id, "rating": 3},
    )
    assert r2.status_code == 201

    product = client.get(f"/api/v1/products/{p1.id}").json()["product_info"]
    assert product["rating_count"] == 2
    assert product["avg_rating"] == 4.0

    # Update user 1 rating 5 -> 1: avg becomes (1 + 3) / 2 = 2.0
    upd = client.put(
        "/api/v1/ratings/",
        headers=user_headers,
        json={"product_id": p1.id, "rating": 1},
    )
    assert upd.status_code == 200
    product = client.get(f"/api/v1/products/{p1.id}").json()["product_info"]
    assert product["avg_rating"] == 2.0

    # Delete user 1 rating: avg becomes 3.0, count 1
    dele = client.delete(f"/api/v1/ratings/{p1.id}", headers=user_headers)
    assert dele.status_code == 204
    product = client.get(f"/api/v1/products/{p1.id}").json()["product_info"]
    assert product["rating_count"] == 1
    assert product["avg_rating"] == 3.0


def test_comments_enforce_author_or_admin_permissions(
    client, user_headers, second_user_headers, admin_headers, seeded_catalog
):
    p1 = seeded_catalog["products"][0]

    created = client.post(
        "/api/v1/ratings/comment",
        headers=user_headers,
        json={"product_id": p1.id, "comment": "Great build quality!"},
    )
    assert created.status_code == 201
    comment_id = created.json()["id"]

    # Another regular user cannot edit or delete
    assert (
        client.put(
            f"/api/v1/ratings/comment/{comment_id}",
            headers=second_user_headers,
            json={"comment": "Hacked"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/ratings/comment/{comment_id}",
            headers=second_user_headers,
        ).status_code
        == 403
    )

    # Author can edit
    edited = client.put(
        f"/api/v1/ratings/comment/{comment_id}",
        headers=user_headers,
        json={"comment": "Updated review"},
    )
    assert edited.status_code == 200
    assert edited.json()["comment"] == "Updated review"

    # Admin can delete
    deleted = client.delete(f"/api/v1/ratings/comment/{comment_id}", headers=admin_headers)
    assert deleted.status_code == 204
