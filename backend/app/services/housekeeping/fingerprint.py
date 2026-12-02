"""The fingerprint a routine run's final answer is compared by."""

import hashlib


def answer_fingerprint(answer: str) -> str:
    """sha256 of the answer with every run of whitespace collapsed to one space.

    Only the digest is stored, never the answer, so two runs compare equal when
    they said the same words however the model spaced them.
    """
    return hashlib.sha256(" ".join(answer.split()).encode()).hexdigest()
