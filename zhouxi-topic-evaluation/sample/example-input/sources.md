# Source records

Search protocol: Web of Science and Scopus were searched with the query "perovskite lifetime prediction degradation". The search identified 1,240 records; after deduplication we screened 210 records and included 5 studies. We excluded 205 records lacking evaluation data.

## S1 Arrhenius lifetime extrapolation for perovskite cells (2022)

The task is estimating perovskite cell lifetime from accelerated aging tests.
The method is Arrhenius extrapolation from high-temperature aging data.
Data come from 40 aging batches with weekly efficiency measurements.
Evaluation uses prediction error of time-to-20%-efficiency-loss.
Results show Arrhenius extrapolation assumes constant humidity and misses humidity-driven degradation.
A limitation is that humidity cycling effects remain unaddressed; future work should model humidity-triggered phase segregation.

## S2 Machine learning lifetime prediction for perovskite cells (2024)

The task is perovskite cell lifetime prediction from degradation data.
The method is a machine learning model that predicts perovskite cell lifetime from degradation curves and composition features.
Data are degradation curves from 3000 cells with composition features.
Evaluation reports prediction accuracy on held-out cells.
Results show the machine learning model significantly improved lifetime prediction accuracy over linear regression.

## S3 Inline photoluminescence process control (2023)

The task is process control for perovskite module manufacturing.
The method links inline photoluminescence signals to lamination parameters for yield control.
Data are factory production records with yield outcomes.
Evaluation uses manufacturing yield percentage before and after control.
Results show photoluminescence-guided control improved yield, but factory data access was restricted to the partner.

## S4 Generative design of perovskite compositions (2025)

The task is designing new perovskite compositions with high efficiency.
The method is a generative model trained on composition databases to propose new compositions.
Data are 8000 compositions with measured efficiency.
Evaluation uses predicted versus measured power conversion efficiency.
Results show generative candidates did not significantly outperform random search; no significant difference was found.

## S5 Encapsulation damp-heat protocol study (2021)

The task is encapsulation testing of perovskite modules under damp heat.
The method is the standard damp-heat protocol at 85 degrees and 85% humidity for 1000 hours.
Data are efficiency retention measurements on encapsulated modules.
Evaluation reports efficiency retention after 1000 hours.
Results show standard encapsulation retains 92% efficiency after damp-heat testing.
