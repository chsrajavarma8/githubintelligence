"""Response schemas for every Gemini prompt. Replies are validated against these models;
anything that does not validate is rejected rather than shown."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["critical", "high", "medium", "low"]
Category = Literal["architecture", "code_quality", "security", "documentation", "testing", "performance",
                   "dependencies", "configuration", "production_readiness", "maintainability"]
Complexity = Literal["trivial", "low", "medium", "high"]
Score = Field(ge=0, le=100)


# --- Pass 1: project understanding + architecture --------------------------------
class Understanding(BaseModel):
    description_paragraph_1: str = Field(description="What the project does, purpose, audience, major functionality, technologies.")
    description_paragraph_2: str = Field(description="Usefulness, practical applications, strengths, limitations, potential improvements.")
    purpose: str
    main_functionality: list[str]
    target_audience: str
    category: str
    tech_stack: list[str]
    main_features: list[str]
    maturity: Literal["prototype", "early", "developing", "mature", "unknown"]
    maturity_reason: str


class Architecture(BaseModel):
    summary: str
    folder_structure: str
    code_organization: str
    patterns: list[str]
    frontend: str = Field(description="Frontend structure, or 'Not applicable'.")
    backend: str = Field(description="Backend structure, or 'Not applicable'.")
    api: str = Field(description="API architecture, or 'Not applicable'.")
    database: str = Field(description="Database architecture, or 'Not applicable'.")
    reusability: str
    scalability: str
    score: int = Score


class OverviewResponse(BaseModel):
    understanding: Understanding
    architecture: Architecture
    documentation_observations: list[str]
    readme_quality: Literal["missing", "minimal", "adequate", "good", "excellent"]


# --- Pass 2: code review per chunk ---------------------------------------------
class AIFinding(BaseModel):
    category: Category
    severity: Severity
    title: str = Field(description="Short, specific title. Never include secret values.")
    problem: str
    why_it_matters: str
    file: str = Field(description="Exact path of the affected file as given in the input.")
    line: int = Field(description="1-based line number of the problem, 0 if not applicable.")
    evidence: str = Field(description="A short snippet (one line, max 200 chars) copied VERBATIM from the file that shows the problem.")
    solution: str
    expected_benefit: str
    complexity: Complexity
    confidence: float = Field(ge=0, le=1, description="Probability this is a real problem, given only the code shown.")


class ChunkReview(BaseModel):
    findings: list[AIFinding]
    code_quality_notes: list[str]
    security_notes: list[str]
    performance_notes: list[str]
    code_quality_score: int = Score
    security_score: int = Score
    performance_score: int = Score


# --- Pass 3: synthesis ---------------------------------------------------------
class SectionSummary(BaseModel):
    summary: str
    strengths: list[str]
    weaknesses: list[str]


class ReadinessItem(BaseModel):
    area: Literal["environment_configuration", "error_handling", "security", "logging", "monitoring", "scalability",
                  "testing", "deployment", "documentation", "maintenance"]
    status: Literal["ready", "partial", "missing", "unknown"]
    note: str


class RoadmapItem(BaseModel):
    title: str
    priority: Severity
    category: Category
    problem: str
    why_it_matters: str
    affected: str = Field(description="Exact file or component affected.")
    solution: str
    expected_benefit: str
    complexity: Complexity
    term: Literal["short", "long"]


class ExecutiveSummary(BaseModel):
    overview: str = Field(description="Purpose of the project and the technologies it uses, 2-3 sentences.")
    current_condition: str = Field(description="Honest assessment of the current state, referencing the scores.")
    major_problems: list[str] = Field(description="The most important problems, most severe first (max 6).")
    improvement_opportunities: list[str] = Field(description="The most valuable improvements (max 6).")


class Synthesis(BaseModel):
    executive_summary: ExecutiveSummary
    configuration: SectionSummary
    maintainability: SectionSummary
    code_quality: SectionSummary
    security: SectionSummary
    documentation: SectionSummary
    testing: SectionSummary
    performance: SectionSummary
    dependencies: SectionSummary
    production_readiness: list[ReadinessItem]
    production_readiness_summary: str
    code_quality_score: int = Score
    performance_score: int = Score
    roadmap: list[RoadmapItem]


# --- Market & potential ----------------------------------------------------------
class Competitor(BaseModel):
    name: str
    description: str
    verification: Literal["well_known_product", "unverified_suggestion"]


class ValueScore(BaseModel):
    dimension: Literal["technical_quality", "innovation", "market_potential", "practical_usefulness",
                       "open_source_potential", "scalability", "commercial_potential"]
    score: int = Score
    rationale: str


class MarketAnalysis(BaseModel):
    category: str
    problem_solved: str
    target_users: list[str]
    potential_customers: list[str]
    competitors: list[Competitor]
    market_gaps: list[str]
    competitive_advantages: list[str]
    weaknesses: list[str]
    unique_selling_proposition: str
    demand_assessment: str = Field(description="Qualitative only. No numbers, market sizes or statistics.")
    value_scores: list[ValueScore]
    competitor_features_missing: list[str]
    possible_integrations: list[str]
    monetization_models: list[str]
    productization_opportunities: list[str]
    caveats: str


# --- Issues & PRs ------------------------------------------------------------------
class IssueAnalysis(BaseModel):
    summary: str
    kind: Literal["bug", "feature_request", "security", "question", "documentation", "maintenance", "other"]
    recommended_priority: Severity
    root_cause: str
    possible_solution: str
    relevant_files: list[str]
    implementation_approach: str
    missing_information: list[str]
    confidence: float = Field(ge=0, le=1)


class IssueGroup(BaseModel):
    issue_numbers: list[int]
    relation: Literal["duplicate", "similar"]
    reason: str


class IssueBatchItem(BaseModel):
    number: int
    summary: str
    kind: Literal["bug", "feature_request", "security", "question", "documentation", "maintenance", "other"]
    recommended_priority: Severity
    critical: bool
    missing_information: list[str]


class IssueBatchAnalysis(BaseModel):
    items: list[IssueBatchItem]
    groups: list[IssueGroup]
    unresolved_themes: list[str]


class PRProblem(BaseModel):
    severity: Severity
    kind: Literal["bug", "security", "code_quality", "compatibility", "performance", "tests", "other"]
    description: str
    file: str


class PRAnalysis(BaseModel):
    summary: str
    main_changes: list[str]
    potential_problems: list[PRProblem]
    important_reviewer_comments: list[str]
    suggested_improvements: list[str]
    compatibility_notes: str
    risk: Literal["low", "medium", "high"]
    recommended_next_action: str


# --- Insights & commands ---------------------------------------------------------
class InsightItem(BaseModel):
    title: str
    detail: str
    repo: str
    priority: Severity


class Insights(BaseModel):
    headline: str
    important_problems: list[InsightItem]
    security_concerns: list[InsightItem]
    maintenance_needed: list[InsightItem]
    recommended_next_steps: list[InsightItem]


class CommandIntent(BaseModel):
    action: Literal[
        "analyze_all", "analyze_repo", "find_security_problems", "needs_attention", "outdated_dependencies",
        "compare_quality", "missing_documentation", "unanswered_pr_comments", "improvement_roadmap",
        "open_source_candidates", "ai_created_issues", "activity_report", "list_repos", "list_issues",
        "list_pull_requests", "sync_now", "health_report", "unsupported",
    ]
    repo: str = Field(description="Repository name or owner/name if the command targets one, else empty string.")
    target: Literal["none", "most_popular", "most_recent", "least_maintained"] = Field(
        description="Use when the user refers to a repository by property instead of name.")
    days: int = Field(description="Time window in days if mentioned, else 0.")
    filter: str = Field(description="Free-text filter such as a language, label or state, else empty string.")
    explanation: str = Field(description="One sentence describing what will be done.")


class ReportText(BaseModel):
    title: str
    summary: str
    sections: list[SectionSummary]


# --- CI failures & suggested fixes ---------------------------------------------------
class CIFailureExplanation(BaseModel):
    summary: str = Field(description="One or two sentences: what failed, in plain words.")
    failing_step: str = Field(description="Name of the step that failed, as it appears in the log.")
    root_cause: str
    category: Literal["test_failure", "build_error", "lint", "dependency", "configuration", "infrastructure",
                      "timeout", "permissions", "flaky", "other"]
    fix_steps: list[str]
    likely_files: list[str] = Field(description="Repository paths mentioned in the log that probably need a change.")
    is_flaky: bool = Field(description="True only if the log suggests a transient/infrastructure failure.")
    confidence: float = Field(ge=0, le=1)


class PatchEdit(BaseModel):
    find: str = Field(description="Exact text copied VERBATIM from the file (whole lines, enough to be unique).")
    replace: str = Field(description="The text that replaces it.")


class FixPatch(BaseModel):
    explanation: str
    edits: list[PatchEdit]
    notes: list[str] = Field(description="Follow-up steps the patch cannot do (e.g. rotate a key, add a dependency).")
    confidence: float = Field(ge=0, le=1)
