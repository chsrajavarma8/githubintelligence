export type Severity = "critical" | "high" | "medium" | "low";

export interface Job {
  id: string;
  kind: string;
  label: string;
  status: "running" | "completed" | "failed" | "cancelled";
  progress: number;
  message: string | null;
  done: number | null;
  total: number | null;
  error: string | null;
  started_at: string;
  finished_at: string | null;
  result?: unknown;
}

export interface Status {
  github: {
    configured: boolean;
    source: string | null;
    account: { login: string; avatar_url: string; html_url: string; synced_at: string } | null;
    rate: Record<string, { limit: number; remaining: number; reset: number }>;
    scopes: string[];
  };
  gemini: { configured: boolean; source: string | null; model: string; ai_enabled: boolean };
  last_sync: { at: string; errors: string[]; activity_only: boolean } | null;
  repos: number;
  analyzed: number;
  jobs: Job[];
  unread_notifications: number;
  schedule: { id: string; next_run: string | null }[];
}

export interface Repo {
  id: number;
  full_name: string;
  owner: string;
  name: string;
  description: string | null;
  html_url: string;
  private: number;
  fork: number;
  archived: number;
  is_owner: number;
  can_push: number;
  language: string | null;
  languages: Record<string, number> | null;
  topics: string[] | null;
  stars: number;
  forks: number;
  open_issues: number;
  size_kb: number;
  default_branch: string;
  branch_count: number | null;
  commit_count: number | null;
  head_sha: string | null;
  last_commit_at: string | null;
  created_at: string;
  updated_at: string;
  pushed_at: string;
  license: string | null;
  homepage: string | null;
  health_score: number | null;
  analysis_status: string | null;
  analysis_error: string | null;
  analysis_error_detail?: ErrorHelp | null;
  last_analyzed_at: string | null;
  critical_count?: number;
  open_findings?: number;
}

export interface Finding {
  id: number;
  repo_id: number;
  fingerprint: string;
  category: string;
  severity: Severity;
  title: string;
  problem: string;
  why: string | null;
  file: string | null;
  line: number | null;
  solution: string | null;
  benefit: string | null;
  complexity: string | null;
  confidence: number;
  source: "static" | "ai" | "github";
  verified: number;
  external_url?: string | null;
  alert_kind?: "dependabot" | "code_scanning" | "secret_scanning" | null;
  status: string;
  first_seen: string;
  last_seen: string;
  resolved_at?: string | null;
  analysis_id?: number | null;
  issue_url: string | null;
  issue_status: "created" | "linked_existing" | "failed" | "unverified" | null;
  issue_error: string | null;
  issue_number: number | null;
  evidence: string | null;
}

export interface FindingSummary {
  total: number; critical: number; high: number; medium: number; low: number;
  issues_auto: number; issues_manual: number; linked_existing: number; failed: number;
  recommendations: number; resolved: number; dismissed: number;
}

export interface IssueResult { status: "created" | "duplicate" | "skipped" | "failed"; reason?: string; url?: string; number?: number; needs_confirmation?: boolean; labels?: string[] }

export interface AiIssue {
  id: number; repo_id: number; repo_full_name: string; finding_id: number | null; fingerprint: string; title: string;
  status: "created" | "skipped_duplicate" | "failed"; reason: string | null; issue_number: number | null;
  issue_url: string | null; created_at: string; severity: Severity | null; category: string | null;
  analysis_id: number | null; trigger: "manual" | "automatic" | null; finding_title?: string | null; finding_status?: string | null;
}

export interface AuditEntry { id: number; created_at: string; actor: string; action: string; repo_full_name: string | null; detail: string; status: string; url: string | null }

export interface SectionSummary { summary: string; strengths: string[]; weaknesses: string[] }
export interface RoadmapItem {
  title: string; priority: Severity; category: string; problem: string; why_it_matters: string; affected: string;
  solution: string; expected_benefit: string; complexity: string; term: "short" | "long";
}
export interface ReadinessItem { area: string; status: "ready" | "partial" | "missing" | "unknown"; note: string }

export interface DepReport {
  total: number;
  ecosystems: string[];
  external_lookups: boolean;
  packages: { name: string; spec: string; ecosystem: string; dev: boolean; manifest: string; version?: string; latest?: string; outdated?: string | null }[];
  vulnerable: { name: string; version: string; ecosystem: string; manifest: string; vulns: { id: string; severity: string; summary: string; url: string; fixed_in?: string[] }[] }[];
  outdated: { name: string; current: string; latest: string; level: string; manifest: string }[];
  deprecated: { name: string; reason: string; manifest: string }[];
  possibly_unused: string[];
  unused_check_possible: boolean;
  conflicts: { name: string; ecosystem: string; specs: string[] }[];
}

export interface MarketReport {
  category: string; problem_solved: string; target_users: string[]; potential_customers: string[];
  competitors: { name: string; description: string; verification: string }[];
  market_gaps: string[]; competitive_advantages: string[]; weaknesses: string[];
  unique_selling_proposition: string; demand_assessment: string;
  value_scores: { dimension: string; score: number; rationale: string }[];
  competitor_features_missing: string[]; possible_integrations: string[]; monetization_models: string[];
  productization_opportunities: string[]; caveats: string; generated_at?: string;
}

export interface AnalysisReport {
  overview: {
    understanding: {
      description_paragraph_1: string; description_paragraph_2: string; purpose: string; main_functionality: string[];
      target_audience: string; category: string; tech_stack: string[]; main_features: string[]; maturity: string;
      maturity_reason: string;
    };
    architecture: {
      summary: string; folder_structure: string; code_organization: string; patterns: string[]; frontend: string;
      backend: string; api: string; database: string; reusability: string; scalability: string; score: number;
    };
    documentation_observations: string[];
    readme_quality: string;
  } | null;
  synthesis: {
    executive_summary?: { overview: string; current_condition: string; major_problems: string[]; improvement_opportunities: string[] };
    configuration?: SectionSummary; maintainability?: SectionSummary;
    code_quality: SectionSummary; security: SectionSummary; documentation: SectionSummary; testing: SectionSummary;
    performance: SectionSummary; dependencies: SectionSummary; production_readiness_summary: string;
  } | null;
  readiness: ReadinessItem[];
  roadmap: RoadmapItem[];
  market: MarketReport | null;
  dependencies: DepReport;
  notes: Record<string, string[]>;
  errors: string[];
  ai: { enabled: boolean; reason: string; model: string | null; source_code_sent: boolean; files_sent: number };
  mode: string;
  empty?: boolean;
  note?: string;
}

export interface Analysis {
  id: number;
  status: string;
  mode: string;
  head_sha: string;
  model: string | null;
  started_at: string;
  finished_at: string;
  scores: Record<string, number | null>;
  overall: number;
  production_readiness: number;
  report: AnalysisReport;
  facts: Record<string, any>;
  files_analyzed: number;
  tokens_used: number;
  new_findings: number;
  resolved_findings: number;
  issues_created: number | null;
}

export interface Issue {
  id: number;
  /** Opened by this app from a finding (recorded in history or carrying the app's fingerprint marker). */
  ai_created?: boolean;
  finding_id?: number | null;
  repo_id: number;
  repo_full_name: string;
  number: number;
  title: string;
  body?: string;
  html_url: string;
  state: string;
  author: string;
  assignees: string[];
  labels: string[];
  comments: number;
  created_at: string;
  updated_at: string;
  closed_at: string | null;
  priority: string;
  ai: Record<string, any> | null;
}

export interface Pull {
  id: number;
  repo_id: number | null;
  repo_full_name: string;
  number: number;
  title: string;
  body?: string;
  html_url: string;
  author: string;
  state: string;
  draft: number;
  merged: number;
  merged_at: string | null;
  created_at: string;
  updated_at: string;
  head_ref: string;
  base_ref: string;
  mergeable: number | null;
  mergeable_state: string | null;
  review_status: string | null;
  comments: number | null;
  review_comments: number | null;
  requested_reviewers: string[];
  assignees: string[];
  labels: string[];
  changed_files: number | null;
  additions: number | null;
  deletions: number | null;
  is_mine: number;
  external: number;
  unanswered?: number | null;
  has_ai?: number;
  detail?: PullDetail | null;
  ai?: Record<string, any> | null;
}

export interface Comment { id: number; author: string; body: string; created_at: string; url: string; unanswered?: boolean; bot?: boolean }
export interface PullDetail {
  reviews: { id: number; author: string; state: string; body: string; submitted_at: string; url: string }[];
  comments: Comment[];
  threads: { resolved: boolean; outdated: boolean; path: string; line: number | null; comments: Comment[]; unanswered: boolean }[];
  unanswered: number;
  requested_reviewers: string[];
  requested_teams: string[];
}

export interface Notification {
  id: number;
  title: string;
  description: string;
  repo_full_name: string | null;
  event_type: string;
  priority: Severity;
  url: string | null;
  read: number;
  created_at: string;
  repo_id: number | null;
  finding_id: number | null;
  finding_title: string | null;
  issue_url: string | null;
  link: string | null;
}

export interface CommandResult {
  kind: "table" | "job" | "message";
  title: string;
  summary: string;
  columns?: { key: string; label: string }[];
  rows?: Record<string, any>[];
  job_id?: string;
  repo_id?: number;
  interpretation?: string;
  parser?: string;
}

/** Actionable explanation of an error, produced by the backend (app/errors.py). */
export interface ErrorHelp {
  code: string;
  title: string;
  message: string;
  explanation: string;
  steps: string[];
  example: string | null;
  link: { label: string; url: string } | null;
  retryable: boolean;
}

export interface FixSuggestion {
  finding_id: number; file: string; ref: string; explanation: string; notes: string[]; problems: string[];
  confidence: number; diff: string; applied_edits: number; created_at: string; apply_hint: string;
}

export interface WorkflowRun {
  id: number; repo_id: number; repo_full_name: string; workflow_id: number; workflow_name: string; run_number: number;
  run_attempt: number; event: string; branch: string; head_sha: string; status: string; conclusion: string | null;
  html_url: string; actor: string | null; created_at: string; updated_at: string; duration_s: number | null;
  ai: CIExplanation | null;
}

export interface CIExplanation {
  summary: string; failing_step: string; root_cause: string; category: string; fix_steps: string[];
  likely_files: string[]; is_flaky: boolean; confidence: number; job: string | null; job_url: string | null;
  analyzed_at: string;
}

export interface WorkflowStat {
  repo_id: number; repo_full_name: string; workflow_id: number; workflow_name: string; runs: number; success: number;
  failed: number; success_rate: number | null; avg_duration_s: number | null; flaky_commits: number; flaky: boolean;
  last_conclusion: string | null; last_run_at: string; last_run_url: string; last_run_id: number; last_branch: string;
}

export interface CISummary {
  runs: number; success: number; failed: number; repos: number; success_rate: number | null; failing_now: number;
  flaky: number; workflow_count: number; in_progress: number; workflows: WorkflowStat[]; days: number;
}
