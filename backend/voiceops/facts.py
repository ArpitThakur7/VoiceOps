"""Conservative appliance mentions for this English intake demo, not general NLU."""
import re

MENTION = re.compile(r"\b(washing machine|dishwasher|refrigerator|fridge|microwave|oven|dryer)\b", re.I)
NEGATED = re.compile(r"\b(?:not|isn't|isnt|wasn't|wasnt|instead\s+of|rather\s+than)\s+(?:(?:my|the|a|an)\s+)?$", re.I)
ALIASES = {"fridge": "refrigerator"}


def update_appliance(previous, text):
    mentions = list(MENTION.finditer(text))
    if not mentions:
        return previous
    positive, negative = set(), set()
    for match in mentions:
        value = ALIASES.get(match.group().lower(), match.group().lower())
        target = negative if NEGATED.search(text[:match.start()]) else positive
        target.add(value)
    # Conflicting candidates are deliberately unknown; the assistant must clarify.
    if len(positive) == 1:
        return positive.pop()
    if len(positive) > 1 or previous in negative:
        return None
    return previous
