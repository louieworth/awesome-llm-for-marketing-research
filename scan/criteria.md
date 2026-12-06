# Scan inclusion criteria

This file sets the standard for papers the automatic scan proposes. It is **narrower** than `docs/curation-rules.md`, and both apply; placement and citation format follow `docs/curation-rules.md`. Changes here take effect on the next scan.

In this file, LLM includes transformer models, such as customer-journey, consumption-sequence or market-basket transformers trained on marketing data, encoder models such as BERT, vision-language models such as CLIP, and pretrained text or image embeddings that are core inputs to a marketing model. Visual generative AI with a marketing setting (diffusion or text-to-image models, or image generators steered by text through CLIP) is in scope as well, as `docs/curation-rules.md` describes. Convolutional networks, VAEs or GANs used alone are not.

## Scope: the marketing gate, or the human-simulation bar

Propose a paper only if it passes the **marketing gate** (tracks A and C), or if it is human-simulation research that clears the **bar** under track B.

### The marketing gate (tracks A and C)

A **marketing setting** must be part of the paper's research question, its data or its evaluation. A marketing setting means at least one of:

- consumers or customers choosing, buying, rating or reacting to products, brands or services;
- preferences, choice, conjoint, willingness to pay, pricing or demand;
- advertising, promotions, marketing content or persuasion aimed at customers;
- engagement with marketing or media content, such as headline clicks and headline A/B tests, video views, thumbnails or influencer videos;
- product, logo or packaging design, including design contests;
- sales force hiring and personal selling;
- market research: consumer surveys, concept or product tests, customer interviews, perceptual maps, segmentation;
- recommendation, personalization, search or customer data in a commercial setting.

These do **not** pass the gate on their own:

- general social-science, political, psychological or economic-game simulation, such as public opinion polls, GSS, ANES, WVS or Pew items, values, moral judgments, norms, well-being, ultimatum or 11–20 games (these can still qualify under track B);
- general LLM methods, persona collections or agents with no marketing task and no simulation of people;
- naming marketing as one possible application;
- the venue: a UTD 24 journal does not make a paper a marketing paper.

If the abstract shows neither a marketing setting nor LLM simulation of people, **exclude** the paper. Do not mark it uncertain.

### The human-simulation bar (track B)

Papers in which LLMs simulate people without a marketing setting are treated as digital-twin research and are in scope, but only if they clear a bar. The paper must:

- be published in a peer-reviewed venue: a journal, or the main proceedings or Findings of a major conference (workshops, companion proceedings and proceedings series do not count), **or**
- be highly cited: at least 100 citations, or at least 50 a year (`influence` in `scripts/scan_config.json`), **or**
- have at least one business-school author in the broad sense defined under "What counts as a business school" below, which includes economics, statistics and operations research departments. This catches new digital-twin and LLM-as-human-surrogate work by marketing, information-systems, economics and statistics researchers before it is published or cited.

Unpublished preprints and working papers below the citation bar and without a business-school author are excluded, however relevant they look. `scripts/build_proposals.py` applies the bar after citation verification, using the verified venue, the citation count and the verified affiliations. The bar replaces the business-school author tiers for track B; the length rule still applies.

## Length

An arXiv preprint needs at least **20 pages** in its full PDF, references and appendices included (`min_pages` in `scripts/scan_config.json`). `scripts/page_count.py` counts the pages after screening, and arXiv papers below the minimum are excluded automatically. Published journal articles, SSRN working papers and working papers hosted on an author's or school's site are exempt. Papers on the industry-experiment route (tier 3 below) need at least **8 pages** (`min_pages.industry_experiment`), because company teams usually post conference-length papers.

## Journals

Review capacity is limited, so a published journal article must also clear a venue rule, whatever its track or tier. It passes if the journal is:

- a UTD 24 journal (`journal_sets.utd24` in `scripts/scan_config.json`);
- a marketing journal: marketing, consumer research, advertising, retailing or services, such as IJRM, JAMS, JCP, Journal of Retailing, JRCS, Journal of Advertising, JAR, JIM, Psychology & Marketing, JSR, QME, Marketing Letters or EJM;
- a flagship multidisciplinary journal: Nature, Science, PNAS, PNAS Nexus, or a Nature-branded research journal such as Nature Human Behaviour, Nature Computational Science or Nature Machine Intelligence. npj, Communications and Scientific Reports journals do not count;
- a leading economics journal: American Economic Review, Econometrica, Journal of Political Economy, Quarterly Journal of Economics, Review of Economic Studies or RAND Journal of Economics (`journal_rule.economics`).

An article in any other journal needs at least 100 citations or 50 a year (`influence` in `scan_config.json`); otherwise it is excluded, even with a business-school author. General business journals such as the Journal of Business Research are marked uncertain and decided case by case. The maintainer may keep a clearly important exception. `scripts/build_proposals.py` applies this rule after citation verification (`journal_rule` in `scan_config.json`). Conference papers, SSRN working papers and arXiv preprints are not affected.

## Tracks

### A. `consumer_simulation`: consumer digital twins and consumer simulation → category 1

LLMs simulate consumers or customers in a marketing setting, for example:

- preferences, choice, conjoint, willingness to pay;
- purchase intent, product or concept evaluation, brand perception;
- responses to advertising or prices;
- market research surveys and customer interviews.

Forms include digital twins, synthetic respondents, silicon samples and personas. Persona generation counts here too: an LLM that builds customer or consumer personas from purchase histories, reviews, comments or survey data is track A even when the personas then feed a recommender or a segmentation. Simulation methods, validity tests and limitation studies all count, with public or private data. A public human-response dataset counts only when the simulated outcomes are consumer or marketing outcomes, such as the pricing and product questions in Twin-2K-500.

### C. `marketing_method`: marketing content generation and analysis, or model augmentation → categories 2 and 3

Meets the `docs/curation-rules.md` requirements for category 2 or category 3, with a marketing task in the data or the evaluation:

- category 2, content generation and content analysis: LLMs that create or personalize marketing content, or that analyze marketing or consumer-generated content to produce insight (customer needs, emotions or sentiment, review attributes, topics, engagement drivers, and hypotheses generated from text such as headlines);
- category 3, model and algorithm augmentation: the LLM enhances an existing marketing model or algorithm (choice, demand, conjoint or pricing models, recommenders, ad targeting, bidding or keyword algorithms, bandits, inference with LLM outputs), or is a measurement instrument whose output feeds such a model.

For LLM labeling or measurement, the purpose decides: a general measurement tool feeding downstream models is category 3; insight as the end goal is category 2. A paper that fits neither category is excluded.

### B. `human_simulation`: LLM simulation of people outside marketing → category 1, with the bar

LLMs simulate people, and the paper compares the simulation with human data or examines whether it is valid. No marketing setting is needed, but the bar above is. For example:

- survey and opinion-poll responses, such as GSS, ANES, WVS, Pew, OpinionQA or census items;
- psychology, social-science and economic-game experiments, and their replication;
- cultural or moral values, norms, well-being and personality, measured against human data;
- general human-behavior simulation benchmarks, and digital twins of individuals.

Not track B: value-alignment papers whose aim is to align or steer the model itself rather than to stand in for people, general machine-learning papers such as model collapse or training on synthetic data, statistics methods that do not simulate people, persona collections built only as training data, and papers that study LLMs as a market or product.

## Tiers: where the paper comes from and who wrote it

Tiers apply to tracks A and C, and every tier requires the marketing gate. Track B uses the bar above instead of the tiers.

- **Tier 1, UTD 24 journals** (listed under `journal_sets.utd24` in `scripts/scan_config.json`): propose regardless of author affiliation.
- **Tier 2, other sources** (arXiv, SSRN, conferences, other journals): at least one author must be from a business school, in the broad sense defined below (economics, statistics and operations research departments count).
  - Confirmed business-school author: propose.
  - Confirmed none: go to tier 3.
  - Cannot tell: mark uncertain and list the affiliations found.
- **Tier 3, no business-school author** (often CS or NLP work): the marketing gate still applies, so a CS paper needs a real marketing setting. Propose only if one of these holds:
  - the paper has at least 100 citations or at least 50 a year (set under `influence` in `scan_config.json`);
  - the screener flags it as exceptionally valuable and says why;
  - it is a main-track paper at a top computer-science venue (`cs_venues` in `scan_config.json`: ACL, EMNLP, NAACL, NeurIPS, ICML, ICLR, COLM, KDD, The Web Conference, SIGIR, WSDM, CHI, UIST, AAAI, IJCAI, CVPR, ICCV, ECCV, ACM Multimedia and ACM EC) and is not a recommender or ad-delivery paper. Findings, workshops, industry tracks, companion proceedings, demos and extended abstracts are not main track;
  - it is a track A paper with at least one company author (`industry` from the citation-verifier) whose simulated consumers are checked against the measured outcomes of real A/B tests or field experiments (`experiment_validation` from the screener), and it is not a recommender or ad-delivery paper. Any venue counts on this route, including industry tracks, workshops and arXiv.

  Recommender and ad-delivery papers do not get the venue route: the CS literature has many of them, mostly industrial engineering, so only highly cited or flagged ones are proposed. They are papers whose main contribution is a system that decides which items or ads users see or how ads are bought: recommendation, ranking, retrieval, click-through prediction, auto-bidding, budget allocation and campaign performance forecasting. Ad creative generation, ad content analysis and customer personas are not delivery papers.

  The industry-experiment route admits company work that tests LLM consumers against the company's own experiments, such as Amazon and Shopify papers on simulating A/B tests before running them. It is narrow on purpose. Comparing simulated users with logs of browsing, clicks or purchases does not count, since nearly every industrial user simulator does that; the check must be against the treatment effects of experiments run with real customers. The route is for track A only, and recommender or ad-delivery papers stay out even when they report A/B tests.

## Decisions

- `include`: clearly passes the marketing gate and fits track A or C, or clearly fits track B (the bar is applied later, by script).
- `uncertain`: in scope, but the abstract leaves the LLM's role or the track unclear. Never use uncertain because the marketing setting is unclear: a paper without one is track B if it simulates people, and excluded otherwise.
- `exclude`: everything else.

A candidate with no abstract, after the fetch script has tried Crossref, OpenAlex, Semantic Scholar and an OpenAlex search for another version of the same work, is `uncertain` and flagged ⚠️ so the maintainer can judge it from the link. It is excluded on its title alone only when the title clearly puts it out of scope: an unrelated field, or a case on the "Always exclude" list below. An unclear LLM role is never a reason to exclude a paper without an abstract.

Expect a handful of proposals a week at most. A week with none is normal.

## What counts as a business school

"Business-school author" is used broadly here. Besides business schools, it covers economics, statistics and operations research departments, whose methods work (sample-size and inference questions for synthetic data, demand and choice models, experimentation) feeds marketing research directly. Judge the department or appointment, not the university.

**Counts:**

- business schools and schools of management;
- marketing, operations, information systems, strategy, finance and accounting departments inside a business school;
- economics departments and schools of economics, such as the Toulouse School of Economics and the New Economic School, and economists in combined social-science divisions, such as Caltech's Division of the Humanities and Social Sciences;
- statistics departments, including biostatistics and combined departments such as mathematics and statistics, or statistics and data science;
- operations research, industrial engineering and management science departments, such as Columbia IEOR, Cornell ORIE, Stanford MS&E and Michigan IOE;
- for example Wharton, Booth, Kellogg, HBS, Stern, Columbia Business School, MIT Sloan, Rotman, Ivey, INSEAD, LBS, HKUST Business School, CKGSB, Peking University Guanghua and Tsinghua SEM.

**Does not count:**

- computer science, standalone data science, psychology, sociology, political science, communication, education and public health departments;
- mixed schools, such as a school of economic, political and policy sciences, unless the author's own program is economics;
- research-methods departments without statistics in their name, such as LSE's Department of Methodology;
- corporate research labs, such as Google, Meta, Alibaba and Kuaishou. Company authors matter only for the industry-experiment route in tier 3.

## Always exclude (all tiers, including UTD 24)

- Papers that treat an LLM only as the product or market being studied, such as pricing theory for LLM platforms or audits of brand exposure in LLM answers. These neither simulate consumers with an LLM nor use one as part of a marketing method.
- General agent, tool-use, RL or recommender-system engineering papers without commercial data or a marketing outcome.
- Papers that only carry a "generative AI" label without substantive LLM use, mention AI in passing, or study pre-LLM rule-based chatbots or classic machine learning, including convolutional networks, VAEs or GANs used without a transformer or text-conditioned component.
