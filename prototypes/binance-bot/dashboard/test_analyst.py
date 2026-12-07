import analyst


def test_rsi_all_up_is_100():
    assert analyst.rsi([float(i) for i in range(30)]) == 100.0


def test_rsi_all_down_is_0():
    assert analyst.rsi([float(30 - i) for i in range(30)]) < 1


def test_ask_routes(monkeypatch):
    calls = []
    monkeypatch.setattr(analyst, "analyze", lambda s, i: calls.append(("a", s, i)) or {"text": ""})
    monkeypatch.setattr(analyst, "leverage", lambda s, lev: calls.append(("l", s, lev)) or {"text": ""})
    monkeypatch.setattr(analyst, "multi", lambda s: calls.append(("m", s)) or {"text": ""})
    analyst.ask("analyze BTC 1h")
    analyst.ask("leverage 20x")
    analyst.ask("should I be careful here")
    analyst.ask("analyze eth 4h")
    assert calls == [("a", "BTCUSDT", "1h"), ("l", "BTCUSDT", 20), ("m", "BTCUSDT"), ("a", "ETHUSDT", "4h")]


def test_text_has_risk_line(monkeypatch):
    assert "not advice" in analyst.RISK


def test_leverage_zero_does_not_crash():
    assert "at least 1x" in analyst.leverage("BTCUSDT", 0)["text"]
