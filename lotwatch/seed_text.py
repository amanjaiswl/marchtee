"""Message templates for synthetic customer tickets.

Deliberately messy: WhatsApp shorthand, Hinglish, indirect phrasing ("fits my
12 yr old now" = shrinkage), typos, and noise sentences, so keyword rules
struggle and the extraction step has real work to do.

Slots: {p} product phrase, {c} colour, {s} size, {su} size up, {sd} size down,
{o} order number, {d} days, {c2} other colour, {s2} other size.
"""

TEMPLATES: dict[str, list[str]] = {
    "fit_runs_small": [
        "The {p} in {s} is way too tight on the chest. I'm a {s} in every brand.",
        "Usually wear {s} everywhere but this {p} is snug around the arms and stomach",
        "{p} {s} chota hai bhai, chest pe bahut tight hai",
        "hammo is supposed to be oversized right?? mine fits like a regular tee, barely covers my waist",
        "Length is fine but it's hugging me too much. Not the relaxed look in the pics",
        "Ordered my usual {s} in the {c} {p}, can't even raise my arms comfortably",
        "size {s} feels like {sd}. disappointing",
        "Fitting thoda tight aa raha hai {s} mein, shoulders pe kheench raha hai",
        "Got the {p}. Fabric is lovely but it's skin tight on me, didn't expect that from {s}",
    ],
    "fit_runs_large": [
        "The {p} in {s} is huge on me, shoulders drop way too much",
        "too loose!! looks like a night dress. I'm normally {s}",
        "{s} {p} bahut dheela hai, ek size chhota chahiye",
        "Sleeves are long and the body is boxy, swimming in it",
        "Love the {c} colour but {s} is massive, think the size chart is off",
        "it's baggy around the waist, not the slim fit shown on the site",
    ],
    "shrinkage": [
        "Washed the {p} once, cold water, inside out like you said, and it has shrunk almost a size",
        "after 2 washes my {c} {p} is short n tight. at this price?? not ok",
        "Bhai {p} ek wash ke baad chhota ho gaya, length kam ho gayi hai",
        "My {s} {p} now fits my 12 yr old son. I followed the care instructions.",
        "Length has reduced by about 3-4 cm after the first wash. Is that normal for 100% cotton?",
        "the tee rides up above my belt now after washing, it was perfect when it arrived",
        "{c} {p} shrank. Hand washed it, no dryer. Width also gone down",
        "dhone ke baad size {sd} jaisa ho gaya hai, pehle bilkul sahi tha",
        "Third wash and it's visibly smaller than my other March tees from last year",
    ],
    "pilling": [
        "Small fuzz balls all over the underarm and sides after a few weeks",
        "my {c} {p} is pilling near the sides where my bag strap rubs",
        "{p} pe roye aa gaye hain, 1 month bhi nahi hua",
        "surface has gone rough and bobbly after maybe 6 washes",
        "Expected better from Supima, the fabric is already looking old and fuzzy",
    ],
    "colour_issue": [
        "The {c} {p} bled in the wash and stained my white shirts blue",
        "colour is running!! first wash, water turned dark",
        "{c} {p} ka rang nikal raha hai, baaki kapde bhi kharab ho gaye",
        "Navy has faded patchy after 3 washes, looks old already",
        "There's a colour transfer on my white sofa from the {p}, is that normal??",
        "{c} has gone uneven, lighter streaks near the side seams",
    ],
    "construction_defect": [
        "The side seam of my {p} opened up after a week",
        "small hole near the hem, noticed it on first wear",
        "the tee is twisting, side seam has moved to the front after washing",
        "stitching coming off at the collar of the {c} {p}",
        "silai khul gayi hai sleeve pe, {p} {s}",
        "Neckline has gone wavy and the collar rib is loose",
    ],
    "wrong_item": [
        "Ordered {c} but received {c2}. Please check",
        "got size {s2} instead of {s} in the {p}",
        "Package had a {c2} {p}, I ordered {c}",
        "galat size aaya hai, {s} manga tha {s2} aaya",
    ],
    "delivery_delay": [
        "Order placed {d} days ago and still not delivered. Tracking stuck",
        "where is my order?? tracking hasn't moved in 4 days",
        "abhi tak delivery nahi hui, {d} din ho gaye",
        "Courier says out for delivery since 2 days. Nothing came",
        "My parcel is showing 'in transit' at the hub for a week now",
    ],
    "pickup_failed": [
        "Return pickup was cancelled saying customer not available but I was home all day",
        "pickup guy never came for my return",
        "pickup ke liye koi nahi aaya, 2 baar schedule kiya",
        "The return pickup got marked failed. Your site says only one attempt, now what?",
    ],
    "refund_status": [
        "Returned my order {d} days back, refund still not received",
        "where is my store credit? return was picked up last week",
        "refund kab aayega? pickup ho chuka hai",
        "Exchange was approved but I haven't got the new size or any update",
    ],
    "general_query": [
        "Do you ship to Dubai?",
        "will you restock the {c} {p} in {s}?",
        "How should I wash the supima tees so they last?",
        "Is the {p} more like a slim fit or regular? I'm between {s} and {su}",
        "kya {p} ka {c} colour wapas aayega?",
        "Do you do bulk orders for our office team, about 80 tees?",
    ],
    "praise": [
        "Got my {p} yesterday, fits like a dream. Ordering 3 more",
        "honestly the best tee I own. the {c} is gorgeous",
        "maza aa gaya, quality top class hai",
        "Packaging was lovely and the {p} feels premium. Well done",
    ],
}

# Ask phrases are appended to the message and define the gold "customer_ask".
ASK_PHRASES: dict[str, list[str]] = {
    "exchange_size": [
        "Can I exchange it for {su}?", "need {su} instead pls", "{su} mein exchange kar do",
        "Please send a {su}.", "want to swap for a bigger size",
    ],
    "exchange_size_down": [
        "Can I exchange it for {sd}?", "need one size smaller", "{sd} mein exchange kar do please",
    ],
    "refund": [
        "I want a refund.", "just want my money back", "refund kar do please",
        "Please process a full refund.", "cancel it and refund",
    ],
    "replacement": [
        "Please send a replacement.", "can you replace this piece?", "naya bhej do",
        "I'd like the same tee replaced.",
    ],
    "store_credit": [
        "Store credit is fine.", "you can give me credit for next order",
    ],
    "info": [
        "Please update.", "what's the status?", "pls check and tell me", "kya hua iska?",
    ],
    "none": [""],
}

NOISE = [
    "Delivery was super fast though.",
    "Btw your tees are expensive yaar.",
    "I have 6 of your tees and never had this before.",
    "Sent from my iPhone",
    "Thanks",
    "pls revert asap",
    "Really disappointed.",
    "",
]

FIRST_NAMES = [
    "Aarav", "Vivaan", "Aditya", "Ishaan", "Rohan", "Kabir", "Arjun", "Siddharth", "Nikhil",
    "Rahul", "Karan", "Varun", "Pranav", "Aniket", "Omkar", "Tejas", "Yash", "Harsh",
    "Ananya", "Diya", "Isha", "Priya", "Sneha", "Neha", "Riya", "Kavya", "Meera", "Tanvi",
    "Shruti", "Pooja", "Aditi", "Sanya", "Nisha", "Gauri", "Mihir", "Farhan", "Zoya",
    "Imran", "Joel", "Sarah", "Arun", "Lakshmi", "Vikram", "Deepa", "Suresh", "Anjali",
]
LAST_NAMES = [
    "Sharma", "Patil", "Kulkarni", "Deshpande", "Joshi", "Iyer", "Nair", "Menon", "Reddy",
    "Gupta", "Mehta", "Shah", "Kapoor", "Malhotra", "Singh", "Khan", "D'Souza", "Pillai",
    "Rao", "Bhat", "Chatterjee", "Banerjee", "Mukherjee", "Agarwal", "Jain", "Verma",
]
CITIES = [
    ("Pune", 0.18), ("Mumbai", 0.2), ("Bengaluru", 0.18), ("Delhi", 0.12),
    ("Hyderabad", 0.1), ("Chennai", 0.08), ("Kolkata", 0.05), ("Ahmedabad", 0.05),
    ("Kochi", 0.04),
]
