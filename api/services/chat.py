"""
chat.py: the rule-based "Crypto Coroner" (Phase 3).

No AI model and no internet: it matches the question against keyword rules, then answers from
(1) the model output for the selected coin and (2) a small glossary. It never gives investment advice.

    reply("why is it risky?", coin_id="BriaCoin (BRIA)")  ->  {"reply": "...", "suggestions": [...]}
"""
import re

DISCLAIMER = "Activity patterns only. Not investment advice."

# ---- numbers from the 2017 test (see Model Lab / Coin_Checkup_Model_Status.docx)
AT_RISK_HIT = "about 1 in 3"       # 34% of "At risk" warnings were right in 2017
RANDOM_HIT = "about 1 in 10"       # base rate 10.1%

GLOSSARY = {
    "liquidity": (r"liquid",
        "Liquidity is how easily you can sell a coin without moving its price. A liquid coin has many buyers "
        "and sellers every day. A coin with almost no trading is illiquid: you may not find anyone to buy it, "
        "which is exactly the trap Coin Checkup warns about."),
    "volume": (r"\bvolume",
        "Trading volume is how much of a coin was bought and sold in a period (here, in US dollars). "
        "Falling volume means fewer people are trading it. We compare a coin's volume with its own peak, "
        "for example 'volume is 3% of its peak'."),
    "market cap": (r"market ?cap|mcap|capitali[sz]ation",
        "Market cap is price multiplied by the number of coins in circulation. It shows a coin's size, not "
        "its activity: a dead coin can still show a big market cap on paper. That is why we also look at "
        "volume compared with market cap."),
    "zombie coin": (r"zombie|dead coin|abandon",
        "In this project a zombie coin is still listed and still has a price, but its trading has collapsed: "
        "monthly average volume stays at or below 1% of the coin's own peak for 3 months in a row. "
        "It is our own working rule, inspired by research on abandoned coins, not an official label."),
    "peak": (r"\bpeak",
        "A coin's peak is its highest monthly trading volume so far. 'Volume is 3% of its peak' means "
        "trading is now only 3% of what it once was."),
    "drawdown": (r"drawdown|all.?time high|\bath\b",
        "Drawdown is how far the price is below its all-time high. '90% below its high' means the price "
        "is a tenth of what it once was. Many healthy coins also have large drawdowns, so it is only one clue."),
    "volatility": (r"volatil",
        "Volatility is how wildly the price moves within a month. Very jumpy prices can mean a thin market "
        "where a few trades move the price a lot."),
    "risk score": (r"risk score|exit.?risk|\bscore\b|gauge",
        "The exit-risk score runs from 0 to 100. It shows where a coin stands compared with the other coins "
        "in our dataset: 90 means it looks riskier than about 90% of them. It is a ranking, not a "
        "probability."),
    "death pattern": (r"death pattern|steady fade|dead.?cat|pump then crash|\bpattern",
        "Death patterns group coins that are At risk or already dead by how their trading faded. We found three: "
        "Steady fade (volume drains slowly month after month), Dead-cat bounce (a short, jumpy rebound "
        "after the collapse) and Pump then crash (a sudden burst of volume that does not last). "
        "The names are our own reading of the numbers."),
    "healthy": (r"\bhealthy",
        "Healthy means the model sees no strong warning signs: its estimated chance of becoming a zombie "
        "within 6 months is low. It does not mean the coin is safe to invest in."),
    "declining": (r"\bdeclining",
        "Declining is a mild warning: some warning signs are present, but less than for 'At risk'. "
        "In our tests it was a lighter signal, so treat it as 'keep an eye on this', not as a verdict."),
    "at risk": (r"at.?risk",
        "At risk is the strongest warning: the coin is already a zombie, or the model's calibrated chance of "
        "becoming one within 6 months is 23% or more. In the 2017 test, " + AT_RISK_HIT +
        " of these warnings were right, against " + RANDOM_HIT + " for a random coin."),
    "survivorship bias": (r"survivor",
        "Survivorship bias means the data may miss coins that vanished completely, so the dead coins we "
        "learn from may not be all of them. It is one of the limits we state openly."),
    "precision and recall": (r"precision|recall|confusion",
        "Precision: of the coins we warn about, how many really died. Recall: of the coins that really died, "
        "how many we warned about. We report both, because accuracy alone is misleading when most coins survive. "
        "See the Model Lab tab for the numbers."),
}

PATTERN_TEXT = {
    "Steady fade": "volume has drained slowly month after month (typically only a few percent of its peak, "
                   "with the peak well in the past). Most past zombie coins, about 4 in 5, fall into this pattern.",
    "Dead-cat bounce": "after the collapse the coin shows short, jumpy rebounds in volume and price, but "
                       "volume stays far below its peak.",
    "Pump then crash": "a recent burst of volume from a very low base, with the peak only a few months ago. "
                       "Bursts like this have not lasted in past coins.",
}

ADVICE = re.compile(
    r"\b(should i|shall i|do you recommend|is it (a )?(good|worth|safe)|is (this|that|the) (coin )?(a )?(good|safe)|"
    r"worth (it|buying|investing)|safe|buy|sell|invest|hold|moon|10x|100x|price prediction|predict (the )?price|"
    r"go up|going up|will it (rise|recover|rebound|pump|go|moon)|good investment|financial advice)\b", re.I)
WHY = re.compile(r"\b(why|reason|because|verdict|explain (it|this|the|that|my)|how come|what makes|what('s| is) wrong)\b", re.I)
SIMILAR = re.compile(r"\b(similar|neighbou?r|like this|compar|resembl|same as)", re.I)
PATTERN_Q = re.compile(r"\b(pattern|how (is|did) it (die|dying)|how will it die)", re.I)
SCORE_Q = re.compile(r"\b(score|how risky|how (bad|dangerous)|probability|chance|odds|likel)", re.I)
VOLUME_Q = re.compile(r"\b(volume|trading|traded|activity)\b", re.I)
STATUS_Q = re.compile(r"\b(status|healthy|declining|at.?risk|alive|dead|zombie)\b", re.I)
GREET = re.compile(r"^\s*(hi|hello|hey|salam|assalam\S*|help|start|menu|what can you do|who are you)\b", re.I)
ABOUT = re.compile(r"\b(how (does|do) (this|it|the app|coin checkup) work|what is (this|coin checkup)|about|how accurate|accura|how good|reliable|trust|data|dataset|last trained|up to date|how old)\b", re.I)

MENU = ["Why is it risky?", "What is liquidity?", "Show similar coins", "What is a death pattern?", "How accurate is this?"]


def _out(text, suggestions=None):
    return {"reply": text, "suggestions": suggestions if suggestions is not None else MENU}


def _glossary(msg):
    # longer / more specific patterns first so 'at risk' is not caught by 'risk score'
    order = ["at risk", "declining", "healthy", "risk score", "death pattern", "zombie coin", "market cap",
             "liquidity", "volume", "peak", "drawdown", "volatility", "survivorship bias", "precision and recall"]
    for term in order:
        if re.search(GLOSSARY[term][0], msg, re.I):
            return term, GLOSSARY[term][1]
    return None, None


def _refuse(p):
    text = ("I can't tell you whether to buy, sell or hold a coin, or say that a coin is safe. "
            "I only read activity patterns (trading volume and price history), and past patterns do not "
            "guarantee the future.")
    if p:
        text += (f"\n\nWhat I can say: {p['coin']} is currently rated {p['status']} "
                 f"(risk score {p['risk_score']}/100). Ask me why, and I'll explain the reasons.")
    return _out(text + "\n\n" + DISCLAIMER, ["Why is that the verdict?", "What is liquidity?", "How accurate is this?"])


def _why(p):
    lines = [f"{p['coin']} is rated {p['status']}."]
    lines.append(f"Its exit-risk score is {p['risk_score']}/100, so it looks riskier than about "
                 f"{p['risk_score']}% of the coins in our dataset. The model's estimate is a "
                 f"{p['zombie_probability'] * 100:.0f}% chance of becoming a zombie within 6 months (a rough estimate).")
    lines.append("\nWhat the model sees:")
    lines += [f"• {w}" for w in p["why"]]
    if p["status"] == "At risk":
        lines.append(f"\nFor context: when we tested this on 2017, {AT_RISK_HIT} 'At risk' warnings were right, "
                     f"against {RANDOM_HIT} for a random coin. It is a strong signal, not a certainty.")
    elif p["status"] == "Declining":
        lines.append("\nDeclining is a mild warning. In our tests it was a lighter signal than 'At risk'.")
    else:
        lines.append("\nNo strong warning signs, but this is not a statement that the coin is safe.")
    if p.get("death_pattern"):
        lines.append(f"\nDeath pattern: {p['death_pattern']}.")
    return _out(_with_notes("\n".join(lines), p), ["Show similar coins", "What is a death pattern?", "What is liquidity?"])


def _with_notes(text, p):
    if p.get("source") == "live":
        text += "\n\nNote: this coin is not in our dataset, so this is an experimental live estimate."
    return text + "\n\n" + DISCLAIMER


def _similar(p):
    n = p["neighbors"]
    died = sum(1 for x in n if x["outcome"] == "Became zombie")
    lines = [f"The {len(n)} past coins that looked most like {p['coin']} at that time:"]
    lines += [f"• {x['coin']} ({x['month']}): {x['outcome'].lower()}" for x in n]
    lines.append(f"\n{died} of {len(n)} became zombies within 6 months. Similar coins are a clue, not a prediction.")
    return _out(_with_notes("\n".join(lines), p), ["Why is it risky?", "What is a death pattern?"])


def _pattern(p):
    pat = p.get("death_pattern")
    if not pat:
        return _out(_with_notes(f"{p['coin']} is rated {p['status']}, so it has no death pattern: patterns are "
                                "only assigned to coins that are At risk or Declining.", p),
                    ["Why is it risky?", "What is a death pattern?"])
    return _out(_with_notes(f"Death pattern for {p['coin']}: {pat}.\n\nIn this pattern, {PATTERN_TEXT[pat]}\n\n"
                            "The pattern names are our own reading of the clusters.", p),
                ["Why is it risky?", "Show similar coins"])


def _score(p):
    return _out(_with_notes(f"{p['coin']}: risk score {p['risk_score']}/100, status {p['status']}, estimated "
                            f"{p['zombie_probability'] * 100:.0f}% chance of becoming a zombie within 6 months.\n\n"
                            "The score ranks the coin against others in our dataset; the percentage is a rough estimate.", p),
                ["Why is it risky?", "What is a risk score?"])


def _volume(p):
    series = p.get("volume_series") or []
    text = f"{p['coin']}: "
    if series:
        peak = max(v for _, v in series)
        last = series[-1][1]
        text += (f"latest monthly volume is {last / peak * 100:.1f}% of its peak "
                 f"(data to {series[-1][0][:7]}). The volume chart shows when trading collapsed.")
    else:
        text += "no volume history available."
    return _out(_with_notes(text, p), ["Why is it risky?", "What is liquidity?"])


def _about(model_lab_fn):
    text = ("Coin Checkup learns from past coins that died and flags coins heading the same way. "
            "It reads trading volume and price history, not news or price forecasts.")
    try:
        m = model_lab_fn()
        h = m["headline_2017"]
        text += (f"\n\nHow well did it work? On the unseen 2017 test, of the 10% of coins it flagged as riskiest, "
                 f"{h['precision_top10'] * 100:.0f}% really became zombies (random picking: {m['base_rate'] * 100:.0f}%). "
                 f"Last trained: {m['last_trained']}. Data covers April 2013 to February 2018 only, so live coins are experimental.")
    except Exception:  # noqa: BLE001  (never let the chatbot crash because of a missing file)
        pass
    return _out(text + "\n\n" + DISCLAIMER, ["How does it decide?", "What is a zombie coin?"])


def reply(message, coin_id=None, predict_fn=None, model_lab_fn=None):
    """Return {"reply": str, "suggestions": [str]}.  predict_fn(coin_id) -> API dict."""
    msg = (message or "").strip()
    p = None
    if coin_id and predict_fn:
        try:
            p = predict_fn(coin_id)
        except Exception:  # noqa: BLE001  (unknown coin etc.: answer without coin context)
            p = None

    if not msg:
        return _out("Ask me about a coin's verdict or about crypto terms like liquidity, volume or market cap.")

    # 0) beginner question about being stuck with a coin: that is a liquidity question, not advice
    if re.search(r"(can.?t|cannot|unable to|why can i not) (i )?(sell|find (a )?buyer)|no buyers|stuck with", msg, re.I):
        return _out(GLOSSARY["liquidity"][1] + "\n\nThat is exactly what happens to zombie coins: the price is still listed, "
                    "but nobody is buying.", ["What is a zombie coin?", "Why is it risky?", "How accurate is this?"])

    # 1) investment advice is always refused, before anything else
    if ADVICE.search(msg) and not re.search(r"\b(what is|what's|what does|define|meaning of)\b.*\b(buy|sell|hold)\b", msg, re.I):
        return _refuse(p)

    # 2) greeting / help
    if GREET.search(msg):
        return _out("Hi, I'm the Crypto Coroner. I explain a coin's verdict and common crypto terms. "
                    + ("Pick a question below." if p else "Check a coin first, then ask me why it got its verdict.")
                    + "\n\nI can't give investment advice.")

    # 3) questions about the selected coin (checked before the glossary so 'why is it at risk' works)
    if WHY.search(msg):
        return _why(p) if p else _need_coin()
    if SIMILAR.search(msg):
        return _similar(p) if p else _need_coin()

    # "its death pattern" is about the selected coin; "what is a death pattern" is the glossary
    if p and PATTERN_Q.search(msg) and re.search(r"\b(its|it|it's|this|that|my)\b", msg, re.I):
        return _pattern(p)

    # 4) glossary
    term, text = _glossary(msg)
    if term:
        return _out(text, ["Why is it risky?", "Show similar coins", "How accurate is this?"])

    # 5) other coin questions
    if p:
        if PATTERN_Q.search(msg):
            return _pattern(p)
        if VOLUME_Q.search(msg):
            return _volume(p)
        if SCORE_Q.search(msg) or STATUS_Q.search(msg):
            return _score(p)

    # 6) about / accuracy
    if ABOUT.search(msg):
        return _about(model_lab_fn or (lambda: {}))

    if not p and (PATTERN_Q.search(msg) or SCORE_Q.search(msg) or VOLUME_Q.search(msg)):
        return _need_coin()

    return _out("I didn't understand that. I can explain a coin's verdict ('why is it risky?'), show similar "
                "past coins, and explain terms like liquidity, volume, market cap, zombie coin or risk score.")


def _need_coin():
    return _out("Check a coin first (use the 'Check a coin' tab), then I can explain its verdict. "
                "You can still ask me about terms like liquidity or market cap.",
                ["What is liquidity?", "What is a zombie coin?", "How accurate is this?"])
