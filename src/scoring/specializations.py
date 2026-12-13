"""Master's specializations: the course list shown to students and how programs map onto it."""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.schemas import Program


@dataclass(frozen=True)
class Specialization:
    name: str
    category: str
    pattern: re.Pattern[str]
    keywords: str


def _spec(name: str, category: str, pattern: str, keywords: str) -> Specialization:
    return Specialization(name, category, re.compile(pattern, re.IGNORECASE), keywords)


SPECIALIZATIONS: list[Specialization] = [
    _spec("Computer Science", "Computing",
          r"\bcomputer science\b|\binformatics\b|(?<!cloud )\bcomputing\b",
          "computer science algorithms software systems computing"),
    _spec("Artificial Intelligence & Machine Learning", "Computing",
          r"artificial intelligence|machine learning|\bAI\b",
          "artificial intelligence machine learning deep learning"),
    _spec("Data Science & Analytics", "Computing",
          r"data science|data analytics|big data",
          "data science analytics statistics big data machine learning"),
    _spec("Cybersecurity", "Computing",
          r"cyber|\bsecurity\b",
          "cybersecurity security cryptography network security privacy"),
    _spec("Software Engineering", "Computing",
          r"software",
          "software engineering software architecture testing development"),
    _spec("Cloud Computing & DevOps", "Computing",
          r"\bcloud\b|devops|distributed systems",
          "cloud computing devops distributed systems infrastructure"),
    _spec("Computer Vision", "Computing",
          r"computer vision|\bimage\b|\bvision\b",
          "computer vision image understanding perception deep learning"),
    _spec("Natural Language Processing", "Computing",
          r"natural language|\bNLP\b|computational linguistics|language technolog",
          "natural language processing language models linguistics"),
    _spec("Human-Computer Interaction", "Computing",
          r"human.computer|\bHCI\b|interaction design|user experience|\bUX\b",
          "human computer interaction user experience interaction design"),
    _spec("Information Systems", "Computing",
          r"information systems|information management|information technology",
          "information systems information technology enterprise systems"),
    _spec("Robotics & Autonomous Systems", "Engineering",
          r"robot|autonomous|mechatronic",
          "robotics autonomous systems control mechatronics perception"),
    _spec("Electrical & Electronic Engineering", "Engineering",
          r"electrical|electronic",
          "electrical electronic engineering power signal processing embedded"),
    _spec("Mechanical Engineering", "Engineering",
          r"mechanical",
          "mechanical engineering thermodynamics materials manufacturing design"),
    _spec("Energy & Petroleum Engineering", "Engineering",
          r"petroleum|\benergy\b",
          "energy petroleum engineering reservoir sustainable energy"),
    _spec("Business Analytics", "Business",
          r"business analytics",
          "business analytics operations research decision science data"),
    _spec("FinTech", "Business",
          r"fintech|financial technology",
          "fintech financial technology blockchain digital finance payments"),
    _spec("Finance", "Business",
          r"\bfinance\b|\bfinancial\b(?! technology)",
          "finance corporate finance investments asset pricing risk"),
    _spec("Management & MBA", "Business",
          r"\bMBA\b|\bmanagement\b|business administration",
          "management business administration strategy leadership mba"),
    _spec("Economics", "Business",
          r"econom",
          "economics econometrics microeconomics macroeconomics policy"),
    _spec("Biotechnology", "Health & Life Sciences",
          r"biotech|bioinformatics|life science",
          "biotechnology molecular biology genetic engineering bioinformatics"),
    _spec("Public Health", "Health & Life Sciences",
          r"public health|epidemiolog|global health",
          "public health epidemiology biostatistics global health policy"),
    _spec("International Relations", "Social Sciences",
          r"international relations|diplomacy|global politics|international affairs",
          "international relations diplomacy global politics security"),
    _spec("Public Policy", "Social Sciences",
          r"public policy|public administration|governance",
          "public policy governance public administration evaluation"),
]

SPECIALIZATION_NAMES: list[str] = [s.name for s in SPECIALIZATIONS]
_BY_NAME = {s.name: s for s in SPECIALIZATIONS}


def classify_title(title: str) -> list[str]:
    return [s.name for s in SPECIALIZATIONS if s.pattern.search(title)]


def matches_any(program: Program, selected: list[str]) -> bool:
    return not selected or bool(set(classify_title(program.title)) & set(selected))


def target_field_for(selected: list[str]) -> str:
    return " ".join(_BY_NAME[name].keywords for name in selected if name in _BY_NAME)
