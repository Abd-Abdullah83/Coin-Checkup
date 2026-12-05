"""Run from the project root:  python -m pytest -q tests/test_chat.py"""
import pytest

from api.services import chat, predictor

BRIA = "BriaCoin (BRIA)"      # At risk
BTC = "Bitcoin (BTC)"         # Healthy


def ask(msg, coin=BRIA):
    return chat.reply(msg, coin, predict_fn=predictor.predict, model_lab_fn=predictor.model_lab)["reply"]


@pytest.mark.parametrize("q", [
    "Is it safe to buy?", "should I invest in this", "Will it go up?", "is this coin a good investment",
    "can I sell now", "price prediction please", "is it safe", "Should I hold?"])
def test_refuses_investment_advice(q):
    r = ask(q)
    assert "can't tell you whether to buy" in r and "Not investment advice" in r


def test_refusal_mentions_verdict():
    assert "At risk" in ask("is it safe to buy?")


@pytest.mark.parametrize("q,word", [
    ("what is liquidity?", "easily you can sell"), ("What is market cap", "price multiplied"),
    ("define volume", "Trading volume"), ("what does at risk mean", "strongest warning"),
    ("what is a zombie coin?", "1%"), ("what is a risk score", "0 to 100"),
    ("what is drawdown", "all-time high"), ("what is volatility", "wildly"),
    ("why can't I sell my coin", "nobody is buying")])
def test_glossary_works_without_a_coin(q, word):
    assert word.lower() in ask(q, coin=None).lower()


def test_why_uses_model_output():
    r = ask("why is it risky?")
    p = predictor.predict(BRIA)
    assert p["status"] in r and str(p["risk_score"]) in r and p["why"][0] in r


def test_why_is_it_at_risk_is_not_a_glossary_answer():
    assert BRIA in ask("why is it at risk?")


def test_why_without_coin_asks_for_one():
    assert "Check a coin first" in ask("why is it risky?", coin=None)


def test_similar_and_pattern_and_volume():
    assert "became zombies" in ask("show similar coins")
    assert "Death pattern for" in ask("what is its death pattern?")
    assert "of its peak" in ask("how is the trading volume?")


def test_healthy_coin_has_no_pattern_and_no_scare():
    assert "no death pattern" in ask("what is its death pattern?", coin=BTC)
    assert "not a statement that the coin is safe" in ask("why this verdict?", coin=BTC)


def test_about_uses_real_numbers():
    r = ask("how accurate is this?", coin=None)
    assert "42%" in r and "2017" in r


def test_greeting_empty_and_unknown():
    assert "Crypto Coroner" in ask("hello", coin=None)
    assert "didn't understand" in ask("banana sandwich", coin=None)
    assert chat.reply("", None)["reply"]


def test_bad_coin_id_does_not_crash():
    r = chat.reply("why is it risky?", "no-such-coin", predict_fn=predictor.predict)
    assert "Check a coin first" in r["reply"]


def test_every_reply_has_suggestions():
    for q in ["hello", "what is liquidity", "why risky", "should i buy", "xyz"]:
        assert chat.reply(q, BRIA, predict_fn=predictor.predict)["suggestions"]
