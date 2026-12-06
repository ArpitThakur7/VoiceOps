from hashlib import sha256

from fastapi.testclient import TestClient

from voiceops import server
from voiceops.manuals import ManualLibrary


def test_source_link_returns_the_exact_approved_passage(store, monkeypatch):
    library = ManualLibrary(store.connect)
    citation = library.search_manual("Aster D100", "E24", "E24")["sources"][0]
    monkeypatch.setattr("voiceops.manuals.ManualLibrary", lambda: library)
    with TestClient(server.app) as client:
        response = client.get("/api/manuals/passages/" + citation["passage_id"])
        assert response.status_code == 200
        assert response.json() == library.passage(citation["passage_id"])
        assert response.json()["sha256"] == citation["sha256"]
        pdf = client.get("/api/manuals/passages/" + citation["passage_id"] + "/pdf")
        assert pdf.headers["content-type"] == "application/pdf"
        assert sha256(pdf.content).hexdigest() == citation["sha256"]
        assert client.get("/api/manuals/passages/missing").status_code == 404
        assert client.get("/api/manuals/passages/missing/pdf").status_code == 404
