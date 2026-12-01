"""Domain vocabulary for March: styles, colours, sizes and the issue taxonomy.

Style names/fabrics follow what marchtee.com publicly lists; prices, lots and
everything downstream are synthetic.
"""

from dataclasses import dataclass, field

SIZES = ["XS", "S", "M", "L", "XL", "XXL"]

COLOURS = [
    "oyster grey", "midnight navy", "camp green", "patina blue",
    "fossil", "french vanilla", "black", "white",
]


@dataclass(frozen=True)
class Style:
    code: str
    name: str
    fabric: str
    fit: str
    price_inr: int
    colours: tuple[str, ...]
    aliases: tuple[str, ...] = field(default_factory=tuple)


STYLES: list[Style] = [
    Style("HCR", "Heavy Crew", "100% Cotton, 240 GSM", "Straight", 1590,
          ("black", "white", "oyster grey", "camp green", "midnight navy"),
          ("heavy crew", "heavy tee", "heavy t-shirt", "heavyweight", "heavy")),
    Style("CCS", "Classic Crew", "100% Supima", "Slim Straight", 1890,
          ("white", "black", "midnight navy", "oyster grey", "patina blue", "french vanilla"),
          ("classic crew", "supima crew", "classic tee", "supima tee", "classic")),
    Style("CVN", "Classic V", "100% Supima", "Slim Straight", 1890,
          ("white", "black", "midnight navy", "fossil"),
          ("classic v", "v neck", "v-neck", "vneck")),
    Style("HML", "Hammo Lite", "Cotton Blend", "Oversized", 1790,
          ("black", "fossil", "camp green", "french vanilla", "oyster grey"),
          ("hammo lite", "hammo", "oversized tee", "oversized")),
    Style("HPL", "Heavy Polo", "Cotton Blend", "Straight", 2290,
          ("black", "midnight navy", "camp green", "white"),
          ("heavy polo", "polo")),
    Style("CHN", "Classic Henley", "100% Supima", "Straight", 2090,
          ("white", "oyster grey", "patina blue"),
          ("henley", "classic henley")),
    Style("SLC", "Suvin Lisle Crew", "100% Suvin", "Slim Straight", 2490,
          ("white", "midnight navy", "oyster grey", "black"),
          ("suvin lisle", "suvin", "lisle", "suvin crew")),
]
STYLE_BY_CODE = {s.code: s for s in STYLES}

# Issue taxonomy. QC categories are product-quality problems that can be traced
# to a production lot; the rest are service/ops issues.
CATEGORIES = {
    "fit_runs_small": "Fit runs small / too tight",
    "fit_runs_large": "Fit runs large / too loose",
    "shrinkage": "Shrinkage after wash",
    "pilling": "Pilling / fuzzing",
    "colour_issue": "Colour bleed or fade",
    "construction_defect": "Seam, stitch, hole, twisting",
    "wrong_item": "Wrong item / size / colour shipped",
    "delivery_delay": "Delivery delay",
    "pickup_failed": "Return pickup failed",
    "refund_status": "Refund / store credit status",
    "general_query": "General question",
    "praise": "Praise / positive feedback",
}
QC_CATEGORIES = {
    "fit_runs_small", "fit_runs_large", "shrinkage",
    "pilling", "colour_issue", "construction_defect",
}
FIT_CATEGORIES = {"fit_runs_small", "fit_runs_large"}

CUSTOMER_ASKS = {
    "refund": "Wants money back",
    "exchange_size": "Wants a different size",
    "replacement": "Wants the same item replaced",
    "store_credit": "Wants store credit",
    "info": "Wants information / status",
    "none": "No explicit ask",
}

SEVERITIES = ["low", "medium", "high"]


def size_up(size: str) -> str:
    i = SIZES.index(size)
    return SIZES[min(i + 1, len(SIZES) - 1)]


def size_down(size: str) -> str:
    i = SIZES.index(size)
    return SIZES[max(i - 1, 0)]
