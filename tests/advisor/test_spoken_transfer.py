import pytest


@pytest.mark.parametrize(
    "utterance,amount",
    [
        ("十六毫米，改为一点八厘米", 18),
        ("16 millimetres instead 1.8 centimeters", 18),
        ("十八毫米，更正为二十点五毫米", 20.5),
        ("一厘米改成两厘米", 20),
    ],
)
def test_T183_transcript_rehearsal(client, pid, utterance, amount):
    url = f"/api/assistant/{pid}/1/"
    body = {
        "window": "s1",
        "cursor": "c0",
        "focus": "flange",
        "param": "thickness",
        "phrase": utterance,
    }
    r = client.post(url + "preview", json=body)
    assert r.status_code == 200, r.text
    result = r.json()["proposal"]
    assert (
        result["after"] == amount
        and result["unit"] == "mm"
        and len(result["discarded"]) == 1
    )
    client.post(url + "dismiss", json={"window": "s1"}).raise_for_status()
    assert client.post(url + "apply", json={**body, **r.json()}).status_code >= 400
    for k, v in [
        ("param", "hole_count"),
        ("focus", "wheel"),
        ("phrase", "16 改为 18 毫米"),
        ("phrase", "一百二毫米"),
    ]:
        assert (
            400 <= client.post(url + "preview", json={**body, k: v}).status_code < 500
        )
    assert client.get("/api/p/" + pid).json()["v"] == 1
