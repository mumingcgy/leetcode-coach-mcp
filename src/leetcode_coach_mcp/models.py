from pydantic import BaseModel, Field


class Candidate(BaseModel):
    title_slug: str
    title: str
    difficulty: str
    tags: list[str] = Field(default_factory=list)
    url: str
    paid: bool = False
    solved: bool | None = None


class Problem(Candidate):
    markdown: str
    hints: list[str]
    similar: list[Candidate]


class Submission(BaseModel):
    id: str = ""
    title_slug: str
    timestamp: int
    status: str
    lang: str = ""

    @property
    def accepted(self):
        return self.status.lower() in {"accepted", "ac", "通过", "10"}


class Mistake(BaseModel):
    title_slug: str
    title: str
    difficulty: str
    tags: list[str]
    error_type: str
    root_cause: str
    key_takeaway: str
    wrong_code_snippet: str | None = None
