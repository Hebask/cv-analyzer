from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict


def _validate_score(score: int) -> int:
    if not 0 <= score <= 100:
        raise ValueError("Scores must be between 0 and 100.")
    return score


Score = Annotated[int, AfterValidator(_validate_score)]


class StrictAnalysisModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class CandidateLinks(StrictAnalysisModel):
    linkedin: str
    github: str
    portfolio: str


class Candidate(StrictAnalysisModel):
    full_name: str
    email: str
    phone: str
    location: str
    links: CandidateLinks


class Summary(StrictAnalysisModel):
    headline: str
    years_experience: int
    current_title: str
    core_domain: str


class Skills(StrictAnalysisModel):
    hard_skills: list[str]
    soft_skills: list[str]
    tools: list[str]
    languages: list[str]


class Experience(StrictAnalysisModel):
    company: str
    title: str
    start_date: str
    end_date: str
    location: str
    highlights: list[str]
    keywords_found: list[str]


class Education(StrictAnalysisModel):
    institution: str
    degree: str
    field: str
    start_date: str
    end_date: str
    gpa: str
    notes: str


class Project(StrictAnalysisModel):
    name: str
    description: str
    tech_stack: list[str]
    impact: str
    link: str


class Certification(StrictAnalysisModel):
    name: str
    issuer: str
    date: str
    expires: str


class DimensionScores(StrictAnalysisModel):
    relevance_to_role: Score
    skills_match: Score
    experience_strength: Score
    education_fit: Score
    clarity_and_structure: Score


class Scoring(StrictAnalysisModel):
    overall_score: Score
    dimension_scores: DimensionScores
    missing_keywords: list[str]
    strengths: list[str]
    gaps: list[str]
    recommendations: list[str]


class AnalysisMeta(StrictAnalysisModel):
    requirements_version: str
    model: str
    analysis_timestamp_utc: str


class CVAnalysis(StrictAnalysisModel):
    candidate: Candidate
    summary: Summary
    skills: Skills
    experience: list[Experience]
    education: list[Education]
    projects: list[Project]
    certifications: list[Certification]
    scoring: Scoring
    meta: AnalysisMeta
