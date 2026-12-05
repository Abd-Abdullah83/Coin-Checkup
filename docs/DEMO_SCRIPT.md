# Coin Checkup: demo script (about 6 minutes)

All numbers below come from the finished model and were checked. Say them as shown; do not promise anything about live coins.

## Before you start (10 minutes earlier)
- [ ] Wake the hosted site (free hosting sleeps): open `/health` and wait for the JSON.
- [ ] `python scripts/doctor.py` shows no FAIL.
- [ ] Run once by hand: `python jobs/retrain.py` and `python jobs/refresh_data.py --top 20`, so the Pipeline card has entries.
- [ ] Open the page in a clean browser window. Zoom 110%.
- [ ] Have a recorded video of this demo ready as backup.

## 1. The problem (30 s)
"Beginners buy coins that later go quiet. They stay listed, but nobody trades them, so you cannot sell. We call these zombie coins.
Our app learns what dying coins looked like in the past and warns before it happens."

## 2. Check a healthy coin (45 s)
Search **Bitcoin (BTC)**. Expect: **Healthy**, risk **29**, 3.8% zombie chance, reason "Volume is 74.9% of its peak".
Point at: badge, gauge, why-list, volume chart, 5 similar coins, galaxy ring.
Say: "Healthy does not mean safe to invest. It only means no dying pattern."

## 3. Check dying coins (90 s)
- **GameUnits (UNITS)**: **Declining**, risk 87, 22% chance, pattern Steady fade. "A mild warning."
- **BriaCoin (BRIA)**: **At risk**, risk 99, about 50% chance, "volume 0.2% of its peak", below 5% of peak for 8 months.
- **1CRedit (1CR)**: **At risk**, already a zombie. Pattern Dead-cat bounce. "Our rule: volume at or under 1% of its own peak for 3 months."
Show the similar coins: "2 of 5 became zombies" (BriaCoin).

## 4. Chatbot (60 s)
On BriaCoin open **Crypto Coroner**:
1. "Why is it risky?" (explains with the real reasons)
2. "What is liquidity?"
3. "Is it safe to buy?" (polite refusal: it only reads activity patterns)
Say: "It is rule-based on purpose. It cannot invent facts, and it never gives investment advice."

## 5. Model Lab: the honest part (90 s)
Open **Model Lab**.
- "On 2017, a year the model never saw, of the 10% of coins we flagged as riskiest, **42%** really became zombies. Random picking gives 10%. That is **4.2 times better**."
- Confusion matrix per 1,000 coin-months: 47 caught, 53 missed, 91 false alarms, 809 correctly left alone.
- "Always saying 'not a zombie' is **89.9% accurate** and useless. Our accuracy is **lower (85.6%)**, which is why we report precision and recall."
- "When we say At risk, **about 1 in 3** is right. It is a warning, not a verdict."

## 6. Live coins and the weekly job (60 s)
- Search a coin that is not in the dataset (for example `solana`), click **Search live coins on CoinGecko**.
  Say what appears, including the amber **EXPERIMENTAL** box: "Our training data is 2013 to 2018, so live results are experimental."
- Show the **Pipeline status** card and `.github/workflows/retrain.yml`: "Every Monday it refreshes live data and retrains. Retraining on the same labelled data gives the same model, we tested that. Live data is scored but not trained on, because outcomes need 6 months to be known."

## Likely questions
| Question | Short answer |
|---|---|
| How did you define a dead coin? | Our own rule, inspired by research on abandoned coins: monthly volume at or below 1% of its own peak for 3 months in a row. |
| Why is accuracy not enough? | Only about 10% of coin-months become zombies; "always no" is 90% accurate and catches none. |
| Is there data leakage? | Time-based tests with a 7-month gap: train on the past, test on later months. Cut-offs were first chosen on 2016 and checked on 2017. The final app cut-offs use 2016 and 2017 together, so the 2017 numbers at those cut-offs are slightly optimistic. |
| Why does the 2017 number look lower than 2016? | 2017 is the only clean test year; more coins died in 2016, which makes the earlier tests look easier. |
| Survivorship bias? | Yes, coins that vanished completely may be missing from the data. Stated as a limit. |
| Why a random forest, not KNN? | It scored best across three rolling tests. KNN is still used for the similar-coins list. |
| Is the live part reliable? | No. It is marked experimental: free API gives 12 months, the model learned from 2013 to 2018. |
| Does weekly retraining change the model? | Not unless labelled history is added. We say so openly. |
| Would you invest on this? | It is not investment advice. It spots activity collapse, nothing else. |
