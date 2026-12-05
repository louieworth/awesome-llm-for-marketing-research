# Data collection: Consumer Simulation (Category 1)

The list is built by one pipeline that serves all three categories: a scripted search, keyword and topical filters, screening by language-model agents against written criteria, scripted inclusion rules, and a final decision by the maintainer. This document describes the pipeline and the rules that place a paper in Category 1. The settings are in `scripts/scan_config.json`, the screening criteria in `scan/criteria.md`, and the placement rules in `docs/curation-rules.md`.

## 1. Sources and time window

The search covers work released from 1 December 2022, the month ChatGPT was released.

| Source | How it is searched |
|---|---|
| arXiv | The arXiv API, in 15 categories: cs.CL, cs.AI, cs.HC, cs.CY, cs.IR, cs.LG, cs.MA, cs.SI, cs.GT, econ.GN, econ.EM, econ.TH, stat.AP, stat.ME and q-fin.GN. The query requires a language-model term and a domain term (section 2) in the abstract and selects records by first-submission date. |
| SSRN | Crossref, DOI prefix 10.2139, by the date the DOI was created. |
| Journals | Crossref, by ISSN, for 45 journals (below). |

The 45 journals fall into three groups:

- **UTD 24 (24 journals):** Marketing Science, Journal of Marketing Research, Journal of Marketing, Journal of Consumer Research, Management Science, Information Systems Research, MIS Quarterly, INFORMS Journal on Computing, Operations Research, Manufacturing & Service Operations Management, Production and Operations Management, Journal of Operations Management, Organization Science, Strategic Management Journal, Academy of Management Journal, Academy of Management Review, Administrative Science Quarterly, Journal of International Business Studies, The Accounting Review, Journal of Accounting and Economics, Journal of Accounting Research, Journal of Finance, Journal of Financial Economics and Review of Financial Studies.
- **Other marketing journals (14):** Journal of Consumer Psychology, Quantitative Marketing and Economics, International Journal of Research in Marketing, Journal of the Academy of Marketing Science, Journal of Retailing, Journal of Advertising, Journal of Advertising Research, Journal of Interactive Marketing, Psychology & Marketing, Journal of Service Research, Marketing Letters, European Journal of Marketing, Journal of Retailing and Consumer Services and Journal of Marketing Analytics.
- **Flagship multidisciplinary journals (7):** Nature, Science, PNAS, PNAS Nexus, Nature Human Behaviour, Nature Computational Science and Nature Machine Intelligence.

The search runs in two modes:

- **Full-window search** over the whole period. SSRN is too large to retrieve in full over several years, so this mode runs 20 relevance-ranked Crossref queries on each quarter of the window and keeps the top 250 results per query and quarter. The queries combine a language-model term with a topic, for example "LLM survey respondents simulation", "synthetic respondents language model", "silicon samples LLM", "digital twin consumer language model", "LLM conjoint willingness to pay", "LLM simulate human subjects", "LLM public opinion survey", "LLM human surrogates" and "LLM persona simulation".
- **Weekly update.** A scheduled job searches the period since the previous scan, starting two days before it (at least 9 and at most 35 days), and takes every SSRN record in that period.

**Missing abstracts.** Crossref lacks abstracts for many SSRN records and for some publishers. For the journals affected, abstracts are filled by DOI from OpenAlex and then Semantic Scholar before the keyword filter. For SSRN records that pass the filters, the same DOI lookup is followed by an OpenAlex title search for another version of the same work (same normalized title and a shared author surname).

## 2. Keyword filter

A record is kept only if its title or abstract names a language model. The pattern accepts "large language model(s)", "language model(s)", "LLM(s)", GPT model names (GPT-4, GPT-4o and others), "ChatGPT", "Claude", "Gemini", "Llama", "language model agent(s)", "generative agent(s)", "generative AI", "GenAI", "foundation model(s)" and "transformer(s)". Transformers count as LLMs when they are a core component of the method, for example transformers trained on customer journeys or consumption sequences.

arXiv and SSRN records, and articles in the 7 flagship journals, must also contain one of 61 domain terms. Articles in the UTD 24 and the other marketing journals are exempt. The domain terms are:

- **Marketing:** marketing, consumer(s), customer(s), advertising, advertisement, brand(s), conjoint, willingness to pay, pricing, market research, discrete choice, choice model, purchase, persuasion, personalization, personalized content, e-commerce, demand estimation, A/B test, online experiment, product reviews, recommender.
- **Simulation of people:** synthetic respondents, synthetic participants, silicon sample(s), digital twin(s), persona(s), homo silicus, simulate human, human behavior simulation, human subjects, human participants, human respondents, human surrogate(s), human decisions, economic agents.
- **Surveys and named human-response data:** survey responses, survey respondents, survey research, survey question(s), opinion survey(s), public opinion, OpinionQA, Twin-2K-500, World Values Survey, General Social Survey, ANES, American National Election, Pew, American Trends Panel, European Social Survey, Many Labs.

## 3. Topical gate (full-window search only)

The full-window search returns thousands of keyword matches, so arXiv records, SSRN records and flagship-journal articles must also pass a topical gate before screening. Articles in the UTD 24 and the other marketing journals are exempt. A record passes if any of these holds:

1. It names a public human-response dataset: OpinionQA, Twin-2K-500, the World Values Survey, the General Social Survey, the American National Election Studies, the Pew American Trends Panel or Pew Research, the European Social Survey, or Many Labs.
2. It uses a strong human-simulation term: digital twin(s); synthetic respondents, participants, samples, subjects or panels; silicon samples, subjects or participants; homo silicus; human surrogate(s) or surrogates for human participants or respondents; human participants, subjects or respondents; survey responses or respondents; public opinion; opinion poll(s); or replication of human, psychology, social-science or experimental results.
3. It pairs a general simulation term (simulation, surrogate, persona, respondents, replication, digital twin, synthetic or silicon samples, human subjects or participants, survey responses) with a consumer term (consumer, customer, shopper, marketing, purchase, brand, willingness to pay, conjoint, product, market research, advertising, pricing, preference, e-commerce or choice).
4. Its title contains a core marketing term (marketing, advertising, conjoint, willingness to pay, market research, brand, consumer, consumer behavior, A/B test or bandit), or its abstract contains two different ones.

The weekly update skips this gate, because its volume is small.

## 4. Merging, deduplication and the screening queue

Records of the same work from arXiv, SSRN and a journal are merged by normalized title, and the published version leads. A record is dropped if its DOI, arXiv or SSRN identifier, or normalized title matches a paper already in the list or a record screened in any earlier scan, so each work is screened once.

Each scan screens at most 80 records. Records are ranked by a pre-screening score: a domain term counts 3 in the title and 1 in the abstract, each of 16 strong terms, such as "synthetic respondents", "digital twin" or "conjoint", adds 2, a journal article adds 5, and a language-model term in the title adds 2. Records beyond the cap are stored and screened first in the next scan.

## 5. Screening

A language-model screening agent reads each title and abstract against `scan/criteria.md` and `docs/curation-rules.md`. It decides include, uncertain or exclude, gives a reason, may flag a paper as exceptionally valuable ("notable"), and assigns one of three tracks. Two tracks lead to Category 1:

- **Track A, consumer simulation.** An LLM simulates consumers or customers in a marketing setting: preferences, choice, conjoint and willingness to pay; purchase intent, product or concept evaluation and brand perception; responses to advertising or prices; market research surveys and customer interviews. Forms include digital twins, synthetic respondents, silicon samples and personas. Persona generation also belongs here: a paper in which an LLM builds customer or consumer personas from purchase histories, reviews, comments or survey data is track A, even when the personas then feed a recommender or a segmentation. Simulation methods, validity tests and limitation studies all count, with public or private data. A public human-response dataset counts only when the simulated outcomes are consumer or marketing outcomes.
- **Track B, human simulation outside marketing.** An LLM stands in for people, and the paper compares the simulation with human data or examines its validity: survey and opinion-poll responses (GSS, ANES, WVS, Pew, OpinionQA, census items); psychology, social-science and economic-game experiments and their replication; cultural or moral values, norms, well-being and personality measured against human data; general behavior-simulation benchmarks; and digital twins of individuals. No marketing setting is needed, but the paper must clear the bar in section 8. Track B excludes value-alignment papers that steer the model rather than stand in for people, machine-learning papers on synthetic training data or model collapse, statistics methods that simulate no one, persona collections built only as training data, and papers that study an LLM as a product or market.

Track C (marketing methods) leads to Categories 2 and 3.

A marketing setting must be part of the research question, the data or the evaluation. Naming marketing as one possible application does not count, and neither does the venue. A paper with neither a marketing setting nor LLM simulation of people is excluded. Three kinds of paper are excluded at every tier: papers that study an LLM only as a product or market; general agent, tool-use, reinforcement-learning or recommender engineering without commercial data or a marketing outcome; and papers that carry a generative-AI label without substantive LLM use.

"Uncertain" means in scope but with the LLM's role or the track unclear. A record with no abstract after all fill attempts is marked uncertain and flagged for the maintainer, unless its title alone puts it out of scope.

## 6. Classification

A second agent places each paper in a subsection, following `docs/curation-rules.md` and the placement of similar papers already in the list:

- **1.1 Capabilities and Opportunities:** demonstrations and use cases.
- **1.2 Validity and Limitations:** behavioral, group, statistical and causal validity studies, and validity-centered reviews.
- **1.3 Methods and Improvements:** only papers whose central contribution is an explicit methodological innovation, such as a new estimator, calibration objective, algorithm, probabilistic model, response-measurement procedure or computational evaluation method, with supporting derivation or validation. Comparing models, prompts, interviews, data depth or reasoning settings does not qualify; such papers go to 1.1 or 1.2. A new persona-generation method goes in 1.3; a comparison of LLMs or prompts for building personas goes in 1.1.
- **1.4 Benchmarks and Datasets:** the original dataset paper, with a one-line description of the data (type, scale, human or synthetic) and a link to the data. A dataset paper keeps its thematic entry and is also listed here.

## 7. Verification

A third agent verifies each citation against Crossref, arXiv and the publisher's or SSRN landing page: title, author order, venue, date, link, and whether a published version exists (the published version is cited when there is one). It also records each author's affiliation, from the first page of the arXiv HTML version, from publisher pages, and for SSRN papers from university and faculty pages found by web search. A script then counts the pages of each arXiv preprint that passed screening.

## 8. Inclusion rules

A script applies these rules after verification, using the verified venue, citation count and affiliations.

- **Length.** An arXiv preprint needs at least 20 pages, references and appendices included, or 8 pages on the industry-experiment route below. Journal articles and SSRN working papers are exempt.
- **Journal.** A journal article passes if the journal is in the UTD 24, is a marketing journal (marketing, consumer research, advertising, retailing or services), or is a flagship multidisciplinary journal (Nature, Science, PNAS, PNAS Nexus or a Nature-branded research journal; npj, Communications and Scientific Reports journals do not count). An article in any other journal needs at least 100 citations or 50 a year. General business journals such as the Journal of Business Research are left to the maintainer.
- **Track B bar.** A track B paper must be published in a peer-reviewed venue (a journal, or the main proceedings or Findings of a major conference; workshops and companion proceedings do not count), have at least 100 citations or 50 a year, or have a business-school author.
- **Tiers, for track A.**
  - Tier 1: an article in a UTD 24 journal passes regardless of affiliation.
  - Tier 2: any other paper passes with at least one business-school author. If the affiliations cannot be determined, the paper is marked uncertain.
  - Tier 3: a paper without a business-school author passes only if it has at least 100 citations or 50 a year, carries the notable flag with a stated reason, or is a main-track paper at a top computer-science venue (ACL, EMNLP, NAACL, NeurIPS, ICML, ICLR, COLM, KDD, The Web Conference, SIGIR, WSDM, CHI, UIST, AAAI, IJCAI, CVPR, ICCV, ECCV, ACM Multimedia or ACM EC). Findings, workshops, industry tracks, companion proceedings, demos and extended abstracts are not main track. Recommender and ad-delivery systems do not get the venue route (see Category 3); persona-generation papers are not delivery papers.
  - Tier 3, industry-experiment route: a paper with at least one company author also passes, at any venue, if its simulated consumers are checked against the measured outcomes of real A/B tests or field experiments, such as Amazon and Shopify work on simulating A/B tests before launch. Comparisons with browsing, click or purchase logs alone do not count, and recommender or ad-delivery papers stay out.
- **Business school.** The term is used broadly. It covers business schools and their departments, economics departments and schools of economics, statistics departments (including biostatistics and combined mathematics-and-statistics or statistics-and-data-science departments), and operations research, industrial engineering and management science departments. Computer science, standalone data science, psychology, sociology, political science, communication, education and public health departments do not count, and neither do corporate research labs. The department or appointment is judged, not the university.

## 9. Review and entry

Each scan opens a GitHub pull request that lists the proposed and uncertain papers with a checkbox, the subsection, the venue and date, a short reason and flags (⚠️ for items to confirm, 🏫 for a business-school author). Excluded records and their reasons are kept in a details file. The maintainer ticks the papers to include and may change a subsection number.

A second script then writes the ticked papers into the README in the format of `docs/curation-rules.md`: author, quoted title, verified venue or arXiv/SSRN identifier, YYYY-MM date and a link. Dates are the first online journal publication month, or else the conference month or the first posting month of the preprint. Within each subsection, published journal and conference papers come first and unpublished papers (preprints, working papers, forthcoming papers without an online date) after them, each group from oldest to newest. The script updates the category counts and records unticked papers as rejected, so the search never proposes them again. The maintainer checks the changes and merges them.
