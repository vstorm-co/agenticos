"""Deterministic prose for the synthetic documents.

Real sentences rather than lorem ipsum, so OCR has words a dictionary knows and a
reader can tell a page apart from the next. A seed picks them; the same seed
always gives the same paragraph.
"""

import random

SENTENCES = (
    "The rowing club opens its boathouse at seven every weekday morning.",
    "Members who store a boat over the winter pay the fee before the end of October.",
    "The new pontoon was delivered in March and installed by volunteers over two weekends.",
    "Coaches record every outing in the logbook kept beside the door of the workshop.",
    "A safety launch accompanies junior crews whenever the river runs above its normal level.",
    "The bakery on the corner supplies bread for the annual regatta lunch.",
    "Invoices are sent at the start of each quarter and are due within thirty days.",
    "Our warehouse in the harbour district handles about four hundred pallets a week.",
    "Deliveries to the northern region leave on Tuesday and Thursday afternoons.",
    "The committee agreed to replace the heating system in the changing rooms next spring.",
    "Visitors must sign in at reception and wear the badge they are given.",
    "The quarterly report compares spending against the budget approved in January.",
    "Training sessions for new members start in April and run for six weeks.",
    "Each crew is responsible for cleaning its boat and returning the oars to the rack.",
    "The library extended its opening hours during the examination period.",
    "A survey of the riverbank found erosion near the second bridge.",
    "The finance team closes the accounts on the fifth working day of the month.",
    "Spare parts for the outboard engines are ordered from a supplier in Gdansk.",
    "The website lists every race the club has entered since its founding in 1921.",
    "Parking near the boathouse is limited to members with a valid permit.",
    "The kitchen staff prepare a vegetarian option for every event on the calendar.",
    "All equipment loans are recorded in the shared spreadsheet maintained by the secretary.",
    "The insurance policy covers boats on the water and in storage.",
    "A first aid kit and a defibrillator are kept in the office next to the stairs.",
    "The annual general meeting takes place on the last Saturday of November.",
    "Juniors under fourteen may only row when a qualified coach is present.",
    "The harbour authority publishes tide tables for the estuary each month.",
    "Our accountant recommends keeping receipts for at least five years.",
    "The marketing plan focuses on schools and universities in the city.",
    "Water quality is tested weekly by the regional environment agency.",
    "The new website will let members book a boat without calling the office.",
    "The cleaning contract was renewed for another two years at the same price.",
)


def prose(seed: int, sentences: int = 4) -> str:
    """A paragraph of `sentences` sentences, the same for the same seed."""
    rng = random.Random(seed)
    return " ".join(rng.sample(SENTENCES, sentences))


def paragraphs(seed: int, count: int, sentences: int = 4) -> list[str]:
    return [prose(seed * 1000 + k, sentences) for k in range(count)]
