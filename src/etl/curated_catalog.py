"""Offline catalog of ~2,000 representative master's programs with approximate 2026-27 figures.

Values are typical published ranges for international students, not confirmed data:
always check the official website before applying.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path

from src.config import DATA_DIR

CURATED_CSV = DATA_DIR / "seed" / "curated_programs.csv"
CURATED_COLUMNS = [
    "institution_name", "country_code", "program_title", "degree_level", "tuition_amount", "tuition_currency",
    "tuition_period", "ielts_min", "gpa_min", "gpa_scale", "gre_required", "deadline", "source_url",
    "description", "data_source",
]
APPROX_NOTE = (
    "Representative program with approximate figures (typical published ranges for international "
    "students, 2026-27); check the exact program name, tuition, requirements and deadline on the "
    "official website."
)
TIER_GPA = {1: 3.5, 2: 3.2, 3: 3.0, 4: 2.8}  # indicative minimum GPA (4.0 scale) by selectivity tier
COUNTRY_DEADLINE = {
    "DE": "2027-05-31", "IE": "2027-06-30", "NL": "2027-02-01", "AT": "2027-03-31",
    "PL": "2027-06-30", "IT": "2027-03-15", "FR": "2027-03-31", "HU": "2027-05-31",
    "SE": "2027-01-15", "CH": "2027-04-30", "SG": "2027-01-31", "AE": "2027-05-31",
    "SA": "2027-02-28", "JP": "2027-01-31", "GB": "2027-03-31", "CA": "2027-01-15",
    "AU": "2027-10-31", "US": "2027-01-15", "NZ": "2027-05-01", "KR": "2027-04-30",
}


@dataclass(frozen=True)
class ProgramTemplate:
    key: str
    title: str
    factor: float
    description: str


# key | title | tuition factor vs the university's base fee | description
TEMPLATE_TABLE = """
cs | Computer Science | 1 | Advanced algorithms, software engineering, distributed systems, security and machine learning.
ds | Data Science | 1 | Statistics, machine learning, big data engineering, data visualisation and applied analytics.
ai | Artificial Intelligence | 1.05 | Machine learning, deep learning, natural language processing, computer vision and AI ethics.
ee | Electrical Engineering | 0.95 | Power systems, electronics, signal processing, communications and embedded systems.
me | Mechanical Engineering | 0.95 | Thermodynamics, fluid mechanics, materials, manufacturing and product design.
rob | Robotics | 1 | Robot perception, control, autonomous systems, mechatronics and human-robot interaction.
econ | Economics | 0.95 | Microeconomics, macroeconomics, econometrics, policy analysis and quantitative methods.
bio | Biotechnology | 1 | Molecular biology, genetic engineering, bioprocessing, bioinformatics and life sciences.
ph | Public Health | 0.95 | Epidemiology, biostatistics, global health, health policy and health systems.
ir | International Relations | 0.9 | Global politics, diplomacy, security studies, international law and political economy.
mba | MBA | 1.6 | General management, strategy, leadership, corporate finance, marketing and entrepreneurship.
fin | Finance | 1.15 | Corporate finance, asset pricing, investments, financial econometrics and risk management.
ba | Business Analytics | 1.1 | Business data analytics, operations research, machine learning for business and decision science.
mgmt | Management | 1 | Organisational behaviour, strategy, international business, marketing and operations.
pp | Public Policy | 0.95 | Policy analysis, public economics, governance, evaluation methods and public management.
cv | Computer Vision | 1 | Image understanding, 3D vision, deep learning for vision, video analysis and perception.
nlp | Natural Language Processing | 1 | Language models, machine translation, speech, information extraction and computational linguistics.
ml | Machine Learning | 1 | Statistical learning theory, optimisation, probabilistic models, reinforcement learning and deep learning.
pe | Petroleum Engineering | 1 | Reservoir engineering, drilling, production engineering and energy transition technologies.
energy | Sustainable Energy Engineering | 0.95 | Renewable energy systems, power generation, energy storage, efficiency and energy policy.
cyber | Cybersecurity | 1 | Network security, cryptography, secure software, digital forensics and security management.
se | Software Engineering | 1 | Software architecture, requirements, testing, agile development and large-scale software systems.
cloud | Cloud Computing and DevOps | 1 | Cloud architecture, distributed systems, containers, infrastructure as code and DevOps practice.
hci | Human-Computer Interaction | 1 | User experience research, interaction design, usability, prototyping and accessible technology.
is | Information Systems | 0.95 | Enterprise systems, IT management, business process design, databases and digital transformation.
fintech | FinTech | 1.1 | Financial technology, blockchain, digital payments, algorithmic trading and data-driven finance.
"""
TEMPLATES = {
    key: ProgramTemplate(key, title, float(factor), description)
    for key, title, factor, description in (line.split(" | ") for line in TEMPLATE_TABLE.strip().splitlines())
}

KIND_PROGRAMS = {
    "tech": ["cs", "ai", "ds", "cyber", "se", "cloud", "ee", "me"],
    "comp": ["cs", "ai", "ds", "cyber", "is", "hci", "econ", "bio", "ph", "fin", "ba", "mgmt"],
    "biz": ["mba", "fin", "ba", "mgmt", "fintech", "is"],
    "bizpub": ["fin", "ba", "mgmt", "econ", "fintech"],  # business schools whose MBA is priced separately
    "social": ["ir", "econ", "pp", "fin"],
    "ai": ["ml", "cv", "nlp", "ai", "rob"],
    "energy": ["pe", "cs", "ee", "me", "ds", "cyber"],
}


@dataclass(frozen=True)
class University:
    name: str
    country: str
    website: str
    kind: str
    tier: int
    tuition: float
    currency: str
    ielts: float
    deadline: str = ""
    extra: tuple[str, ...] = ()


# name | country | website | kind | tier | yearly fee in local currency (0 = free) | currency | IELTS | deadline (- = country default) | extra programs
UNIVERSITY_TABLE = """
# Germany: most public universities charge no tuition; TUM and Baden-Wuerttemberg charge non-EU fees.
Technical University of Munich | DE | https://www.tum.de | tech | 1 | 10000 | EUR | 6.5 | - | rob
Ludwig-Maximilians-Universität München | DE | https://www.lmu.de | comp | 1 | 0 | EUR | 6.5 | -
RWTH Aachen University | DE | https://www.rwth-aachen.de | tech | 1 | 0 | EUR | 6.5 | - | rob
Heidelberg University | DE | https://www.uni-heidelberg.de | comp | 1 | 3000 | EUR | 6.5 | -
Karlsruhe Institute of Technology | DE | https://www.kit.edu | tech | 2 | 3000 | EUR | 6.5 | -
Technische Universität Berlin | DE | https://www.tu.berlin | tech | 2 | 0 | EUR | 6.5 | -
University of Stuttgart | DE | https://www.uni-stuttgart.de | tech | 2 | 3000 | EUR | 6.5 | -
TU Dresden | DE | https://tu-dresden.de | tech | 2 | 0 | EUR | 6.5 | -
University of Freiburg | DE | https://uni-freiburg.de | comp | 2 | 3000 | EUR | 6.5 | -
University of Mannheim | DE | https://www.uni-mannheim.de | bizpub | 2 | 3000 | EUR | 6.5 | -
Humboldt-Universität zu Berlin | DE | https://www.hu-berlin.de | comp | 2 | 0 | EUR | 6.5 | -
University of Bonn | DE | https://www.uni-bonn.de | comp | 2 | 0 | EUR | 6.5 | -
Universität Hamburg | DE | https://www.uni-hamburg.de | comp | 3 | 0 | EUR | 6.5 | -
Goethe University Frankfurt | DE | https://www.uni-frankfurt.de | comp | 3 | 0 | EUR | 6.5 | -
# Ireland
Trinity College Dublin | IE | https://www.tcd.ie | comp | 1 | 26000 | EUR | 6.5 | -
University College Dublin | IE | https://www.ucd.ie | comp | 1 | 27000 | EUR | 6.5 | - | ba
University of Galway | IE | https://www.universityofgalway.ie | comp | 3 | 20000 | EUR | 6.5 | -
University College Cork | IE | https://www.ucc.ie | comp | 3 | 20000 | EUR | 6.5 | -
Dublin City University | IE | https://www.dcu.ie | tech | 3 | 18000 | EUR | 6.5 | -
University of Limerick | IE | https://www.ul.ie | tech | 3 | 18000 | EUR | 6.5 | -
Maynooth University | IE | https://www.maynoothuniversity.ie | comp | 4 | 17000 | EUR | 6.5 | -
# Netherlands
University of Amsterdam | NL | https://www.uva.nl | comp | 1 | 20000 | EUR | 6.5 | - | ai
Delft University of Technology | NL | https://www.tudelft.nl | tech | 1 | 21000 | EUR | 6.5 | - | rob
Leiden University | NL | https://www.universiteitleiden.nl | comp | 2 | 21000 | EUR | 6.5 | -
Utrecht University | NL | https://www.uu.nl | comp | 2 | 21000 | EUR | 6.5 | -
Eindhoven University of Technology | NL | https://www.tue.nl | tech | 2 | 19000 | EUR | 6.5 | -
Erasmus University Rotterdam | NL | https://www.eur.nl | biz | 2 | 22000 | EUR | 6.5 | -
University of Groningen | NL | https://www.rug.nl | comp | 2 | 21000 | EUR | 6.5 | -
Wageningen University & Research | NL | https://www.wur.nl | comp | 2 | 21000 | EUR | 6 | -
Maastricht University | NL | https://www.maastrichtuniversity.nl | comp | 3 | 18000 | EUR | 6.5 | -
University of Twente | NL | https://www.utwente.nl | tech | 3 | 18000 | EUR | 6.5 | -
# Austria: public universities charge about EUR 1,450 per semester to non-EU students.
TU Wien | AT | https://www.tuwien.at | tech | 2 | 2900 | EUR | 6 | -
University of Vienna | AT | https://www.univie.ac.at | comp | 2 | 2900 | EUR | 6 | -
Graz University of Technology | AT | https://www.tugraz.at | tech | 3 | 2900 | EUR | 6 | -
University of Innsbruck | AT | https://www.uibk.ac.at | comp | 3 | 2900 | EUR | 6 | -
Johannes Kepler University Linz | AT | https://www.jku.at | tech | 3 | 2900 | EUR | 6 | -
Vienna University of Economics and Business | AT | https://www.wu.ac.at | bizpub | 2 | 2900 | EUR | 6.5 | -
# Poland
University of Warsaw | PL | https://www.uw.edu.pl | comp | 3 | 4000 | EUR | 6 | -
Warsaw University of Technology | PL | https://www.pw.edu.pl | tech | 3 | 4000 | EUR | 6 | -
Jagiellonian University | PL | https://www.uj.edu.pl | comp | 3 | 4000 | EUR | 6 | -
AGH University of Krakow | PL | https://www.agh.edu.pl | tech | 3 | 3500 | EUR | 6 | -
Wrocław University of Science and Technology | PL | https://pwr.edu.pl | tech | 4 | 3500 | EUR | 6 | -
Gdańsk University of Technology | PL | https://pg.edu.pl | tech | 4 | 3500 | EUR | 6 | -
Poznań University of Technology | PL | https://www.put.poznan.pl | tech | 4 | 3000 | EUR | 6 | -
Kozminski University | PL | https://www.kozminski.edu.pl | bizpub | 3 | 8000 | EUR | 6 | -
# Italy
Politecnico di Milano | IT | https://www.polimi.it | tech | 1 | 3900 | EUR | 6 | -
University of Bologna | IT | https://www.unibo.it | comp | 2 | 3000 | EUR | 6 | -
Sapienza University of Rome | IT | https://www.uniroma1.it | comp | 2 | 3000 | EUR | 6 | -
Politecnico di Torino | IT | https://www.polito.it | tech | 2 | 2600 | EUR | 6 | -
University of Padua | IT | https://www.unipd.it | comp | 2 | 2700 | EUR | 6 | -
University of Milan | IT | https://www.unimi.it | comp | 2 | 3000 | EUR | 6 | -
Bocconi University | IT | https://www.unibocconi.it | bizpub | 1 | 16000 | EUR | 6.5 | -
University of Trento | IT | https://www.unitn.it | comp | 3 | 2500 | EUR | 6 | -
# France: public universities charge about EUR 3,879/year to non-EU master's students.
Sorbonne University | FR | https://www.sorbonne-universite.fr | comp | 2 | 3879 | EUR | 6.5 | -
Université Paris-Saclay | FR | https://www.universite-paris-saclay.fr | comp | 1 | 3879 | EUR | 6.5 | - | ai
Université PSL | FR | https://psl.eu | comp | 1 | 3879 | EUR | 6.5 | -
Institut Polytechnique de Paris | FR | https://www.ip-paris.fr | tech | 1 | 12000 | EUR | 6.5 | -
Sciences Po | FR | https://www.sciencespo.fr | social | 2 | 19000 | EUR | 7 | -
HEC Paris | FR | https://www.hec.edu | biz | 1 | 50000 | EUR | 7 | -
Université Grenoble Alpes | FR | https://www.univ-grenoble-alpes.fr | tech | 2 | 3879 | EUR | 6.5 | -
Aix-Marseille University | FR | https://www.univ-amu.fr | comp | 3 | 3879 | EUR | 6.5 | -
University of Strasbourg | FR | https://www.unistra.fr | comp | 3 | 3879 | EUR | 6.5 | -
# Hungary
Budapest University of Technology and Economics | HU | https://www.bme.hu | tech | 3 | 7000 | EUR | 6 | -
Eötvös Loránd University | HU | https://www.elte.hu | comp | 3 | 6000 | EUR | 6 | -
University of Debrecen | HU | https://unideb.hu | comp | 3 | 7000 | EUR | 6 | -
University of Szeged | HU | https://u-szeged.hu | comp | 3 | 6500 | EUR | 6 | -
Corvinus University of Budapest | HU | https://www.uni-corvinus.hu | bizpub | 3 | 7000 | EUR | 6 | -
University of Pécs | HU | https://pte.hu | comp | 4 | 6000 | EUR | 5.5 | -
# Sweden: non-EU tuition, SEK per year.
KTH Royal Institute of Technology | SE | https://www.kth.se | tech | 1 | 170000 | SEK | 6.5 | - | rob
Lund University | SE | https://www.lu.se | comp | 1 | 165000 | SEK | 6.5 | -
Uppsala University | SE | https://www.uu.se | comp | 2 | 145000 | SEK | 6.5 | -
Chalmers University of Technology | SE | https://www.chalmers.se | tech | 1 | 160000 | SEK | 6.5 | -
Stockholm University | SE | https://www.su.se | comp | 2 | 140000 | SEK | 6.5 | -
Linköping University | SE | https://liu.se | tech | 2 | 140000 | SEK | 6.5 | -
University of Gothenburg | SE | https://www.gu.se | comp | 2 | 140000 | SEK | 6.5 | -
Stockholm School of Economics | SE | https://www.hhs.se | bizpub | 1 | 165000 | SEK | 7 | -
# Switzerland: CHF per year for international students.
ETH Zurich | CH | https://ethz.ch | tech | 1 | 4380 | CHF | 7 | 2026-12-15 | rob
EPFL | CH | https://www.epfl.ch | tech | 1 | 4380 | CHF | 7 | 2026-12-15 | rob
University of Zurich | CH | https://www.uzh.ch | comp | 1 | 1700 | CHF | 7 | -
University of Geneva | CH | https://www.unige.ch | comp | 2 | 1000 | CHF | 6.5 | -
University of Basel | CH | https://www.unibas.ch | comp | 2 | 1700 | CHF | 6.5 | -
University of Bern | CH | https://www.unibe.ch | comp | 2 | 1900 | CHF | 6.5 | -
University of Lausanne | CH | https://www.unil.ch | comp | 2 | 1160 | CHF | 6.5 | -
University of St. Gallen | CH | https://www.unisg.ch | bizpub | 1 | 7800 | CHF | 7 | -
# Singapore
National University of Singapore | SG | https://www.nus.edu.sg | comp | 1 | 50000 | SGD | 6.5 | - | ai
Nanyang Technological University | SG | https://www.ntu.edu.sg | tech | 1 | 45000 | SGD | 6.5 | -
Singapore Management University | SG | https://www.smu.edu.sg | biz | 2 | 55000 | SGD | 6.5 | -
Singapore University of Technology and Design | SG | https://www.sutd.edu.sg | tech | 2 | 50000 | SGD | 6.5 | -
# United Arab Emirates
Mohamed bin Zayed University of Artificial Intelligence | AE | https://mbzuai.ac.ae | ai | 1 | 0 | AED | 6.5 | 2027-01-15
Khalifa University | AE | https://www.ku.ac.ae | tech | 2 | 60000 | AED | 6.5 | -
United Arab Emirates University | AE | https://www.uaeu.ac.ae | comp | 3 | 50000 | AED | 6 | -
American University of Sharjah | AE | https://www.aus.edu | tech | 3 | 95000 | AED | 6.5 | -
University of Sharjah | AE | https://www.sharjah.ac.ae | comp | 3 | 60000 | AED | 6 | -
Abu Dhabi University | AE | https://www.adu.ac.ae | biz | 4 | 70000 | AED | 6 | -
Zayed University | AE | https://www.zu.ac.ae | comp | 4 | 60000 | AED | 6 | -
# Saudi Arabia: many graduate places are fully funded (tuition 0 here).
King Abdullah University of Science and Technology | SA | https://www.kaust.edu.sa | tech | 1 | 0 | SAR | 6.5 | 2027-01-15
King Fahd University of Petroleum and Minerals | SA | https://www.kfupm.edu.sa | energy | 2 | 0 | SAR | 6 | -
King Saud University | SA | https://ksu.edu.sa | comp | 3 | 0 | SAR | 6 | -
King Abdulaziz University | SA | https://www.kau.edu.sa | comp | 3 | 0 | SAR | 6 | -
Alfaisal University | SA | https://www.alfaisal.edu | comp | 3 | 80000 | SAR | 6.5 | -
Prince Sultan University | SA | https://www.psu.edu.sa | biz | 4 | 60000 | SAR | 6 | -
# Japan: national universities charge JPY 535,800/year (Science Tokyo JPY 635,400).
The University of Tokyo | JP | https://www.u-tokyo.ac.jp | comp | 1 | 535800 | JPY | 6.5 | - | ai
Kyoto University | JP | https://www.kyoto-u.ac.jp | comp | 1 | 535800 | JPY | 6.5 | -
Osaka University | JP | https://www.osaka-u.ac.jp | comp | 1 | 535800 | JPY | 6.5 | -
Institute of Science Tokyo | JP | https://www.isct.ac.jp | tech | 1 | 635400 | JPY | 6.5 | - | rob
Tohoku University | JP | https://www.tohoku.ac.jp | tech | 2 | 535800 | JPY | 6 | -
Nagoya University | JP | https://www.nagoya-u.ac.jp | tech | 2 | 535800 | JPY | 6 | -
Kyushu University | JP | https://www.kyushu-u.ac.jp | comp | 2 | 535800 | JPY | 6 | -
Hokkaido University | JP | https://www.hokudai.ac.jp | comp | 2 | 535800 | JPY | 6 | -
Keio University | JP | https://www.keio.ac.jp | biz | 2 | 1.5e+06 | JPY | 6.5 | -
Waseda University | JP | https://www.waseda.jp | comp | 2 | 1.4e+06 | JPY | 6.5 | -
# United Kingdom: one-year taught master's, overseas fee.
Imperial College London | GB | https://www.imperial.ac.uk | tech | 1 | 40000 | GBP | 7 | - | ai
University College London | GB | https://www.ucl.ac.uk | comp | 1 | 36000 | GBP | 7 | - | ml
University of Edinburgh | GB | https://www.ed.ac.uk | comp | 1 | 37000 | GBP | 6.5 | - | ai
London School of Economics and Political Science | GB | https://www.lse.ac.uk | social | 1 | 35000 | GBP | 7 | - | ds
University of Manchester | GB | https://www.manchester.ac.uk | comp | 2 | 32000 | GBP | 6.5 | -
King's College London | GB | https://www.kcl.ac.uk | comp | 2 | 33000 | GBP | 7 | -
University of Warwick | GB | https://warwick.ac.uk | comp | 2 | 34000 | GBP | 6.5 | -
University of Bristol | GB | https://www.bristol.ac.uk | comp | 2 | 31000 | GBP | 6.5 | -
University of Glasgow | GB | https://www.gla.ac.uk | comp | 2 | 30000 | GBP | 6.5 | -
University of Leeds | GB | https://www.leeds.ac.uk | comp | 3 | 30000 | GBP | 6.5 | -
University of Southampton | GB | https://www.southampton.ac.uk | tech | 3 | 29000 | GBP | 6.5 | -
University of Birmingham | GB | https://www.birmingham.ac.uk | comp | 3 | 29000 | GBP | 6.5 | -
University of Sheffield | GB | https://www.sheffield.ac.uk | comp | 3 | 28000 | GBP | 6.5 | -
# Canada
University of Toronto | CA | https://www.utoronto.ca | comp | 1 | 60000 | CAD | 7 | - | ai
University of British Columbia | CA | https://www.ubc.ca | comp | 1 | 50000 | CAD | 6.5 | -
McGill University | CA | https://www.mcgill.ca | comp | 1 | 30000 | CAD | 6.5 | -
University of Waterloo | CA | https://uwaterloo.ca | tech | 1 | 45000 | CAD | 7 | -
University of Alberta | CA | https://www.ualberta.ca | comp | 2 | 30000 | CAD | 6.5 | - | ai
McMaster University | CA | https://www.mcmaster.ca | comp | 2 | 35000 | CAD | 6.5 | -
Université de Montréal | CA | https://www.umontreal.ca | comp | 2 | 28000 | CAD | 6.5 | - | ai
University of Calgary | CA | https://www.ucalgary.ca | tech | 2 | 25000 | CAD | 6.5 | -
Simon Fraser University | CA | https://www.sfu.ca | comp | 3 | 30000 | CAD | 6.5 | -
Western University | CA | https://www.uwo.ca | comp | 3 | 35000 | CAD | 6.5 | -
# Australia
The University of Melbourne | AU | https://www.unimelb.edu.au | comp | 1 | 52000 | AUD | 6.5 | -
Australian National University | AU | https://www.anu.edu.au | comp | 1 | 50000 | AUD | 6.5 | -
The University of Sydney | AU | https://www.sydney.edu.au | comp | 1 | 55000 | AUD | 6.5 | -
UNSW Sydney | AU | https://www.unsw.edu.au | tech | 1 | 52000 | AUD | 6.5 | -
The University of Queensland | AU | https://www.uq.edu.au | comp | 1 | 50000 | AUD | 6.5 | -
Monash University | AU | https://www.monash.edu | comp | 1 | 50000 | AUD | 6.5 | -
University of Adelaide | AU | https://www.adelaide.edu.au | comp | 2 | 48000 | AUD | 6.5 | -
The University of Western Australia | AU | https://www.uwa.edu.au | comp | 2 | 46000 | AUD | 6.5 | -
RMIT University | AU | https://www.rmit.edu.au | tech | 3 | 42000 | AUD | 6.5 | -
University of Technology Sydney | AU | https://www.uts.edu.au | tech | 3 | 45000 | AUD | 6.5 | -
# United States: tuition per year for international graduate students.
Massachusetts Institute of Technology | US | https://www.mit.edu | tech | 1 | 62000 | USD | 7 | 2026-12-15 | rob
Stanford University | US | https://www.stanford.edu | comp | 1 | 64000 | USD | 7 | 2026-12-15 | ai
Carnegie Mellon University | US | https://www.cmu.edu | tech | 1 | 55000 | USD | 7 | 2026-12-15 | rob ml
University of California, Berkeley | US | https://www.berkeley.edu | comp | 1 | 45000 | USD | 7 | 2026-12-15
Columbia University | US | https://www.columbia.edu | comp | 1 | 65000 | USD | 7 | - | mba
Georgia Institute of Technology | US | https://www.gatech.edu | tech | 1 | 32000 | USD | 7 | - | rob
University of Illinois Urbana-Champaign | US | https://illinois.edu | tech | 1 | 38000 | USD | 6.5 | -
University of Michigan | US | https://umich.edu | comp | 1 | 55000 | USD | 7 | - | rob
University of Texas at Austin | US | https://www.utexas.edu | comp | 1 | 40000 | USD | 6.5 | -
University of Washington | US | https://www.washington.edu | comp | 1 | 35000 | USD | 7 | -
Purdue University | US | https://www.purdue.edu | tech | 2 | 30000 | USD | 6.5 | -
Northeastern University | US | https://www.northeastern.edu | comp | 2 | 45000 | USD | 6.5 | -
Arizona State University | US | https://www.asu.edu | tech | 3 | 30000 | USD | 6.5 | 2027-02-01
# New Zealand: international postgraduate tuition, NZD per year.
University of Auckland | NZ | https://www.auckland.ac.nz | comp | 1 | 50000 | NZD | 6.5 | - | rob
University of Otago | NZ | https://www.otago.ac.nz | comp | 2 | 42000 | NZD | 6.5 | -
Victoria University of Wellington | NZ | https://www.wgtn.ac.nz | comp | 2 | 42000 | NZD | 6.5 | -
University of Canterbury | NZ | https://www.canterbury.ac.nz | tech | 2 | 44000 | NZD | 6.5 | -
Massey University | NZ | https://www.massey.ac.nz | comp | 3 | 38000 | NZD | 6.5 | -
Auckland University of Technology | NZ | https://www.aut.ac.nz | tech | 3 | 40000 | NZD | 6.5 | -
University of Waikato | NZ | https://www.waikato.ac.nz | comp | 3 | 38000 | NZD | 6 | -
# South Korea: graduate tuition, KRW per year (many international students receive waivers).
Seoul National University | KR | https://www.snu.ac.kr | comp | 1 | 1e+07 | KRW | 6.5 | -
Korea Advanced Institute of Science and Technology | KR | https://www.kaist.ac.kr | tech | 1 | 8e+06 | KRW | 6.5 | - | rob
Pohang University of Science and Technology | KR | https://www.postech.ac.kr | tech | 1 | 8e+06 | KRW | 6.5 | -
Korea University | KR | https://www.korea.ac.kr | comp | 2 | 1.2e+07 | KRW | 6.5 | -
Yonsei University | KR | https://www.yonsei.ac.kr | comp | 2 | 1.2e+07 | KRW | 6.5 | -
Sungkyunkwan University | KR | https://www.skku.edu | tech | 2 | 1.1e+07 | KRW | 6 | -
Hanyang University | KR | https://www.hanyang.ac.kr | tech | 3 | 1.1e+07 | KRW | 6 | -
KAIST College of Business | KR | https://business.kaist.ac.kr | biz | 2 | 3e+07 | KRW | 6.5 | -
"""


def _parse_universities(table: str) -> list[University]:
    universities = []
    for line in table.strip().splitlines():
        if line.startswith("#"):
            continue
        name, cc, site, kind, tier, fee, cur, ielts, deadline, extra = (line.split(" | ") + [""])[:10]
        numbers = int(tier), float(fee), cur, float(ielts)
        universities.append(University(name, cc, site, kind, *numbers, deadline.strip("-"), tuple(extra.split())))
    return universities


UNIVERSITIES = _parse_universities(UNIVERSITY_TABLE)


def program_title(country: str, template: ProgramTemplate) -> str:
    if template.key == "mba":
        return "MBA"
    return f"{'MS' if country == 'US' else 'MSc'} {template.title}"


# extra specialist programs at research-intensive universities, by (kind, max tier)
TIER_EXTRAS = {
    ("tech", 1): ("cv", "nlp", "rob"),
    ("tech", 2): ("energy", "rob"),
    ("comp", 1): ("cv", "nlp", "ir", "pp", "fintech"),
    ("comp", 2): ("ir", "pp"),
}


def program_keys(uni: University) -> list[str]:
    keys = [*KIND_PROGRAMS[uni.kind], *uni.extra]
    for (kind, max_tier), extra in TIER_EXTRAS.items():
        if uni.kind == kind and uni.tier <= max_tier:
            keys.extend(extra)
    return list(dict.fromkeys(keys))


def build_rows() -> list[dict[str, str]]:
    rows = []
    for uni in UNIVERSITIES:
        for key in program_keys(uni):
            t = TEMPLATES[key]
            tuition = round(uni.tuition * t.factor, -1) if uni.tuition else 0
            gpa = TIER_GPA[uni.tier] + (0.1 if key in {"mba", "ai", "ml"} and uni.tier <= 2 else 0.0)
            ielts = uni.ielts + (0.5 if key == "mba" and uni.ielts < 7.0 else 0.0)
            values = [
                uni.name, uni.country, program_title(uni.country, t), "master", f"{tuition:g}", uni.currency, "year",
                f"{min(ielts, 9.0):g}", f"{min(gpa, 4.0):.1f}", "4", "", uni.deadline or COUNTRY_DEADLINE[uni.country],
                uni.website, f"{t.description} {APPROX_NOTE}", "curated",
            ]
            rows.append(dict(zip(CURATED_COLUMNS, values, strict=True)))
    return rows


def write_curated_csv(path: Path = CURATED_CSV) -> int:
    rows = build_rows()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CURATED_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def ensure_curated_csv(path: Path = CURATED_CSV) -> None:
    if not path.exists():
        print(f"Created curated catalog with {write_curated_csv(path)} programs -> {path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the offline curated program catalog CSV.")
    parser.add_argument("--output", type=Path, default=CURATED_CSV)
    args = parser.parse_args(argv)
    count = write_curated_csv(args.output)
    countries = len({u.country for u in UNIVERSITIES})
    print(f"Wrote {count} programs from {len(UNIVERSITIES)} universities in {countries} countries -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
