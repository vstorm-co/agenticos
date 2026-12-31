"""An equation of a Word document as one line of text.

Word keeps an equation as a tree - a fraction holds its numerator and denominator -
and python-docx steps over it, so a formula used to leave a gap in its sentence.
Reading only the letters would be worse: `a` over `b` would become `ab`. The line
is written the way one is typed: `(a+b)/c`, `x^2`, `√(x)`.
"""

import re
from typing import Any

_SIMPLE = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]\d*")
"""An operand that needs no brackets around it: one number or one letter. `1/xy` would read
as `(1/x)y`."""

_MAX_SIGN_CHARS = 2
"""The longest bracket, separator or operator: the file states it, and a separator is
repeated between any number of arguments."""


def _name(element: Any) -> str:
    tag = element.tag
    return tag.rpartition("}")[2] if isinstance(tag, str) else ""


def _property(element: Any, name: str, default: str) -> str:
    """A setting of an equation part, such as the bracket it is drawn with."""
    from docx.oxml.ns import qn

    found = element.find(f"{qn(f'm:{_name(element)}Pr')}/{qn(f'm:{name}')}")
    return default if found is None else found.get(qn("m:val"), "")[:_MAX_SIGN_CHARS]


def _arguments(element: Any, name: str) -> list[Any]:
    from docx.oxml.ns import qn

    return element.findall(qn(f"m:{name}"))


def _argument(element: Any, name: str) -> str:
    return "".join(map(equation_text, _arguments(element, name)))


def _operand(element: Any, name: str) -> str:
    """One argument, in brackets unless it reads as one thing without them."""
    from docx.oxml.ns import qn

    text = _argument(element, name)
    parts = [
        _name(part)
        for argument in _arguments(element, name)
        for part in argument
        if _name(part) not in ("ctrlPr", "argPr")
    ]
    # A bracket that is drawn with nothing on one side does not hold the text together.
    if (
        parts == ["d"]
        and (own := next(element.iterfind(f"{qn(f'm:{name}')}/{qn('m:d')}"), None)) is not None
    ):
        bracketed = all(_property(own, *side) for side in (("begChr", "("), ("endChr", ")")))
    else:
        bracketed = False
    return text if not text or bracketed or _SIMPLE.fullmatch(text) else f"({text})"


def _scripts(element: Any) -> str:
    """The lower and upper scripts of a part, whichever of them it has."""
    return "".join(
        sign + text
        for sign, text in (("_", _operand(element, "sub")), ("^", _operand(element, "sup")))
        if text
    )


def _large_operator(element: Any) -> str:
    sign = _property(element, "chr", "∫")
    return f"{sign}{_scripts(element)} {_operand(element, 'e')}"


def _root(element: Any) -> str:
    degree = _argument(element, "deg")
    return f"√{f'[{degree}]' if degree else ''}({_argument(element, 'e')})"


def _brackets(element: Any) -> str:
    inner = _property(element, "sepChr", "|").join(map(equation_text, _arguments(element, "e")))
    return _property(element, "begChr", "(") + inner + _property(element, "endChr", ")")


def _function(element: Any) -> str:
    argument = _operand(element, "e")
    return _argument(element, "fName") + (argument if argument.startswith("(") else f"({argument})")


def _matrix(element: Any) -> str:
    rows = (
        ", ".join(map(equation_text, _arguments(row, "e"))) for row in _arguments(element, "mr")
    )
    return f"[{'; '.join(rows)}]"


def _fraction(element: Any) -> str:
    from docx.oxml.ns import qn

    kind = element.find(f"{qn('m:fPr')}/{qn('m:type')}")
    # Without its bar it is no division: two numbers one over the other, as in a binomial.
    bar = " over " if kind is not None and kind.get(qn("m:val")) == "noBar" else "/"
    return _operand(element, "num") + bar + _operand(element, "den")


def _equations(element: Any) -> str:
    """Equations one under another. `&` marks where they align, `#` sets off a number."""
    return "; ".join(
        re.sub(r"&|#", lambda sign: " " if sign[0] == "#" else "", equation_text(line))
        for line in _arguments(element, "e")
    )


_WRITERS = {
    "f": _fraction,
    "sSup": lambda part: _operand(part, "e") + _scripts(part),
    "sSub": lambda part: _operand(part, "e") + _scripts(part),
    "sSubSup": lambda part: _operand(part, "e") + _scripts(part),
    "sPre": lambda part: f"{_scripts(part)} {_operand(part, 'e')}",
    "limLow": lambda part: f"{_argument(part, 'e')}_({_argument(part, 'lim')})",
    "limUpp": lambda part: f"{_argument(part, 'e')}^({_argument(part, 'lim')})",
    "nary": _large_operator,
    "rad": _root,
    "d": _brackets,
    "func": _function,
    "m": _matrix,
    "eqArr": _equations,
    "oMathPara": lambda part: "; ".join(
        filter(None, map(equation_text, _arguments(part, "oMath")))
    ),
    "br": lambda _part: "; ",
}


def equation_text(element: Any) -> str:
    """The text of an equation or of any part of one.

    A part with no writer of its own, such as a box or an accent, is read as what it
    holds. The recursion is as deep as the XML, which the parser bounds at 256.
    """
    name = _name(element)
    if name == "t":
        return element.text or ""
    if name in _WRITERS:
        return _WRITERS[name](element)
    text = ""
    previous = ""
    for part in element:
        written = equation_text(part)
        # `2` before `1/2` is not `21/2`, nor is `10^2` before `5` the same as `10^25`.
        apart = {previous, _name(part)} != {"r"} and text[-1:].isalnum() and written[:1].isalnum()
        # Scripts that stand before their symbol are not those of the number before them.
        apart = apart or (_name(part) == "sPre" and text[-1:].isalnum())
        text += f" {written}" if apart else written
        if written:
            previous = _name(part)
    return text
