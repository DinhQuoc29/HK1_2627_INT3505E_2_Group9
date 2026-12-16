import re
import unicodedata
import zlib
from collections import Counter

K1 = 1.2
B = 0.75
CANDIDATE_LIMIT = 200


def normalize_lexical_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    return "".join(char for char in normalized if not unicodedata.combining(char))


def tokenize(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", normalize_lexical_text(text))


# Qdrant stores BM25 as a sparse vector and applies the IDF factor at query time (modifier "idf").
# The service therefore supplies only the term-frequency part: a hashed term index and a saturated, length-normalized weight.
# Qdrant's own bm25 model assumes 256-token documents; the demo's titles are far shorter, so length normalization is mild.
AVERAGE_LENGTH = 256
SPARSE_VERSION = "terms-v2"
STOPWORDS = frozenset(
    "a an and are as at be but by for if in into is it no not of on or such that the their then there these they this "
    "to was will with".split()
)


def term_index(term: str) -> int:
    return zlib.crc32(term.encode("utf-8"))


def stem(term: str) -> str:
    """Plural folding only (shirts -> shirt, dresses -> dress). Qdrant's bm25 model uses a full Snowball stemmer."""
    if len(term) > 4 and term.endswith("ies"):
        return term[:-3] + "y"
    if len(term) > 4 and term.endswith(("sses", "xes", "ches", "shes")):
        return term[:-2]
    if len(term) > 3 and term.endswith("s") and not term.endswith(("ss", "us", "is")):
        return term[:-1]
    return term


def lexical_terms(text: str) -> list[str]:
    tokens = tokenize(text)
    # A query made only of stop words ("a", "the") still searches for them rather than matching nothing.
    return [stem(token) for token in tokens if token not in STOPWORDS] or [stem(token) for token in tokens]


def document_sparse_vector(text: str) -> dict[str, list]:
    counts = Counter(lexical_terms(text))
    length = counts.total()
    length_factor = 1 - B + B * length / AVERAGE_LENGTH
    indices, values = [], []
    for term, frequency in sorted(counts.items()):
        indices.append(term_index(term))
        values.append(frequency * (K1 + 1) / (frequency + K1 * length_factor))
    return {"indices": indices, "values": values}


def query_sparse_vector(query: str) -> dict[str, list] | None:
    terms = sorted({term_index(term) for term in lexical_terms(query)})
    return {"indices": terms, "values": [1.0] * len(terms)} if terms else None
