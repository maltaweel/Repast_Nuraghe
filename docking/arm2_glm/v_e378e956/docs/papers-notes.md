# Paper notes for the nuraghe ABM report (Methods / Introduction support)

Read from the agent's local copy of the papers, 2026-11-04.
Page conventions: for Collier & Ozik and Macal & North the printed proceedings page and the PDF page differ
(printed = PDF + 191 and printed = PDF + 5 respectively); both are given. Gilbert is the SAGE e-book where
"Page N of 66" = PDF page N. Heppenstall et al. is the printed Springer book page (PDF page noted, offset
varies 9->1 through the volume, so PDF page is given per item).

---

## 1. The agentic-ABM framework paper (2026; cited in the repository README)

**Citation:** withheld in this copy for anonymous review (the repository README cites the paper).
Open access (CC BY 4.0).
Pages below are PDF pages (article is 16 pp.).

**The argument for coupling agentic AI with ABM (core framing for our project):**
- ABM formalizes agents and behaviours so results are testable and replicable, but in archaeological ABM
  "behavior is often programmed and incorporated directly by researchers, which can limit possible outcomes"
  and can import researcher bias or miss behaviours entirely (p. 4). Archaeology cannot observe past behaviour,
  so hand-coded rules are a special constraint (p. 4).
- AI in archaeology has so far been case-specific (discriminative/generative: classification, reconstruction,
  gap-filling); its theoretical contribution has been indirect, and the theoretical work stays post hoc — the
  archaeologist interprets generative output rather than using the system to operationalize competing claims.
  "We know of no existing use of agentic AI in archeology" (pp. 3-4).
- Agentic AI's contribution is a reconfiguration of *one* element of the ABM architecture: the source of agent
  decision-making. In classical ABM the modeller enumerates the action space and stochasticity selects among
  options; an agentic engine generates the action space dynamically from the agent's perceptual and internal
  state, so "theoretical constructs (such as 'cooperation' or 'ritual authority') can be operationalized as
  goal specifications or contextual cues rather than as hand-encoded action rules" (p. 7).
- The "potential past" (extending Forte 2010): rather than singular reconstructions, explore "structured ranges
  of plausible conditions under which social, cognitive, and material phenomena could have emerged"; theory is
  reinterpreted as a generator of constraints, premises and mechanisms defining "what was possible, rather than
  what can be asserted as factual" (p. 3). Falsifiability is relocated: "falsifiability is not sought in the
  verification of a single historical narrative, but in the evaluation of which theoretical configurations fail
  to produce coherent, stable, or perceptually plausible worlds" (p. 9).

**How they propose the tooling should work (our implementation blueprint):**
- Architecture: ABM layer advances discrete agent states tick by tick; a reconstructed environment renders the
  spatial/visual/material conditions for the next tick's decisions; perception feeds the engine, action writes
  back into model state, loop closes (pp. 7-8). The ABM is the orchestrator: it advances simulation time, holds
  the authoritative agent/environment state, and invokes the decision engine at each agent decision point; the
  engine is stateless with respect to simulation time, so all needed history must be in the prompt context
  (pp. 10-12).
- Decision engine: SLMs / domain-specific language models (DSLM) / hierarchical reasoning models (HRM) instead
  of general LLMs — archaeological data is too disparate and small for fine-tuning a general LLM (p. 6).
  Three-stage training: (1) general pre-trained SLM base (e.g. Phi, Mistral, Gemma families); (2) domain
  adaptation on archaeological literature and databases (ARIADNE, tDAR, Open Context) + ethnographic/historical
  records; (3) task-specific fine-tuning on annotated decision examples built by the researchers — "the largest
  methodological unknown in the architecture" (pp. 9-10).
- Prompt protocol — three parts at each decision step: persistent system specification (agent identity, goals,
  theoretical constraints); rolling context window (visible environment, audible events, proximal agents,
  internal state such as fatigue/attention/memory); recent action history (pp. 9-10). Output is structured:
  next action + optional internal state update + natural-language justification (p. 10).
- Data interchange: ABM serializes per-agent perceptual/internal state to JSON; engine returns a JSON action;
  both conform to a simulation ontology schema. This decouples ABM internals from the engine and "permits
  logging and audit of every decision, which is essential for the reproducibility and interpretability of
  simulation results" (p. 10). A shared ontology (physical entities, perceptual properties, social relations,
  temporal elements, theoretical constructs; CIDOC-CRM as starting point) is "the medium through which
  theoretical commitment is expressed" (p. 10).
- Coupling patterns: call-based (engine as external service; per-call latency limits scale), local embedding
  (small model in-process; size-limited), batched coupling (decisions grouped across agents/timesteps;
  granularity traded for throughput). For "typically modeling dozens to hundreds of agents over simulated
  decades, call-based or batched coupling with a locally hosted SLM or HRM is likely the most practical starting
  point" (p. 7). Platform review concludes "Mesa and Repast4Py emerge as the most immediately viable coupling
  platforms" (p. 6); Repast/Repast4Py praised for HPC scalability, distributed runs, and "running scenarios that
  explore variability across hundreds of model iterations" (p. 5, citing Collier and Ozik 2022).
- Worked illustration: monument construction is named as a use case — "in mobilizing the construction of
  monuments, agents would generate tasks and actions in organizing and obtaining the needed materials for
  building monuments", seeking "what is possible based on social and environmental constraints (e.g.,
  constraints of technology or climate)"; more consistent outcomes across runs indicate what is likely (p. 12).
  Directly analogous to nuraghe construction logistics.

**Scenario exploration and validation statements:**
- Uncertainty is made explicit rather than eliminated: classical ABM encodes uncertainty in chosen rules and
  stochastic draws; agentic simulation relocates it into an inspectable-but-not-fully-transparent engine;
  running the coupled model under varying theoretical specifications and comparing outcomes is the analytical
  method — "the methodological novelty lies not in eliminating ambiguity but in rendering its sources computable
  and comparable" (p. 13).
- Evidence acts as constraint: simulations "foreground the role of evidence as constraint, boundary condition,
  and corrective force, ensuring that generativity remains archeologically grounded"; uncertainty becomes "a
  measurable dimension of knowledge production" (p. 9).
- Validation of engine outputs is flagged as an open problem: "how to determine whether the engine is generating
  behaviorally plausible actions rather than merely fluent ones — is an open question shared with agentic AI
  research more broadly", along with fine-tuning corpus construction and the computational cost of engine calls
  at statistical-analysis scale (p. 12).
- ODD protocol compatibility: Overview/Details unchanged; Design concepts must be extended — under
  'stochasticity' declare that engine context-sensitivity replaces/augments random draws; under 'learning' and
  'adaptation' characterize the engine's decision logic and training provenance; they expect a modified ODD
  standard for agentic ABM to emerge (p. 13). Emergence remains an empirical property of the system, measured
  "through the analysis of outcomes across model runs", not something the formalism guarantees (p. 4).

---

## 2. Collier N., Ozik J. (2022), "Distributed Agent-Based Simulation with Repast4Py"

**Citation:** Collier, N. & Ozik, J. (2022). Distributed agent-based simulation with Repast4Py. In *Proceedings
of the 2022 Winter Simulation Conference (WSC)*, B. Feng et al. (eds.), IEEE, Singapore, pp. 192-206.
Page cites below are printed proceedings pages (PDF page = printed - 191).

- **What Repast4Py is:** "a Python agent-based modeling framework that provides the ability to build large,
  MPI-distributed agent-based models (ABM) that span multiple processing cores", designed as "an easier on-ramp
  for researchers from diverse scientific communities to apply distributed ABM methods" (p. 192, abstract).
  BSD-3 licensed; builds on mpi4py, NumPy/PyTorch and the Python C API (pp. 192-193); newest member of the
  Repast suite after Repast Simphony (Java) and Repast HPC (C++/MPI) (p. 193).
- **One-sentence architecture (usable in Methods):** In Repast4Py an ABM's agents and environment are
  partitioned among multiple MPI processes running in parallel, with the framework maintaining "a coherent
  unified simulation from these separate processes" via Shared classes whose instances cooperate across ranks
  (p. 193).
- **Agent distribution across ranks:** each agent resides on, and is local to, one compute process, which
  executes its behaviour; processes may also hold read-only copies of non-local "ghost" agents (with `save` /
  `restore` / `update` state-serialization methods) so local agents can interact with neighbours on other ranks
  (pp. 193, 195-196). Agent ids are a (type, creating-rank, id) triple unique across the simulation (p. 193).
  Spaces (SharedGrid, SharedCSpace, SharedValueLayer) and networks are each partitioned so every rank owns a
  subsection, stitched to neighbours through a duplicated buffer zone (p. 195); network partitions can be made
  with METIS, which "can result in increased performance given the resulting smaller number of ghost agents"
  (p. 198). Scheduling is a distributed discrete-event scheduler "tightly synchronized across processes"
  (SharedScheduleRunner) (p. 194); agents crossing projection bounds are migrated with an MPI all-to-all
  exchange (p. 200).
- **Performance claims and guidance:** strong-scaling study on Argonne's Bebop cluster with 3.6 million walker
  agents on a 2016x2016 grid: 320.15 s at 36 ranks vs 71.92 s at 288 ranks, i.e. speedups of 1.88x (36->72),
  1.85x (72->144), 1.28x (144->288), parallel efficiency 0.94 / 0.87 / 0.55 — "scales well through 144 processes
  and then sees a drop off at 288" as inter-process communication overtakes computation (p. 203, Table 2). A
  6-million-node small-world rumour model (METIS partitioning) scaled only to 1.75x at 288 ranks (efficiency
  0.22) because per-tick work was light — illustrating that "structural differences between even simple models
  can dramatically affect scaling performance" (p. 203, Table 3). Tuning workflow: profile with cProfile/
  kernprof, re-code hotspots with NumPy + Numba; load balancing and caching agents that bounce between border
  ranks also help (pp. 200-202).

---

## 3. Gilbert N. (2020), *Agent-Based Models*, 2nd edition

**Citation:** Gilbert, N. (2020). *Agent-Based Models* (Quantitative Applications in the Social Sciences,
2nd ed.). Thousand Oaks, CA: SAGE Publications. DOI 10.4135/9781506355580, online ISBN 9781506355580.
NOTE: the supplied PDF (66 pp.) contains the Series Editor's Introduction, Preface, Chapter 1, Resources,
Glossary and References only — Chapters 2-5 are not in the file, so V&V is documented from the glossary and
Ch. 1 cross-references. Page cites: e-book "Page N of 66", which equals PDF page N.

- **Definition of ABM:** "agent-based modeling is (1) a computational method that enables a researcher to
  create, analyze, and (2) experiment with (3) models composed of (4) agents that interact within (5) the
  environment" — each of the five terms gets its own section (p. 13; the same definition is quoted on p. 7).
- **Why ABM vs variable/equation-based approaches:** it allows "modeling individual heterogeneity,
  representing explicitly agents' decision rules, and situating agents in a geographical or another type of
  space", plus multiple scales, emergence of macro structure from individual action, and adaptation/learning
  (p. 13). Experiments on models replace impossible/unethical experiments on social systems: an experiment can
  be repeated many times over ranges of parameters — with the caveat that results are only interesting "if the
  model behaves in the same way as the human system... and one may not know whether that is the case. So,
  experimentation on models is not a panacea" (p. 15).
- **Agents and environment:** agents are "either separate computer programs or, more commonly, distinct parts of
  a program that are used to represent social actors — individual people, organizations such as firms, or
  bodies such as nation-states", programmed to react to a computational environment (p. 17). Glossary: "a
  computer program, or part of a program, that can be considered to act autonomously and that represents an
  individual, organization, nation-state, or other social actor" (p. 39). The environment is the virtual world
  in which agents act, commonly representing geographical space (p. 17).
- **Characteristic features of ABM (sect. 1.3, pp. 29-31):** ontological correspondence (direct mapping between
  computational agents and real-world actors, easing design and interpretation, p. 29); heterogeneous agents
  (each can follow its own preferences/rules where analytics requires representative agents, p. 29);
  representation of the environment incl. GIS-linked landscapes (p. 30); agent interactions (from simple data
  transfer to language-based messaging, p. 30); bounded rationality (Simon; "the challenge is usually not to
  limit the rationality of agents but rather to extend their intelligence", and zero-intelligence agents can
  still match macro behaviour, pp. 30-31); learning (individual, population/selection, and social learning,
  p. 31).
- **Verification vs validation (glossary, since Ch. 4 is not in this PDF):** "validation — The process of
  checking that a model is a good representation of the target"; "verification — The process of checking that a
  model conforms to its specification — that is, that it does not include errors, also called bugs" (p. 44).
  Ch. 1 promises that Ch. 4 "provides some practical advice about developing, verifying, and validating
  agent-based models" and Ch. 5 covers policy applications (p. 13); the 2nd edition "expands the coverage of
  verification, validation, and documentation" and adds ABMs informing public policy (p. 7). A model's target
  is "the social phenomenon or process that is represented by a model" (p. 44).

---

## 4. Heppenstall A.J., Crooks A.T., See L.M., Batty M. (eds.) (2012), *Agent-Based Models of Geographical Systems*

**Citation:** Heppenstall, A.J., Crooks, A.T., See, L.M. & Batty, M. (eds.) (2012). *Agent-Based Models of
Geographical Systems*. Dordrecht: Springer. DOI 10.1007/978-90-481-8927-4. Page cites are the printed book
pages; PDF page in brackets where useful. Chapters used: 1 (Batty et al.), 5 (Crooks & Heppenstall),
7 (Manson, Sun & Bonsal), 8 (Abdou, Hamill & Gilbert), 10 (Ngo & See), 12 (Crooks & Castle).

- **Purpose of spatial ABM (Ch. 1):** after 50 years of aggregate, parsimonious geographical modelling, "there
  has been a perceptible shift from aggregate to disaggregate, from populations to individuals, from macro to
  micro. In this, the notion of an 'agent' has become the focus of this new quest" (p. 2 [PDF 11]). ABMs
  "represent geographical systems at a level of richness and variety that is an order of magnitude greater than
  their aggregate precursors", deliberately breaking Occam's razor because excluding untestable hypotheses
  "distort[s] our theory simply due to the expediency of not being able to test it" (pp. 3-4 [PDF 12-13]).
- **Model purpose beyond prediction (Ch. 1):** "models are no longer built for prediction per se but as much to
  inform general scientific inquiry as well as any debate between stakeholders over what the future might hold
  (Epstein 2008). In short, these kinds of model are as much to structure debate and dialogue as to provide
  measures of how the future might turn out" (p. 4 [PDF 13]) — useful for framing scenario exploration.
- **Agent properties (Ch. 5, Crooks & Heppenstall):** features common to most agents: autonomy (no centralised
  control; independent decisions), heterogeneity, and active features — pro-active/goal-directed,
  reactive/perceptive (with 'mental maps'), bounded rationality, interactive/communicative, mobility,
  adaptation/learning producing complex adaptive systems (p. 87 [PDF 94]). Agents can represent "people,
  buildings, cars, land parcels, water droplets or insects" (p. 88 [PDF 95]); an ABM is a collection of
  multiple interacting agents situated in a simulation environment (p. 89 [PDF 96]); rules come from published
  literature, expert knowledge, data analysis or numerical work (p. 89 [PDF 96]); environments fix proximity by
  distance, grid adjacency, or network connectivity (p. 90 [PDF 97]); ABM as "a miniature laboratory... a tool
  to 'think with'" (p. 90 [PDF 97]).
- **ABM vs CA and microsimulation (Ch. 5):** CA cells are fixed and cannot hold multiple attributes while agents
  roam and multi-attribute; MSM is one-directional (policy->individual) with no interaction between individuals
  and "does not have the behavioural modelling capability of ABM"; the two are complementary and hybridization
  is a trend (pp. 91-92 [PDF 98-99]).
- **Design workflow (Ch. 8, Abdou, Hamill & Gilbert):** stages: identify the research question; review relevant
  literature ("all ABMs are built based on assumptions (usually about the micro-level). These assumptions need
  to be clearly articulated, supported by the existing theories and justified by whatever information is
  available", p. 149 [PDF 152]); model design — per agent type, specify attributes and behavioural rules as
  condition-action lists of how environment affects agent and vice versa; choose environment form (spatial vs
  network) and outputs showing reproduction of the targeted macro-level regularities (p. 149 [PDF 152]);
  implementation as setup + dynamics procedures (p. 150 [PDF 153]).
- **Verification, calibration, validation (Ch. 5 and Ch. 10):** "Verification is the process of making sure
  that an implemented model matches its design. Validation is the process of making sure that an implemented
  model matches the real-world" (North & Macal 2007, quoted Ch. 5, p. 93 [PDF 100]). Validity is not binary —
  "a model can have a certain degree of validity" (p. 93 [PDF 100]); calibration fine-tunes parameters to a
  context, "many if not most agent-based models suffer from a lack of uniqueness in parameter estimation"
  because assumptions outweigh data (p. 94 [PDF 101]). Ch. 10 (Ngo & See) gives a four-step validation
  pipeline: (1) face validation (do animated behaviours/output trends match reality?), (2) sensitivity analysis
  (which parameters affect outputs?), (3) calibration (do processes, parameters, results match reality?),
  (4) output validation (do predictions match reality?) — Fig. 10.1, p. 183 [PDF 184]; "very few examples of
  where comprehensive system validation has been applied to ABMs" (p. 183 [PDF 184]); verification = face
  validation + sensitivity analysis (p. 184 [PDF 185]); face validation typically needs >= 30 runs to compare
  simulated vs real distributions (p. 185 [PDF 186]); Zeigler's three validation types — replicative,
  predictive, structural — are laid out on p. 182 [PDF 183]; GA-based calibration with fitness measures RMSE,
  MAPE, ROC, Kappa, Multiple Resolution goodness-of-fit, and Pareto fronts of non-unique parameter sets
  (pp. 189-190 [PDF 190-191]).
- **Emergence and complexity (Ch. 7, Manson et al.):** emergence = "processes occurring at one level that are
  not evident based on a summing up of lower-level processes" (p. 131 [PDF 135]); emergent properties are
  scalar and often unintentional (traffic gridlock from individual driving decisions) (p. 132 [PDF 136]).
  Evaluation: calibration = adjusting parameters/specifications to fit theory or data; verification = does the
  model run per design and intention (simulated data + sensitivity testing); validation = comparing outputs
  with real-world situations or other models via statistical and geovisualization analysis; pattern-process
  disconnect and equifinality (different processes, same outcome) are the standing dangers (pp. 130-131
  [PDF 134-135]). The Anasazi ABM (Axtell et al. 2002; Dean et al. 2000) is their standing example of an
  archaeological model generating a pattern pre-determined by archaeologists (p. 131 [PDF 135]).
- **Geospatial ABM (Ch. 12, Crooks & Castle):** reviews GIS-ABM integration, coupling methods and toolkit
  choice, with guidelines for developing geospatial simulations (abstract, p. 219 [PDF 218]); GIS handles
  space well but time poorly (snapshot model, redundant storage), which is why dynamic simulation is coupled
  to GIS (pp. 221-222 [PDF 220-221]). Ch. 15 (Evans, "Uncertainty and Error", pp. 309ff) covers input,
  parameter and model-form error; flagged by Ch. 5 (p. 94 [PDF 101]), not extracted in detail here.

---

## 5. Macal C.M., North M.J. (2014), "Introductory Tutorial: Agent-Based Modeling and Simulation"

**Citation:** Macal, C.M. & North, M.J. (2014). Introductory tutorial: agent-based modeling and simulation.
In *Proceedings of the 2014 Winter Simulation Conference*, A. Tolk et al. (eds.), IEEE, Argonne National
Laboratory preprint, pp. 1-15. Page cites are printed pages (PDF page = printed - 5).

- **Definition of ABM:** "Agent-based simulation (ABS), or agent-based modeling (ABM), is a modeling and
  computational framework for simulating dynamic processes that involve autonomous agents. An autonomous agent
  acts on its own without external direction in response to situations the agent encounters during the
  simulation. Modeling a population of autonomous agents, each with its own characteristics and behaviors, that
  extensively interact is a defining feature of an ABS" (p. 1 [PDF 1]). ABM "is most commonly used to model
  individual decision-making and social and organizational behavior" (p. 1 [PDF 1]).
- **The widely quoted agent-properties list (p. 9 [PDF 4], Fig. 1):** Autonomy — "An agent is autonomous and
  self-directed"; Modularity — "An agent is modular or self-contained... an identifiable, discrete entity with
  a set of characteristics or attributes, behaviors, and decision-making capability" with a clear boundary;
  Sociality — "An agent is social, interacting with other agents" (contention for space, communication,
  influence); Conditionality/proactivity — an agent has a state that varies over time, and its "behaviors are
  conditioned on its state". Additional, non-requisite properties: explicit goals ("criteria against which to
  assess the effectiveness of its decision and actions"), learning and adaptation, memory (p. 9 [PDF 4]).
- **Structure of an ABM (p. 8 [PDF 3]):** three elements: (1) agents, their attributes and behaviours;
  (2) agent relationships and methods of interaction, with an underlying topology of connectedness;
  (3) the agents' environment (p. 8 [PDF 3]). Interaction topologies include soup, grid/lattice, network, and
  GIS "realistic patches of geo-spatial landscapes" (p. 10 [PDF 5]); the essential idea is that agents interact
  only with a limited set of neighbours at any time (p. 10 [PDF 5]).
- **Emergence as motivation (p. 10 [PDF 5]):** "One of the motivations for agent-based modeling is its ability
  to capture emergence. Even simple agent-based models in which agents are completely described by simple,
  deterministic rules and use only local information can self-organize and sustain themselves in ways that have
  not been explicitly programmed into the models" (p. 10 [PDF 5]).
- **What ABM is used for (pp. 1-8):** applications "from modeling ancient civilizations that have been gone for
  hundreds of years, to designing new markets for products that do not exist right now"; the tutorial's goals
  are to show ABS is Useful, Usable, Used; "only agent-based models can explicitly incorporate the complexity
  arising from individual behaviors and interactions that exist in the real-world" (p. 2 [PDF 2]); applications
  span epidemiology, supply chains, markets, health care, ancient civilizations (pp. 1, 8); the abstract frames
  ABMs as "electronic laboratories to aid in discovery" (p. 1 [PDF 1]).
- **Workflow and documentation (p. 12 [PDF 7]):** Table 2 gives the pre-development question checklist (model
  purpose and value-added of ABM; who the agents are; agent data static vs endogenous; agent behaviours and
  how to represent them — if-then rules, reinforcement learning, heuristics, regression, neural networks;
  interaction design; experiment design; and "How might we validate the model, especially the agent behaviors
  and the agent interaction mechanisms?") (p. 12 [PDF 7]). Describing ABMs: ODD (Overview, Design concepts,
  Details) is "chief among these standards", quoting Grimm et al. (2010) on making model descriptions complete
  so ABMs are "less subject to criticism for being irreproducible" (p. 12 [PDF 7]). Design is a key phase using
  object-oriented patterns and reusable stubs to verify the core design before scaling up (p. 13 [PDF 8]).

---

## Cross-paper synthesis hooks for our Methods section

1. Framing: the framework paper's "potential past" + Heppenstall Ch. 1's "models to structure debate" justify
   exploring plausible construction scenarios rather than claiming a unique reconstruction.
2. Agent design: Macal & North's four requisite properties + Heppenstall Ch. 5 feature list = the checklist for
   builder/crew/community agents; Gilbert supports bounded rationality and heterogeneous agents.
3. Platform: Repast4Py's MPI partitioning is a top viable coupling platform per the framework paper, p. 6; cite
   Collier & Ozik pp. 193-195 (architecture) and p. 203 (scaling; efficiency decays past ~144 ranks).
4. Validation: North & Macal's verification/validation distinction (Heppenstall Ch. 5, p. 93) + Ngo & See's
   four-step pipeline (>= 30 runs) + Gilbert's glossary; declare agentic stochasticity in ODD (A&F p. 13).
5. Precedent/caveat: Heppenstall Ch. 7's Anasazi discussion (pattern vs process, equifinality, p. 131) is the
   honest caveat for inferring construction organization from standing towers.
