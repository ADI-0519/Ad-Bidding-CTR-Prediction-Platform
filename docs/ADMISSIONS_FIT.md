# Programme fit and portfolio scope

Assessed 2026-12-05 for **Imperial MSc Computing (Artificial Intelligence and Machine Learning)** and **UCL MSc Machine Learning**, following the user's clarification. Applicant: current KCL BSc Artificial Intelligence student. The supplied CV is the basis for the assessment; other project repositories and claims have not been independently audited.

## Judgement

The proposed project can add strong **complementary evidence**, but cannot be labelled a guaranteed hypercompetitive admissions asset. A generic Kafka/FastAPI/XGBoost demo adds little to this particular CV. A completed, reproducible ML-systems experiment adds more: it makes independently owned deployment and measurement evidence inspectable alongside existing ML research and internship experience.

Do not let this project reduce dissertation quality, academic performance, reference strength or application specificity. The current portfolio does not lack breadth. We should optimise the marginal evidence, not the number of technologies or project bullets. This is a judgement about the supplied portfolio, not a university admissions scoring rule.

## Programme-specific facts

### Imperial

The appropriate named target is **Computing (Artificial Intelligence and Machine Learning)**, not automatically the plain MSc Artificial Intelligence. Imperial's course guidance directs applicants with a full CS/AI degree towards the advanced Computing specialism. Its published minimum is a first-class degree with substantial Computing content.

For a KCL AI BSc, evidence the actual computing/mathematical preparation through the transcript and relevant modules rather than relying on the degree title. The supplied CV's first-class trajectory, mathematics/statistics, ML, computational theory and programming results are relevant preparation; they do not guarantee selection.

Sources: [official Computing AI/ML course](https://www.imperial.ac.uk/study/courses/postgraduate-taught/computing-artificial-intelligence-msc/), [AI course background guidance](https://www.imperial.ac.uk/computing/prospective-students/courses/pg/mai/), [departmental entry FAQ](https://www.imperial.ac.uk/computing/prospective-students/pg/faqs/). Imperial's full pages were intermittently inaccessible through the research browser; official search-index text and the accessible departmental material supported this distinction. Check the application-cycle page before submission.

### UCL

The current 2027 Machine Learning MSc page specifies a quantitative minimum upper-second degree and comfort with undergraduate linear algebra/calculus. Its application guidance asks for course-specific motivation, relevant preparation, programming and career direction. Meeting the minimum is not a prediction of competitiveness.

The compulsory Supervised Learning module is explicitly mathematical and proof-oriented. The 60-credit project emphasises individual analysis, design, implementation and realistic planning. Thus mathematical understanding and rigorous existing research should remain central to the application; production tooling is complementary, not a replacement.

Sources: [official ML MSc](https://www.ucl.ac.uk/study/prospective-students/graduate/courses/machine-learning-msc), [Supervised Learning](https://www.ucl.ac.uk/module-catalogue/modules/supervised-learning-COMP0078), [ML project](https://www.ucl.ac.uk/module-catalogue/modules/msc-machine-learning-project-COMP0091). Module pages describe 2026/27 and are indicative, not guaranteed 2027/28 offerings.

## How this project fits the existing CV

| Existing evidence in supplied CV | What it already demonstrates | What CTR should add, not repeat |
|---|---|---|
| LLM-deception dissertation | Supervised research, controlled robustness evaluation and metric reconstruction | A deployment/system constraint, not another broad LLM research story |
| TypiClust | Reproduction, algorithmic extension, repeated-seed comparisons and uncertainty | Deadline-aware useful throughput and honest performance attribution |
| Seekr | End-to-end ML application with retrieval and segmentation evaluation | Replayable streaming, tail latency and failure accounting, not another dashboard |
| UK policy knowledge graph | Evidence-grounded structured modelling and generalisation evaluation | No need to add a separate semantics/knowledge-graph subsystem |
| Goldman Sachs internship | Actor-style concurrency, gRPC, optimisation and production observability | Independent, public, reproducible systems ownership beyond another concurrency claim |
| KCL AI academic record | Relevant computing/ML study and a strong reported academic trajectory | Practical investigation, not a substitute for mathematical foundations |

For the personal statement, use the dissertation and/or TypiClust as the primary research-depth examples. Use CTR concisely to explain a specific lesson about deploying evaluated models under resource/deadline constraints. Do not compress all projects into a stack list. The project should support an intellectual progression, not merely occupy another paragraph.

## Revised core scope

Keep one genuine CPU model, a serious LR baseline, future-test evaluation, shared inference fidelity, one synchronous path, Kafka replay, size-or-time batching, controlled process/thread comparisons, and exact failure accounting. Produce a small reproducibility bundle and a short empirical report with at least one explained non-obvious trade-off.

Defer adaptive scheduling, multiple datasets/model families, feature stores, Kubernetes and distributed budget enforcement unless measurements establish a specific need. The original [research plan](RESEARCH_PLAN.md) is a design space, not a requirement to implement every extension. The [benchmark protocol](BENCHMARK_PROTOCOL.md) still governs any eventual performance claim.

The previously stated 12% figure remains unsupported. The completed [streaming evaluation](results/KAFKA_STUDY.md) now contains short-run delivery checks and a ten-minute observed goodput of 2,305.89 timely predictions/s, but the latter failed the declared deadline/control gates. Do not turn those observations into an unqualified SLO-compliant capacity claim. Report only measured endpoints. Negative findings can be useful if their conditions and limitations are explicit. Code is AI-assisted here; readability, correctness, testing and the applicant's ability to understand/defend it matter, not pretending it was exclusively human-authored.

## Development decision

Proceed with spec-driven, small reviewable increments. Each increment gets a normative spec, acceptance tests, implementation, focused execution, independent review and recorded limitations. [Spec 001](specs/001-result-accounting.md) establishes result accounting before infrastructure. It does not satisfy the CV's finished-platform claim by itself.
