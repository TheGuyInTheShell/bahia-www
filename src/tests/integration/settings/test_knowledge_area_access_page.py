def test_knowledge_area_access_has_its_own_settings_view(client):
    response = client.get("/settings/knowledge-areas", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "/sign/in"
