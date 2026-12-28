"""The test drugs and the clinic's drug list."""

from app.sound import best_likeness

# Pairs that hospitals confuse, plus two common drugs. The dose is one that is really sold.
TEST_DRUGS = {
    "losartán": 50,
    "metformina": 850,
    "hidroxicina": 25,
    "hidralazina": 50,
    "metamizol": 500,
    "metimazol": 5,
    "clonazepam": 2,
    "clobazam": 10,
    "lamotrigina": 100,
    "lamivudina": 150,
}
# Four test drugs are missing on purpose. Matching must not turn them into the drug that they
# sound like: a real list is never complete.
NOT_LISTED = ("metimazol", "clobazam", "lamivudina", "hidralazina")
DRUG_LIST = (
    "acetaminofén", "ácido valproico", "alopurinol", "amlodipino", "amoxicilina", "aspirina",
    "atenolol", "atorvastatina", "azitromicina", "captopril", "carbamazepina", "cefalexina",
    "cetirizina", "ciprofloxacina", "clonazepam", "clopidogrel", "diclofenaco", "enalapril",
    "escitalopram", "esomeprazol", "espironolactona", "fluoxetina", "furosemida", "gabapentina",
    "glibenclamida", "hidroclorotiazida", "hidroxicina", "ibuprofeno", "irbesartán", "lamotrigina",
    "levotiroxina", "loratadina", "losartán", "metamizol", "metformina", "metoprolol", "naproxeno",
    "omeprazol", "pregabalina", "prednisona", "quetiapina", "rosuvastatina", "sertralina",
    "tramadol", "trazodona", "valsartán", "warfarina",
)  # fmt: skip

MATCH = 0.85  # how close a drug must sound
MARGIN = 0.05  # and how much closer than the next one


def match(sentence: str) -> str | None:
    """The listed drug that the sentence sounds like, or None when it is not clear."""
    ranked = sorted(((best_likeness(d, sentence), d) for d in DRUG_LIST), reverse=True)
    (first, drug), (second, _) = ranked[:2]
    return drug if first >= MATCH and first - second >= MARGIN else None
