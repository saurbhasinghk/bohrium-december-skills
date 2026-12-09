# Task: decide a research-topic portfolio on perovskite stability

Evaluate the candidate topics below against the provided source
records (sources.md) under the constraint scenario (constraints.md).
Judge novelty only against the provided records. Decide, for each
topic, whether to advance, revise, or abandon it, and select a
portfolio under the resource budget.

## Candidate topics

### T1 Humidity-triggered phase-segregation early-warning model

The object is encapsulated perovskite solar cells aged at 85% relative humidity.
The outcome variable is time-to-20%-efficiency-loss, measured weekly.
We compare against the standard Arrhenius extrapolation baseline on the same aging batches.
The claim fails if prediction error is not reduced by at least 25% versus baseline in at least 2 of 3 batches.
We propose a novel early-warning model that couples halide-migration kinetics with humidity cycling, unlike existing lifetime models that assume constant humidity.
Open aging dataset from the materials archive is available for download.
Premature module failure wastes 12% of installed capacity value for solar farm operators and burdens engineers with replacement work.
A reliable early-warning model would enable operators to schedule replacement before failure.

### T2 Machine-learning lifetime prediction for perovskite cells

The object is perovskite solar cells with measured degradation curves.
The outcome variable is predicted lifetime in hours.
We compare against linear regression as baseline.
The claim fails if prediction accuracy is below 80% on held-out cells.
We propose a machine learning model that predicts perovskite cell lifetime from degradation curves and composition features.
The degradation dataset is publicly available.

### T3 Proprietary factory aging-line yield optimization

The object is production-line perovskite modules in a partner factory.
The outcome variable is manufacturing yield percentage.
We compare against the current factory process baseline.
The claim fails if yield does not improve by at least 5% within one production quarter.
We propose a novel closed-loop control method coupling photoluminescence decay curves with real-time lamination temperature adjustment.
The factory aging-line data are required for training.
Factory operators would benefit from higher yield.

### T4 Better solar materials with AI

The object is solar energy materials in general.
We want to use AI to make better materials somehow.

### T5 GPU-heavy generative design of new perovskite compositions

The object is candidate perovskite compositions screened in simulation.
The outcome variable is predicted power conversion efficiency.
We compare against random composition search as baseline.
The claim fails if no candidate exceeds the baseline efficiency by at least 2% after screening.
We propose a novel diffusion-based generative model conditioned on stability descriptors to design new perovskite compositions.
The composition database is publicly available.
This topic requires a GPU cluster for generative model training.
Solar researchers would benefit from new high-efficiency compositions.

### T6 Replication study of standard encapsulation testing

The object is encapsulated perovskite modules under damp-heat testing.
The outcome variable is efficiency retention after 1000 hours.
We compare against the published encapsulation protocol baseline.
The claim fails if retention differs by more than 3% from the published protocol.
This topic does not propose a new method; it merely replicates the standard encapsulation test to check reproducibility.
The test modules are available in our lab.
