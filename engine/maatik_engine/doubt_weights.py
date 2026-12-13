"""Parameters of the combined doubt score (maatik_engine/doubt.py). Fitted on 30.11.2026 by
engine/experiments/doubt_signals (see docs/research/doubt-signals-2026-11.md). A Python file, not
JSON, so that it ships with the package to Modal (only .py files are copied)."""

WEIGHTS = {
    "features": [
        "1-conf",
        "-lm",
        "-lm_min",
        "-log1p(lexicon count)",
        "not in lexicon",
        "lm pieces",
        "length"
    ],
    "mean": [
        0.063335,
        6.079253,
        6.524932,
        -8.238045,
        0.091084,
        1.197831,
        4.132771
    ],
    "std": [
        0.086042,
        6.144789,
        6.831889,
        4.163169,
        0.287729,
        0.453256,
        1.5456
    ],
    "coef": [
        0.638726,
        1.26605,
        0.059458,
        1.502595,
        1.45535,
        -0.49666,
        -1.101029
    ],
    "intercept": -1.123399,
    "disagree": 2.0,
    "high": 3.8077,
    "check": 0.04,
    "fitted_on": "toledano-rh base (3,564 words) + ms-20261130-72fe base (586 words), 30.11.2026; thresholds: 5% / 15% of words on toledano-rh v2 test pages (1,122 words)",
    # 13.12.2026: the lexicon grew (Sefaria open-licence versions, Ben-Yehuda, Wikisource, approved words of the
    # same manuscript). Both thresholds were moved so that exactly as many real errors as before are marked, and
    # marked high, on 35,088 words of approved lines (engine/scripts/lexicon_experiment.py, "same_catch"):
    # high 4.3362 -> 3.8077, check 0.3373 -> 0.04. Correct words marked high fell from 176 to 107.
    "thresholds_moved": "13.12.2026, enriched lexicon, same catch of real errors"
}
