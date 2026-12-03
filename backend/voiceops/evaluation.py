"""Small, dependency-free metrics used by the local speech evaluation."""
import re


def word_error_rate(reference, hypothesis):
    expected = re.findall(r"\w+", reference.lower())
    actual = re.findall(r"\w+", hypothesis.lower())
    if not expected:
        raise ValueError("A nonempty reference is required")
    previous = list(range(len(actual) + 1))
    for i, word in enumerate(expected, start=1):
        current = [i]
        for j, other in enumerate(actual, start=1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + (word != other)))
        previous = current
    return previous[-1] / len(expected)
