"""The typed fields a trigger declares - what a run starts with, asked for by name.

A leaf, so a schema can name a field without importing a node and the execution
service behind it: the Manual, API, Form and Called by a workflow triggers declare
these, and a form's public page draws them.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_OPTIONS = 50
MAX_FIELD_FILES = 20
"""The most files one `files` field takes."""

InputFieldType = Literal[
    "text", "string_list", "number", "integer", "boolean", "date", "choice", "file", "files"
]
FILE_FIELD_TYPES = frozenset({"file", "files"})
"""Fields an App task fills with its own input files; nothing else can (#3712)."""

# Whether a form's public page takes the field's value from its own address: the query
# parameter of the field's name. `prefill` shows it in the box to change; `hidden`
# sends it without a box, for what the page that linked here knows and the visitor
# need not type - a campaign tag, a result. Only a form's page reads it.
FromLink = Literal["never", "prefill", "hidden"]


class InputField(BaseModel):
    """One value a run starts with, asked for by name in the Run dialog."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(
        pattern=r"^[a-z][a-z0-9_]{0,63}$",
        description="The key in the run's input, and in payload for a binding",
    )
    label: str | None = Field(default=None, max_length=120, description="Shown in the Run form")
    type: InputFieldType = "text"
    required: bool = True
    description: str | None = Field(default=None, max_length=500)
    options: list[str] = Field(
        default_factory=list, max_length=MAX_OPTIONS, description="What a choice offers"
    )
    from_link: FromLink = Field(
        default="never",
        description="Whether a form's page fills the field from its link's query parameter of the same name",
    )

    @model_validator(mode="after")
    def _fits_its_type(self) -> InputField:
        # A name the generated payload model would inherit from `BaseModel`
        # (`copy`, `json`, ...) cannot be one of its fields.
        if hasattr(BaseModel, self.name):
            raise ValueError(f"{self.name!r} is reserved; name the field something else")
        if self.type == "choice":
            if not self.options or any(not option.strip() for option in self.options):
                raise ValueError("A choice needs at least one option, and none of them blank")
            if len(set(self.options)) != len(self.options):
                raise ValueError("A choice offers each option once")
        elif self.options:
            raise ValueError("Only a choice has options")
        # A visitor cannot fill in a box they are not shown, so a link without the value
        # would leave the form impossible to send.
        if self.type in FILE_FIELD_TYPES and self.from_link != "never":
            raise ValueError("A file cannot be supplied by a link")
        if self.from_link == "hidden" and self.required:
            raise ValueError("A field filled from the link without a box cannot be required")
        return self
