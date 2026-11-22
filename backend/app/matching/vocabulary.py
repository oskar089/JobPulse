"""Technology vocabulary shared by matching, cover letter verification and the ATS check."""

import re

TECH_TERMS: tuple[str, ...] = (
    "python",
    "java",
    "javascript",
    "typescript",
    "golang",
    "rust",
    "ruby",
    "php",
    "kotlin",
    "swift",
    "scala",
    "c++",
    "c#",
    ".net",
    "dotnet",
    "sql",
    "nosql",
    "html",
    "css",
    "sass",
    "react",
    "angular",
    "vue",
    "svelte",
    "next.js",
    "nuxt",
    "node.js",
    "express",
    "nestjs",
    "django",
    "flask",
    "fastapi",
    "spring",
    "rails",
    "laravel",
    "symfony",
    "graphql",
    "rest",
    "grpc",
    "postgresql",
    "postgres",
    "mysql",
    "mongodb",
    "redis",
    "elasticsearch",
    "kafka",
    "rabbitmq",
    "celery",
    "docker",
    "kubernetes",
    "terraform",
    "ansible",
    "jenkins",
    "git",
    "github actions",
    "gitlab ci",
    "ci/cd",
    "aws",
    "azure",
    "gcp",
    "linux",
    "bash",
    "nginx",
    "pandas",
    "numpy",
    "scikit-learn",
    "tensorflow",
    "pytorch",
    "spark",
    "hadoop",
    "airflow",
    "dbt",
    "snowflake",
    "bigquery",
    "tableau",
    "power bi",
    "excel",
    "machine learning",
    "deep learning",
    "nlp",
    "llm",
    "microservices",
    "agile",
    "scrum",
    "jira",
    "figma",
    "selenium",
    "playwright",
    "cypress",
    "pytest",
    "jest",
    "junit",
    "webpack",
    "vite",
    "tailwind",
    "redux",
    "sqlalchemy",
    "pydantic",
    "oauth",
    "jwt",
    "devops",
    "sre",
    "android",
    "ios",
    "flutter",
    "react native",
    "unity",
    "sap",
    "salesforce",
    "wordpress",
)


def _pattern(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w+#.]){re.escape(term)}(?![\w+#])", re.IGNORECASE)


_PATTERNS: dict[str, re.Pattern[str]] = {term: _pattern(term) for term in TECH_TERMS}


def find_terms(text: str) -> set[str]:
    """Return the vocabulary terms mentioned in ``text`` (whole-word, case-insensitive)."""
    return {term for term, pattern in _PATTERNS.items() if pattern.search(text or "")}


def profile_text(profile: dict) -> str:
    """Flatten every profile field that can legitimately support a claim."""
    parts: list[str] = [*(profile.get("tech_stack") or []), *(profile.get("target_roles") or [])]
    for skill in profile.get("skills") or []:
        parts.append(skill.get("name", "") if isinstance(skill, dict) else str(skill))
    for exp in profile.get("work_experience") or []:
        if isinstance(exp, dict):
            parts.extend(str(exp.get(key) or "") for key in ("role", "description", "company"))
    parts.extend(str(profile.get(key) or "") for key in ("headline", "summary"))
    return " ".join(parts)
